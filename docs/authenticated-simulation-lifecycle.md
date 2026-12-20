# ProfitForge authenticated paper-trading lifecycle

Status: Incremental implementation in draft PR #284. Repository-only. Not approved for production use.

## Objective

Deliver an authenticated paper-trading workflow that creates durable virtual accounts, obtains fresh provider reference prices, requires explicit user confirmation, records simulated trades, and exposes owner-scoped open/closed trade history.

Live execution remains disabled. This implementation does not call a broker or exchange.

## Implemented in PR #284

- Authenticated, owner-scoped virtual-account read/create routes, gated by the distinct `paper_trade_simulation` entitlement.
- Durable `simulation_trades` and `simulation_trade_events` tables with narrow service-role RPCs.
- Transactional open/list/close operations. Trade opening checks account ownership/status, idempotency, quote freshness, currency compatibility, reward/risk, per-trade risk, aggregate open risk, gross notional exposure, and open-trade count.
- API routes for list/open/manual close. The server obtains the provider reference price; it does not accept a client-supplied execution price.
- The frontend asks the user to review a fresh LIVE quote and explicitly confirm. The server rejects if the current provider reference price has moved more than 0.05% from the reviewed value.
- Paper Trading workspace for explicit account initialization, review/confirm, open positions, manual close, and trade history. Qualified signals can prefill the symbol, direction, stop-loss and take-profit fields, but never submit a trade automatically. Quantity and final quote review remain user-controlled.
- Closing quote source and observation timestamp are preserved in the append-only trade event ledger.
- Backend API regression tests, frontend signal-prefill tests and disposable-PostgreSQL migration contract tests.

## Explicit v1 simulation limitations

- Pricing model: `provider_reference_no_fee_v1`. The trade records the provider reference price without modeled slippage or fees. It is not an exchange fill simulator.
- Stop-loss and take-profit values are stored and validated, but no background monitor or automatic stop/target trigger is enabled.
- Open trades are manually closed at a fresh provider reference price.
- Account equity reflects realized P&L only. Unrealized P&L is not incorporated into the stored account equity.
- No FX conversion is performed. The virtual account currency must match the instrument's quote currency. Symbols without a pair suffix are treated as USD-quoted.
- The v1 server-side limits are 0.75% per trade, 2% aggregate open risk, 1x maximum gross open notional exposure, five open trades, and minimum 2:1 reward/risk.
- The v1 trade ledger does not model margin, financing, funding, borrow costs, contract multipliers, partial fills, or exchange queue position.

## Security and execution boundary

- All routes use the existing authenticated session and derive the owner from the verified session.
- Every mutation requires CSRF validation.
- Simulation access uses `paper_trade_simulation` only; it does not imply or require `live_trade_execution`.
- Account and trade ownership are checked again in database RPCs. Client-supplied owner IDs and entry prices are not accepted as authority.
- Idempotency keys are owner-scoped and cannot be reused for a different order.
- Browser roles have no direct table access; narrow service-role RPCs execute under the restricted `execution_persistence_owner` role.
- The existing generic `POST /api/execution/order` remains fail-closed. Existing live approval and claim/result RPCs are not enabled by this work.
- No broker adapter, live order path, production migration, deployment, scheduler, secret or trading permission has been enabled.

## API routes

- `GET /api/execution/simulation/accounts`
- `POST /api/execution/simulation/accounts`
- `GET /api/execution/simulation/trades?account_id={id}`
- `POST /api/execution/simulation/trades`
- `POST /api/execution/simulation/trades/{trade_id}/close`

## Persistence

Migrations:
- `supabase/migrations/20261219220000_execution_simulation_accounts.sql`
- `supabase/migrations/20261220190000_execution_simulation_trade_lifecycle.sql`

Tables:
- `simulation_accounts` — explicit user-owned starting equity and realized account equity.
- `simulation_trades` — trade parameters, pricing provenance and lifecycle status/outcome.
- `simulation_trade_events` — append-only lifecycle event records, including closing quote provenance.

RPCs:
- `create_simulation_account`
- `get_simulation_accounts`
- `open_simulation_trade`
- `list_simulation_trades`
- `close_simulation_trade`

The migrations have not been applied to any connected or production database. The integration workflow applies them only to a disposable PostgreSQL 16 service.

## Validation status

- Previous implementation head `a0049cd3c667530826bd23e5136faa65be3a53d8`: backend CI passed; PostgreSQL 16 integration passed (94 tests); frontend tests and production build passed.
- Subsequent changes add signal-to-paper-trade handoff, a focused frontend prefill test, closing quote timestamp audit data, and a gross notional exposure cap with a PostgreSQL regression test.
- CI is being rerun against the exact latest head. The previous passing results do not certify the subsequent changes.
- Vercel preview deployment is blocked by the account's daily free deployment quota. This does not establish a source-code build failure.
- Independent code review: pending.
- Authenticated browser acceptance against a disposable database: pending.
- PR #284 remains draft and unmerged. No production deployment has been performed.

## Remaining engineering work before release

1. Complete exact-head CI and inspect all test output, including the new exposure-cap and quote-provenance tests.
2. Complete independent security review, including database RPC ownership, idempotency, concurrency and owner-isolation behavior.
3. Complete authenticated browser acceptance for account creation, signal handoff, quote review, trade open, restart persistence, manual close and history.
4. Decide whether a later simulation version should add mark-to-market equity, fees/slippage and automatic stop/target monitoring. Those are not part of v1.
5. Obtain explicit user approval before merge, production migration, or deployment.

## Release rule

Passing unit/API tests alone does not constitute delivery acceptance. The feature is not production-ready until exact-head PostgreSQL integration, security review and authenticated browser acceptance are complete. Live execution remains disabled regardless of paper-trading release status.
