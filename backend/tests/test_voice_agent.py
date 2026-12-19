"""The contract with the Bolna agent: variables sent with a call, its five tools, and statuses."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.config import get_settings

from .conftest import TOOL_SECRET
from .test_api import APPOINTMENT, MEDICINE, freeze

NOON = datetime(2030, 3, 5, 6, 30, tzinfo=UTC)  # 12:00 in Kolkata
PERSON = {"caregiver_name": "Nikhil", "birth_year": 1950, "language": "te"}
CALLER = {"caller_phone": "+910000000001", "verification_value": "1950"}


@pytest.fixture
def tool(api):
    def use(name, **body):
        headers = {"Authorization": f"Bearer {TOOL_SECRET}"}
        response = api.post(f"/tools/{name}", json=body, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    return use


@pytest.fixture
def reminder_id(asha, monkeypatch):
    freeze(monkeypatch, NOON)
    asha.with_recipient(**PERSON)
    asha.send("POST", "medicines", {**MEDICINE, "medicine_cue": "small white tablet"})
    return asha.get("today").json()["medicines"][0]["reminder_id"]


@pytest.fixture
def appointment_reminder(asha, reminder_id, phone):
    """A reminder created by calling about tomorrow's appointment."""
    body = {**APPOINTMENT, "scheduled_local": "2030-03-06T08:00", "title": "Blood test"}
    body["preparation_instructions"] = "Fast for 10 hours"
    appointment_id = asha.send("POST", "appointments", body).json()["id"]
    assert asha.send("POST", f"appointments/{appointment_id}/call", {}).status_code == 202
    return phone.calls[-1]["user_data"]["reminder_id"]


def medicine(asha):
    return asha.get("today").json()["medicines"][0]


# --- Variables sent with a call -------------------------------------------------------------


def test_medicine_call_sends_exactly_the_agreed_variables(asha, reminder_id, phone):
    assert asha.send("POST", f"reminders/{reminder_id}/call", {}).status_code == 202
    assert phone.calls == [
        {
            "agent_id": "test-agent",
            "recipient_phone_number": "+910000000001",
            "user_data": {
                "call_direction": "outbound",
                "reminder_type": "medicine",
                "reminder_id": reminder_id,
                "greeting": "Good afternoon",
                "adult_name": "Kamala Example",
                "caregiver_name": "Nikhil",
                "preferred_language": "Telugu",
                "scheduled_time": "8:30 AM",
                "medicine_name": "Sample Medicine A",
                "medicine_cue": "small white tablet",
                "instructions": "1 tablet after breakfast",
                "appointment_title": "",
                "appointment_time": "",
                "appointment_location": "",
                "appointment_instructions": "",
            },
        }
    ]
    assert medicine(asha)["last_call_status"] == "queued"
    assert medicine(asha)["outcome"] == "unconfirmed"


def test_appointment_call_sends_exactly_the_agreed_variables(asha, appointment_reminder, phone):
    sent = phone.calls[-1]["user_data"]
    assert sent["reminder_type"] == "appointment"
    assert (sent["medicine_name"], sent["medicine_cue"], sent["instructions"]) == ("", "", "")
    assert sent["appointment_title"] == "Blood test"
    assert sent["appointment_time"] == "Tomorrow at 8:00 AM"
    assert sent["appointment_location"] == "Example Eye Clinic"
    assert sent["appointment_instructions"] == "Fast for 10 hours"


def test_calls_are_refused_when_they_should_not_happen(asha, reminder_id, phone, monkeypatch):
    def call():
        return asha.send("POST", f"reminders/{reminder_id}/call", {})

    freeze(monkeypatch, NOON - timedelta(hours=5))  # before the reminder time
    assert call().status_code == 409
    freeze(monkeypatch, NOON)
    assert call().status_code == 202
    assert call().status_code == 409  # pressed twice
    freeze(monkeypatch, NOON + timedelta(minutes=10))
    asha.send("PUT", f"reminders/{reminder_id}/outcome", {"outcome": "reported_taken"})
    assert call().status_code == 409  # already answered
    assert len(phone.calls) == 1


def test_failed_or_unconfigured_call_is_reported(asha, reminder_id, phone, monkeypatch):
    phone.fail = True
    response = asha.send("POST", f"reminders/{reminder_id}/call", {})
    assert response.status_code == 502
    assert "balance is too low" in response.json()["detail"]
    assert medicine(asha)["last_call_status"] is None
    monkeypatch.setattr(get_settings(), "bolna_api_key", "")
    assert "not set up" in asha.send("POST", f"reminders/{reminder_id}/call", {}).json()["detail"]
    assert asha.get("today").json()["calls_enabled"] is False


