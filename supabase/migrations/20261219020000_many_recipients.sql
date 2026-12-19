-- One caregiver can look after several older adults. Row Level Security already checks the
-- caregiver on every row, so only the one-profile limit has to go.

alter table public.care_recipients drop constraint care_recipients_caregiver_id_key;
create index care_recipients_caregiver_idx on public.care_recipients (caregiver_id);
