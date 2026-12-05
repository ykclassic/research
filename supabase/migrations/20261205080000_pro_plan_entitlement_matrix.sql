-- Align paid-plan entitlements with the approved commercial tier matrix.
-- Free remains 5/21, Pro becomes 15/21, Premium / Professional remains 21/21.
-- This migration only changes the six explicitly excluded Pro features.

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
    'phase10_intelligence'
  ]) as required(feature_id)
  left join public.billing_features feature
    on feature.id = required.feature_id
  where feature.id is null;

  if missing_features is not null then
    raise exception 'Cannot apply Pro tier matrix; missing billing features: %', missing_features;
  end if;
end;
$$;

insert into public.billing_plan_features (plan_id, feature_id, enabled)
values
  ('pro', 'advanced_portfolio_analytics', false),
  ('pro', 'mcp', false),
  ('pro', 'api', false),
  ('pro', 'exports', false),
  ('pro', 'advanced_research', false),
  ('pro', 'phase10_intelligence', false)
on conflict (plan_id, feature_id)
do update set enabled = excluded.enabled;

-- Fail the migration if the resulting production matrix would not match the
-- approved counts. Free and Premium are checked but never updated here.
do $$
declare
  free_enabled integer;
  pro_enabled integer;
  premium_enabled integer;
  feature_total integer;
begin
  select count(*) into feature_total
  from public.billing_features;

  select count(*) into free_enabled
  from public.billing_plan_features
  where plan_id = 'free' and enabled = true;

  select count(*) into pro_enabled
  from public.billing_plan_features
  where plan_id = 'pro' and enabled = true;

  select count(*) into premium_enabled
  from public.billing_plan_features
  where plan_id = 'premium' and enabled = true;

  if feature_total <> 21
     or free_enabled <> 5
     or pro_enabled <> 15
     or premium_enabled <> 21 then
    raise exception
      'Billing entitlement matrix mismatch: features %, Free %, Pro %, Premium %; expected 21, 5, 15, 21',
      feature_total, free_enabled, pro_enabled, premium_enabled;
  end if;
end;
$$;
