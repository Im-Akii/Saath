import re
from datetime import date, datetime, time
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    NaiveDatetime,
    StringConstraints,
    model_validator,
)

Language = Literal["hi", "en", "bn", "gu", "kn", "ml", "mr", "pa", "ta", "te"]


def _text(max_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=1, max_length=max_length)


def _phone(value: str) -> str:
    digits = re.sub(r"[\s\-()]", "", value)
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", digits):
        raise ValueError(
            "Enter the phone number with its country code, for example +91 98765 43210"
        )
    return digits


def _timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (KeyError, ValueError, OSError) as error:
        raise ValueError("Unknown timezone") from error
    return value


def _minute_precision(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("Reminder time is local and must not include a timezone")
    return value.replace(second=0, microsecond=0)


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


class RequestModel(BaseModel):
    # Unknown fields (such as a caregiver_id) are rejected rather than silently ignored.
    model_config = ConfigDict(extra="forbid")


class RecipientIn(RequestModel):
    name: Annotated[str, _text(120)]
    phone: Annotated[str, AfterValidator(_phone)]
    language: Language
    timezone: Annotated[str, AfterValidator(_timezone)] = "Asia/Kolkata"


class RecipientOut(BaseModel):
    id: UUID
    name: str
    phone: str
    language: str
    timezone: str


class MedicineIn(RequestModel):
    medicine_name: Annotated[str, _text(200)]
    instructions: Annotated[str, _text(1000)]
    reminder_time: Annotated[time, AfterValidator(_minute_precision)]
    start_date: date
    end_date: date | None = None

    @model_validator(mode="after")
    def _date_order(self) -> "MedicineIn":
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("End date must be on or after the start date")
        return self


class MedicineStatusIn(RequestModel):
    is_active: bool


class MedicineOut(BaseModel):
    id: UUID
    medicine_name: str
    instructions: str
    reminder_time: time
    start_date: date
    end_date: date | None
    is_active: bool


class AppointmentIn(RequestModel):
    title: Annotated[str, _text(200)]
    # Wall-clock time in the recipient's timezone; the server converts it to UTC.
    scheduled_local: NaiveDatetime
    location: Annotated[str, _text(300)]
    preparation_instructions: Annotated[
        Annotated[str, _text(1000)] | None, BeforeValidator(_blank_to_none)
    ] = None


class AppointmentOut(BaseModel):
    id: UUID
    title: str
    scheduled_at: datetime
    location: str
    preparation_instructions: str | None


Outcome = Literal["reported_taken", "reported_not_taken", "snoozed", "uncertain", "unconfirmed"]


class OutcomeIn(RequestModel):
    # "snoozed" is missing on purpose: only the older adult can ask for a callback.
    # "unconfirmed" undoes an outcome recorded by mistake.
    outcome: Literal["reported_taken", "reported_not_taken", "uncertain", "unconfirmed"]


class OutcomeOut(BaseModel):
    reminder_id: UUID
    outcome: Outcome


class TodayMedicine(BaseModel):
    reminder_id: UUID
    medicine_name: str
    instructions: str
    scheduled_at: datetime
    # "time_passed" says nothing about whether the medicine was taken.
    status: Literal["upcoming", "time_passed"]
    outcome: Outcome


class TodayOut(BaseModel):
    recipient: RecipientOut
    today: date
    medicines: list[TodayMedicine]
    appointments: list[AppointmentOut]


class OverviewItem(BaseModel):
    recipient: RecipientOut
    not_confirmed: int  # time has passed and nobody has reported either way
    reported_not_taken: int
    uncertain: int
    next_medicine: TodayMedicine | None
    next_appointment: AppointmentOut | None
