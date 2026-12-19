from datetime import UTC, date, datetime, timedelta

import pytest
from psycopg.errors import UndefinedTable

from app import main, tools

MEDICINE = {
    "medicine_name": "Sample Medicine A",
    "instructions": "1 tablet after breakfast",
    "reminder_time": "08:30",
    "start_date": "2026-01-01",
}
APPOINTMENT = {
    "title": "Eye check-up",
    "scheduled_local": "2030-03-05T10:30",
    "location": "Example Eye Clinic",
}


def freeze(monkeypatch, moment: datetime) -> None:
    monkeypatch.setattr(main, "now_utc", lambda: moment)
    monkeypatch.setattr(tools, "now_utc", lambda: moment)


def test_one_caregiver_looks_after_several_people(asha):
    assert asha.get("/api/recipients").json() == []
    first = asha.with_recipient().person_id
    asha.send("POST", "medicines", MEDICINE)
    second = asha.with_recipient(name="Joseph Example", language="en").person_id
    people = asha.get("/api/recipients").json()
    assert [p["id"] for p in people] == [first, second]
    assert people[0]["phone"] == "+910000000001"
    assert people[0]["timezone"] == "Asia/Kolkata"

    changed = {"name": "Joseph E.", "phone": "+910000000002", "language": "ml"}
    assert asha.send("PUT", f"/api/recipients/{second}", changed).json()["name"] == "Joseph E."
    assert [p["name"] for p in asha.get("/api/recipients").json()] == [
        "Kamala Example",
        "Joseph E.",
    ]
    assert asha.get("medicines").json() == []  # the medicine belongs to the first person only


def test_records_are_reachable_only_through_their_own_person(asha):
    first = asha.with_recipient().person_id
    medicine_id = asha.send("POST", "medicines", MEDICINE).json()["id"]
    reminder_id = asha.get("today").json()["medicines"][0]["reminder_id"]
    asha.with_recipient(name="Joseph Example")
    assert asha.send("PATCH", f"medicines/{medicine_id}", {"is_active": False}).status_code == 404
    outcome = {"outcome": "reported_taken"}
    assert asha.send("PUT", f"reminders/{reminder_id}/outcome", outcome).status_code == 404
    asha.person_id = first
    assert asha.send("PUT", f"reminders/{reminder_id}/outcome", outcome).status_code == 200


def test_overview_summarises_each_person(asha, monkeypatch):
    freeze(monkeypatch, datetime(2030, 3, 5, 6, 30, tzinfo=UTC))  # noon in Kolkata
    asha.with_recipient()
    for at in ("08:00", "09:00", "10:00", "11:00", "20:30", "21:30"):
        asha.send("POST", "medicines", {**MEDICINE, "medicine_name": at, "reminder_time": at})
    reminders = asha.get("today").json()["medicines"]
    for reminder, outcome in zip(
        reminders, ("reported_taken", "reported_not_taken", "uncertain"), strict=False
    ):
        asha.send("PUT", f"reminders/{reminder['reminder_id']}/outcome", {"outcome": outcome})
    asha.send("POST", "appointments", {**APPOINTMENT, "scheduled_local": "2030-03-06T10:30"})
    asha.with_recipient(name="Joseph Example")

    kamala, joseph = asha.get("/api/overview").json()
    assert (kamala["not_confirmed"], kamala["reported_not_taken"], kamala["uncertain"]) == (1, 1, 1)
    assert kamala["next_medicine"]["medicine_name"] == "20:30"
    assert kamala["next_appointment"]["title"] == "Eye check-up"
    assert joseph["recipient"]["name"] == "Joseph Example"
    assert (joseph["not_confirmed"], joseph["next_medicine"], joseph["next_appointment"]) == (
        0,
        None,
        None,
    )


def test_medicine_create_list_and_pause(asha):
    asha.with_recipient()
    created = asha.send("POST", "medicines", MEDICINE)
    assert created.status_code == 201
    assert created.json()["is_active"] is True
    path = f"medicines/{created.json()['id']}"
    assert asha.send("PATCH", path, {"is_active": False}).json()["is_active"] is False
    assert [m["is_active"] for m in asha.get("medicines").json()] == [False]


