"""Endpoints for the Bolna voice agent: its five tools, incoming-call details and call status.

Tools always answer 200 with `ok`, because the agent may only confirm something to the older adult
after `ok: true`. Bolna does not document what its agent sees for other status codes.
"""

import hmac
import logging
import re
import time
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import Connection
from psycopg.rows import DictRow
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from . import bolna
from .calls import (
    FINISHED,
    UNANSWERED,
    CallRefused,
    NoMoreTries,
    appointment_variables,
    cancel_callbacks,
    clock,
    pending_callbacks,
    person_variables,
    place_reminder_call,
    reminder_variables,
    retry_unanswered_call,
)
from .config import get_settings
from .db import AgentDb, act_as_caregiver
from .reminders import get_reminder, list_reminders, save_reminders, set_outcome
from .whatsapp import alert_caregiver

logger = logging.getLogger("uvicorn.error")
Result = dict[str, Any]

# Bolna's custom tools send the configured value in the Authorization header.
bearer = HTTPBearer(auto_error=False)


def only_bolna(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> None:
    secret = get_settings().bolna_tool_secret
    given = credentials.credentials if credentials else ""
    if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not allowed")


router = APIRouter(dependencies=[Depends(only_bolna)])


def now_utc() -> datetime:
    return datetime.now(UTC)


def failed(error: str) -> Result:
    return {"ok": False, "error": error}


# --- What the agent sends -------------------------------------------------------------------


def _blank(value: object) -> object:
    """Treat empty values and unfilled placeholders, "%(notes)s" or "{notes}", as missing."""
    if isinstance(value, str) and re.fullmatch(
        r"\s*|none|null|%\(\w+\)[sif]|\{+[\w.]+\}+", value.strip(), re.I
    ):
        return None
    return value


def _shorten(limit: int) -> BeforeValidator:
    return BeforeValidator(lambda value: value[:limit] if isinstance(value, str) else value)


def _urgency(value: object) -> str:
    """Anything not clearly routine counts as urgent, so an unusual word cannot hide a problem."""
    routine = ("", "low", "normal", "medium", "routine", "not urgent", "non-urgent")
    return "normal" if str(_blank(value) or "").strip().lower() in routine else "urgent"


Notes = Annotated[str | None, _shorten(1000), BeforeValidator(_blank)]


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="ignore", coerce_numbers_to_str=True)


class CallerIn(ToolInput):
    caller_phone: str
    verification_value: str  # year of birth


class ResponseIn(ToolInput):
    reminder_id: UUID
    outcome: Literal["reported_taken", "reported_not_taken", "uncertain", "stopped", "acknowledged"]
    notes: Notes = None
    idempotency_key: Annotated[str | None, _shorten(200), BeforeValidator(_blank)] = None


class CallbackIn(ToolInput):
    reminder_id: UUID
    delay_minutes: Annotated[int, Field(ge=1, le=720)]
    reason: Notes = None


class FollowupIn(ToolInput):
    reminder_id: UUID
    reason: Annotated[str, _shorten(1000), Field(min_length=1, pattern=r"\S")]
    urgency: Annotated[Literal["normal", "urgent"], BeforeValidator(_urgency)] = "normal"


# --- Finding whose request it is ------------------------------------------------------------


def open_reminder(conn: Connection[DictRow], reminder_id: UUID) -> tuple[DictRow, DictRow] | None:
    """The recipient and reminder, continuing as their caregiver so RLS applies from here on."""
    recipient = conn.execute(
        """select p.* from public.reminders r
           left join public.medicine_schedules s on s.id = r.schedule_id
           left join public.appointments a on a.id = r.appointment_id
           join public.care_recipients p on p.id = coalesce(s.recipient_id, a.recipient_id)
           where r.id = %s""",
        (reminder_id,),
    ).fetchone()
    if recipient is None:
        return None
    act_as_caregiver(conn, recipient["caregiver_id"])
    reminder = get_reminder(conn, recipient["id"], reminder_id)
    return None if reminder is None else (recipient, reminder)


def spoken_reminder(recipient: DictRow, reminder: DictRow) -> str:
    """Names a reminder in an alert without saying which medicine or appointment it is."""
    if reminder["appointment_id"]:
        return "an appointment reminder"
    local = reminder["scheduled_at"].astimezone(ZoneInfo(recipient["timezone"]))
    return f"the {clock(local)} medicine reminder"


def phone_number(raw: str) -> str:
    return "+" + re.sub(r"\D", "", raw)


