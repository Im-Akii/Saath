# Connect the Bolna agent

Do this on the agent **Saath - Live**. Leave "Saath - Care Reminder Test" alone.

Placing calls, `schedule_callback`, `record_reminder_response` and the status webhook work with the real
Bolna service. The other three tools have only been tested against a stand-in. Points marked **check** are not settled by Bolna's documentation, so confirm them on the first call.

## 1. Update the database

Run `supabase/migrations/20261219030000_voice_agent.sql` once in the Supabase SQL Editor.

## 2. Fill in `backend/.env`

| Setting | Value |
| --- | --- |
| `BOLNA_API_KEY` | Bolna: **Developers > API Keys** |
| `BOLNA_AGENT_ID` | Bolna: **Copy Agent ID** on "Saath - Live" |
| `BOLNA_TOOL_SECRET` | A long random value you create, see below |

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Restart the backend afterwards. These values belong only in `backend/.env` and in Bolna.

## 3. Give Bolna an address it can reach

Bolna cannot reach `localhost`. Deploy the backend, or run a tunnel to port 8000 while testing.
Below, replace `https://YOUR-ADDRESS` with that address and `YOUR-TOOL-SECRET` with the secret.

## 4. Add the five tools

On the agent's **Tools** tab, under **Add a Custom Tool > Custom Function**, choose **Write manually**. Replace
the sample with one block below and submit it. Repeat for all five, then choose **Save agent**.

```json
{
  "name": "get_pending_reminders",
  "description": "Incoming calls only. Use after the caller has said their year of birth, to verify them and get their reminders that are still open. Use the reminder_id values it returns in other tools.",
  "pre_call_message": "One moment, please.",
  "parameters": {
    "type": "object",
    "properties": {
      "caller_phone": { "type": "string", "description": "The caller's phone number from the call context. Never ask for it." },
      "verification_value": { "type": "string", "description": "The caller's year of birth as four digits, for example 1950" }
    },
    "required": ["caller_phone", "verification_value"]
  },
  "key": "custom_task",
  "value": {
    "method": "POST",
    "param": { "caller_phone": "%(caller_phone)s", "verification_value": "%(verification_value)s" },
    "url": "https://YOUR-ADDRESS/tools/get_pending_reminders",
    "api_token": "Bearer YOUR-TOOL-SECRET",
    "headers": { "Content-Type": "application/json" }
  }
}
```

```json
{
  "name": "get_appointment_details",
  "description": "Incoming calls only. Use after the caller has said their year of birth, when they ask about a test or an appointment.",
  "pre_call_message": "One moment, please.",
  "parameters": {
    "type": "object",
    "properties": {
      "caller_phone": { "type": "string", "description": "The caller's phone number from the call context. Never ask for it." },
      "verification_value": { "type": "string", "description": "The caller's year of birth as four digits, for example 1950" }
    },
    "required": ["caller_phone", "verification_value"]
  },
  "key": "custom_task",
  "value": {
    "method": "POST",
    "param": { "caller_phone": "%(caller_phone)s", "verification_value": "%(verification_value)s" },
    "url": "https://YOUR-ADDRESS/tools/get_appointment_details",
    "api_token": "Bearer YOUR-TOOL-SECRET",
    "headers": { "Content-Type": "application/json" }
  }
}
```

```json
{
  "name": "record_reminder_response",
  "description": "Save what the person said about a reminder. Use once per decision. Confirm it to them only if the reply has ok: true.",
  "pre_call_message": "Let me note that.",
  "parameters": {
    "type": "object",
    "properties": {
      "reminder_id": { "type": "string", "description": "The reminder ID from the call context, or from get_pending_reminders on an incoming call. Never ask for it." },
      "outcome": { "type": "string", "description": "Exactly one of: reported_taken, reported_not_taken, uncertain, stopped, acknowledged. Use acknowledged only for appointments, and the two reported values only for medicines." },
      "notes": { "type": "string", "description": "A few words on what they said. Use an empty string if there is nothing to add. Never ask for it." },
      "idempotency_key": { "type": "string", "description": "The call ID from the call context. Never ask for it." }
    },
    "required": ["reminder_id", "outcome", "notes", "idempotency_key"]
  },
  "key": "custom_task",
  "value": {
    "method": "POST",
    "param": { "reminder_id": "%(reminder_id)s", "outcome": "%(outcome)s", "notes": "%(notes)s", "idempotency_key": "%(idempotency_key)s" },
    "url": "https://YOUR-ADDRESS/tools/record_reminder_response",
    "api_token": "Bearer YOUR-TOOL-SECRET",
    "headers": { "Content-Type": "application/json" }
  }
}
```

