"""One caregiver must never reach another's data, through the API or directly under RLS."""

import json

import psycopg
import pytest

from .conftest import RECIPIENT
from .test_api import APPOINTMENT, MEDICINE

TABLES = ("care_recipients", "medicine_schedules", "appointments", "medicine_reminders")


@pytest.fixture
def ashas_schedule(asha):
    asha.with_recipient()
    asha.send("POST", "/api/appointments", APPOINTMENT)
    schedule_id = asha.send("POST", "/api/medicines", MEDICINE).json()["id"]
    asha.get("/api/today")  # saves today's reminder
    return schedule_id


def as_role(admin_db, role, user_id=None):
    if user_id:
        claims = json.dumps({"sub": str(user_id), "role": role})
        admin_db.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
    admin_db.execute(f"set local role {role}")


def test_api_isolates_caregivers(ravi, asha, ashas_schedule):
    ravi.with_recipient(name="Someone Else")
    assert ravi.get("/api/recipient").json()["name"] == "Someone Else"
    assert ravi.get("/api/medicines").json() == []
    assert ravi.get("/api/appointments").json() == []
    assert ravi.get("/api/today").json()["medicines"] == []
    path = f"/api/medicines/{ashas_schedule}"
    assert ravi.send("PATCH", path, {"is_active": False}).status_code == 404
    assert asha.get("/api/medicines").json()[0]["is_active"] is True

    reminder_id = asha.get("/api/today").json()["medicines"][0]["reminder_id"]
    path = f"/api/reminders/{reminder_id}/outcome"
    assert ravi.send("PUT", path, {"outcome": "reported_taken"}).status_code == 404
    assert asha.get("/api/today").json()["medicines"][0]["outcome"] == "unconfirmed"


def test_client_supplied_owner_is_rejected(asha, ravi):
    body = {**RECIPIENT, "caregiver_id": str(ravi.id)}
    assert asha.send("POST", "/api/recipient", body).status_code == 422


def test_rls_hides_other_caregivers_rows(admin_db, asha, ravi, ashas_schedule):
    for user, expected in ((asha, 1), (ravi, 0)):
        with admin_db.transaction():
            as_role(admin_db, "authenticated", user.id)
            for table in TABLES:
                count = admin_db.execute(f"select count(*) from public.{table}").fetchone()[0]
                assert count == expected, (table, user.id)


def test_rls_blocks_writes_to_other_caregivers(admin_db, asha, ravi, ashas_schedule):
    recipient_id = asha.get("/api/recipient").json()["id"]
    forbidden = [
        (
            "insert into public.medicine_schedules"
            " (recipient_id, medicine_name, instructions, reminder_time, start_date)"
            " values (%s, 'x', 'x', '08:00', '2026-01-01')",
            recipient_id,
        ),
        (
            "insert into public.appointments (recipient_id, title, scheduled_at, location)"
            " values (%s, 'x', now(), 'x')",
            recipient_id,
        ),
        (
            "insert into public.medicine_reminders (schedule_id, reminder_date, scheduled_at)"
            " values (%s, '2026-01-01', now())",
            ashas_schedule,
        ),
        (
            "insert into public.care_recipients (caregiver_id, name, phone, language)"
            " values (%s, 'x', '+910000000001', 'hi')",
            asha.id,
        ),
        ("update public.care_recipients set caregiver_id = %s", ravi.id),
        ("delete from public.care_recipients where id = %s", recipient_id),
    ]
    for statement, value in forbidden:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), admin_db.transaction():
            as_role(admin_db, "authenticated", ravi.id)
            admin_db.execute(statement, (value,))

    with admin_db.transaction():
        as_role(admin_db, "authenticated", ravi.id)
        changed = admin_db.execute("update public.medicine_schedules set is_active = false")
        assert changed.rowcount == 0
        changed = admin_db.execute("update public.medicine_reminders set scheduled_at = now()")
        assert changed.rowcount == 0


def test_anonymous_role_has_no_access(admin_db):
    for table in TABLES:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), admin_db.transaction():
            as_role(admin_db, "anon")
            admin_db.execute(f"select 1 from public.{table}")
