-- Atomic research-intelligence claims and idempotent persistence.
-- All functions are transaction-scoped by PostgreSQL; no application-side
-- read-before-write sequence is relied upon for exclusivity.

create table if not exists public.research_intelligence_claims (
    user_id uuid not null references auth.users(id) on delete cascade,
    symbol text not null,
    claim_token uuid not null,
    lease_expires_at timestamptz not null,
    completed_at timestamptz,
    updated_at timestamptz not null default now(),
    primary key (user_id, symbol),
    constraint research_intelligence_claim_symbol_length check (char_length(trim(symbol)) between 1 and 32)
);
alter table public.research_intelligence_claims enable row level security;
revoke all on public.research_intelligence_claims from anon, authenticated;
grant all on public.research_intelligence_claims to service_role;

create or replace function public.claim_research_intelligence_target(
    p_user_id uuid, p_symbol text, p_interval_minutes integer default 15,
    p_lease_seconds integer default 900
) returns uuid
language plpgsql security definer set search_path = public, pg_temp
as $$
declare v_token uuid := gen_random_uuid(); v_claim uuid;
begin
    if p_user_id is null or p_symbol is null or length(trim(p_symbol)) not between 1 and 32
       or p_interval_minutes < 1 or p_lease_seconds < 30 then
        raise exception 'Invalid research claim parameters';
    end if;
    insert into public.research_intelligence_claims
        (user_id, symbol, claim_token, lease_expires_at, completed_at, updated_at)
    select p_user_id, upper(trim(p_symbol)), v_token,
           now() + make_interval(secs => p_lease_seconds), null, now()
    where not exists (
        select 1 from public.research_snapshots s
        where s.user_id = p_user_id and s.symbol = upper(trim(p_symbol))
          and s.snapshot_type = 'SESSION'
          and s.snapshot_at >= now() - make_interval(mins => p_interval_minutes)
    )
    on conflict (user_id, symbol) do update
       set claim_token = excluded.claim_token,
           lease_expires_at = excluded.lease_expires_at,
           completed_at = null, updated_at = now()
     where research_intelligence_claims.lease_expires_at <= now()
       and (research_intelligence_claims.completed_at is null
            or research_intelligence_claims.completed_at <= now() - make_interval(mins => p_interval_minutes))
       and not exists (
          select 1 from public.research_snapshots s
          where s.user_id = p_user_id and s.symbol = upper(trim(p_symbol))
            and s.snapshot_type = 'SESSION'
            and s.snapshot_at >= now() - make_interval(mins => p_interval_minutes)
       )
    returning claim_token into v_claim;
    return v_claim;
end;
$$;

create or replace function public.release_research_intelligence_claim(
    p_user_id uuid, p_symbol text, p_claim_token uuid, p_completed boolean default false
) returns boolean
language plpgsql security definer set search_path = public, pg_temp
as $$
declare v_count integer;
begin
    update public.research_intelligence_claims
       set lease_expires_at = now(),
           completed_at = case when p_completed then now() else completed_at end,
           updated_at = now()
     where user_id = p_user_id and symbol = upper(trim(p_symbol))
       and claim_token = p_claim_token;
    get diagnostics v_count = row_count;
    return v_count = 1;
end;
$$;

