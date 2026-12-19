"""Add or remove fictional demo data in the database from backend/.env.

    python -m scripts.seed_demo --email you@example.com   add demo data
    python -m scripts.seed_demo --remove                  remove it again

Adds sample medicines and appointments to your own existing profile, plus two fictional caregivers
with one older adult each. Those caregivers have no password, so nobody can sign in as them.
Every row has a fixed ID: running twice adds nothing, and --remove deletes only these rows.
The phone numbers cannot belong to anyone.
"""

import argparse
from datetime import date, datetime, time, timedelta
from typing import Any, NamedTuple
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

import psycopg

from app.config import get_settings

NAMESPACE = UUID("5aa7b000-0000-4000-8000-000000000000")


def demo_id(*parts: str) -> UUID:
    return uuid5(NAMESPACE, "/".join(parts))


class Medicine(NamedTuple):
    name: str
    instructions: str
    time: str
    starts_in: int = -14  # days from today
    ends_in: int | None = None
    active: bool = True


class Appointment(NamedTuple):
    title: str
    in_days: int
    time: str
    location: str
    preparation: str | None = None


class Person(NamedTuple):
    key: str
    name: str
    phone: str
    language: str
    medicines: list[Medicine]
    appointments: list[Appointment]


OWN_MEDICINES = [
    Medicine("Sample BP tablet", "1 tablet after breakfast", "08:00"),
    Medicine("Sample sugar tablet (morning)", "1 tablet with breakfast", "08:30"),
    Medicine("Sample calcium tablet", "1 tablet after lunch", "14:00"),
    Medicine("Sample sugar tablet (night)", "1 tablet with dinner", "20:30"),
    Medicine("Sample eye drops", "1 drop in each eye at bedtime", "21:30", ends_in=10),
    Medicine("Sample vitamin capsule", "1 capsule after breakfast", "09:00", active=False),
    Medicine("Sample cough syrup", "5 ml after dinner", "21:00", starts_in=-12, ends_in=-5),
]
OWN_APPOINTMENTS = [
    Appointment(
        "Blood test", 1, "08:00", "Example Diagnostics, Pune", "Bring the lab request form"
    ),
    Appointment("Eye check-up", 3, "10:30", "Example Eye Clinic, Pune", "Bring current spectacles"),
    Appointment("Physiotherapy", 12, "17:00", "Example Physio Centre, Pune"),
]
PEOPLE = [
    Person(
        "kamala",
        "Kamala Example",
        "+910000000001",
        "hi",
        [
            Medicine("Sample thyroid tablet", "1 tablet before breakfast", "06:30"),
            Medicine("Sample BP tablet", "1 tablet after dinner", "20:00"),
        ],
        [Appointment("General check-up", 2, "11:00", "Example Clinic, Jaipur")],
    ),
    Person(
        "joseph",
        "Joseph Example",
        "+910000000002",
        "en",
        [
            Medicine("Sample heart tablet", "1 tablet after breakfast", "09:00"),
            Medicine("Sample pain relief gel", "Apply to the knee at night", "21:00", ends_in=7),
        ],
        [Appointment("Dentist", 5, "16:15", "Example Dental Care, Kochi", "Bring previous X-rays")],
    ),
]


def add_schedule(
    conn: psycopg.Connection[Any],
    owner: str,
    recipient_id: UUID,
    medicines: list[Medicine],
    appointments: list[Appointment],
) -> None:
    row = conn.execute(
        "select timezone from public.care_recipients where id = %s", (recipient_id,)
    ).fetchone()
    assert row is not None
    zone = ZoneInfo(row[0])
    today = datetime.now(zone).date()

    def day(offset: int) -> date:
        return today + timedelta(days=offset)

    for m in medicines:
        conn.execute(
            """insert into public.medicine_schedules (id, recipient_id, medicine_name, instructions,
                 reminder_time, start_date, end_date, is_active)
               values (%s, %s, %s, %s, %s, %s, %s, %s)
               on conflict (id) do nothing""",
            (
                demo_id(owner, "medicine", m.name),
                recipient_id,
                m.name,
                m.instructions,
                m.time,
                day(m.starts_in),
                None if m.ends_in is None else day(m.ends_in),
                m.active,
            ),
        )
    for a in appointments:
        conn.execute(
            """insert into public.appointments
                 (id, recipient_id, title, scheduled_at, location, preparation_instructions)
               values (%s, %s, %s, %s, %s, %s)
               on conflict (id) do nothing""",
            (
                demo_id(owner, "appointment", a.title),
                recipient_id,
                a.title,
                datetime.combine(day(a.in_days), time.fromisoformat(a.time), zone),
                a.location,
                a.preparation,
            ),
        )


def seed(conn: psycopg.Connection[Any], email: str) -> None:
    own = conn.execute(
        """select r.id from public.care_recipients r join auth.users u on u.id = r.caregiver_id
           where lower(u.email) = lower(%s)""",
        (email,),
    ).fetchone()
    if own is None:
        raise SystemExit("No profile found for that email. Sign in and save a profile first.")
    add_schedule(conn, "own", own[0], OWN_MEDICINES, OWN_APPOINTMENTS)

    for person in PEOPLE:
        caregiver_id = demo_id(person.key, "caregiver")
        # Empty strings, not nulls: Supabase Auth cannot list users whose token columns are null.
        conn.execute(
            """insert into auth.users (id, instance_id, aud, role, email, email_confirmed_at,
                 raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
                 confirmation_token, recovery_token, email_change_token_new, email_change)
               values (%s, '00000000-0000-0000-0000-000000000000', 'authenticated',
                 'authenticated', %s, now(), '{"provider":"email","providers":["email"]}',
                 '{"demo":true}', now(), now(), '', '', '', '')
               on conflict (id) do nothing""",
            (caregiver_id, f"demo-caregiver-{person.key}@example.test"),
        )
        recipient_id = demo_id(person.key, "recipient")
        conn.execute(
            """insert into public.care_recipients (id, caregiver_id, name, phone, language)
               values (%s, %s, %s, %s, %s) on conflict (id) do nothing""",
            (recipient_id, caregiver_id, person.name, person.phone, person.language),
        )
        add_schedule(conn, person.key, recipient_id, person.medicines, person.appointments)


def remove(conn: psycopg.Connection[Any]) -> None:
    conn.execute(
        "delete from public.medicine_schedules where id = any(%s)",
        ([demo_id("own", "medicine", m.name) for m in OWN_MEDICINES],),
    )
    conn.execute(
        "delete from public.appointments where id = any(%s)",
        ([demo_id("own", "appointment", a.title) for a in OWN_APPOINTMENTS],),
    )
    # Their older adults, medicines and appointments are deleted with them.
    conn.execute(
        "delete from auth.users where id = any(%s)",
        ([demo_id(person.key, "caregiver") for person in PEOPLE],),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Add or remove fictional demo data.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--email", help="the email you sign in to Saath with")
    action.add_argument("--remove", action="store_true", help="delete the demo data")
    args = parser.parse_args()
    # One transaction: either everything is applied or nothing is.
    with psycopg.connect(get_settings().database_url, prepare_threshold=None) as conn:
        if args.remove:
            remove(conn)
        else:
            seed(conn, args.email)
    print("Demo data removed." if args.remove else "Demo data added.")


if __name__ == "__main__":
    main()
