from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest


DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")
USER_ID = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")


@pytest.fixture(scope="session")
def database():
    assert DATABASE_URL
    root = Path(__file__).resolve().parents[2]
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS auth")
        conn.execute("""
            DO $$ BEGIN
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon NOLOGIN; END IF;
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
              IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role NOLOGIN BYPASSRLS; END IF;
            END $$;
        """)
        conn.execute("CREATE TABLE IF NOT EXISTS auth.users (id uuid PRIMARY KEY)")
        conn.execute("CREATE TABLE IF NOT EXISTS public.research_history (id uuid PRIMARY KEY DEFAULT gen_random_uuid())")
        conn.execute("""
            CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE
            AS $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
            CREATE OR REPLACE FUNCTION auth.role() RETURNS text LANGUAGE sql STABLE
            AS $$ SELECT current_setting('request.jwt.claim.role', true) $$;
        """)
        conn.execute((root / "supabase/migrations/20260923150000_phase4_research_intelligence.sql").read_text())
        conn.execute((root / "supabase/migrations/20260923194500_phase4_completion_gates.sql").read_text())
        conn.execute((root / "supabase/migrations/20261223090000_atomic_research_intelligence.sql").read_text())
        conn.execute("INSERT INTO auth.users(id) VALUES (%s) ON CONFLICT DO NOTHING", (USER_ID,))
    yield DATABASE_URL


@pytest.fixture(autouse=True)
def clean(database):
    with psycopg.connect(database, autocommit=True) as conn:
        conn.execute("""
            TRUNCATE public.research_watchpoint_events, public.research_provenance,
                     public.research_snapshots, public.research_watchpoints,
                     public.research_intelligence_claims CASCADE
        """)


def claim(conn, symbol="BTC", lease=900):
    return conn.execute(
        "SELECT public.claim_research_intelligence_target(%s,%s,15,%s)",
        (USER_ID, symbol, lease),
    ).fetchone()[0]


def test_two_concurrent_workers_only_one_claims(database):
    barrier = threading.Barrier(2)

    def worker():
        with psycopg.connect(database) as conn:
            barrier.wait(timeout=10)
            return claim(conn)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: worker(), range(2)))

    assert sum(token is not None for token in results) == 1


def test_expired_lease_can_be_reclaimed_and_stale_token_cannot_release(database):
    with psycopg.connect(database) as conn:
        first = claim(conn, lease=30)
        assert first is not None
        conn.execute(
            "UPDATE public.research_intelligence_claims SET lease_expires_at=now()-interval '1 second' WHERE user_id=%s AND symbol='BTC'",
            (USER_ID,),
        )
        second = claim(conn)
        assert second is not None and second != first
        assert conn.execute(
            "SELECT public.release_research_intelligence_claim(%s,'BTC',%s,false)",
            (USER_ID, first),
        ).fetchone()[0] is False
        assert conn.execute(
            "SELECT claim_token FROM public.research_intelligence_claims WHERE user_id=%s AND symbol='BTC'",
            (USER_ID,),
        ).fetchone()[0] == second


def test_snapshot_and_provenance_rollback_together_on_invalid_provenance(database):
    snapshot = {
        "user_id": str(USER_ID), "symbol": "BTC", "snapshot_type": "SESSION",
        "snapshot_at": "2026-12-24T00:00:00Z", "state": {}, "engine_version": "test",
    }
    invalid_provenance = [{
        "claim_type": None, "claim": "bad", "analysis": "bad", "data": {},
        "sources": [], "observed_at": "2026-12-24T00:00:00Z",
        "method": "test", "engine_version": "test",
    }]
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('request.jwt.claim.role', 'service_role', true)")
        with pytest.raises(psycopg.Error):
            conn.execute(
                "SELECT public.persist_research_snapshot_with_provenance(%s::jsonb,%s::jsonb)",
                (psycopg.types.json.Jsonb(snapshot), psycopg.types.json.Jsonb(invalid_provenance)),
            )
        conn.rollback()
        assert conn.execute("SELECT count(*) FROM public.research_snapshots").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM public.research_provenance").fetchone()[0] == 0


