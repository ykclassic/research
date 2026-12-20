-- Durable ProfitForge paper-trade lifecycle v1.
-- Repository-only. Apply only to a disposable database during CI until separately approved.
-- No broker integration or live execution is introduced.

create table if not exists public.simulation_trades (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete restrict,
  account_id uuid not null references public.simulation_accounts(id) on delete restrict,
  idempotency_key text not null check (char_length(idempotency_key) between 16 and 128),
  symbol text not null check (char_length(symbol) between 3 and 32),
  side text not null check (side in ('LONG', 'SHORT')),
  quantity numeric(30, 10) not null check (quantity > 0),
  entry_price numeric(30, 10) not null check (entry_price > 0),
  stop_loss numeric(30, 10) not null check (stop_loss > 0),
  take_profit numeric(30, 10) not null check (take_profit > 0),
  status text not null default 'OPEN' check (status in ('OPEN', 'CLOSED')),
  exit_price numeric(30, 10),
  realized_pnl numeric(30, 10),
  quote_source text not null check (char_length(quote_source) between 1 and 100),
  quote_observed_at timestamptz not null,
  pricing_model text not null check (pricing_model = 'provider_reference_no_fee_v1'),
  opened_at timestamptz not null default now(),
  closed_at timestamptz,
  close_reason text check (close_reason in ('MANUAL', 'STOP_LOSS', 'TAKE_PROFIT')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, idempotency_key),
  check (
    (side = 'LONG' and stop_loss < entry_price and take_profit > entry_price)
    or (side = 'SHORT' and take_profit < entry_price and stop_loss > entry_price)
  ),
  check (
    (status = 'OPEN' and exit_price is null and realized_pnl is null and closed_at is null)
    or (status = 'CLOSED' and exit_price > 0 and realized_pnl is not null and closed_at is not null)
  )
);

create index if not exists simulation_trades_owner_status_idx
  on public.simulation_trades(user_id, account_id, status, opened_at desc);

create table if not exists public.simulation_trade_events (
  event_seq bigint generated always as identity primary key,
  trade_id uuid not null references public.simulation_trades(id) on delete restrict,
  user_id uuid not null references auth.users(id) on delete restrict,
  event_type text not null check (event_type in ('TRADE_OPENED', 'TRADE_CLOSED')),
  event_data jsonb not null default '{}'::jsonb check (jsonb_typeof(event_data) = 'object'),
  occurred_at timestamptz not null default now()
);

create index if not exists simulation_trade_events_trade_seq_idx
  on public.simulation_trade_events(trade_id, event_seq);

create or replace function public.reject_simulation_trade_event_mutation()
returns trigger
language plpgsql
security definer
set search_path = pg_catalog
as $reject_simulation_trade_event_mutation$
begin
  raise exception 'simulation trade events are append-only' using errcode = '55000';
end;
$reject_simulation_trade_event_mutation$;

create trigger simulation_trade_events_append_only
before update or delete on public.simulation_trade_events
for each row execute function public.reject_simulation_trade_event_mutation();

alter table public.simulation_trades enable row level security;
alter table public.simulation_trade_events enable row level security;
revoke all on public.simulation_trades, public.simulation_trade_events
  from public, anon, authenticated, service_role;

create or replace function public.open_simulation_trade(
  p_user_id uuid,
  p_account_id uuid,
  p_idempotency_key text,
  p_symbol text,
  p_quote_currency text,
  p_side text,
  p_quantity numeric,
  p_entry_price numeric,
  p_expected_entry_price numeric,
  p_stop_loss numeric,
  p_take_profit numeric,
  p_quote_source text,
  p_quote_observed_at timestamptz,
  p_pricing_model text
)
returns table (
  trade_id uuid,
  created boolean,
  account_id uuid,
  symbol text,
  side text,
  quantity numeric,
  entry_price numeric,
  stop_loss numeric,
  take_profit numeric,
  status text,
  quote_source text,
  quote_observed_at timestamptz,
  pricing_model text,
  opened_at timestamptz
)
language plpgsql
security definer
set search_path = pg_catalog
as $open_simulation_trade$
declare
  v_account public.simulation_accounts%rowtype;
  v_trade public.simulation_trades%rowtype;
  v_created boolean := false;
  v_risk_per_unit numeric;
  v_reward_per_unit numeric;
