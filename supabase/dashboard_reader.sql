-- Read-only database role for the private Streamlit dashboard.
-- Replace the password placeholder with a unique, strong alphanumeric password before running.
-- Do not reuse the Supabase postgres password or commit a filled-in copy of this file.

begin;

do $role$
begin
  if not exists (select 1 from pg_roles where rolname = 'ltb_dashboard_reader') then
    create role ltb_dashboard_reader with
      login password 'REPLACE_WITH_A_UNIQUE_RANDOM_PASSWORD'
      nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls;
  end if;
end
$role$;

alter role ltb_dashboard_reader
  with login nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls;
grant connect on database postgres to ltb_dashboard_reader;
grant usage on schema public to ltb_dashboard_reader;
grant select on table
  public.positions,
  public.trades,
  public.strategy_signals,
  public.system_events,
  public.risk_events
to ltb_dashboard_reader;

drop policy if exists ltb_dashboard_reader_select on public.positions;
create policy ltb_dashboard_reader_select on public.positions
  for select to ltb_dashboard_reader using (true);
drop policy if exists ltb_dashboard_reader_select on public.trades;
create policy ltb_dashboard_reader_select on public.trades
  for select to ltb_dashboard_reader using (true);
drop policy if exists ltb_dashboard_reader_select on public.strategy_signals;
create policy ltb_dashboard_reader_select on public.strategy_signals
  for select to ltb_dashboard_reader using (true);
drop policy if exists ltb_dashboard_reader_select on public.system_events;
create policy ltb_dashboard_reader_select on public.system_events
  for select to ltb_dashboard_reader using (true);
drop policy if exists ltb_dashboard_reader_select on public.risk_events;
create policy ltb_dashboard_reader_select on public.risk_events
  for select to ltb_dashboard_reader using (true);

commit;