# Failed checks per phone number, so a year of birth cannot be guessed by trying them all.
MAX_FAILURES, FAILURE_WINDOW = 5, 15 * 60
failures: defaultdict[str, list[float]] = defaultdict(list)


def verified_person(conn: Connection[DictRow], body: CallerIn) -> DictRow | None:
    """The one person with this phone number and year of birth."""
    phone = phone_number(body.caller_phone)
    recent = [t for t in failures[phone] if t > time.monotonic() - FAILURE_WINDOW]
    failures[phone] = recent
    years = re.findall(r"(?<!\d)(?:19|20)\d\d(?!\d)", body.verification_value)
    if len(recent) < MAX_FAILURES and len(years) == 1:
        people = conn.execute(
            "select * from public.care_recipients where phone = %s and birth_year = %s",
            (phone, int(years[0])),
        ).fetchall()
        if len(people) == 1:
            act_as_caregiver(conn, people[0]["caregiver_id"])
            return people[0]
    recent.append(time.monotonic())
    return None


NOT_VERIFIED = "The caller could not be verified. Share no health information."
NOT_FOUND = "No such reminder."


# --- The five tools -------------------------------------------------------------------------


@router.post("/tools/get_pending_reminders")
def get_pending_reminders(body: CallerIn, conn: AgentDb) -> Result:
    """Reminders whose time has come today and that are still open."""
    person = verified_person(conn, body)
    if person is None:
        return failed(NOT_VERIFIED)
    now = now_utc()
    local = now.astimezone(ZoneInfo(person["timezone"]))
    save_reminders(conn, person, local.date())
    # "uncertain" is left out: offering it again could lead to a second dose.
    waiting = ("unconfirmed", "snoozed", "reported_not_taken")
    return {
        "ok": True,
        "reminders": [
            {name: value for name, value in reminder_variables(row, local).items() if value}
            for row in list_reminders(conn, person["id"], local.date(), "any")
            if row["outcome"] in waiting and row["scheduled_at"] <= now
        ],
    }


@router.post("/tools/get_appointment_details")
def get_appointment_details(body: CallerIn, conn: AgentDb) -> Result:
    person = verified_person(conn, body)
    if person is None:
        return failed(NOT_VERIFIED)
    now = now_utc()
    local = now.astimezone(ZoneInfo(person["timezone"]))
    rows = conn.execute(
        """select title, location, preparation_instructions, scheduled_at as appointment_at
           from public.appointments where recipient_id = %s and scheduled_at > %s
           order by scheduled_at limit 5""",
        (person["id"], now),
    ).fetchall()
    return {"ok": True, "appointments": [appointment_variables(row, local) for row in rows]}


@router.post("/tools/record_reminder_response")
def record_reminder_response(body: ResponseIn, conn: AgentDb) -> Result:
    found = open_reminder(conn, body.reminder_id)
    if found is None:
        return failed(NOT_FOUND)
    recipient, reminder = found
    is_medicine = reminder["schedule_id"] is not None
    if body.outcome in ("reported_taken", "reported_not_taken") and not is_medicine:
        return failed("This is an appointment reminder. Use acknowledged, uncertain or stopped.")
    if body.outcome == "acknowledged" and is_medicine:
        return failed("This is a medicine reminder. Say whether it was reported taken or not.")

    is_new = conn.execute(
        """insert into public.reminder_responses (reminder_id, outcome, notes, idempotency_key)
           values (%s, %s, %s, %s)
           on conflict (reminder_id, idempotency_key, outcome) do nothing returning id""",
        (body.reminder_id, body.outcome, body.notes, body.idempotency_key),
    ).fetchone()
    now = now_utc()
    if is_new:
        set_outcome(conn, body.reminder_id, body.outcome, "older_adult", now)
        if body.outcome == "stopped":
            about = spoken_reminder(recipient, reminder)
            alert_caregiver(f"{recipient['name']} asked Saath to stop calling about {about}.")
    # A repeated request tries again to cancel, unless something newer has been recorded since.
    is_current = is_new or reminder["outcome"] == body.outcome
    # Calling again after "uncertain" could lead to a second dose.
    if is_current and body.outcome != "reported_not_taken":
        try:
            cancel_callbacks(conn, body.reminder_id, now)
        except bolna.BolnaError as error:
            logger.warning("A callback could not be cancelled: %s", error)
            if body.outcome == "stopped":
                # The answer is saved, but "I won't call you again" might not be true.
                return failed("Saved, but a callback already arranged could not be cancelled.")
    return {"ok": True, "outcome": body.outcome}