begin
  if p_user_id is null or p_account_id is null
     or p_idempotency_key is null or char_length(p_idempotency_key) not between 16 and 128
     or p_symbol is null or char_length(p_symbol) not between 3 and 32
     or p_quote_currency is null or p_quote_currency !~ '^[A-Z]{3,4} or p_side not in ('LONG', 'SHORT')
     or p_quantity is null or p_quantity::text in ('NaN', 'Infinity', '-Infinity') or p_quantity <= 0
     or p_entry_price is null or p_entry_price::text in ('NaN', 'Infinity', '-Infinity') or p_entry_price <= 0
     or p_expected_entry_price is null or p_expected_entry_price::text in ('NaN', 'Infinity', '-Infinity') or p_expected_entry_price <= 0
     or p_stop_loss is null or p_stop_loss::text in ('NaN', 'Infinity', '-Infinity') or p_stop_loss <= 0
     or p_take_profit is null or p_take_profit::text in ('NaN', 'Infinity', '-Infinity') or p_take_profit <= 0
     or p_quote_source is null or char_length(p_quote_source) not between 1 and 100
     or p_quote_observed_at is null
     or p_quote_observed_at < now() - interval '15 seconds'
     or p_quote_observed_at > now() + interval '2 seconds'
     or p_pricing_model is distinct from 'provider_reference_no_fee_v1' then
    raise exception 'simulation trade parameters are invalid or market data is stale'
      using errcode = '22023';
  end if;

  -- Resolve an idempotent replay before applying mutable account limits.
  select * into v_trade
    from public.simulation_trades t
    where t.user_id = p_user_id and t.idempotency_key = p_idempotency_key
    for update;
  if found then
    if v_trade.account_id <> p_account_id
       or v_trade.symbol <> p_symbol
       or v_trade.side <> p_side
       or v_trade.quantity <> p_quantity
       or v_trade.stop_loss <> p_stop_loss
       or v_trade.take_profit <> p_take_profit then
      raise exception 'idempotency key conflicts with a different simulation trade' using errcode = '23505';
    end if;
    return query select
      v_trade.id, false, v_trade.account_id, v_trade.symbol, v_trade.side,
      v_trade.quantity, v_trade.entry_price, v_trade.stop_loss, v_trade.take_profit,
      v_trade.status, v_trade.quote_source, v_trade.quote_observed_at,
      v_trade.pricing_model, v_trade.opened_at;
    return;
  end if;

  if abs((p_entry_price - p_expected_entry_price) / p_expected_entry_price) > 0.0005 then
    raise exception 'provider price moved more than 0.05 percent from the reviewed price'
      using errcode = '22023';
  end if;

  if p_side = 'LONG' then
    if not (p_stop_loss < p_entry_price and p_take_profit > p_entry_price) then
      raise exception 'long stop and target are invalid' using errcode = '22023';
    end if;
    v_risk_per_unit := p_entry_price - p_stop_loss;
    v_reward_per_unit := p_take_profit - p_entry_price;
  else
    if not (p_take_profit < p_entry_price and p_stop_loss > p_entry_price) then
      raise exception 'short stop and target are invalid' using errcode = '22023';
    end if;
    v_risk_per_unit := p_stop_loss - p_entry_price;
    v_reward_per_unit := p_entry_price - p_take_profit;
  end if;

  if v_risk_per_unit <= 0 or v_reward_per_unit / v_risk_per_unit < 2 then
    raise exception 'simulation trade does not meet minimum reward-to-risk' using errcode = '22023';
  end if;

  select * into v_account
    from public.simulation_accounts a
    where a.id = p_account_id and a.user_id = p_user_id
    for update;

  if not found or v_account.status <> 'ACTIVE' then
    raise exception 'simulation account is unavailable' using errcode = '42501';
  end if;

  -- The API derives quote currency from the canonical symbol mapping.
  -- The v1 ledger does not perform FX or stablecoin conversion.
  if v_account.currency <> p_quote_currency then
    raise exception 'simulation account currency must match the instrument quote currency'
      using errcode = '22023';
  end if;

  if v_risk_per_unit * p_quantity > v_account.current_equity * 0.0075 then
    raise exception 'simulation trade exceeds the 0.75 percent per-trade risk limit' using errcode = '22023';
  end if;

  if coalesce((
       select sum(abs(t.entry_price - t.stop_loss) * t.quantity)
       from public.simulation_trades t
       where t.user_id = p_user_id
         and t.account_id = p_account_id
         and t.status = 'OPEN'
     ), 0) + (v_risk_per_unit * p_quantity) > v_account.current_equity * 0.02 then
    raise exception 'aggregate open simulation risk exceeds the 2 percent account limit' using errcode = '22023';
  end if;

  if (select count(*) from public.simulation_trades t
      where t.user_id = p_user_id and t.account_id = p_account_id and t.status = 'OPEN') >= 5 then
    raise exception 'simulation account has reached the five open trade limit' using errcode = '22023';
  end if;

  insert into public.simulation_trades(
    user_id, account_id, idempotency_key, symbol, side, quantity,
    entry_price, stop_loss, take_profit, quote_source, quote_observed_at, pricing_model
  ) values (
    p_user_id, p_account_id, p_idempotency_key, p_symbol, p_side, p_quantity,
    p_entry_price, p_stop_loss, p_take_profit, p_quote_source, p_quote_observed_at, p_pricing_model
  )
  on conflict (user_id, idempotency_key) do nothing
  returning * into v_trade;

  if found then
    v_created := true;
    insert into public.simulation_trade_events(trade_id, user_id, event_type, event_data)
    values (v_trade.id, p_user_id, 'TRADE_OPENED',
      jsonb_build_object('pricing_model', p_pricing_model, 'quote_source', p_quote_source));
  else
    select * into v_trade from public.simulation_trades t
      where t.user_id = p_user_id and t.idempotency_key = p_idempotency_key;
    if not found
       or v_trade.account_id <> p_account_id
       or v_trade.symbol <> p_symbol
       or v_trade.side <> p_side
       or v_trade.quantity <> p_quantity
       or v_trade.stop_loss <> p_stop_loss
       or v_trade.take_profit <> p_take_profit then
      raise exception 'idempotency key conflicts with a different simulation trade' using errcode = '23505';
    end if;
  end if;

  return query select
    v_trade.id, v_created, v_trade.account_id, v_trade.symbol, v_trade.side,
    v_trade.quantity, v_trade.entry_price, v_trade.stop_loss, v_trade.take_profit,
    v_trade.status, v_trade.quote_source, v_trade.quote_observed_at,
    v_trade.pricing_model, v_trade.opened_at;
