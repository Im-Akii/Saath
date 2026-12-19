"""The two Bolna API calls Saath uses. The API key never leaves the backend."""

from datetime import datetime
from uuid import UUID

import httpx

from .config import get_settings

API_URL = "https://api.bolna.ai"


class BolnaError(Exception):
    """A call could not be placed or cancelled. The message is safe to show the caregiver."""


def is_configured() -> bool:
    settings = get_settings()
    return bool(settings.bolna_api_key and settings.bolna_agent_id)


def _post(path: str, body: dict[str, object] | None = None) -> dict[str, object]:
    if not is_configured():
        raise BolnaError("Calling is not set up. Add the Bolna key and agent ID to the backend.")
    try:
        response = httpx.post(
            f"{API_URL}{path}",
            json=body,
            headers={"Authorization": f"Bearer {get_settings().bolna_api_key}"},
            timeout=10,
        )
        result = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise BolnaError("Bolna could not be reached. Try again shortly.") from error
    if not isinstance(result, dict):
        raise BolnaError("Bolna sent an unexpected reply.")
    if response.is_error:
        raise BolnaError(f"Bolna refused the call: {result.get('message', response.status_code)}")
    return result


def place_call(phone: str, user_data: dict[str, str], at: datetime | None = None) -> UUID:
    """Ask Bolna to phone now, or at a given time. Returns Bolna's ID for the call."""
    body: dict[str, object] = {
        "agent_id": get_settings().bolna_agent_id,
        "recipient_phone_number": phone,
        "user_data": user_data,
    }
    if at is not None:
        body["scheduled_at"] = at.isoformat(timespec="seconds")  # numeric offset, not "Z"
    result = _post("/call", body)
    try:
        return UUID(str(result["execution_id"]))
    except (KeyError, ValueError) as error:
        raise BolnaError("Bolna sent an unexpected reply.") from error


def stop_call(execution_id: UUID) -> None:
    """Cancel a call that has not started yet."""
    _post(f"/call/{execution_id}/stop")
