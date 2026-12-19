# Project status

Last updated: 2026-12-19

## Milestone 1: foundation (complete, running on the hosted Supabase project)

- Caregiver sign-in and sign-out with Supabase Auth.
- Older-adult profiles: create and edit.
- Medicine schedules: create, list, pause and resume.
- Appointments: create and list.
- Today dashboard: today's medicines, and appointments in the next 7 days.
- Optional fictional demo data: `backend/scripts/seed_demo.py`.

Checked on the hosted project: pooler connection, tables, Row Level Security, and ownership between three
caregivers. A profile saved through the website also confirms real sign-in. Automated tests use a
temporary Postgres. Still to do: turn off public sign-up in Supabase.

## Milestone 2, step 1: saved reminders and outcomes (complete, on the hosted project)

- One saved reminder per medicine per day, with its outcome, in `reminders`.
- The Today page shows each outcome. The caregiver can record taken, not taken or not sure, and undo it.

## Many people per caregiver (complete, on the hosted project)

- One account can look after several older adults. Each has their own medicines, appointments and reminders.
- The People page shows, for each person, what is not confirmed or reported not taken today, and what is next.

## Milestone 2, step 2: Bolna voice agent (connected, first conversations done)

- Calls send the variables in the agent's prompt. The caregiver starts each call with **Call now**.
- The agent's five tools, incoming-call details and the call-status webhook, under `/tools` and `/webhooks`.
- The website shows answers given by phone, callbacks, call status and requests for help.
- The migration is on the hosted project. In real calls the agent has read a reminder, saved "reported
  taken", and arranged a callback that was dialled on time. The other three tools, automatic retries and
  WhatsApp alerts have only been tested against a stand-in.
- Setup, and what is still missing: [docs/bolna-setup.md](docs/bolna-setup.md).

## Decisions

- **Tools are open only to holders of `BOLNA_TOOL_SECRET`,** and refuse everyone while it is empty. Each
  request then switches to the caregiver who owns the reminder, so Row Level Security still applies.
- **Tools always answer 200 with `ok`,** because the agent may confirm only after `ok: true`.
- **Incoming callers** are checked by phone number and year of birth, with five tries per 15 minutes
  (counted in memory, so per backend process).
- **`uncertain` medicines are not offered again** to an incoming caller, which could lead to a second dose.
- **`stopped` applies to one reminder on one day,** not to the medicine. The caregiver decides the rest.
- **Call status never changes an outcome:** no answer leaves it as it was.
- **Unanswered calls are tried twice more, 5 minutes apart** (busy, no answer or failed). After three
  unanswered calls within 30 minutes Saath stops, so it cannot keep ringing someone.
- **WhatsApp alerts go to one number, set on the server,** so only one caregiver can use a server that has
  them on. They never name a medicine or a symptom, because they can show on a locked phone.
- **Transcripts and recordings are not stored** by Saath.
- **The person is part of every address**, in the website and the API (`/api/recipients/{id}/...`). The
  backend checks that the person belongs to the signed-in caregiver, and answers 404 if not.
- **Two people may share one phone number**, as in a shared home. Incoming calls will have to ask who is
  speaking.
- **Each person has one caregiver account.** Sharing a person between caregivers is not supported.
- **Reminders are saved when the Today page loads**, because nothing else runs yet. Days when nobody opens
  it have no records. The calling worker will reuse `save_reminders` and close that gap.
- **`unconfirmed` is the starting outcome** and stays until somebody reports something.
- **`snoozed` and `stopped` cannot be set by the caregiver:** only the older adult can ask for those.
- **`reported_by`** separates what the caregiver entered from what the older adult said.
- **Appointment reminders are saved when the caregiver calls about one:** how far ahead to call
  automatically is still to be decided.
- **Data access:** the website uses Supabase for sign-in only. All data goes through FastAPI.
- **Identity:** the caregiver ID comes only from the verified access token. Requests containing
  unknown fields, such as `caregiver_id`, are rejected.
- **Ownership is enforced twice:** every query filters by the caregiver, and every transaction switches
  to the `authenticated` role, so Row Level Security also applies.
- **Tokens:** ES256/RS256 through the project's public keys; HS256 only if a legacy secret is set.
- **No public sign-up:** caregivers are added in the Supabase dashboard.
- **Time:** appointments are stored in UTC. Medicine reminders are stored as a local wall-clock time.
  Both are entered and shown in the older adult's timezone, not the caregiver's.
- **No editing or deleting** of medicines and appointments yet, beyond pausing a medicine.
- **No Docker:** it overloads the development laptop, so tests use a Python-packaged Postgres.

## Rules to preserve

- Instructions are copied from an existing prescription. Saath never recommends doses or changes treatment.
- Outcomes must stay distinct: `reported_taken`, `reported_not_taken`, `snoozed`, `uncertain`, `unconfirmed`,
  `stopped`, `acknowledged`.
- An unanswered call does not prove a missed dose. The dashboard says "Time passed", never "Missed".
- Appointment reminders never change the clinic's booking.

## Next milestone

1. One Bolna test call to the caregiver's own phone, with the result saved as an outcome.
2. Automatic calls at reminder times.
3. A WhatsApp number for each caregiver.
