-- ProfitForge user-scoped virtual accounts for paper-trade simulation.
-- Repository-only migration. Do not apply to production without a separate approval.

create table if not exists public.simulation_accounts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete restrict,
  currency text not null check (currency ~ '^[A-Z]{3,4},
  initial_equity numeric(30, 10) not null check (initial_equity > 0),
  cash_balance numeric(30, 10) not null check (cash_balance >= 0),
  current_equity numeric(30, 10) not null check (current_equity >= 0),
  account_version bigint not null default 1 check (account_version > 0),
  status text not null default 'ACTIVE' check (status in ('ACTIVE', 'SUSPENDED', 'CLOSED')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, currency),
  check (current_equity >= 0)
);

create index if not exists simulation_accounts_user_status_idx
  on public.simulation_accounts(user_id, status, created_at desc);

alter table public.simulation_accounts enable row level security;
revoke all on public.simulation_accounts from public, anon, authenticated, service_role;

create or replace function public.create_simulation_account(
  p_user_id uuid,
  p_currency text,
  p_initial_equity numeric
)
returns table(
  account_id uuid,
  created boolean,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language plpgsql
security definer
set search_path = pg_catalog
as $simulation_account_create$
declare
  v_account public.simulation_accounts%rowtype;
  v_created boolean := false;
begin
  if p_user_id is null
     or p_currency is null
     or p_currency !~ '^[A-Z]{3,4}
     or p_initial_equity is null
     or p_initial_equity::text in ('NaN', 'Infinity', '-Infinity')
     or p_initial_equity <= 0 then
    raise exception 'simulation account parameters are invalid' using errcode = '22023';
  end if;

  insert into public.simulation_accounts(
    user_id, currency, initial_equity, cash_balance, current_equity
  ) values (
    p_user_id, p_currency, p_initial_equity, p_initial_equity, p_initial_equity
  )
  on conflict on constraint simulation_accounts_user_id_currency_key do nothing
  returning * into v_account;

  if found then
    v_created := true;
  else
    select * into v_account
      from public.simulation_accounts a
      where a.user_id = p_user_id and a.currency = p_currency
      for update;
    if not found then
      raise exception 'simulation account conflict could not be resolved' using errcode = '40001';
    end if;
    if v_account.initial_equity <> p_initial_equity then
      raise exception 'simulation account already exists with a different initial equity' using errcode = '23505';
    end if;
  end if;

  return query select
    v_account.id, v_created, v_account.currency, v_account.initial_equity,
    v_account.cash_balance, v_account.current_equity, v_account.account_version,
    v_account.status, v_account.created_at, v_account.updated_at;
end;
$simulation_account_create$;

create or replace function public.get_simulation_accounts(p_user_id uuid)
returns table(
  account_id uuid,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language sql
stable
security definer
set search_path = pg_catalog
as $simulation_account_get$
  select a.id, a.currency, a.initial_equity, a.cash_balance, a.current_equity,
         a.account_version, a.status, a.created_at, a.updated_at
  from public.simulation_accounts a
  where a.user_id = p_user_id
  order by a.created_at asc, a.id asc;
$simulation_account_get$;

grant usage on schema public to execution_persistence_owner;
grant select, insert on public.simulation_accounts to execution_persistence_owner;
alter table public.simulation_accounts owner to execution_persistence_owner;
alter function public.create_simulation_account(uuid,text,numeric) owner to execution_persistence_owner;
alter function public.get_simulation_accounts(uuid) owner to execution_persistence_owner;

revoke all on function public.create_simulation_account(uuid,text,numeric) from public, anon, authenticated;
revoke all on function public.get_simulation_accounts(uuid) from public, anon, authenticated;
grant execute on function public.create_simulation_account(uuid,text,numeric) to service_role;
grant execute on function public.get_simulation_accounts(uuid) to service_role;
),
  initial_equity numeric(30, 10) not null check (initial_equity > 0),
  cash_balance numeric(30, 10) not null check (cash_balance >= 0),
  current_equity numeric(30, 10) not null check (current_equity >= 0),
  account_version bigint not null default 1 check (account_version > 0),
  status text not null default 'ACTIVE' check (status in ('ACTIVE', 'SUSPENDED', 'CLOSED')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, currency),
  check (current_equity >= 0)
);

create index if not exists simulation_accounts_user_status_idx
  on public.simulation_accounts(user_id, status, created_at desc);

alter table public.simulation_accounts enable row level security;
revoke all on public.simulation_accounts from public, anon, authenticated, service_role;

