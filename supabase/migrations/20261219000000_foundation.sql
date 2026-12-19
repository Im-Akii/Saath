-- Saath foundation: one care recipient per caregiver, medicine schedules, appointments.
-- Every table is protected by Row Level Security keyed on the signed-in caregiver.

create table public.care_recipients (
  id           uuid primary key default gen_random_uuid(),
  -- unique: this milestone supports one older-adult profile per caregiver.
  caregiver_id uuid not null unique default auth.uid() references auth.users (id) on delete cascade,
  name         text not null check (char_length(btrim(name)) between 1 and 120),
  phone        text not null check (phone ~ '^\+[1-9][0-9]{7,14}$'), -- E.164
  language     text not null check (language ~ '^[a-z]{2,3}$'),
  timezone     text not null default 'Asia/Kolkata',
  created_at   timestamptz not null default now()
);

create table public.medicine_schedules (
  id            uuid primary key default gen_random_uuid(),
  recipient_id  uuid not null references public.care_recipients (id) on delete cascade,
  medicine_name text not null check (char_length(btrim(medicine_name)) between 1 and 200),
  instructions  text not null check (char_length(btrim(instructions)) between 1 and 1000),
  reminder_time time not null, -- wall-clock time in the recipient's timezone
  start_date    date not null,
  end_date      date,          -- inclusive; null = ongoing
  is_active     boolean not null default true,
  created_at    timestamptz not null default now(),
  check (end_date is null or end_date >= start_date)
);
comment on column public.medicine_schedules.instructions is
  'Copied by the caregiver from an existing prescription. Never generated or altered by Saath.';

create table public.appointments (
  id                       uuid primary key default gen_random_uuid(),
  recipient_id             uuid not null references public.care_recipients (id) on delete cascade,
  title                    text not null check (char_length(btrim(title)) between 1 and 200),
  scheduled_at             timestamptz not null,
  location                 text not null check (char_length(btrim(location)) between 1 and 300),
  preparation_instructions text check (char_length(preparation_instructions) <= 1000),
  created_at               timestamptz not null default now()
);
comment on table public.appointments is
  'Reminder records only. Changing a row never changes the booking held by the clinic.';

create index medicine_schedules_recipient_idx on public.medicine_schedules (recipient_id);
create index appointments_recipient_time_idx on public.appointments (recipient_id, scheduled_at);

-- Privileges: only signed-in users, and only the operations this milestone uses.
revoke all on public.care_recipients, public.medicine_schedules, public.appointments
  from anon, authenticated;

grant select, insert on public.care_recipients, public.medicine_schedules, public.appointments
  to authenticated;
grant update (name, phone, language, timezone) on public.care_recipients to authenticated;
grant update (is_active) on public.medicine_schedules to authenticated;

-- Row Level Security
alter table public.care_recipients enable row level security;
alter table public.medicine_schedules enable row level security;
alter table public.appointments enable row level security;

create policy "Caregiver reads own recipient" on public.care_recipients
  for select to authenticated using (caregiver_id = (select auth.uid()));
create policy "Caregiver creates own recipient" on public.care_recipients
  for insert to authenticated with check (caregiver_id = (select auth.uid()));
create policy "Caregiver updates own recipient" on public.care_recipients
  for update to authenticated
  using (caregiver_id = (select auth.uid()))
  with check (caregiver_id = (select auth.uid()));

create policy "Caregiver reads own medicine schedules" on public.medicine_schedules
  for select to authenticated using (
    recipient_id in (select id from public.care_recipients where caregiver_id = (select auth.uid()))
  );
create policy "Caregiver creates own medicine schedules" on public.medicine_schedules
  for insert to authenticated with check (
    recipient_id in (select id from public.care_recipients where caregiver_id = (select auth.uid()))
  );
create policy "Caregiver updates own medicine schedules" on public.medicine_schedules
  for update to authenticated
  using (
    recipient_id in (select id from public.care_recipients where caregiver_id = (select auth.uid()))
  )
  with check (
    recipient_id in (select id from public.care_recipients where caregiver_id = (select auth.uid()))
  );

create policy "Caregiver reads own appointments" on public.appointments
  for select to authenticated using (
    recipient_id in (select id from public.care_recipients where caregiver_id = (select auth.uid()))
  );
create policy "Caregiver creates own appointments" on public.appointments
  for insert to authenticated with check (
    recipient_id in (select id from public.care_recipients where caregiver_id = (select auth.uid()))
  );
