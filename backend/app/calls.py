"""Turns a saved reminder into a Bolna call, with the variables the agent's prompt expects."""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Connection
from psycopg.rows import DictRow

from . import bolna

LANGUAGES = {
    "hi": "Hindi",
    "en": "English",
    "bn": "Bengali",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ml": "Malayalam",
    "mr": "Marathi",
    "pa": "Punjabi",
    "ta": "Tamil",
    "te": "Telugu",
}
# Bolna statuses after which a call can no longer ring.
FINISHED = (
    "completed",
    "busy",
    "no-answer",
    "canceled",
    "failed",
    "stopped",
    "error",
    "balance-low",
)
REPEAT_GUARD = timedelta(minutes=2)

# An unanswered call is tried again, until this many calls went unanswered within the window.
UNANSWERED = ("busy", "no-answer", "failed")
MAX_UNANSWERED, UNANSWERED_WINDOW = 3, timedelta(minutes=30)
RETRY_AFTER = timedelta(minutes=5)


class CallRefused(Exception):
    """Saath will not place this call. The message explains why."""


class NoMoreTries(CallRefused):
    """Nobody answered, and Saath will not call again by itself."""


def clock(moment: datetime) -> str:
    return moment.strftime("%I:%M %p").lstrip("0")


def spoken_day_and_time(moment: datetime, now: datetime) -> str:
    """For example "Tomorrow at 8:00 AM". Both times must be in the same timezone."""
    days = (moment.date() - now.date()).days
    day = {0: "Today", 1: "Tomorrow"}.get(days, f"{moment:%A}, {moment.day} {moment:%B}")
    return f"{day} at {clock(moment)}"


def appointment_variables(appointment: DictRow, now: datetime) -> dict[str, str]:
    """`now` carries the recipient's timezone."""
    return {
        "appointment_title": appointment["title"],
        "appointment_time": spoken_day_and_time(
            appointment["appointment_at"].astimezone(now.tzinfo), now
        ),
        "appointment_location": appointment["location"],
        "appointment_instructions": appointment["preparation_instructions"] or "None recorded",
    }


def reminder_variables(reminder: DictRow, now: datetime) -> dict[str, str]:
    """Every reminder variable, with the ones that do not apply left empty."""
    variables = {
        "reminder_type": "medicine" if reminder["schedule_id"] else "appointment",
        "reminder_id": str(reminder["reminder_id"]),
        "scheduled_time": clock(reminder["scheduled_at"].astimezone(now.tzinfo)),
        "medicine_name": reminder["medicine_name"] or "",
        "medicine_cue": reminder["medicine_cue"] or "",
        "instructions": reminder["instructions"] or "",
        "appointment_title": "",
        "appointment_time": "",
        "appointment_location": "",
        "appointment_instructions": "",
    }
    if reminder["appointment_id"]:
        variables |= appointment_variables(reminder, now)
        variables["scheduled_time"] = clock(reminder["appointment_at"].astimezone(now.tzinfo))
    return variables


def person_variables(
    recipient: DictRow, direction: Literal["outbound", "inbound"], now: datetime
) -> dict[str, str]:
    greeting = "Good morning" if now.hour < 12 else "Good afternoon"
    return {
        "call_direction": direction,
        "greeting": "Good evening" if now.hour >= 17 else greeting,
        "adult_name": recipient["name"],
        "caregiver_name": recipient["caregiver_name"] or "your caregiver",
        "preferred_language": LANGUAGES.get(recipient["language"], "English"),
    }


def place_reminder_call(
    conn: Connection[DictRow],
    recipient: DictRow,
    reminder: DictRow,
    now: datetime,
    callback_at: datetime | None = None,
) -> UUID:
    """Phone now, or at `callback_at`. Raises CallRefused or bolna.BolnaError."""
    if reminder["outcome"] == "stopped":
        raise CallRefused(f"{recipient['name']} asked not to be called again for this reminder.")
    if reminder["outcome"] in ("reported_taken", "acknowledged"):
        raise CallRefused("This reminder has already been answered.")
    if reminder["is_active"] is False:
        raise CallRefused("Reminders for this medicine are paused.")

    at = callback_at or now
    if reminder["appointment_id"]:
        if reminder["appointment_at"] <= at:
            raise CallRefused("This appointment will already have started.")
    elif reminder["scheduled_at"] > at:
        # Calling early could prompt someone to take a medicine before its time.
        raise CallRefused("It is not time for this medicine yet.")

    local = at.astimezone(ZoneInfo(recipient["timezone"]))
    user_data = person_variables(recipient, "outbound", local) | reminder_variables(reminder, local)
    execution_id = bolna.place_call(
        recipient["phone"], user_data, local if callback_at is not None else None
    )
    conn.execute(
        """insert into public.reminder_calls
             (reminder_id, execution_id, is_callback, scheduled_for, created_at)
           values (%s, %s, %s, %s, %s)""",
        (reminder["reminder_id"], execution_id, callback_at is not None, at.astimezone(UTC), now),
    )
    return execution_id


def call_now(
    conn: Connection[DictRow], recipient: DictRow, reminder: DictRow, now: datetime
) -> UUID:
    recent = conn.execute(
        """select 1 from public.reminder_calls
           where reminder_id = %s and status <> all(%s)
             and scheduled_for between %s and %s""",
        (reminder["reminder_id"], list(FINISHED), now - REPEAT_GUARD, now + REPEAT_GUARD),
    ).fetchone()
    if recent:
        raise CallRefused("A call for this reminder was requested a moment ago.")
    cancel_callbacks(conn, reminder["reminder_id"], now)  # this call replaces a waiting retry
    return place_reminder_call(conn, recipient, reminder, now)


def retry_unanswered_call(
    conn: Connection[DictRow], recipient: DictRow, reminder: DictRow, now: datetime
) -> None:
    """Arrange another try. Raises CallRefused or bolna.BolnaError if there will not be one."""
    unanswered = conn.execute(
        """select count(*) as n from public.reminder_calls
           where reminder_id = %s and status = any(%s) and scheduled_for > %s""",
        (reminder["reminder_id"], list(UNANSWERED), now - UNANSWERED_WINDOW),
    ).fetchone()
    assert unanswered is not None
    if unanswered["n"] >= MAX_UNANSWERED:
        raise NoMoreTries("Several calls in a row were not answered.")
    if pending_callbacks(conn, reminder["reminder_id"], now):
        raise CallRefused("Another call is already arranged.")
    place_reminder_call(conn, recipient, reminder, now, now + RETRY_AFTER)


def pending_callbacks(conn: Connection[DictRow], reminder_id: UUID, now: datetime) -> list[DictRow]:
    """Calls arranged for later: callbacks they asked for, and retries."""
    return conn.execute(
        """select * from public.reminder_calls
           where reminder_id = %s and is_callback and scheduled_for > %s and status <> all(%s)""",
        (reminder_id, now, list(FINISHED)),
    ).fetchall()


def cancel_callbacks(conn: Connection[DictRow], reminder_id: UUID, now: datetime) -> None:
    """Cancel unwanted callbacks. Raises bolna.BolnaError if one might still ring."""
    for call in pending_callbacks(conn, reminder_id, now):
        bolna.stop_call(call["execution_id"])
        conn.execute(
            "update public.reminder_calls set status = 'stopped' where id = %s", (call["id"],)
        )