end;
$open_simulation_trade$;

create or replace function public.list_simulation_trades(
  p_user_id uuid,
  p_account_id uuid
)
returns setof public.simulation_trades
language sql
stable
security definer
set search_path = pg_catalog
as $list_simulation_trades$
  select t.*
  from public.simulation_trades t
  join public.simulation_accounts a
    on a.id = t.account_id and a.user_id = p_user_id
  where t.user_id = p_user_id
    and (p_account_id is null or t.account_id = p_account_id)
  order by t.opened_at desc, t.id desc;
$list_simulation_trades$;

create or replace function public.close_simulation_trade(
  p_user_id uuid,
  p_trade_id uuid,
  p_exit_price numeric,
  p_quote_source text,
  p_quote_observed_at timestamptz,
  p_close_reason text
)
returns table (
  trade_id uuid,
  account_id uuid,
  status text,
  entry_price numeric,
  exit_price numeric,
  quantity numeric,
  side text,
  realized_pnl numeric,
  closed_at timestamptz
)
language plpgsql
security definer
set search_path = pg_catalog
as $close_simulation_trade$
declare
  v_trade public.simulation_trades%rowtype;
  v_pnl numeric;
  v_now timestamptz := now();
begin
  if p_exit_price is null or p_exit_price::text in ('NaN', 'Infinity', '-Infinity') or p_exit_price <= 0
     or p_quote_source is null or char_length(p_quote_source) not between 1 and 100
     or p_quote_observed_at is null
     or p_quote_observed_at < v_now - interval '15 seconds'
     or p_quote_observed_at > v_now + interval '2 seconds'
     or p_close_reason is null or p_close_reason not in ('MANUAL', 'STOP_LOSS', 'TAKE_PROFIT') then
    raise exception 'simulation close parameters are invalid or market data is stale'
      using errcode = '22023';
  end if;

  select * into v_trade
    from public.simulation_trades t
    where t.id = p_trade_id and t.user_id = p_user_id
    for update;

  if not found or v_trade.status <> 'OPEN' then
    raise exception 'open simulation trade is unavailable' using errcode = '42501';
  end if;

  if v_trade.side = 'LONG' then
    v_pnl := (p_exit_price - v_trade.entry_price) * v_trade.quantity;
  else
    v_pnl := (v_trade.entry_price - p_exit_price) * v_trade.quantity;
  end if;

  update public.simulation_trades
    set status = 'CLOSED',
        exit_price = p_exit_price,
        realized_pnl = v_pnl,
        closed_at = v_now,
        close_reason = p_close_reason,
        updated_at = v_now
    where id = v_trade.id;

  update public.simulation_accounts
    set cash_balance = cash_balance + v_pnl,
        current_equity = current_equity + v_pnl,
        account_version = account_version + 1,
        updated_at = v_now
    where id = v_trade.account_id and user_id = p_user_id;

  insert into public.simulation_trade_events(trade_id, user_id, event_type, event_data)
  values (v_trade.id, p_user_id, 'TRADE_CLOSED',
    jsonb_build_object('exit_price', p_exit_price, 'realized_pnl', v_pnl,
                       'quote_source', p_quote_source, 'close_reason', p_close_reason));

  return query select v_trade.id, v_trade.account_id, 'CLOSED',
    v_trade.entry_price, p_exit_price, v_trade.quantity, v_trade.side, v_pnl, v_now;
