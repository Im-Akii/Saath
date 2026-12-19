"""Saved reminders: one per medicine or appointment per day in the recipient's timezone."""

from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Connection
from psycopg.rows import DictRow

# A reminder with everything known about it, including its latest call.
REMINDER_QUERY = """
    select r.*, r.id as reminder_id,
           s.medicine_name, s.medicine_cue, s.instructions, s.is_active,
           a.title, a.location, a.preparation_instructions, a.scheduled_at as appointment_at,
           c.status as last_call_status, c.scheduled_for as last_call_at
    from public.reminders r
    left join public.medicine_schedules s on s.id = r.schedule_id
    left join public.appointments a on a.id = r.appointment_id
    left join lateral (
      select status, scheduled_for from public.reminder_calls
      where reminder_id = r.id order by created_at desc limit 1
    ) c on true
    where coalesce(s.recipient_id, a.recipient_id) = %s
"""


def save_reminders(conn: Connection[DictRow], recipient: DictRow, day: date) -> None:
    """Create the day's medicine reminders. Safe to repeat: recorded outcomes are never touched."""
    zone = ZoneInfo(recipient["timezone"])
    schedules = conn.execute(
        """select id, reminder_time from public.medicine_schedules
           where recipient_id = %s and is_active
             and start_date <= %s and (end_date is null or end_date >= %s)""",
        (recipient["id"], day, day),
    ).fetchall()
    # The time moves only if the profile's timezone changed before anything was reported.
    conn.execute(
        """insert into public.reminders as r (schedule_id, reminder_date, scheduled_at)
           select schedule_id, %s, scheduled_at
           from unnest(%s::uuid[], %s::timestamptz[]) as due (schedule_id, scheduled_at)
           on conflict (schedule_id, reminder_date) do update
             set scheduled_at = excluded.scheduled_at
             where r.outcome = 'unconfirmed' and r.scheduled_at <> excluded.scheduled_at""",
        (
            day,
            [s["id"] for s in schedules],
            [datetime.combine(day, s["reminder_time"], zone).astimezone(UTC) for s in schedules],
        ),
    )


def save_appointment_reminder(
    conn: Connection[DictRow], appointment_id: UUID, day: date, now: datetime
) -> UUID:
    """Today's reminder for an appointment, created the first time it is needed."""
    conn.execute(
        """insert into public.reminders (appointment_id, reminder_date, scheduled_at)
           values (%s, %s, %s) on conflict (appointment_id, reminder_date) do nothing""",
        (appointment_id, day, now),
    )
    row = conn.execute(
        "select id from public.reminders where appointment_id = %s and reminder_date = %s",
        (appointment_id, day),
    ).fetchone()
    assert row is not None
    reminder_id: UUID = row["id"]
    return reminder_id


def list_reminders(
    conn: Connection[DictRow], recipient_id: UUID, day: date, kind: Literal["medicine", "any"]
) -> list[DictRow]:
    """The day's reminders, leaving out paused medicines that have nothing recorded."""
    only_medicines = "and r.schedule_id is not null" if kind == "medicine" else ""
    return conn.execute(
        f"""{REMINDER_QUERY} and r.reminder_date = %s {only_medicines}
            and (s.is_active is not false or r.outcome <> 'unconfirmed')
            order by r.scheduled_at, s.medicine_name, r.id""",
        (recipient_id, day),
    ).fetchall()


def get_reminder(
    conn: Connection[DictRow], recipient_id: UUID, reminder_id: UUID
) -> DictRow | None:
    """One reminder, locked so that two requests cannot act on it at the same time."""
    return conn.execute(
        f"{REMINDER_QUERY} and r.id = %s for update of r", (recipient_id, reminder_id)
    ).fetchone()


def set_outcome(
    conn: Connection[DictRow],
    reminder_id: UUID,
    outcome: str,
    reported_by: Literal["caregiver", "older_adult"],
    recorded_at: datetime,
    callback_at: datetime | None = None,
) -> None:
    reported = outcome != "unconfirmed"
    conn.execute(
        """update public.reminders
           set outcome = %s, reported_by = %s, outcome_recorded_at = %s, callback_at = %s
           where id = %s""",
        (
            outcome,
            reported_by if reported else None,
            recorded_at if reported else None,
            callback_at,
            reminder_id,
        ),
    )
