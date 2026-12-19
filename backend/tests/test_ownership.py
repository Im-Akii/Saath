"""One caregiver must never reach another's data, through the API or directly under RLS."""

import json

import psycopg
import pytest

from .conftest import RECIPIENT
from .test_api import APPOINTMENT, MEDICINE

TABLES = (
    "care_recipients",
    "medicine_schedules",
    "appointments",
    "reminders",
    "reminder_responses",
    "reminder_calls",
    "followup_requests",
)


@pytest.fixture
def ashas_schedule(asha, admin_db):
    asha.with_recipient()
    asha.send("POST", "appointments", APPOINTMENT)
    schedule_id = asha.send("POST", "medicines", MEDICINE).json()["id"]
    reminder_id = asha.get("today").json()["medicines"][0]["reminder_id"]
    admin_db.execute(
        "insert into public.reminder_responses (reminder_id, outcome) values (%s, 'uncertain')",
        (reminder_id,),
    )
    admin_db.execute(
        "insert into public.reminder_calls (reminder_id, execution_id, is_callback, scheduled_for)"
        " values (%s, gen_random_uuid(), false, now())",
        (reminder_id,),
    )
    admin_db.execute(
        "insert into public.followup_requests (recipient_id, reason, urgency)"
        " values (%s, 'Feels unwell', 'urgent')",
        (asha.person_id,),
    )
    return schedule_id


def as_role(admin_db, role, user_id=None):
    if user_id:
        claims = json.dumps({"sub": str(user_id), "role": role})
        admin_db.execute("select set_config('request.jwt.claims', %s, true)", (claims,))
    admin_db.execute(f"set local role {role}")


def test_api_isolates_caregivers(ravi, asha, ashas_schedule):
    ravi.with_recipient(name="Someone Else")
    assert [p["name"] for p in ravi.get("/api/recipients").json()] == ["Someone Else"]
    assert [p["recipient"]["name"] for p in ravi.get("/api/overview").json()] == ["Someone Else"]
    assert ravi.get("medicines").json() == []
    assert ravi.get("appointments").json() == []
    assert ravi.get("today").json()["medicines"] == []
    path = f"medicines/{ashas_schedule}"
    assert ravi.send("PATCH", path, {"is_active": False}).status_code == 404
    assert asha.get("medicines").json()[0]["is_active"] is True

    reminder_id = asha.get("today").json()["medicines"][0]["reminder_id"]
    path = f"reminders/{reminder_id}/outcome"
    assert ravi.send("PUT", path, {"outcome": "reported_taken"}).status_code == 404
    assert asha.get("today").json()["medicines"][0]["outcome"] == "unconfirmed"


def test_another_caregivers_person_is_not_found(ravi, asha, ashas_schedule, phone):
    """Knowing somebody else's ID must not open any endpoint."""
    ravi.person_id = asha.person_id
    for path in ("medicines", "appointments", "today"):
        assert ravi.get(path).status_code == 404
    reminder_id = asha.get("today").json()["medicines"][0]["reminder_id"]
    appointment_id = asha.get("appointments").json()[0]["id"]
    followup_id = asha.get("today").json()["followups"][0]["id"]
    for method, path, body in (
        ("POST", "medicines", MEDICINE),
        ("POST", "appointments", APPOINTMENT),
        ("PATCH", f"medicines/{ashas_schedule}", {"is_active": False}),
        ("PUT", f"/api/recipients/{asha.person_id}", RECIPIENT),
        ("PUT", f"reminders/{reminder_id}/outcome", {"outcome": "reported_taken"}),
        ("POST", f"reminders/{reminder_id}/call", {}),
        ("POST", f"appointments/{appointment_id}/call", {}),
        ("POST", f"followups/{followup_id}/handled", {}),
    ):
        assert ravi.send(method, path, body).status_code == 404, path
    assert asha.get("medicines").json()[0]["is_active"] is True
    assert asha.get("today").json()["medicines"][0]["outcome"] == "unconfirmed"
    assert len(asha.get("today").json()["followups"]) == 1
    assert phone.requests == []


def test_client_supplied_owner_is_rejected(asha, ravi):
    body = {**RECIPIENT, "caregiver_id": str(ravi.id)}
    assert asha.send("POST", "/api/recipients", body).status_code == 422


def test_rls_hides_other_caregivers_rows(admin_db, asha, ravi, ashas_schedule):
    for user, expected in ((asha, 1), (ravi, 0)):
        with admin_db.transaction():
            as_role(admin_db, "authenticated", user.id)
            for table in TABLES:
                count = admin_db.execute(f"select count(*) from public.{table}").fetchone()[0]
                assert count == expected, (table, user.id)


def test_rls_blocks_writes_to_other_caregivers(admin_db, asha, ravi, ashas_schedule):
    recipient_id = asha.person_id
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
            "insert into public.reminders (schedule_id, reminder_date, scheduled_at)"
            " values (%s, '2026-01-01', now())",
            ashas_schedule,
        ),
        (
            "insert into public.care_recipients (caregiver_id, name, phone, language)"
            " values (%s, 'x', '+910000000001', 'hi')",
            asha.id,
        ),
        (
            "insert into public.followup_requests (recipient_id, reason, urgency)"
            " values (%s, 'x', 'normal')",
            recipient_id,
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
        changed = admin_db.execute("update public.reminders set scheduled_at = now()")
        assert changed.rowcount == 0


def test_anonymous_role_has_no_access(admin_db):
    for table in TABLES:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), admin_db.transaction():
            as_role(admin_db, "anon")
            admin_db.execute(f"select 1 from public.{table}")