end;
$close_simulation_trade$;

grant usage on schema public to execution_persistence_owner;
grant select, insert, update on public.simulation_trades, public.simulation_trade_events
  to execution_persistence_owner;
grant update on public.simulation_accounts to execution_persistence_owner;
grant usage, select on sequence public.simulation_trade_events_event_seq_seq
  to execution_persistence_owner;
alter table public.simulation_trades owner to execution_persistence_owner;
alter table public.simulation_trade_events owner to execution_persistence_owner;
alter function public.reject_simulation_trade_event_mutation()
  owner to execution_persistence_owner;
alter function public.open_simulation_trade(uuid,uuid,text,text,text,text,numeric,numeric,numeric,numeric,numeric,text,timestamptz,text)
  owner to execution_persistence_owner;
alter function public.list_simulation_trades(uuid,uuid)
  owner to execution_persistence_owner;
alter function public.close_simulation_trade(uuid,uuid,numeric,text,timestamptz,text)
  owner to execution_persistence_owner;

revoke all on function public.reject_simulation_trade_event_mutation()
  from public, anon, authenticated, service_role;
revoke all on function public.open_simulation_trade(uuid,uuid,text,text,text,text,numeric,numeric,numeric,numeric,numeric,text,timestamptz,text)
  from public, anon, authenticated;
revoke all on function public.list_simulation_trades(uuid,uuid)
  from public, anon, authenticated;
revoke all on function public.close_simulation_trade(uuid,uuid,numeric,text,timestamptz,text)
  from public, anon, authenticated;
grant execute on function public.open_simulation_trade(uuid,uuid,text,text,text,text,numeric,numeric,numeric,numeric,numeric,text,timestamptz,text)
  to service_role;
