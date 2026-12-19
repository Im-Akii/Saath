-- What the Bolna voice agent needs: extra details, reminders for appointments, callbacks,
-- a record of calls and answers, and requests for caregiver help.

alter table public.care_recipients
  -- What the older adult calls the caregiver, spoken in calls.
  add column caregiver_name text check (char_length(btrim(caregiver_name)) between 1 and 120),
  -- Checked before health details are shared on an incoming call.
  add column birth_year smallint check (birth_year between 1900 and 2100);
grant update (caregiver_name, birth_year) on public.care_recipients to authenticated;

alter table public.medicine_schedules
  add column medicine_cue text check (char_length(medicine_cue) <= 200); -- e.g. small white tablet

-- Reminders now cover medicines and appointments.
alter table public.medicine_reminders rename to reminders;
alter table public.reminders
  alter column schedule_id drop not null,
  add column appointment_id uuid references public.appointments (id) on delete cascade,
  add column callback_at timestamptz,
  add unique (appointment_id, reminder_date),
  add check (num_nonnulls(schedule_id, appointment_id) = 1),
  drop constraint medicine_reminders_outcome_check,
  add constraint reminders_outcome_check check (
    outcome in ('unconfirmed', 'snoozed', 'uncertain', 'stopped')
    or (schedule_id is not null and outcome in ('reported_taken', 'reported_not_taken'))
    or (appointment_id is not null and outcome = 'acknowledged')
  ),
  add constraint reminders_callback_check check ((outcome = 'snoozed') = (callback_at is not null));
grant update (callback_at) on public.reminders to authenticated;

-- The inner tables have their own Row Level Security, so these subqueries return only rows that
-- belong to the signed-in caregiver.
drop policy "Caregiver reads own medicine reminders" on public.reminders;
drop policy "Caregiver creates own medicine reminders" on public.reminders;
drop policy "Caregiver updates own medicine reminders" on public.reminders;
create policy "Caregiver manages own reminders" on public.reminders
  for all to authenticated
  using (
    schedule_id in (select id from public.medicine_schedules)
    or appointment_id in (select id from public.appointments)
  )
  with check (
    schedule_id in (select id from public.medicine_schedules)
    or appointment_id in (select id from public.appointments)
  );

-- Every answer the older adult gave, including ones later replaced.
create table public.reminder_responses (
  id              uuid primary key default gen_random_uuid(),
  reminder_id     uuid not null references public.reminders (id) on delete cascade,
  outcome         text not null,
  notes           text check (char_length(notes) <= 1000),
  idempotency_key text check (char_length(idempotency_key) <= 200),
  created_at      timestamptz not null default now(),
  unique (reminder_id, idempotency_key, outcome)
);

create table public.reminder_calls (
  id            uuid primary key default gen_random_uuid(),
  reminder_id   uuid not null references public.reminders (id) on delete cascade,
  execution_id  uuid not null unique, -- Bolna's ID for the call
  is_callback   boolean not null,
  scheduled_for timestamptz not null,
  status        text not null default 'queued', -- as reported by Bolna; says nothing about the dose
  created_at    timestamptz not null default now()
);
create index reminder_calls_reminder_idx on public.reminder_calls (reminder_id, scheduled_for);

create table public.followup_requests (
  id           uuid primary key default gen_random_uuid(),
  recipient_id uuid not null references public.care_recipients (id) on delete cascade,
  reminder_id  uuid references public.reminders (id) on delete set null,
  reason       text not null check (char_length(btrim(reason)) between 1 and 1000),
  urgency      text not null check (urgency in ('normal', 'urgent')),
  created_at   timestamptz not null default now(),
  handled_at   timestamptz
);
create index followup_requests_open_idx on public.followup_requests (recipient_id)
  where handled_at is null;

revoke all on public.reminder_responses, public.reminder_calls, public.followup_requests
  from anon, authenticated;
grant select, insert on public.reminder_responses, public.reminder_calls, public.followup_requests
  to authenticated;
grant update (status) on public.reminder_calls to authenticated;
grant update (handled_at) on public.followup_requests to authenticated;

alter table public.reminder_responses enable row level security;
alter table public.reminder_calls enable row level security;
alter table public.followup_requests enable row level security;

create policy "Caregiver manages own reminder responses" on public.reminder_responses
  for all to authenticated
  using (reminder_id in (select id from public.reminders))
  with check (reminder_id in (select id from public.reminders));
create policy "Caregiver manages own reminder calls" on public.reminder_calls
  for all to authenticated
  using (reminder_id in (select id from public.reminders))
  with check (reminder_id in (select id from public.reminders));
create policy "Caregiver manages own followup requests" on public.followup_requests
  for all to authenticated
  using (recipient_id in (select id from public.care_recipients))
  with check (recipient_id in (select id from public.care_recipients));