@router.post("/tools/schedule_callback")
def schedule_callback(body: CallbackIn, conn: AgentDb) -> Result:
    found = open_reminder(conn, body.reminder_id)
    if found is None:
        return failed(NOT_FOUND)
    recipient, reminder = found
    now = now_utc()
    callback_at = now + timedelta(minutes=body.delay_minutes)
    reply = {
        "ok": True,
        "delay_minutes": body.delay_minutes,
        "callback_time": clock(callback_at.astimezone(ZoneInfo(recipient["timezone"]))),
    }
    for call in pending_callbacks(conn, body.reminder_id, now):
        same_time = abs(call["scheduled_for"] - callback_at) < timedelta(minutes=1)
        if same_time and now - call["created_at"] < timedelta(minutes=1):
            return reply  # the agent sent the same request twice
    try:
        cancel_callbacks(conn, body.reminder_id, now)  # a new time replaces the old one
        place_reminder_call(conn, recipient, reminder, now, callback_at)
    except (bolna.BolnaError, CallRefused) as error:
        return failed(str(error))
    set_outcome(conn, body.reminder_id, "snoozed", "older_adult", now, callback_at)
    conn.execute(
        """insert into public.reminder_responses (reminder_id, outcome, notes)
           values (%s, 'snoozed', %s)""",
        (body.reminder_id, body.reason),
    )
    return reply


@router.post("/tools/request_caregiver_followup")
def request_caregiver_followup(body: FollowupIn, conn: AgentDb) -> Result:
    found = open_reminder(conn, body.reminder_id)
    if found is None:
        return failed(NOT_FOUND)
    recipient, _ = found
    conn.execute(
        """insert into public.followup_requests (recipient_id, reminder_id, reason, urgency)
           values (%s, %s, %s, %s)""",
        (recipient["id"], body.reminder_id, body.reason.strip(), body.urgency),
    )
    urgent = " It sounded urgent." if body.urgency == "urgent" else ""
    messaged = alert_caregiver(
        f"{recipient['name']} asked for your help.{urgent} Open Saath to see why, or phone them."
    )
    return {
        "ok": True,
        "caregiver_was_messaged": messaged,
        "message": "A WhatsApp message was sent to the caregiver. They may not have read it yet."
        if messaged
        else "Saved on the Saath website for the caregiver to see. They have not been phoned or "
        "messaged, so do not say that they know already.",
    }


# --- Incoming calls and call status ---------------------------------------------------------


@router.get("/tools/inbound_context")
def inbound_context(contact_number: str, conn: AgentDb) -> dict[str, str]:
    """Variables for the welcome message of an incoming call. Never any health information."""
    people = conn.execute(
        "select * from public.care_recipients where phone = %s", (phone_number(contact_number),)
    ).fetchall()
    unknown: DictRow = {
        "name": "there",
        "caregiver_name": None,
        "language": "en",
        "timezone": "Asia/Kolkata",
    }
    # Two people can share a phone. Then nobody is named until the caller says who they are.
    person = people[0] if len(people) == 1 else unknown
    return person_variables(person, "inbound", now_utc().astimezone(ZoneInfo(person["timezone"])))


@router.post("/webhooks/bolna")
def bolna_webhook(execution: dict[str, Any], conn: AgentDb) -> Result:
    """Keep the status of a call, and try again if nobody answered.

    It never changes an outcome: no answer is not a missed dose.
    """
    try:
        execution_id = UUID(str(execution.get("id") or execution.get("execution_id")))
    except ValueError:
        return {"ok": True}  # not about a call, for example Bolna's test payload
    call_status = str(execution.get("status", "unknown"))[:50]
    # Finished calls are left alone, so a repeated webhook cannot start a second retry.
    call = conn.execute(
        """update public.reminder_calls set status = %s
           where execution_id = %s and status <> all(%s) returning reminder_id""",
        (call_status, execution_id, list(FINISHED)),
    ).fetchone()
    if call and call_status in UNANSWERED:
        found = open_reminder(conn, call["reminder_id"])
        if found:
            try:
                retry_unanswered_call(conn, *found, now_utc())
            except (bolna.BolnaError, CallRefused) as reason:
                logger.warning("No further try for call %s: %s", execution_id, reason)
                if isinstance(reason, NoMoreTries | bolna.BolnaError):
                    recipient, reminder = found
                    alert_caregiver(
                        f"Saath could not reach {recipient['name']} by phone about "
                        f"{spoken_reminder(recipient, reminder)}. "
                        "This does not mean that anything was missed."
                    )
    return {"ok": True}