grant execute on function public.list_simulation_trades(uuid,uuid)
  to service_role;
grant execute on function public.close_simulation_trade(uuid,uuid,numeric,text,timestamptz,text)
  to service_role;

     or p_side is null or p_side not in ('LONG', 'SHORT')
     or p_quantity is null or p_quantity::text in ('NaN', 'Infinity', '-Infinity') or p_quantity <= 0
     or p_entry_price is null or p_entry_price::text in ('NaN', 'Infinity', '-Infinity') or p_entry_price <= 0
     or p_expected_entry_price is null or p_expected_entry_price::text in ('NaN', 'Infinity', '-Infinity') or p_expected_entry_price <= 0
     or p_stop_loss is null or p_stop_loss::text in ('NaN', 'Infinity', '-Infinity') or p_stop_loss <= 0
     or p_take_profit is null or p_take_profit::text in ('NaN', 'Infinity', '-Infinity') or p_take_profit <= 0
     or p_quote_source is null or char_length(p_quote_source) not between 1 and 100
     or p_quote_observed_at is null
     or p_quote_observed_at < now() - interval '15 seconds'
     or p_quote_observed_at > now() + interval '2 seconds'
     or p_pricing_model is distinct from 'provider_reference_no_fee_v1' then
    raise exception 'simulation trade parameters are invalid or market data is stale'
      using errcode = '22023';
  end if;

  -- Resolve an idempotent replay before applying mutable account limits.
  select * into v_trade
    from public.simulation_trades t
    where t.user_id = p_user_id and t.idempotency_key = p_idempotency_key
    for update;
  if found then
    if v_trade.account_id <> p_account_id
       or v_trade.symbol <> p_symbol
       or v_trade.side <> p_side
       or v_trade.quantity <> p_quantity
       or v_trade.stop_loss <> p_stop_loss
       or v_trade.take_profit <> p_take_profit then
      raise exception 'idempotency key conflicts with a different simulation trade' using errcode = '23505';
    end if;
    return query select
      v_trade.id, false, v_trade.account_id, v_trade.symbol, v_trade.side,
      v_trade.quantity, v_trade.entry_price, v_trade.stop_loss, v_trade.take_profit,
      v_trade.status, v_trade.quote_source, v_trade.quote_observed_at,
      v_trade.pricing_model, v_trade.opened_at;
    return;
  end if;

  if abs((p_entry_price - p_expected_entry_price) / p_expected_entry_price) > 0.0005 then
    raise exception 'provider price moved more than 0.05 percent from the reviewed price'
      using errcode = '22023';
  end if;

  if p_side = 'LONG' then
    if not (p_stop_loss < p_entry_price and p_take_profit > p_entry_price) then
      raise exception 'long stop and target are invalid' using errcode = '22023';
    end if;
    v_risk_per_unit := p_entry_price - p_stop_loss;
    v_reward_per_unit := p_take_profit - p_entry_price;
  else
    if not (p_take_profit < p_entry_price and p_stop_loss > p_entry_price) then
      raise exception 'short stop and target are invalid' using errcode = '22023';
    end if;
    v_risk_per_unit := p_stop_loss - p_entry_price;
    v_reward_per_unit := p_entry_price - p_take_profit;
  end if;

  if v_risk_per_unit <= 0 or v_reward_per_unit / v_risk_per_unit < 2 then
    raise exception 'simulation trade does not meet minimum reward-to-risk' using errcode = '22023';
  end if;

  select * into v_account
    from public.simulation_accounts a
    where a.id = p_account_id and a.user_id = p_user_id
    for update;

  if not found or v_account.status <> 'ACTIVE' then
    raise exception 'simulation account is unavailable' using errcode = '42501';
  end if;

  -- The v1 ledger has no FX conversion. Risk and equity must share the same
  -- quote currency; symbols without a pair suffix are treated as USD-quoted.
  v_quote_currency := case
    when position('/' in p_symbol) > 0 then upper(split_part(p_symbol, '/', 2))
    else 'USD'
  end;
  if v_account.currency <> v_quote_currency then
    raise exception 'simulation account currency must match the instrument quote currency'
      using errcode = '22023';
  end if;

  if v_risk_per_unit * p_quantity > v_account.current_equity * 0.0075 then
    raise exception 'simulation trade exceeds the 0.75 percent per-trade risk limit' using errcode = '22023';
  end if;

  if coalesce((
       select sum(abs(t.entry_price - t.stop_loss) * t.quantity)
       from public.simulation_trades t
       where t.user_id = p_user_id
         and t.account_id = p_account_id
         and t.status = 'OPEN'
     ), 0) + (v_risk_per_unit * p_quantity) > v_account.current_equity * 0.02 then
    raise exception 'aggregate open simulation risk exceeds the 2 percent account limit' using errcode = '22023';
  end if;

  if (select count(*) from public.simulation_trades t
      where t.user_id = p_user_id and t.account_id = p_account_id and t.status = 'OPEN') >= 5 then
    raise exception 'simulation account has reached the five open trade limit' using errcode = '22023';
  end if;

  insert into public.simulation_trades(
    user_id, account_id, idempotency_key, symbol, side, quantity,
    entry_price, stop_loss, take_profit, quote_source, quote_observed_at, pricing_model
  ) values (
    p_user_id, p_account_id, p_idempotency_key, p_symbol, p_side, p_quantity,
    p_entry_price, p_stop_loss, p_take_profit, p_quote_source, p_quote_observed_at, p_pricing_model
  )
  on conflict (user_id, idempotency_key) do nothing
  returning * into v_trade;

  if found then
    v_created := true;
    insert into public.simulation_trade_events(trade_id, user_id, event_type, event_data)
    values (v_trade.id, p_user_id, 'TRADE_OPENED',
      jsonb_build_object('pricing_model', p_pricing_model, 'quote_source', p_quote_source));
  else
    select * into v_trade from public.simulation_trades t
      where t.user_id = p_user_id and t.idempotency_key = p_idempotency_key;
    if not found
       or v_trade.account_id <> p_account_id
       or v_trade.symbol <> p_symbol
       or v_trade.side <> p_side
       or v_trade.quantity <> p_quantity
       or v_trade.stop_loss <> p_stop_loss
       or v_trade.take_profit <> p_take_profit then
      raise exception 'idempotency key conflicts with a different simulation trade' using errcode = '23505';
    end if;
  end if;

  return query select
    v_trade.id, v_created, v_trade.account_id, v_trade.symbol, v_trade.side,
    v_trade.quantity, v_trade.entry_price, v_trade.stop_loss, v_trade.take_profit,
    v_trade.status, v_trade.quote_source, v_trade.quote_observed_at,
    v_trade.pricing_model, v_trade.opened_at;
