# ProfitForge authenticated paper-trading lifecycle

Status: Incremental implementation in draft PR #284. Repository-only. Not approved for production use.

## Objective

Deliver an authenticated paper-trading workflow that creates durable virtual accounts, obtains fresh provider reference prices, requires explicit user confirmation, records simulated trades, and exposes owner-scoped open/closed trade history.

Live execution remains disabled. This implementation does not call a broker or exchange.

## Implemented in PR #284

- Authenticated, owner-scoped virtual-account read/create routes, gated by the distinct `paper_trade_simulation` entitlement.
- Durable `simulation_trades` and `simulation_trade_events` tables with narrow service-role RPCs.
- Transactional open/list/close operations. Trade opening checks account ownership/status, idempotency, quote freshness, currency compatibility, reward/risk, per-trade risk, aggregate open risk, and open-trade count.
- API routes for list/open/manual close. The server obtains the provider reference price; it does not accept a client-supplied execution price.
- The frontend asks the user to review a fresh LIVE quote and explicitly confirm. The server rejects if the current provider reference price has moved more than 0.05% from the reviewed value.
- Paper Trading workspace for explicit account initialization, review/confirm, open positions, manual close, and trade history. Qualified signals can prefill the symbol, direction, stop-loss and take-profit fields, but never submit a trade automatically.
- Backend API regression tests and disposable-PostgreSQL migration contract tests.

## Explicit v1 simulation limitations

- Pricing model: `provider_reference_no_fee_v1`. The trade records the provider reference price without modeled slippage or fees. It is not an exchange fill simulator.
- Stop-loss and take-profit values are stored and validated, but no background monitor or automatic stop/target trigger is enabled.
- Open trades are manually closed at a fresh provider reference price.
- Account equity reflects realized P&L only. Unrealized P&L is not incorporated into the stored account equity.
- No FX conversion is performed. The virtual account currency must match the instrument's quote currency. Symbols without a pair suffix are treated as USD-quoted.
- The v1 server-side limits are 0.75% per trade, 2% aggregate open risk, five open trades, and minimum 2:1 reward/risk.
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

Migration: `supabase/migrations/20261220190000_execution_simulation_trade_lifecycle.sql`

Tables:
- `simulation_accounts` — explicit user-owned starting equity and realized account equity.
- `simulation_trades` — immutable trade parameters plus lifecycle status and realized close outcome.
- `simulation_trade_events` — append-only lifecycle event records.

RPCs:
- `open_simulation_trade`
- `list_simulation_trades`
- `close_simulation_trade`

The migration is not applied to any connected or production database. It must pass the disposable PostgreSQL integration workflow before release.

## Validation status

- Frontend workspace tests: 36 passed across 7 test files; production build passed on implementation commit `41f8db7e66a55ec8bbab293a6144b7fbd00e29b5`.
- Backend CI: 684 passed, 1 skipped on that implementation commit.
- Disposable PostgreSQL 16 integration: 94 passed on that implementation commit. The run applied the execution-intent, simulation-account and paper-trade lifecycle migrations to a fresh PostgreSQL 16 service, including idempotent replay, USDT account currency and append-only event checks.
- Independent code review: pending.
- Authenticated browser acceptance against a disposable database: pending.
- PR #284 remains draft and unmerged. No production deployment has been performed.

## Remaining engineering work before release

1. Complete PostgreSQL integration validation for the new migration, including concurrency and owner-isolation cases.
2. Add and verify open-position mark-to-market P&L and account equity projection.
3. Add explicit fee/slippage assumptions and versioned fill-model behavior before calling the simulation realistic.
4. Implement stop-loss/take-profit monitoring only with a separately reviewed, reliable scheduler and stale-data fail-closed behavior.
5. Add authenticated browser acceptance for account creation, quote review, trade open, restart persistence, manual close and history.
6. Complete independent security review and verify exact-head CI.
7. Obtain explicit user approval before merge, production migration, or deployment.

## Release rule

Passing unit/API tests alone does not constitute delivery acceptance. The feature is not production-ready until the PostgreSQL migration, security review and authenticated browser acceptance are complete. Live execution remains disabled regardless of paper-trading release status.