create or replace function public.persist_research_snapshot_with_provenance(
    p_snapshot jsonb, p_provenance jsonb
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp
as $$
declare v_snapshot public.research_snapshots%rowtype; v_item jsonb;
begin
    if jsonb_typeof(p_snapshot) <> 'object' or jsonb_typeof(p_provenance) <> 'array' then
        raise exception 'Snapshot and provenance payloads have invalid shapes';
    end if;
    if auth.role() is distinct from 'service_role' and auth.uid() is distinct from (p_snapshot->>'user_id')::uuid then
        raise exception 'Not authorized to persist this snapshot';
    end if;
    insert into public.research_snapshots
        (user_id, symbol, snapshot_type, snapshot_at, source_history_id, state, engine_version)
    values ((p_snapshot->>'user_id')::uuid, p_snapshot->>'symbol',
        p_snapshot->>'snapshot_type', (p_snapshot->>'snapshot_at')::timestamptz,
        nullif(p_snapshot->>'source_history_id','')::uuid,
        coalesce(p_snapshot->'state','{}'::jsonb), p_snapshot->>'engine_version')
    returning * into v_snapshot;
    for v_item in select value from jsonb_array_elements(p_provenance)
    loop
        insert into public.research_provenance
            (user_id, snapshot_id, claim_type, claim, analysis, data, sources,
             observed_at, method, engine_version, model_version)
        values (v_snapshot.user_id, v_snapshot.id, v_item->>'claim_type',
            v_item->>'claim', v_item->>'analysis', coalesce(v_item->'data','{}'::jsonb),
            coalesce(v_item->'sources','[]'::jsonb), (v_item->>'observed_at')::timestamptz,
            v_item->>'method', v_item->>'engine_version',
            coalesce(nullif(v_item->>'model_version', ''), 'deterministic-research'));
    end loop;
    return to_jsonb(v_snapshot);
end;
$$;

alter table public.research_watchpoint_events
    add column if not exists snapshot_id uuid references public.research_snapshots(id) on delete cascade;
create unique index if not exists research_watchpoint_events_snapshot_unique
    on public.research_watchpoint_events (watchpoint_id, snapshot_id, event_type)
    where snapshot_id is not null;

create or replace function public.record_research_watchpoint_evaluation(
    p_user_id uuid, p_watchpoint_id uuid, p_snapshot_id uuid,
    p_matched boolean, p_observed_value jsonb, p_message text
) returns jsonb
language plpgsql security definer set search_path = public, pg_temp
as $$
declare v_watch public.research_watchpoints%rowtype; v_event public.research_watchpoint_events%rowtype;
begin
    if auth.role() is distinct from 'service_role' and auth.uid() is distinct from p_user_id then
        raise exception 'Not authorized to evaluate this watchpoint';
    end if;
    select * into v_watch from public.research_watchpoints
     where id = p_watchpoint_id and user_id = p_user_id and enabled = true
     for update;
    if not found then return null; end if;
    if p_matched and v_watch.last_state is distinct from true then
        insert into public.research_watchpoint_events
            (user_id, watchpoint_id, symbol, event_type, message, observed_value, triggered_at, snapshot_id)
        values (p_user_id, p_watchpoint_id, v_watch.symbol, 'WATCHPOINT',
            p_message, p_observed_value, now(), p_snapshot_id)
        on conflict (watchpoint_id, snapshot_id, event_type) where snapshot_id is not null
        do nothing returning * into v_event;
    end if;
    update public.research_watchpoints
       set last_state = p_matched,
           last_triggered_at = case when p_matched and v_watch.last_state is distinct from true
                                    then now() else last_triggered_at end
     where id = p_watchpoint_id and user_id = p_user_id;
    if v_event.id is null then return null; end if;
    return to_jsonb(v_event);
end;
$$;

revoke all on function public.claim_research_intelligence_target(uuid,text,integer,integer) from public, anon, authenticated;
revoke all on function public.release_research_intelligence_claim(uuid,text,uuid,boolean) from public, anon, authenticated;
revoke all on function public.persist_research_snapshot_with_provenance(jsonb,jsonb) from public, anon;
revoke all on function public.record_research_watchpoint_evaluation(uuid,uuid,uuid,boolean,jsonb,text) from public, anon;
grant execute on function public.claim_research_intelligence_target(uuid,text,integer,integer) to service_role;
grant execute on function public.release_research_intelligence_claim(uuid,text,uuid,boolean) to service_role;
grant execute on function public.persist_research_snapshot_with_provenance(jsonb,jsonb) to service_role, authenticated;
grant execute on function public.record_research_watchpoint_evaluation(uuid,uuid,uuid,boolean,jsonb,text) to service_role, authenticated;
