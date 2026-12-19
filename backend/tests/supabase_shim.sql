-- The parts of a hosted Supabase database that Saath's migrations rely on.
-- Test use only: never run this against a Supabase project.
create role anon nologin;
create role authenticated nologin;

create schema auth;
create table auth.users (id uuid primary key, email text);
create function auth.uid() returns uuid language sql stable as $$
  select (nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'sub')::uuid
$$;

grant usage on schema public, auth to anon, authenticated;
grant execute on function auth.uid() to anon, authenticated;

-- Supabase grants new public tables to API roles by default; the migration must undo this.
alter default privileges in schema public grant all on tables to anon, authenticated;
