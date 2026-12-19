-- One saved reminder per medicine schedule per day, with what is known about its outcome.

create table public.medicine_reminders (
  id                  uuid primary key default gen_random_uuid(),
  schedule_id         uuid not null references public.medicine_schedules (id) on delete cascade,
  reminder_date       date not null,        -- calendar day in the recipient's timezone
  scheduled_at        timestamptz not null,
  -- 'unconfirmed' means nobody has reported either way. It never means a missed dose.
  outcome             text not null default 'unconfirmed' check (
    outcome in ('reported_taken', 'reported_not_taken', 'snoozed', 'uncertain', 'unconfirmed')
  ),
  reported_by         text check (reported_by in ('caregiver', 'older_adult')),
  outcome_recorded_at timestamptz,
  created_at          timestamptz not null default now(),
  unique (schedule_id, reminder_date),
  -- Every outcome except 'unconfirmed' says who reported it and when.
  check (
    (outcome = 'unconfirmed' and reported_by is null and outcome_recorded_at is null)
    or (outcome <> 'unconfirmed' and reported_by is not null and outcome_recorded_at is not null)
  )
);

revoke all on public.medicine_reminders from anon, authenticated;
grant select, insert on public.medicine_reminders to authenticated;
grant update (scheduled_at, outcome, reported_by, outcome_recorded_at)
  on public.medicine_reminders to authenticated;

alter table public.medicine_reminders enable row level security;

create policy "Caregiver reads own medicine reminders" on public.medicine_reminders
  for select to authenticated using (
    schedule_id in (
      select s.id from public.medicine_schedules s
      join public.care_recipients r on r.id = s.recipient_id
      where r.caregiver_id = (select auth.uid())
    )
  );
create policy "Caregiver creates own medicine reminders" on public.medicine_reminders
  for insert to authenticated with check (
    schedule_id in (
      select s.id from public.medicine_schedules s
      join public.care_recipients r on r.id = s.recipient_id
      where r.caregiver_id = (select auth.uid())
    )
  );
create policy "Caregiver updates own medicine reminders" on public.medicine_reminders
  for update to authenticated
  using (
    schedule_id in (
      select s.id from public.medicine_schedules s
      join public.care_recipients r on r.id = s.recipient_id
      where r.caregiver_id = (select auth.uid())
    )
  )
  with check (
    schedule_id in (
      select s.id from public.medicine_schedules s
      join public.care_recipients r on r.id = s.recipient_id
      where r.caregiver_id = (select auth.uid())
    )
  );