create or replace function public.create_simulation_account(
  p_user_id uuid,
  p_currency text,
  p_initial_equity numeric
)
returns table(
  account_id uuid,
  created boolean,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language plpgsql
security definer
set search_path = pg_catalog
as $simulation_account_create$
declare
  v_account public.simulation_accounts%rowtype;
  v_created boolean := false;
begin
  if p_user_id is null
     or p_currency is null
     or p_currency !~ '^[A-Z]{3}$'
     or p_initial_equity is null
     or p_initial_equity::text in ('NaN', 'Infinity', '-Infinity')
     or p_initial_equity <= 0 then
    raise exception 'simulation account parameters are invalid' using errcode = '22023';
  end if;

  insert into public.simulation_accounts(
    user_id, currency, initial_equity, cash_balance, current_equity
  ) values (
    p_user_id, p_currency, p_initial_equity, p_initial_equity, p_initial_equity
  )
  on conflict on constraint simulation_accounts_user_id_currency_key do nothing
  returning * into v_account;

  if found then
    v_created := true;
  else
    select * into v_account
      from public.simulation_accounts a
      where a.user_id = p_user_id and a.currency = p_currency
      for update;
    if not found then
      raise exception 'simulation account conflict could not be resolved' using errcode = '40001';
    end if;
    if v_account.initial_equity <> p_initial_equity then
      raise exception 'simulation account already exists with a different initial equity' using errcode = '23505';
    end if;
  end if;

  return query select
    v_account.id, v_created, v_account.currency, v_account.initial_equity,
    v_account.cash_balance, v_account.current_equity, v_account.account_version,
    v_account.status, v_account.created_at, v_account.updated_at;
end;
$simulation_account_create$;

create or replace function public.get_simulation_accounts(p_user_id uuid)
returns table(
  account_id uuid,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language sql
stable
security definer
set search_path = pg_catalog
as $simulation_account_get$
  select a.id, a.currency, a.initial_equity, a.cash_balance, a.current_equity,
         a.account_version, a.status, a.created_at, a.updated_at
  from public.simulation_accounts a
  where a.user_id = p_user_id
  order by a.created_at asc, a.id asc;
$simulation_account_get$;

grant usage on schema public to execution_persistence_owner;
grant select, insert on public.simulation_accounts to execution_persistence_owner;
alter table public.simulation_accounts owner to execution_persistence_owner;
alter function public.create_simulation_account(uuid,text,numeric) owner to execution_persistence_owner;
alter function public.get_simulation_accounts(uuid) owner to execution_persistence_owner;

revoke all on function public.create_simulation_account(uuid,text,numeric) from public, anon, authenticated;
revoke all on function public.get_simulation_accounts(uuid) from public, anon, authenticated;
grant execute on function public.create_simulation_account(uuid,text,numeric) to service_role;
grant execute on function public.get_simulation_accounts(uuid) to service_role;

     or p_initial_equity is null
     or p_initial_equity::text in ('NaN', 'Infinity', '-Infinity')
     or p_initial_equity <= 0 then
    raise exception 'simulation account parameters are invalid' using errcode = '22023';
  end if;

  insert into public.simulation_accounts(
    user_id, currency, initial_equity, cash_balance, current_equity
  ) values (
    p_user_id, p_currency, p_initial_equity, p_initial_equity, p_initial_equity
  )
  on conflict on constraint simulation_accounts_user_id_currency_key do nothing
  returning * into v_account;

  if found then
    v_created := true;
  else
    select * into v_account
      from public.simulation_accounts a
      where a.user_id = p_user_id and a.currency = p_currency
      for update;
    if not found then
      raise exception 'simulation account conflict could not be resolved' using errcode = '40001';
    end if;
    if v_account.initial_equity <> p_initial_equity then
      raise exception 'simulation account already exists with a different initial equity' using errcode = '23505';
    end if;
  end if;

  return query select
    v_account.id, v_created, v_account.currency, v_account.initial_equity,
    v_account.cash_balance, v_account.current_equity, v_account.account_version,
    v_account.status, v_account.created_at, v_account.updated_at;
end;
$simulation_account_create$;

create or replace function public.get_simulation_accounts(p_user_id uuid)
returns table(
  account_id uuid,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language sql
stable
security definer
set search_path = pg_catalog
as $simulation_account_get$
  select a.id, a.currency, a.initial_equity, a.cash_balance, a.current_equity,
         a.account_version, a.status, a.created_at, a.updated_at
  from public.simulation_accounts a
  where a.user_id = p_user_id
  order by a.created_at asc, a.id asc;
$simulation_account_get$;

grant usage on schema public to execution_persistence_owner;
grant select, insert on public.simulation_accounts to execution_persistence_owner;
alter table public.simulation_accounts owner to execution_persistence_owner;
alter function public.create_simulation_account(uuid,text,numeric) owner to execution_persistence_owner;
alter function public.get_simulation_accounts(uuid) owner to execution_persistence_owner;

revoke all on function public.create_simulation_account(uuid,text,numeric) from public, anon, authenticated;
revoke all on function public.get_simulation_accounts(uuid) from public, anon, authenticated;
grant execute on function public.create_simulation_account(uuid,text,numeric) to service_role;
grant execute on function public.get_simulation_accounts(uuid) to service_role;
),
  initial_equity numeric(30, 10) not null check (initial_equity > 0),
  cash_balance numeric(30, 10) not null check (cash_balance >= 0),
  current_equity numeric(30, 10) not null check (current_equity >= 0),
  account_version bigint not null default 1 check (account_version > 0),
  status text not null default 'ACTIVE' check (status in ('ACTIVE', 'SUSPENDED', 'CLOSED')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, currency),
  check (current_equity >= 0)
);

create index if not exists simulation_accounts_user_status_idx
  on public.simulation_accounts(user_id, status, created_at desc);

alter table public.simulation_accounts enable row level security;
revoke all on public.simulation_accounts from public, anon, authenticated, service_role;

create or replace function public.create_simulation_account(
  p_user_id uuid,
  p_currency text,
  p_initial_equity numeric
)
returns table(
  account_id uuid,
  created boolean,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language plpgsql
security definer
set search_path = pg_catalog
as $simulation_account_create$
declare
  v_account public.simulation_accounts%rowtype;
  v_created boolean := false;
begin
  if p_user_id is null
     or p_currency is null
     or p_currency !~ '^[A-Z]{3}$'
     or p_initial_equity is null
     or p_initial_equity::text in ('NaN', 'Infinity', '-Infinity')
     or p_initial_equity <= 0 then
    raise exception 'simulation account parameters are invalid' using errcode = '22023';
  end if;

  insert into public.simulation_accounts(
    user_id, currency, initial_equity, cash_balance, current_equity
  ) values (
    p_user_id, p_currency, p_initial_equity, p_initial_equity, p_initial_equity
  )
  on conflict on constraint simulation_accounts_user_id_currency_key do nothing
  returning * into v_account;

  if found then
    v_created := true;
  else
    select * into v_account
      from public.simulation_accounts a
      where a.user_id = p_user_id and a.currency = p_currency
      for update;
    if not found then
      raise exception 'simulation account conflict could not be resolved' using errcode = '40001';
    end if;
    if v_account.initial_equity <> p_initial_equity then
      raise exception 'simulation account already exists with a different initial equity' using errcode = '23505';
    end if;
  end if;

  return query select
    v_account.id, v_created, v_account.currency, v_account.initial_equity,
    v_account.cash_balance, v_account.current_equity, v_account.account_version,
    v_account.status, v_account.created_at, v_account.updated_at;
end;
$simulation_account_create$;

create or replace function public.get_simulation_accounts(p_user_id uuid)
returns table(
  account_id uuid,
  currency text,
  initial_equity numeric,
  cash_balance numeric,
  current_equity numeric,
  account_version bigint,
  status text,
  created_at timestamptz,
  updated_at timestamptz
)
language sql
stable
security definer
set search_path = pg_catalog
as $simulation_account_get$
  select a.id, a.currency, a.initial_equity, a.cash_balance, a.current_equity,
         a.account_version, a.status, a.created_at, a.updated_at
  from public.simulation_accounts a
  where a.user_id = p_user_id
  order by a.created_at asc, a.id asc;
$simulation_account_get$;

grant usage on schema public to execution_persistence_owner;
grant select, insert on public.simulation_accounts to execution_persistence_owner;
alter table public.simulation_accounts owner to execution_persistence_owner;
alter function public.create_simulation_account(uuid,text,numeric) owner to execution_persistence_owner;
alter function public.get_simulation_accounts(uuid) owner to execution_persistence_owner;

revoke all on function public.create_simulation_account(uuid,text,numeric) from public, anon, authenticated;
revoke all on function public.get_simulation_accounts(uuid) from public, anon, authenticated;
grant execute on function public.create_simulation_account(uuid,text,numeric) to service_role;
grant execute on function public.get_simulation_accounts(uuid) to service_role;