# --- Access ---------------------------------------------------------------------------------


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Bearer "])
def test_tools_and_webhook_need_the_shared_secret(api, header, monkeypatch):
    headers = {"Authorization": header} if header else {}
    for path in (
        "/tools/get_pending_reminders",
        "/tools/get_appointment_details",
        "/tools/record_reminder_response",
        "/tools/schedule_callback",
        "/tools/request_caregiver_followup",
        "/webhooks/bolna",
    ):
        assert api.post(path, json={}, headers=headers).status_code == 401
    assert api.get("/tools/inbound_context?contact_number=1", headers=headers).status_code == 401
    monkeypatch.setattr(get_settings(), "bolna_tool_secret", "")  # not configured: closed
    assert api.post("/webhooks/bolna", json={}, headers=headers).status_code == 401


# --- record_reminder_response ---------------------------------------------------------------


@pytest.mark.parametrize(
    "outcome", ["reported_taken", "reported_not_taken", "uncertain", "stopped"]
)
def test_medicine_answers_are_saved_as_the_older_adults(asha, admin_db, tool, reminder_id, outcome):
    reply = tool(
        "record_reminder_response",
        reminder_id=reminder_id,
        outcome=outcome,
        notes="said so",
        idempotency_key="k1",
    )
    assert reply == {"ok": True, "outcome": outcome}
    assert medicine(asha)["outcome"] == outcome
    row = admin_db.execute(
        "select reported_by from public.reminders where id = %s", (reminder_id,)
    ).fetchone()
    assert row == ("older_adult",)


def test_repeated_request_is_saved_once_and_cannot_undo_a_newer_answer(
    asha, admin_db, tool, reminder_id
):
    def say(outcome, key):
        return tool(
            "record_reminder_response",
            reminder_id=reminder_id,
            outcome=outcome,
            idempotency_key=key,
        )

    say("reported_not_taken", "a")
    say("reported_taken", "b")
    assert say("reported_not_taken", "a")["ok"] is True
    assert medicine(asha)["outcome"] == "reported_taken"
    query = "select count(*) from public.reminder_responses where reminder_id = %s"
    assert admin_db.execute(query, (reminder_id,)).fetchone() == (2,)


def test_optional_values_may_be_missing_or_unfilled(tool, reminder_id, admin_db):
    tool(
        "record_reminder_response",
        reminder_id=reminder_id,
        outcome="uncertain",
        notes="%(notes)s",
        idempotency_key="{execution_id}",  # the same on every call, so useless as a key
        something_else="ignored",
    )
    query = "select notes, idempotency_key from public.reminder_responses where reminder_id = %s"
    assert admin_db.execute(query, (reminder_id,)).fetchone() == (None, None)


def test_appointment_answers(tool, appointment_reminder, reminder_id):
    def say(reminder, outcome):
        return tool("record_reminder_response", reminder_id=reminder, outcome=outcome)["ok"]

    assert say(appointment_reminder, "acknowledged") is True
    assert say(appointment_reminder, "reported_taken") is False
    assert say(reminder_id, "acknowledged") is False


def test_bad_requests_never_look_successful(tool, reminder_id, asha):
    for body in (
        {"reminder_id": str(uuid4()), "outcome": "reported_taken"},
        {"reminder_id": "not-an-id", "outcome": "reported_taken"},
        {"reminder_id": reminder_id, "outcome": "missed"},
        {"outcome": "reported_taken"},
    ):
        assert tool("record_reminder_response", **body)["ok"] is False
    assert tool("schedule_callback", reminder_id=reminder_id, delay_minutes=0)["ok"] is False
    assert medicine(asha)["outcome"] == "unconfirmed"


# --- schedule_callback ----------------------------------------------------------------------


def test_callback_is_arranged_with_bolna(asha, tool, reminder_id, phone):
    reply = tool("schedule_callback", reminder_id=reminder_id, delay_minutes="20", reason="lunch")
    assert reply == {"ok": True, "delay_minutes": 20, "callback_time": "12:20 PM"}
    assert phone.calls[0]["scheduled_at"] == "2030-03-05T12:20:00+05:30"
    assert phone.calls[0]["user_data"]["reminder_id"] == reminder_id
    saved = medicine(asha)
    assert saved["outcome"] == "snoozed"
    assert datetime.fromisoformat(saved["callback_at"]) == NOON + timedelta(minutes=20)

    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=20)  # sent twice
    assert len(phone.calls) == 1
    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=45)  # changed their mind
    assert (len(phone.calls), len(phone.stops)) == (2, 1)
    assert asha.send("POST", f"reminders/{reminder_id}/call", {}).status_code == 409