def test_repeated_watchpoint_evaluation_is_idempotent(database):
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('request.jwt.claim.role', 'service_role', true)")
        snapshot = conn.execute("""
            INSERT INTO public.research_snapshots(user_id,symbol,snapshot_type,snapshot_at,engine_version)
            VALUES (%s,'BTC','SESSION',now(),'test') RETURNING id
        """, (USER_ID,)).fetchone()[0]
        watchpoint = conn.execute("""
            INSERT INTO public.research_watchpoints(user_id,symbol,name,condition_type,field,operator,value)
            VALUES (%s,'BTC','BTC threshold','FIELD_THRESHOLD','price','gt','100'::jsonb)
            RETURNING id
        """, (USER_ID,)).fetchone()[0]
        args = (USER_ID, watchpoint, snapshot, True, psycopg.types.json.Jsonb(101), "threshold crossed")
        first = conn.execute(
            "SELECT public.record_research_watchpoint_evaluation(%s,%s,%s,%s,%s,%s)",
            args,
        ).fetchone()[0]
        second = conn.execute(
            "SELECT public.record_research_watchpoint_evaluation(%s,%s,%s,%s,%s,%s)",
            args,
        ).fetchone()[0]
        count = conn.execute(
            "SELECT count(*) FROM public.research_watchpoint_events WHERE watchpoint_id=%s",
            (watchpoint,),
        ).fetchone()[0]
        assert first is not None
        assert second is None
        assert count == 1


def test_rpc_execute_permissions_are_least_privilege(database):
    with psycopg.connect(database) as conn:
        assert conn.execute("""
            SELECT has_function_privilege('service_role',
              'public.claim_research_intelligence_target(uuid,text,integer,integer)','EXECUTE')
        """).fetchone()[0]
        assert not conn.execute("""
            SELECT has_function_privilege('authenticated',
              'public.claim_research_intelligence_target(uuid,text,integer,integer)','EXECUTE')
        """).fetchone()[0]
        assert conn.execute("""
            SELECT has_function_privilege('authenticated',
              'public.persist_research_snapshot_with_provenance(jsonb,jsonb)','EXECUTE')
        """).fetchone()[0]
        assert not conn.execute("""
            SELECT has_function_privilege('anon',
              'public.persist_research_snapshot_with_provenance(jsonb,jsonb)','EXECUTE')
        """).fetchone()[0]



def test_authenticated_rpcs_reject_missing_jwt_identity(database):
    snapshot = {
        "user_id": str(USER_ID), "symbol": "BTC", "snapshot_type": "SESSION",
        "snapshot_at": "2026-12-24T00:00:00Z", "state": {}, "engine_version": "test",
    }
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('request.jwt.claim.role', '', true)")
        conn.execute("SELECT set_config('request.jwt.claim.sub', '', true)")
        with pytest.raises(psycopg.Error, match="Not authorized"):
            conn.execute(
                "SELECT public.persist_research_snapshot_with_provenance(%s::jsonb,%s::jsonb)",
                (psycopg.types.json.Jsonb(snapshot), psycopg.types.json.Jsonb([])),
            )
        conn.rollback()

def test_snapshot_persists_provenance_model_version(database):
    snapshot = {
        "user_id": str(USER_ID), "symbol": "BTC", "snapshot_type": "SESSION",
        "snapshot_at": "2026-12-24T00:00:00Z", "state": {}, "engine_version": "engine-test",
    }
    provenance = [{
        "claim_type": "REGIME", "claim": "BTC regime", "analysis": "test analysis",
        "data": {"regime": "range"}, "sources": ["test-source"],
        "observed_at": "2026-12-24T00:00:00Z", "method": "test method",
        "engine_version": "engine-test", "model_version": "model-test-v2",
    }]
    with psycopg.connect(database) as conn:
        conn.execute("SELECT set_config('request.jwt.claim.role', 'service_role', true)")
        conn.execute(
            "SELECT public.persist_research_snapshot_with_provenance(%s::jsonb,%s::jsonb)",
            (psycopg.types.json.Jsonb(snapshot), psycopg.types.json.Jsonb(provenance)),
        )
        row = conn.execute(
            "SELECT model_version, engine_version FROM public.research_provenance"
        ).fetchone()
        assert row == ("model-test-v2", "engine-test")