def test_appointment_local_time_is_stored_as_utc(asha):
    asha.with_recipient()
    created = asha.send("POST", "appointments", {**APPOINTMENT, "preparation_instructions": " "})
    assert created.status_code == 201
    assert datetime.fromisoformat(created.json()["scheduled_at"]) == datetime(
        2030, 3, 5, 5, 0, tzinfo=UTC
    )
    assert created.json()["preparation_instructions"] is None
    assert len(asha.get("appointments").json()) == 1


def test_appointment_time_must_exist_and_be_in_the_future(asha):
    asha.with_recipient(timezone="America/New_York")
    for local in ("2020-01-01T10:00", "2030-03-10T02:30"):  # past; skipped by daylight saving
        body = {**APPOINTMENT, "scheduled_local": local}
        assert asha.send("POST", "appointments", body).status_code == 422


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/recipients", {"name": " ", "phone": "+910000000001", "language": "hi"}),
        ("/api/recipients", {"name": "A", "phone": "98765 43210", "language": "hi"}),
        ("/api/recipients", {"name": "A", "phone": "+910000000001", "language": "xx"}),
        (
            "/api/recipients",
            {"name": "A", "phone": "+910000000001", "language": "hi", "timezone": "Mars/X"},
        ),
        ("medicines", {**MEDICINE, "end_date": "2025-12-31"}),
        ("medicines", {**MEDICINE, "instructions": ""}),
        ("appointments", {**APPOINTMENT, "scheduled_local": "2030-03-05T10:30Z"}),
    ],
)
def test_invalid_input_rejected(asha, path, body):
    assert asha.with_recipient().send("POST", path, body).status_code == 422


def test_today_uses_recipient_timezone_and_filters(asha, monkeypatch):
    # 19:00 UTC on 4 March is already 00:30 on 5 March in Kolkata.
    now = datetime(2030, 3, 4, 19, 0, tzinfo=UTC)
    freeze(monkeypatch, now)
    asha.with_recipient()

    def medicine(name, at="08:30", start="2030-03-01", end=None):
        body = {
            **MEDICINE,
            "medicine_name": name,
            "reminder_time": at,
            "start_date": start,
            "end_date": end,
        }
        return asha.send("POST", "medicines", body).json()["id"]

    medicine("Later today")
    medicine("Already passed", at="00:15")
    medicine("Last day", at="09:00", end="2030-03-05")
    medicine("Ended", end="2030-03-04")
    medicine("Not started", start="2030-03-06")
    paused = medicine("Paused")
    asha.send("PATCH", f"medicines/{paused}", {"is_active": False})

    for title, local in [("Soon", "2030-03-05T10:30"), ("Too far", "2030-03-13T00:30")]:
        asha.send("POST", "appointments", {**APPOINTMENT, "title": title, "scheduled_local": local})

    today = asha.get("today").json()
    assert today["today"] == "2030-03-05"
    assert [(m["medicine_name"], m["status"]) for m in today["medicines"]] == [
        ("Already passed", "time_passed"),
        ("Later today", "upcoming"),
        ("Last day", "upcoming"),
    ]
    assert [a["title"] for a in today["appointments"]] == ["Soon"]

    freeze(monkeypatch, now + timedelta(hours=12))
    assert asha.get("today").json()["appointments"] == []


def test_dates_round_trip(asha):
    asha.with_recipient()
    body = {**MEDICINE, "end_date": str(date(2026, 1, 1))}
    assert asha.send("POST", "medicines", body).json()["end_date"] == "2026-01-01"


def test_pausing_does_not_reorder_the_list(asha):
    asha.with_recipient()
    first = asha.send("POST", "medicines", MEDICINE).json()["id"]
    second = asha.send("POST", "medicines", {**MEDICINE, "reminder_time": "20:30"}).json()["id"]
    asha.send("PATCH", f"medicines/{first}", {"is_active": False})
    assert [m["id"] for m in asha.get("medicines").json()] == [first, second]


def test_missing_tables_are_reported_to_the_website(asha, monkeypatch):
    def fail(*_):
        raise UndefinedTable("relation does not exist")

    monkeypatch.setattr(main, "todays_medicines", fail)
    asha.with_recipient()
    origin = "http://localhost:5173"
    response = asha.api.get("/api/overview", headers={**asha.headers, "Origin": origin})
    assert response.status_code == 503
    assert "tables are missing" in response.json()["detail"]
    assert response.headers["access-control-allow-origin"] == origin
