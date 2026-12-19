"""Saved medicine reminders: one per schedule per day in the recipient's timezone."""

from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg import Connection
from psycopg.rows import DictRow


def save_reminders(conn: Connection[DictRow], recipient: DictRow, day: date) -> None:
    """Create the day's reminders. Safe to repeat: recorded outcomes are never touched."""
    zone = ZoneInfo(recipient["timezone"])
    schedules = conn.execute(
        """select id, reminder_time from public.medicine_schedules
           where recipient_id = %s and is_active
             and start_date <= %s and (end_date is null or end_date >= %s)""",
        (recipient["id"], day, day),
    ).fetchall()
    # The time moves only if the profile's timezone changed before anything was reported.
    conn.execute(
        """insert into public.medicine_reminders as r (schedule_id, reminder_date, scheduled_at)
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


def list_reminders(conn: Connection[DictRow], recipient_id: UUID, day: date) -> list[DictRow]:
    """The day's reminders, leaving out paused medicines that have nothing recorded."""
    return conn.execute(
        """select r.id as reminder_id, s.medicine_name, s.instructions, r.scheduled_at, r.outcome
           from public.medicine_reminders r
           join public.medicine_schedules s on s.id = r.schedule_id
           where s.recipient_id = %s and r.reminder_date = %s
             and (s.is_active or r.outcome <> 'unconfirmed')
           order by r.scheduled_at, s.medicine_name, r.id""",
        (recipient_id, day),
    ).fetchall()


def record_caregiver_outcome(
    conn: Connection[DictRow],
    recipient_id: UUID,
    reminder_id: UUID,
    outcome: str,
    recorded_at: datetime,
) -> DictRow | None:
    reported = outcome != "unconfirmed"
    return conn.execute(
        """update public.medicine_reminders r
           set outcome = %s, reported_by = %s, outcome_recorded_at = %s
           from public.medicine_schedules s
           where r.id = %s and s.id = r.schedule_id and s.recipient_id = %s
           returning r.id as reminder_id, r.outcome""",
        (
            outcome,
            "caregiver" if reported else None,
            recorded_at if reported else None,
            reminder_id,
            recipient_id,
        ),
    ).fetchone()