def test_callback_is_not_promised_if_bolna_fails(asha, tool, reminder_id, phone):
    phone.fail = True
    assert tool("schedule_callback", reminder_id=reminder_id, delay_minutes=5)["ok"] is False
    assert medicine(asha)["outcome"] == "unconfirmed"


@pytest.mark.parametrize("outcome", ["reported_taken", "stopped"])
def test_final_answer_cancels_the_callback(tool, reminder_id, phone, outcome):
    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=20)
    assert tool("record_reminder_response", reminder_id=reminder_id, outcome=outcome)["ok"]
    assert len(phone.stops) == 1
    assert tool("schedule_callback", reminder_id=reminder_id, delay_minutes=5)["ok"] is False


def test_stop_is_not_confirmed_until_the_callback_is_cancelled(asha, tool, reminder_id, phone):
    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=20)
    stop = {"reminder_id": reminder_id, "outcome": "stopped", "idempotency_key": "s"}
    phone.fail = True
    assert tool("record_reminder_response", **stop)["ok"] is False
    assert medicine(asha)["outcome"] == "stopped"
    phone.fail = False
    assert tool("record_reminder_response", **stop)["ok"] is True
    assert len(phone.stops) == 1


def test_caregiver_changes_also_cancel_the_callback(asha, tool, reminder_id, phone):
    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=20)
    path = f"reminders/{reminder_id}/outcome"
    phone.fail = True
    assert asha.send("PUT", path, {"outcome": "reported_taken"}).status_code == 502
    assert medicine(asha)["outcome"] == "snoozed"
    phone.fail = False
    assert asha.send("PUT", path, {"outcome": "reported_taken"}).status_code == 200
    assert (len(phone.stops), medicine(asha)["callback_at"]) == (1, None)


def test_pausing_a_medicine_cancels_its_callback(asha, tool, reminder_id, phone):
    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=20)
    schedule_id = asha.get("medicines").json()[0]["id"]
    assert asha.send("PATCH", f"medicines/{schedule_id}", {"is_active": False}).status_code == 200
    assert len(phone.stops) == 1


# --- request_caregiver_followup -------------------------------------------------------------


def test_followup_reaches_the_website_until_handled(asha, tool, reminder_id):
    reply = tool(
        "request_caregiver_followup",
        reminder_id=reminder_id,
        reason="Feels dizzy",
        urgency="high",
    )
    assert (reply["ok"], reply["caregiver_was_messaged"]) == (True, True)
    tool("request_caregiver_followup", reminder_id=reminder_id, reason="Wants a chat")
    followups = asha.get("today").json()["followups"]
    assert [(f["reason"], f["urgency"]) for f in followups] == [
        ("Feels dizzy", "urgent"),
        ("Wants a chat", "normal"),
    ]
    item = asha.get("/api/overview").json()[0]
    assert (item["followups"], item["urgent_followups"]) == (2, 1)
    assert asha.send("POST", f"followups/{followups[0]['id']}/handled", {}).status_code == 204
    assert len(asha.get("today").json()["followups"]) == 1


# --- Incoming calls -------------------------------------------------------------------------


def test_verified_caller_hears_only_what_is_due(asha, tool, reminder_id):
    later = {**MEDICINE, "medicine_name": "Tonight", "reminder_time": "21:00"}
    asha.send("POST", "medicines", later)
    reply = tool("get_pending_reminders", **CALLER)
    assert reply["ok"] is True
    assert [r["medicine_name"] for r in reply["reminders"]] == ["Sample Medicine A"]
    assert reply["reminders"][0]["reminder_id"] == reminder_id
    tool("record_reminder_response", reminder_id=reminder_id, outcome="uncertain")
    assert tool("get_pending_reminders", **CALLER)["reminders"] == []


def test_appointment_details_for_a_verified_caller(tool, appointment_reminder):
    # Bolna may send the number without "+", and the year as a number or in a phrase.
    body = {"caller_phone": "910000000001", "verification_value": 1950}
    assert tool("get_appointment_details", **body) == {
        "ok": True,
        "appointments": [
            {
                "appointment_title": "Blood test",
                "appointment_time": "Tomorrow at 8:00 AM",
                "appointment_location": "Example Eye Clinic",
                "appointment_instructions": "Fast for 10 hours",
            }
        ],
    }


