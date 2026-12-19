import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import Connection, Error
from psycopg.errors import UndefinedTable, UniqueViolation
from psycopg.rows import DictRow
from psycopg_pool import PoolTimeout

from .auth import CaregiverId
from .config import get_settings
from .db import Db, get_pool
from .reminders import list_reminders, record_caregiver_outcome, save_reminders
from .schemas import (
    AppointmentIn,
    AppointmentOut,
    MedicineIn,
    MedicineOut,
    MedicineStatusIn,
    OutcomeIn,
    OutcomeOut,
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


@app.exception_handler(PoolTimeout)
def database_unavailable(_: Request, __: PoolTimeout) -> JSONResponse:
    return JSONResponse({"detail": "The database is not reachable. Try again shortly."}, 503)


# Without a handler, a crash response has no CORS headers and the website can only say that the
# server is unreachable.
@app.exception_handler(Error)
def database_error(_: Request, error: Error) -> JSONResponse:
    logger.error("Database error", exc_info=error)
    if isinstance(error, UndefinedTable):
        detail = "The database tables are missing. Run the SQL file in supabase/migrations."
        return JSONResponse({"detail": detail}, 503)
    return JSONResponse({"detail": "Something went wrong with the database. Try again."}, 500)


def now_utc() -> datetime:
    return datetime.now(UTC)


def own_recipient(conn: Connection[DictRow], caregiver_id: UUID) -> DictRow:
    row = conn.execute(
        "select * from public.care_recipients where caregiver_id = %s", (caregiver_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Add the older adult's profile first.")
    return row


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/recipient", response_model=RecipientOut)
def get_recipient(conn: Db, caregiver_id: CaregiverId) -> Any:
    return own_recipient(conn, caregiver_id)


@app.post("/api/recipient", response_model=RecipientOut, status_code=status.HTTP_201_CREATED)
def create_recipient(body: RecipientIn, conn: Db, caregiver_id: CaregiverId) -> Any:
    try:
        return conn.execute(
            """insert into public.care_recipients (caregiver_id, name, phone, language, timezone)
               values (%s, %s, %s, %s, %s) returning *""",
            (caregiver_id, body.name, body.phone, body.language, body.timezone),
        ).fetchone()
    except UniqueViolation as error:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "You already have an older-adult profile."
        ) from error


@app.put("/api/recipient", response_model=RecipientOut)
def update_recipient(body: RecipientIn, conn: Db, caregiver_id: CaregiverId) -> Any:
    own_recipient(conn, caregiver_id)
    return conn.execute(
        """update public.care_recipients set name = %s, phone = %s, language = %s, timezone = %s
           where caregiver_id = %s returning *""",
        (body.name, body.phone, body.language, body.timezone, caregiver_id),
    ).fetchone()


@app.get("/api/medicines", response_model=list[MedicineOut])
def list_medicines(conn: Db, caregiver_id: CaregiverId) -> Any:
    recipient = own_recipient(conn, caregiver_id)
    return conn.execute(
        """select * from public.medicine_schedules where recipient_id = %s
           order by reminder_time, medicine_name, created_at""",
        (recipient["id"],),
    ).fetchall()


@app.post("/api/medicines", response_model=MedicineOut, status_code=status.HTTP_201_CREATED)
def create_medicine(body: MedicineIn, conn: Db, caregiver_id: CaregiverId) -> Any:
    recipient = own_recipient(conn, caregiver_id)
    return conn.execute(
        """insert into public.medicine_schedules
             (recipient_id, medicine_name, instructions, reminder_time, start_date, end_date)
           values (%s, %s, %s, %s, %s, %s) returning *""",
        (
            recipient["id"],
            body.medicine_name,
            body.instructions,
            body.reminder_time,
            body.start_date,
            body.end_date,
        ),
    ).fetchone()


@app.patch("/api/medicines/{schedule_id}", response_model=MedicineOut)
def set_medicine_status(
    schedule_id: UUID, body: MedicineStatusIn, conn: Db, caregiver_id: CaregiverId
) -> Any:
    recipient = own_recipient(conn, caregiver_id)
    row = conn.execute(
        """update public.medicine_schedules set is_active = %s
           where id = %s and recipient_id = %s returning *""",
        (body.is_active, schedule_id, recipient["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine schedule not found.")
    return row


@app.get("/api/appointments", response_model=list[AppointmentOut])
def list_appointments(conn: Db, caregiver_id: CaregiverId) -> Any:
    recipient = own_recipient(conn, caregiver_id)
    return conn.execute(
        "select * from public.appointments where recipient_id = %s order by scheduled_at",
        (recipient["id"],),
    ).fetchall()


@app.post("/api/appointments", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def create_appointment(body: AppointmentIn, conn: Db, caregiver_id: CaregiverId) -> Any:
    recipient = own_recipient(conn, caregiver_id)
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


@app.get("/api/today", response_model=TodayOut)
def today_dashboard(conn: Db, caregiver_id: CaregiverId) -> Any:
    """Today's medicines plus remaining appointments for the next week, in the recipient's day."""
    recipient = own_recipient(conn, caregiver_id)
    zone = ZoneInfo(recipient["timezone"])
    now = now_utc()
    today = now.astimezone(zone).date()

    save_reminders(conn, recipient, today)
    medicines = [
        {**row, "status": "upcoming" if row["scheduled_at"] > now else "time_passed"}
        for row in list_reminders(conn, recipient["id"], today)
    ]

    horizon = datetime.combine(today + timedelta(days=UPCOMING_DAYS), time.max, zone)
    appointments = conn.execute(
        """select * from public.appointments
           where recipient_id = %s and scheduled_at > %s and scheduled_at <= %s
           order by scheduled_at""",
        (recipient["id"], now, horizon),
    ).fetchall()
    return {
        "recipient": recipient,
        "today": today,
        "medicines": medicines,
        "appointments": appointments,
    }


@app.put("/api/reminders/{reminder_id}/outcome", response_model=OutcomeOut)
def set_reminder_outcome(
    reminder_id: UUID, body: OutcomeIn, conn: Db, caregiver_id: CaregiverId
) -> Any:
    recipient = own_recipient(conn, caregiver_id)
    row = record_caregiver_outcome(conn, recipient["id"], reminder_id, body.outcome, now_utc())
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found.")
    return row
