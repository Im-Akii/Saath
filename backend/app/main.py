import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import Connection, Error
from psycopg.errors import UndefinedColumn, UndefinedTable
from psycopg.rows import DictRow
from psycopg_pool import PoolTimeout

from . import bolna, tools
from .auth import CaregiverId
from .calls import CallRefused, call_now, cancel_callbacks
from .config import get_settings
from .db import Db, get_pool
from .reminders import (
    get_reminder,
    list_reminders,
    save_appointment_reminder,
    save_reminders,
    set_outcome,
)
from .schemas import (
    AppointmentIn,
    AppointmentOut,
    CallOut,
    MedicineIn,
    MedicineOut,
    MedicineStatusIn,
    OutcomeIn,
    OutcomeOut,
    OverviewItem,
    RecipientIn,
    RecipientOut,
    TodayOut,
)

UPCOMING_DAYS = 7
logger = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    pool = get_pool()
    pool.open()
    yield
    pool.close()


app = FastAPI(title="Saath API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PUT", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)


app.include_router(tools.router)


def for_agent(request: Request) -> bool:
    return request.url.path.startswith("/tools/")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError) -> Response:
    if for_agent(request):
        fields = ", ".join(str(issue["loc"][-1]) for issue in error.errors())
        return JSONResponse(tools.failed(f"Nothing was saved. Check: {fields}."))
    return await request_validation_exception_handler(request, error)


@app.exception_handler(PoolTimeout)
def database_unavailable(request: Request, __: PoolTimeout) -> JSONResponse:
    if for_agent(request):
        return JSONResponse(tools.failed("Nothing was saved. The database is not reachable."))
    return JSONResponse({"detail": "The database is not reachable. Try again shortly."}, 503)


# Without a handler, a crash response has no CORS headers and the website can only say that the
# server is unreachable.
@app.exception_handler(Error)
def database_error(request: Request, error: Error) -> JSONResponse:
    logger.error("Database error", exc_info=error)
    if for_agent(request):
        return JSONResponse(tools.failed("Nothing was saved. The database had a problem."))
    if isinstance(error, UndefinedTable | UndefinedColumn):
        detail = "The database tables are missing or out of date. Run supabase/migrations."
        return JSONResponse({"detail": detail}, 503)
    return JSONResponse({"detail": "Something went wrong with the database. Try again."}, 500)


def now_utc() -> datetime:
    return datetime.now(UTC)