def test_unverified_callers_learn_nothing(tool, reminder_id):
    for change in (
        {"verification_value": "1951"},
        {"verification_value": ""},
        {"verification_value": "1950 or 1951"},
        {"caller_phone": "+910000000009"},
    ):
        for name in ("get_pending_reminders", "get_appointment_details"):
            reply = tool(name, **{**CALLER, **change})
            assert set(reply) == {"ok", "error"}
            assert reply["ok"] is False


def test_year_of_birth_cannot_be_guessed_by_trying_them_all(tool, reminder_id):
    for year in range(1940, 1945):
        tool("get_pending_reminders", **{**CALLER, "verification_value": str(year)})
    assert tool("get_pending_reminders", **CALLER)["ok"] is False


def test_people_sharing_a_phone_are_told_apart_by_year(asha, tool, reminder_id):
    asha.with_recipient(name="Joseph Example", birth_year=1948)
    assert tool("get_pending_reminders", **{**CALLER, "verification_value": "1948"}) == {
        "ok": True,
        "reminders": [],
    }
    asha.with_recipient(name="Twin Example", birth_year=1950)
    assert tool("get_pending_reminders", **CALLER)["ok"] is False  # two people match


def test_incoming_call_variables_hold_no_health_information(api, asha, reminder_id):
    def context(number):
        return api.get(
            "/tools/inbound_context",
            params={"contact_number": number, "agent_id": "a", "execution_id": "e"},
            headers={"Authorization": f"Bearer {TOOL_SECRET}"},
        ).json()

    assert context("+910000000001") == {
        "call_direction": "inbound",
        "greeting": "Good afternoon",
        "adult_name": "Kamala Example",
        "caregiver_name": "Nikhil",
        "preferred_language": "Telugu",
    }
    assert context("+910000000009")["adult_name"] == "there"
    asha.with_recipient(name="Joseph Example")
    assert context("+910000000001")["adult_name"] == "there"


# --- Call status ----------------------------------------------------------------------------


def test_call_status_never_changes_the_outcome(api, asha, admin_db, reminder_id):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    execution_id = admin_db.execute(
        "select execution_id::text from public.reminder_calls where reminder_id = %s",
        (reminder_id,),
    ).fetchone()[0]
    headers = {"Authorization": f"Bearer {TOOL_SECRET}"}
    for call_status in ("ringing", "completed", "ringing"):  # the last one arrives late
        body = {"id": execution_id, "status": call_status, "transcript": "not stored"}
        assert api.post("/webhooks/bolna", json=body, headers=headers).json() == {"ok": True}
    assert medicine(asha)["last_call_status"] == "completed"
    assert medicine(asha)["outcome"] == "unconfirmed"
    for body in ({}, {"id": "sample"}, {"id": str(uuid4()), "status": "completed"}):
        assert api.post("/webhooks/bolna", json=body, headers=headers).status_code == 200


# --- Trying again ---------------------------------------------------------------------------


@pytest.fixture
def unanswered(api, admin_db, monkeypatch):
    """Let the latest call end at a given time, as Bolna would report it."""

    def report(moment, call_status="no-answer"):
        freeze(monkeypatch, moment)
        execution_id = admin_db.execute(
            "select execution_id::text from public.reminder_calls order by created_at desc limit 1"
        ).fetchone()[0]
        headers = {"Authorization": f"Bearer {TOOL_SECRET}"}
        body = {"id": execution_id, "status": call_status}
        for _ in range(2):  # Bolna may send the same status twice
            assert api.post("/webhooks/bolna", json=body, headers=headers).status_code == 200

    return report


def minutes(count):
    return timedelta(minutes=count)


def test_unanswered_call_is_tried_twice_more_then_left(asha, reminder_id, phone, unanswered):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(1), "busy")
    assert len(phone.calls) == 2
    assert phone.calls[1]["scheduled_at"] == "2030-03-05T12:06:00+05:30"
    assert phone.calls[1]["user_data"]["reminder_id"] == reminder_id
    assert datetime.fromisoformat(medicine(asha)["last_call_at"]) == NOON + minutes(6)

    unanswered(NOON + minutes(7))
    unanswered(NOON + minutes(13), "failed")
    assert len(phone.calls) == 3
    assert medicine(asha)["last_call_status"] == "failed"
    assert medicine(asha)["outcome"] == "unconfirmed"


@pytest.mark.parametrize("call_status", ["completed", "stopped", "canceled", "balance-low"])
def test_other_endings_are_not_tried_again(asha, reminder_id, phone, unanswered, call_status):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(1), call_status)
    assert len(phone.calls) == 1