end;
$open_simulation_trade$;

create or replace function public.list_simulation_trades(
  p_user_id uuid,
  p_account_id uuid
)
returns setof public.simulation_trades
language sql
stable
security definer
set search_path = pg_catalog
as $list_simulation_trades$
  select t.*
  from public.simulation_trades t
  join public.simulation_accounts a
    on a.id = t.account_id and a.user_id = p_user_id
  where t.user_id = p_user_id
    and (p_account_id is null or t.account_id = p_account_id)
  order by t.opened_at desc, t.id desc;
$list_simulation_trades$;

create or replace function public.close_simulation_trade(
  p_user_id uuid,
  p_trade_id uuid,
  p_exit_price numeric,
  p_quote_source text,
  p_quote_observed_at timestamptz,
  p_close_reason text
)
returns table (
  trade_id uuid,
  account_id uuid,
  status text,
  entry_price numeric,
  exit_price numeric,
  quantity numeric,
  side text,
  realized_pnl numeric,
  closed_at timestamptz
)
language plpgsql
security definer
set search_path = pg_catalog
as $close_simulation_trade$
declare
  v_trade public.simulation_trades%rowtype;
  v_pnl numeric;
  v_now timestamptz := now();
begin
  if p_exit_price is null or p_exit_price::text in ('NaN', 'Infinity', '-Infinity') or p_exit_price <= 0
     or p_quote_source is null or char_length(p_quote_source) not between 1 and 100
     or p_quote_observed_at is null
     or p_quote_observed_at < v_now - interval '15 seconds'
     or p_quote_observed_at > v_now + interval '2 seconds'
     or p_close_reason is null or p_close_reason not in ('MANUAL', 'STOP_LOSS', 'TAKE_PROFIT') then
    raise exception 'simulation close parameters are invalid or market data is stale'
      using errcode = '22023';
  end if;

  select * into v_trade
    from public.simulation_trades t
    where t.id = p_trade_id and t.user_id = p_user_id
    for update;

  if not found or v_trade.status <> 'OPEN' then
    raise exception 'open simulation trade is unavailable' using errcode = '42501';
  end if;

  if v_trade.side = 'LONG' then
    v_pnl := (p_exit_price - v_trade.entry_price) * v_trade.quantity;
  else
    v_pnl := (v_trade.entry_price - p_exit_price) * v_trade.quantity;
  end if;

  update public.simulation_trades
    set status = 'CLOSED',
        exit_price = p_exit_price,
        realized_pnl = v_pnl,
        closed_at = v_now,
        close_reason = p_close_reason,
        updated_at = v_now
    where id = v_trade.id;

  update public.simulation_accounts
    set cash_balance = cash_balance + v_pnl,
        current_equity = current_equity + v_pnl,
        account_version = account_version + 1,
        updated_at = v_now
    where id = v_trade.account_id and user_id = p_user_id;

  insert into public.simulation_trade_events(trade_id, user_id, event_type, event_data)
  values (v_trade.id, p_user_id, 'TRADE_CLOSED',
    jsonb_build_object('exit_price', p_exit_price, 'realized_pnl', v_pnl,
                       'quote_source', p_quote_source, 'close_reason', p_close_reason));

  return query select v_trade.id, v_trade.account_id, 'CLOSED',
    v_trade.entry_price, p_exit_price, v_trade.quantity, v_trade.side, v_pnl, v_now;
