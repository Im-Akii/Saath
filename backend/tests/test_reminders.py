from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from .conftest import RECIPIENT
from .test_api import MEDICINE, freeze

NOON_IN_KOLKATA = datetime(2030, 3, 5, 6, 30, tzinfo=UTC)


@pytest.fixture
def schedule(asha, monkeypatch):
    freeze(monkeypatch, NOON_IN_KOLKATA)
    asha.with_recipient()
    return asha.send("POST", "/api/medicines", MEDICINE).json()["id"]


def todays(caregiver):
    return caregiver.get("/api/today").json()["medicines"]


def record(caregiver, reminder_id, outcome):
    path = f"/api/reminders/{reminder_id}/outcome"
    return caregiver.send("PUT", path, {"outcome": outcome})


def saved(admin_db, schedule_id):
    return admin_db.execute(
        """select reminder_date::text, outcome, reported_by, outcome_recorded_at
           from public.medicine_reminders where schedule_id = %s order by reminder_date""",
        (schedule_id,),
    ).fetchall()


def test_one_reminder_is_saved_per_day(asha, admin_db, schedule, monkeypatch):
    first, again = todays(asha), todays(asha)
    assert len(first) == 1
    assert first == again
    freeze(monkeypatch, NOON_IN_KOLKATA + timedelta(days=1))
    assert todays(asha)[0]["reminder_id"] != first[0]["reminder_id"]
    assert [row[0] for row in saved(admin_db, schedule)] == ["2030-03-05", "2030-03-06"]


def test_passed_time_stays_unconfirmed(asha, admin_db, schedule, monkeypatch):
    reminder = todays(asha)[0]
    assert (reminder["status"], reminder["outcome"]) == ("time_passed", "unconfirmed")
    freeze(monkeypatch, NOON_IN_KOLKATA + timedelta(days=1))
    todays(asha)
    assert saved(admin_db, schedule)[0] == ("2030-03-05", "unconfirmed", None, None)


@pytest.mark.parametrize("outcome", ["reported_taken", "reported_not_taken", "uncertain"])
def test_caregiver_records_and_undoes_an_outcome(asha, admin_db, schedule, outcome):
    reminder_id = todays(asha)[0]["reminder_id"]
    assert record(asha, reminder_id, outcome).json()["outcome"] == outcome
    assert todays(asha)[0]["outcome"] == outcome  # saving the day again keeps it
    assert saved(admin_db, schedule) == [("2030-03-05", outcome, "caregiver", NOON_IN_KOLKATA)]

    assert record(asha, reminder_id, "unconfirmed").status_code == 200
    assert saved(admin_db, schedule) == [("2030-03-05", "unconfirmed", None, None)]


@pytest.mark.parametrize("outcome", ["snoozed", "missed", "taken", None])
def test_caregiver_cannot_record_other_outcomes(asha, schedule, outcome):
    assert record(asha, todays(asha)[0]["reminder_id"], outcome).status_code == 422


def test_paused_medicine_shows_only_if_an_outcome_was_recorded(asha, schedule):
    reminder_id = todays(asha)[0]["reminder_id"]
    asha.send("PATCH", f"/api/medicines/{schedule}", {"is_active": False})
    assert todays(asha) == []
    record(asha, reminder_id, "reported_taken")
    assert [m["outcome"] for m in todays(asha)] == ["reported_taken"]


def test_timezone_change_moves_only_unreported_reminders(asha, schedule):
    other = asha.send("POST", "/api/medicines", {**MEDICINE, "medicine_name": "Reported"}).json()
    by_name = {m["medicine_name"]: m for m in todays(asha)}
    record(asha, by_name["Reported"]["reminder_id"], "reported_taken")
    asha.send("PUT", "/api/recipient", {**RECIPIENT, "timezone": "Asia/Dubai"})

    moved = {m["medicine_name"]: m["scheduled_at"] for m in todays(asha)}
    assert other["reminder_time"] == "08:30:00"
    assert datetime.fromisoformat(moved["Reported"]) == datetime(2030, 3, 5, 3, 0, tzinfo=UTC)
    assert datetime.fromisoformat(moved[MEDICINE["medicine_name"]]) == datetime(
        2030, 3, 5, 4, 30, tzinfo=UTC
    )


def test_database_requires_a_source_for_every_outcome(asha, admin_db, schedule):
    todays(asha)
    with pytest.raises(psycopg.errors.CheckViolation):
        admin_db.execute(
            "update public.medicine_reminders set outcome = 'reported_taken'"
            " where schedule_id = %s",
            (schedule,),
        )
