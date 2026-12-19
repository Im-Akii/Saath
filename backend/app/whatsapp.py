"""WhatsApp alerts to the caregiver, sent through Twilio."""

import logging

import httpx

from .config import get_settings

API_URL = "https://api.twilio.com/2010-04-01"
logger = logging.getLogger("uvicorn.error")


def _address(number: str) -> str:
    return "whatsapp:" + number.strip().removeprefix("whatsapp:")


def alert_caregiver(text: str) -> bool:
    """Send a message. False if alerts are off or Twilio refused it; never raises.

    True means that Twilio accepted the message, not that it was delivered or read. Keep medicine
    names and symptoms out of `text`: it can show on a locked phone.
    """
    s = get_settings()
    if not (
        s.twilio_account_sid
        and s.twilio_auth_token
        and s.twilio_whatsapp_from
        and s.caregiver_whatsapp_to
    ):
        return False
    try:
        response = httpx.post(
            f"{API_URL}/Accounts/{s.twilio_account_sid}/Messages.json",
            data={
                "From": _address(s.twilio_whatsapp_from),
                "To": _address(s.caregiver_whatsapp_to),
                "Body": text,
            },
            auth=(s.twilio_account_sid, s.twilio_auth_token),
            timeout=5,  # the older adult may be waiting on the phone
        )
    except httpx.HTTPError as error:
        logger.warning("WhatsApp alert not sent: %s", type(error).__name__)
        return False
    if response.is_error:
        logger.warning("WhatsApp alert refused by Twilio: %s", response.text[:300])
        return False
    return True
