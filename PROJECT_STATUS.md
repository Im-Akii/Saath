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

- One saved reminder per medicine per day, with its outcome, in `medicine_reminders`.
- The Today page shows each outcome. The caregiver can record taken, not taken or not sure, and undo it.

## Many people per caregiver (complete, on the hosted project)

- One account can look after several older adults. Each has their own medicines, appointments and reminders.
- The People page shows, for each person, what is not confirmed or reported not taken today, and what is next.

## Decisions

- **The person is part of every address**, in the website and the API (`/api/recipients/{id}/...`). The
  backend checks that the person belongs to the signed-in caregiver, and answers 404 if not.
- **Two people may share one phone number**, as in a shared home. Incoming calls will have to ask who is
  speaking.
- **Each person has one caregiver account.** Sharing a person between caregivers is not supported.
- **Reminders are saved when the Today page loads**, because nothing else runs yet. Days when nobody opens
  it have no records. The calling worker will reuse `save_reminders` and close that gap.
- **`unconfirmed` is the starting outcome** and stays until somebody reports something.
- **`snoozed` cannot be set by the caregiver:** only the older adult can ask for a callback, by phone.
- **`reported_by`** separates what the caregiver entered from what the older adult said.
- **Appointment reminders are not saved yet:** how far ahead to call is still to be decided.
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
- Outcomes must stay distinct: `reported_taken`, `reported_not_taken`, `snoozed`, `uncertain`, `unconfirmed`.
- An unanswered call does not prove a missed dose. The dashboard says "Time passed", never "Missed".
- Appointment reminders never change the clinic's booking.

## Next milestone

1. One Bolna test call to the caregiver's own phone, with the result saved as an outcome.
2. Automatic calls at reminder times, then snoozes and incoming calls.