def own_recipient(recipient_id: UUID, conn: Db, caregiver_id: CaregiverId) -> DictRow:
    """The older adult named in the URL, only if this caregiver looks after them."""
    row = conn.execute(
        "select * from public.care_recipients where id = %s and caregiver_id = %s",
        (recipient_id, caregiver_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Person not found.")
    return row


Recipient = Annotated[DictRow, Depends(own_recipient)]


def todays_medicines(
    conn: Connection[DictRow], recipient: DictRow, now: datetime
) -> tuple[date, list[DictRow]]:
    """Today's date where the person lives, and their saved reminders for it."""
    today = now.astimezone(ZoneInfo(recipient["timezone"])).date()
    save_reminders(conn, recipient, today)
    return today, [
        {**row, "status": "upcoming" if row["scheduled_at"] > now else "time_passed"}
        for row in list_reminders(conn, recipient["id"], today, "medicine")
    ]


def upcoming_appointments(
    conn: Connection[DictRow], recipient: DictRow, now: datetime, today: date
) -> list[DictRow]:
    zone = ZoneInfo(recipient["timezone"])
    horizon = datetime.combine(today + timedelta(days=UPCOMING_DAYS), time.max, zone)
    return conn.execute(
        """select a.*, coalesce(r.outcome, 'unconfirmed') as outcome, r.callback_at,
                  c.status as last_call_status, c.scheduled_for as last_call_at
           from public.appointments a
           left join lateral (
             select * from public.reminders where appointment_id = a.id
             order by reminder_date desc limit 1
           ) r on true
           left join lateral (
             select status, scheduled_for from public.reminder_calls
             where reminder_id = r.id order by created_at desc limit 1
           ) c on true
           where a.recipient_id = %s and a.scheduled_at > %s and a.scheduled_at <= %s
           order by a.scheduled_at""",
        (recipient["id"], now, horizon),
    ).fetchall()


def open_followups(conn: Connection[DictRow], recipient: DictRow) -> list[DictRow]:
    return conn.execute(
        """select * from public.followup_requests where recipient_id = %s and handled_at is null
           order by urgency desc, created_at desc""",
        (recipient["id"],),
    ).fetchall()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/recipients", response_model=list[RecipientOut])
def list_recipients(conn: Db, caregiver_id: CaregiverId) -> Any:
    return conn.execute(
        "select * from public.care_recipients where caregiver_id = %s order by created_at, id",
        (caregiver_id,),
    ).fetchall()


@app.post("/api/recipients", response_model=RecipientOut, status_code=status.HTTP_201_CREATED)
def create_recipient(body: RecipientIn, conn: Db, caregiver_id: CaregiverId) -> Any:
    return conn.execute(
        """insert into public.care_recipients
             (caregiver_id, name, phone, language, timezone, caregiver_name, birth_year)
           values (%s, %s, %s, %s, %s, %s, %s) returning *""",
        (
            caregiver_id,
            body.name,
            body.phone,
            body.language,
            body.timezone,
            body.caregiver_name,
            body.birth_year,
        ),
    ).fetchone()


@app.put("/api/recipients/{recipient_id}", response_model=RecipientOut)
def update_recipient(body: RecipientIn, conn: Db, recipient: Recipient) -> Any:
    return conn.execute(
        """update public.care_recipients
           set name = %s, phone = %s, language = %s, timezone = %s,
               caregiver_name = %s, birth_year = %s
           where id = %s returning *""",
        (
            body.name,
            body.phone,
            body.language,
            body.timezone,
            body.caregiver_name,
            body.birth_year,
            recipient["id"],
        ),
    ).fetchone()


@app.get("/api/overview", response_model=list[OverviewItem])
def overview(conn: Db, caregiver_id: CaregiverId) -> Any:
    """Everyone this caregiver looks after, with what there is to check on today."""
    now = now_utc()
    people = []
    for recipient in list_recipients(conn, caregiver_id):
        today, medicines = todays_medicines(conn, recipient, now)
        open_items = [m for m in medicines if m["outcome"] == "unconfirmed"]
        upcoming = [m for m in open_items if m["status"] == "upcoming"]
        outcomes = [m["outcome"] for m in medicines]
        followups = open_followups(conn, recipient)
        people.append(
            {
                "recipient": recipient,
                "not_confirmed": len(open_items) - len(upcoming),
                "reported_not_taken": outcomes.count("reported_not_taken"),
                "uncertain": outcomes.count("uncertain"),
                "followups": len(followups),
                "urgent_followups": sum(f["urgency"] == "urgent" for f in followups),
                "next_medicine": next(iter(upcoming), None),
                "next_appointment": next(
                    iter(upcoming_appointments(conn, recipient, now, today)), None
                ),
            }
        )
    return people


@app.get("/api/recipients/{recipient_id}/medicines", response_model=list[MedicineOut])
def list_medicines(conn: Db, recipient: Recipient) -> Any:
    return conn.execute(
        """select * from public.medicine_schedules where recipient_id = %s
           order by reminder_time, medicine_name, created_at""",
        (recipient["id"],),
    ).fetchall()


@app.post(
    "/api/recipients/{recipient_id}/medicines",
    response_model=MedicineOut,
    status_code=status.HTTP_201_CREATED,
)
def create_medicine(body: MedicineIn, conn: Db, recipient: Recipient) -> Any:
    return conn.execute(
        """insert into public.medicine_schedules
             (recipient_id, medicine_name, medicine_cue, instructions, reminder_time,
              start_date, end_date)
           values (%s, %s, %s, %s, %s, %s, %s) returning *""",
        (
            recipient["id"],
            body.medicine_name,
            body.medicine_cue,
            body.instructions,
            body.reminder_time,
            body.start_date,
            body.end_date,
        ),
    ).fetchone()


@app.patch("/api/recipients/{recipient_id}/medicines/{schedule_id}", response_model=MedicineOut)
def set_medicine_status(
    schedule_id: UUID, body: MedicineStatusIn, conn: Db, recipient: Recipient
) -> Any:
    row = conn.execute(
        """update public.medicine_schedules set is_active = %s
           where id = %s and recipient_id = %s returning *""",
        (body.is_active, schedule_id, recipient["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine schedule not found.")
    if not body.is_active:
        for reminder in conn.execute(
            """select id from public.reminders where schedule_id = %s and id in
                 (select reminder_id from public.reminder_calls where scheduled_for > %s)""",
            (schedule_id, now_utc()),
        ).fetchall():
            cancel_or_fail(conn, reminder["id"])
    return row


@app.get("/api/recipients/{recipient_id}/appointments", response_model=list[AppointmentOut])
def list_appointments(conn: Db, recipient: Recipient) -> Any:
    return conn.execute(
        "select * from public.appointments where recipient_id = %s order by scheduled_at",
        (recipient["id"],),
    ).fetchall()


@app.post(
    "/api/recipients/{recipient_id}/appointments",
    response_model=AppointmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_appointment(body: AppointmentIn, conn: Db, recipient: Recipient) -> Any:
    zone = ZoneInfo(recipient["timezone"])
    scheduled_at = body.scheduled_local.replace(tzinfo=zone).astimezone(UTC)
    if scheduled_at.astimezone(zone).replace(tzinfo=None) != body.scheduled_local:
        raise HTTPException(422, "That time does not exist because the clocks change that day.")
    if scheduled_at <= now_utc():
        raise HTTPException(422, "Choose an appointment time in the future.")
    return conn.execute(
        """insert into public.appointments
             (recipient_id, title, scheduled_at, location, preparation_instructions)
           values (%s, %s, %s, %s, %s) returning *""",
        (
            recipient["id"],
            body.title,
            scheduled_at,
            body.location,
            body.preparation_instructions,
        ),
    ).fetchone()


@app.get("/api/recipients/{recipient_id}/today", response_model=TodayOut)
def today_dashboard(conn: Db, recipient: Recipient) -> Any:
    """Today's medicines plus remaining appointments for the next week, in the recipient's day."""
    now = now_utc()
    today, medicines = todays_medicines(conn, recipient, now)
    return {
        "calls_enabled": bolna.is_configured(),
        "followups": open_followups(conn, recipient),
        "recipient": recipient,
        "today": today,
        "medicines": medicines,
        "appointments": upcoming_appointments(conn, recipient, now, today),
    }


@app.put(
    "/api/recipients/{recipient_id}/reminders/{reminder_id}/outcome", response_model=OutcomeOut
)
def set_reminder_outcome(reminder_id: UUID, body: OutcomeIn, conn: Db, recipient: Recipient) -> Any:
    reminder = own_reminder(conn, recipient, reminder_id)
    if reminder["schedule_id"] is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This reminder is not for a medicine.")
    cancel_or_fail(conn, reminder_id)
    set_outcome(conn, reminder_id, body.outcome, "caregiver", now_utc())
    return {"reminder_id": reminder_id, "outcome": body.outcome}


def own_reminder(conn: Connection[DictRow], recipient: DictRow, reminder_id: UUID) -> DictRow:
    reminder = get_reminder(conn, recipient["id"], reminder_id)
    if reminder is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found.")
    return reminder


def cancel_or_fail(conn: Connection[DictRow], reminder_id: UUID) -> None:
    """Cancel an arranged callback, or save nothing, so the website never hides a coming call."""
    try:
        cancel_callbacks(conn, reminder_id, now_utc())
    except bolna.BolnaError as error:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"Not saved: a call already arranged could not be cancelled. {error}",
        ) from error


def call_about(conn: Connection[DictRow], recipient: DictRow, reminder_id: UUID) -> dict[str, UUID]:
    reminder = own_reminder(conn, recipient, reminder_id)
    if reminder["outcome"] == "snoozed" and reminder["callback_at"] > now_utc():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "They asked for a callback, already arranged."
        )
    try:
        return {"execution_id": call_now(conn, recipient, reminder, now_utc())}
    except CallRefused as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except bolna.BolnaError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error


@app.post(
    "/api/recipients/{recipient_id}/reminders/{reminder_id}/call",
    response_model=CallOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def call_about_medicine(reminder_id: UUID, conn: Db, recipient: Recipient) -> Any:
    """Phone the older adult now. This rings a real phone."""
    return call_about(conn, recipient, reminder_id)


@app.post(
    "/api/recipients/{recipient_id}/appointments/{appointment_id}/call",
    response_model=CallOut,
    status_code=status.HTTP_202_ACCEPTED,
)
def call_about_appointment(appointment_id: UUID, conn: Db, recipient: Recipient) -> Any:
    """Phone the older adult now. This rings a real phone."""
    if not conn.execute(
        "select 1 from public.appointments where id = %s and recipient_id = %s",
        (appointment_id, recipient["id"]),
    ).fetchone():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Appointment not found.")
    now = now_utc()
    today = now.astimezone(ZoneInfo(recipient["timezone"])).date()
    return call_about(conn, recipient, save_appointment_reminder(conn, appointment_id, today, now))


@app.post(
    "/api/recipients/{recipient_id}/followups/{followup_id}/handled",
    status_code=status.HTTP_204_NO_CONTENT,
)
def mark_followup_handled(followup_id: UUID, conn: Db, recipient: Recipient) -> None:
    done = conn.execute(
        """update public.followup_requests set handled_at = coalesce(handled_at, %s)
           where id = %s and recipient_id = %s returning id""",
        (now_utc(), followup_id, recipient["id"]),
    ).fetchone()
    if done is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Request not found.")
