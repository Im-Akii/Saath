import pytest

from scripts import seed_demo

from .test_api import MEDICINE

TABLES = ("care_recipients", "medicine_schedules", "appointments")


def counts(db):
    return [db.execute(f"select count(*) from {table}").fetchone()[0] for table in TABLES]


def test_seed_is_repeatable_and_remove_keeps_real_data(admin_db, asha):
    asha.with_recipient()
    real = asha.send("POST", "medicines", MEDICINE).json()["id"]
    before = counts(admin_db)
    email = f"{asha.id}@example.test"

    seed_demo.seed(admin_db, email)
    added = counts(admin_db)
    assert [a - b for a, b in zip(added, before, strict=True)] == [2, 11, 5]
    assert len(asha.get("today").json()["medicines"]) == 6  # 5 active samples + the real one
    assert [a["title"] for a in asha.get("today").json()["appointments"]] == [
        "Blood test",
        "Eye check-up",
    ]

    people = asha.get("/api/recipients").json()
    assert [p["name"] for p in people[1:]] == ["Kamala Example", "Joseph Example"]

    seed_demo.seed(admin_db, email)
    assert counts(admin_db) == added

    seed_demo.remove(admin_db)
    assert counts(admin_db) == before
    assert [m["id"] for m in asha.get("medicines").json()] == [real]


def test_seed_needs_an_existing_profile(admin_db):
    with pytest.raises(SystemExit):
        seed_demo.seed(admin_db, "nobody@example.test")
