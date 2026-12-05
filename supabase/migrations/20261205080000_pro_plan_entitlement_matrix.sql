-- Align paid-plan entitlements with the approved commercial tier matrix.
-- Free remains 5/21, Pro becomes 15/21, Premium / Professional remains 21/21.
-- The canonical seed leaves three retained Pro features disabled; enable them
-- explicitly so the final matrix is deterministic on fresh and existing DBs.

do $$
declare
  feature_total integer;
  missing_features text[];
begin
  select count(*) into feature_total
  from public.billing_features;

  if feature_total <> 21 then
    raise exception 'Expected exactly 21 billing features before Pro tier update; found %', feature_total;
  end if;

  select array_agg(required.feature_id)
    into missing_features
  from unnest(array[
    'advanced_portfolio_analytics',
    'mcp',
    'api',
    'exports',
    'advanced_research',
    'phase10_intelligence',
    'team_workspaces',
    'webhooks',
    'copilot_multi_step'
  ]) as required(feature_id)
  left join public.billing_features feature
    on feature.id = required.feature_id
  where feature.id is null;

  if missing_features is not null then
    raise exception 'Cannot apply Pro tier matrix; missing billing features: %', missing_features;
  end if;
end;
$$;

-- Set the complete delta against the canonical seeded Pro matrix:
-- disable the six user-selected features, and restore the three retained
-- features that earlier migrations left disabled by default.
insert into public.billing_plan_features (plan_id, feature_id, enabled)
values
  ('pro', 'advanced_portfolio_analytics', false),
  ('pro', 'mcp', false),
  ('pro', 'api', false),
  ('pro', 'exports', false),
  ('pro', 'advanced_research', false),
  ('pro', 'phase10_intelligence', false),
  ('pro', 'team_workspaces', true),
  ('pro', 'webhooks', true),
  ('pro', 'copilot_multi_step', true)
on conflict (plan_id, feature_id)
do update set enabled = excluded.enabled;

-- Fail closed unless every plan has a complete 21-feature assignment matrix
-- and the exact approved enabled counts. Free and Premium are never written.
do $$
declare
  free_enabled integer;
  pro_enabled integer;
  premium_enabled integer;
  free_total integer;
  pro_total integer;
  premium_total integer;
  feature_total integer;
begin
  select count(*) into feature_total
  from public.billing_features;

  select count(*) filter (where enabled), count(*)
    into free_enabled, free_total
  from public.billing_plan_features
  where plan_id = 'free';

  select count(*) filter (where enabled), count(*)
    into pro_enabled, pro_total
  from public.billing_plan_features
  where plan_id = 'pro';

  select count(*) filter (where enabled), count(*)
    into premium_enabled, premium_total
  from public.billing_plan_features
  where plan_id = 'premium';

  if feature_total <> 21
     or free_total <> 21 or free_enabled <> 5
     or pro_total <> 21 or pro_enabled <> 15
     or premium_total <> 21 or premium_enabled <> 21 then
    raise exception
      'Billing entitlement matrix mismatch: features %, Free %/% , Pro %/% , Premium %/%; expected 21, 5/21, 15/21, 21/21',
      feature_total, free_enabled, free_total, pro_enabled, pro_total, premium_enabled, premium_total;
  end if;
end;
$$;