end;
$close_simulation_trade$;

grant usage on schema public to execution_persistence_owner;
grant select, insert, update on public.simulation_trades, public.simulation_trade_events
  to execution_persistence_owner;
grant update on public.simulation_accounts to execution_persistence_owner;
grant usage, select on sequence public.simulation_trade_events_event_seq_seq
  to execution_persistence_owner;
alter table public.simulation_trades owner to execution_persistence_owner;
alter table public.simulation_trade_events owner to execution_persistence_owner;
alter function public.reject_simulation_trade_event_mutation()
  owner to execution_persistence_owner;
alter function public.open_simulation_trade(uuid,uuid,text,text,text,numeric,numeric,numeric,numeric,numeric,text,timestamptz,text)
  owner to execution_persistence_owner;
alter function public.list_simulation_trades(uuid,uuid)
  owner to execution_persistence_owner;
alter function public.close_simulation_trade(uuid,uuid,numeric,text,timestamptz,text)
  owner to execution_persistence_owner;

revoke all on function public.reject_simulation_trade_event_mutation()
  from public, anon, authenticated, service_role;
revoke all on function public.open_simulation_trade(uuid,uuid,text,text,text,numeric,numeric,numeric,numeric,numeric,text,timestamptz,text)
  from public, anon, authenticated;
revoke all on function public.list_simulation_trades(uuid,uuid)
  from public, anon, authenticated;
revoke all on function public.close_simulation_trade(uuid,uuid,numeric,text,timestamptz,text)
  from public, anon, authenticated;
grant execute on function public.open_simulation_trade(uuid,uuid,text,text,text,numeric,numeric,numeric,numeric,numeric,text,timestamptz,text)
  to service_role;
grant execute on function public.list_simulation_trades(uuid,uuid)
  to service_role;
grant execute on function public.close_simulation_trade(uuid,uuid,numeric,text,timestamptz,text)
  to service_role;