```json
{
  "name": "schedule_callback",
  "description": "Arrange to phone the person again about a reminder. Use once per decision. Promise the call only if the reply has ok: true.",
  "pre_call_message": "Let me arrange that.",
  "parameters": {
    "type": "object",
    "properties": {
      "reminder_id": { "type": "string", "description": "The reminder ID from the call context, or from get_pending_reminders on an incoming call. Never ask for it." },
      "delay_minutes": { "type": "integer", "description": "Minutes from now, 1 to 720" },
      "reason": { "type": "string", "description": "A few words on why, or an empty string. Never ask for it." }
    },
    "required": ["reminder_id", "delay_minutes", "reason"]
  },
  "key": "custom_task",
  "value": {
    "method": "POST",
    "param": { "reminder_id": "%(reminder_id)s", "delay_minutes": "%(delay_minutes)i", "reason": "%(reason)s" },
    "url": "https://YOUR-ADDRESS/tools/schedule_callback",
    "api_token": "Bearer YOUR-TOOL-SECRET",
    "headers": { "Content-Type": "application/json" }
  }
}
```

```json
{
  "name": "request_caregiver_followup",
  "description": "Save a request for the caregiver's help. Use when the person feels unwell, is unsure and wants help, or asks for their caregiver.",
  "pre_call_message": "Let me pass that on.",
  "parameters": {
    "type": "object",
    "properties": {
      "reminder_id": { "type": "string", "description": "The reminder ID from the call context, or from get_pending_reminders on an incoming call. Never ask for it." },
      "reason": { "type": "string", "description": "One short sentence on what they need" },
      "urgency": { "type": "string", "description": "urgent if they feel unwell, are in pain or sound distressed. Otherwise normal." }
    },
    "required": ["reminder_id", "reason", "urgency"]
  },
  "key": "custom_task",
  "value": {
    "method": "POST",
    "param": { "reminder_id": "%(reminder_id)s", "reason": "%(reason)s", "urgency": "%(urgency)s" },
    "url": "https://YOUR-ADDRESS/tools/request_caregiver_followup",
    "api_token": "Bearer YOUR-TOOL-SECRET",
    "headers": { "Content-Type": "application/json" }
  }
}
```

## 5. Change the prompt in two places

Add these lines to **Current Call Context**, so the tools get the right values:

```text
- Caller's phone number: {{from_number}} | Call ID: {{execution_id}}
```

**Check** that Bolna fills in `{{execution_id}}`. If it does not, Saath ignores the key and still saves
the answer.

Replace the second line of **Requests Help / Feels Unwell**. Saath knows whether a WhatsApp message was
sent, but never whether it was read, so "has been notified" could be untrue:

```text
- Only after ok: true: if caregiver_was_messaged is true, say that a message has been sent to {{caregiver_name}}. Otherwise say that the request is saved for {{caregiver_name}} to see. Never say that they have read it. If it feels urgent, ask them to phone {{caregiver_name}}, someone nearby or a doctor now.
```

## 6. Call status and incoming calls

- **Extractions tab > Webhook Configuration > Webhook URL:** `https://YOUR-ADDRESS/webhooks/bolna`. Turn on
  **Add headers** and add `Authorization` with the value `Bearer YOUR-TOOL-SECRET`. Leave **Trigger on
  statuses** on all statuses. Choose **Send test**, then **Save agent**.
- **Calling tab > Inbound Calling > Internal API:** `https://YOUR-ADDRESS/tools/inbound_context`, with
  `YOUR-TOOL-SECRET` as the bearer token. It supplies the name and greeting, and no health details.

## 7. First call

1. On the website, set the profile's phone to a phone you are holding, and add what they call you and
   their year of birth. A trial Bolna account can phone only numbers verified in Bolna.
2. Open **Today** and press **Call now** on a medicine whose time has passed.
3. Say you have taken it. The page should show "Reported taken" within a minute.
4. Call again for another medicine and ask for a callback in 5 minutes. **Check** that it arrives on time:
   Bolna documents a 2-minute minimum and 10-minute rounding for batches, and nothing for single calls.
   A 5-minute callback was dialled on time.

## WhatsApp alerts (optional)

Fill in the four settings at the end of `backend/.env.example` and restart the backend. With Twilio's
WhatsApp Sandbox, the caregiver's phone must first send the join message that Twilio shows.

The caregiver gets a message when nobody answers after the last try, when help is requested, and when the
person asks not to be called again. Messages leave out medicine names and symptoms. Twilio accepting a
message does not prove delivery: if none arrives, look in Twilio under **Monitor > Logs > Messaging**.

## What Saath sends with a call

Every variable in the prompt, always: `call_direction`, `reminder_type`, `reminder_id`, `greeting`,
`adult_name`, `caregiver_name`, `preferred_language`, `scheduled_time`, `medicine_name`, `medicine_cue`,
`instructions`, `appointment_title`, `appointment_time`, `appointment_location` and
`appointment_instructions`. Those that do not apply are empty.

`call_execution_id` is the exception. Bolna creates that ID only after it accepts the call, so it cannot be
sent with it. The prompt does not use it, and `{{execution_id}}` is Bolna's own name for it.

## Not built yet

- Calls that start by themselves at reminder times.
- A WhatsApp number for each caregiver: all alerts go to the one number in `backend/.env`.
- A help request on an incoming call when the person has no open reminder: the tool needs a `reminder_id`.