def test_unanswered_callback_is_tried_again(asha, tool, reminder_id, phone, unanswered):
    tool("schedule_callback", reminder_id=reminder_id, delay_minutes=60)
    unanswered(NOON + minutes(61))
    assert len(phone.calls) == 2
    assert medicine(asha)["outcome"] == "snoozed"


def test_an_answer_cancels_the_retry(asha, tool, reminder_id, phone, unanswered):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(1))
    tool("record_reminder_response", reminder_id=reminder_id, outcome="uncertain")
    assert len(phone.stops) == 1


def test_caregiver_outcome_and_pausing_cancel_the_retry(
    asha, reminder_id, phone, unanswered, monkeypatch
):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(1))
    schedule_id = asha.get("medicines").json()[0]["id"]
    asha.send("PATCH", f"medicines/{schedule_id}", {"is_active": False})
    assert len(phone.stops) == 1
    asha.send("PATCH", f"medicines/{schedule_id}", {"is_active": True})
    freeze(monkeypatch, NOON + minutes(2))
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(3))
    asha.send("PUT", f"reminders/{reminder_id}/outcome", {"outcome": "reported_taken"})
    assert len(phone.stops) == 2


def test_no_retry_once_answered_or_if_bolna_refuses(
    asha, reminder_id, phone, unanswered, monkeypatch
):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    phone.fail = True
    unanswered(NOON + minutes(1))
    assert medicine(asha)["last_call_status"] == "no-answer"
    phone.fail = False
    freeze(monkeypatch, NOON + minutes(2))
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    asha.send("PUT", f"reminders/{reminder_id}/outcome", {"outcome": "reported_taken"})
    unanswered(NOON + minutes(3))
    assert len(phone.calls) == 2


def test_call_now_replaces_the_waiting_retry(asha, reminder_id, phone, unanswered, monkeypatch):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(1))
    freeze(monkeypatch, NOON + minutes(3))
    assert asha.send("POST", f"reminders/{reminder_id}/call", {}).status_code == 202
    assert (len(phone.calls), len(phone.stops)) == (3, 1)


# --- WhatsApp alerts ------------------------------------------------------------------------


def ask_for_help(tool, reminder_id, **body):
    body = {"reason": "Feels dizzy", "urgency": "urgent", **body}
    return tool("request_caregiver_followup", reminder_id=reminder_id, **body)


def test_help_request_alerts_without_health_details(tool, reminder_id, phone):
    ask_for_help(tool, reminder_id)
    ask_for_help(tool, reminder_id, urgency="normal")
    assert phone.messages == [
        "Kamala Example asked for your help. It sounded urgent. "
        "Open Saath to see why, or phone them.",
        "Kamala Example asked for your help. Open Saath to see why, or phone them.",
    ]


def test_help_request_is_saved_even_if_the_alert_fails(asha, tool, reminder_id, phone, monkeypatch):
    phone.twilio_fails = True
    reply = ask_for_help(tool, reminder_id)
    assert (reply["ok"], reply["caregiver_was_messaged"]) == (True, False)
    phone.twilio_fails = False
    monkeypatch.setattr(get_settings(), "twilio_auth_token", "")  # alerts not set up
    assert ask_for_help(tool, reminder_id)["caregiver_was_messaged"] is False
    assert len(asha.get("today").json()["followups"]) == 2
    assert phone.messages == []


def test_only_the_last_unanswered_call_alerts(asha, reminder_id, phone, unanswered):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    unanswered(NOON + minutes(1))
    unanswered(NOON + minutes(7))
    assert phone.messages == []
    unanswered(NOON + minutes(13))
    assert phone.messages == [
        "Saath could not reach Kamala Example by phone about the 8:30 AM medicine reminder. "
        "This does not mean that anything was missed."
    ]


def test_alert_if_another_try_cannot_be_arranged(asha, reminder_id, phone, unanswered):
    asha.send("POST", f"reminders/{reminder_id}/call", {})
    phone.fail = True
    unanswered(NOON + minutes(1))
    assert len(phone.messages) == 1


def test_stop_request_alerts_once_and_other_answers_do_not(
    tool, reminder_id, appointment_reminder, phone
):
    def say(reminder, outcome):
        tool(
            "record_reminder_response",
            reminder_id=reminder,
            outcome=outcome,
            idempotency_key="same-call",
        )

    for outcome in ("reported_not_taken", "uncertain", "reported_taken"):
        say(reminder_id, outcome)
    assert phone.messages == []
    say(appointment_reminder, "stopped")
    say(appointment_reminder, "stopped")
    assert phone.messages == [
        "Kamala Example asked Saath to stop calling about an appointment reminder."
    ]
