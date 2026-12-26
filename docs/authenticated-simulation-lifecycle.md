# ProfitForge authenticated simulation lifecycle

Status: Engineering design / implementation contract. This branch is based on the current PR #277 head and is intentionally stacked on that pending simulator-hardening work. No PR is opened or merged by this change.

## Objective

Make a simulated trade reachable through ProfitForge's authenticated application workflow. The application must create an immutable proposal, require explicit owner approval, revalidate trusted state, submit only to the simulation adapter, persist the result, and expose the result to the same authenticated owner.

This work does not authorize live execution, broker integration, production database changes, or deployment configuration changes.

## Non-goals

- Enabling or changing live-trading entitlement.
- Calling a broker or any live-capable adapter.
- Using client-supplied account equity, risk approval, market price, fill state, or approval booleans as authority.
- Treating the existing in-memory simulator as durable persistence.
- Assuming the existing live_trade_execution entitlement grants permission for paper trading.
- Applying SQL migrations to a connected database or changing Render/Supabase configuration.

## Existing repository facts

- The current public execution endpoint authenticates, checks CSRF and the live_trade_execution entitlement, then deliberately returns HTTP 503 without invoking an adapter.
- The approval preview, challenge and decision endpoints use owner-scoped persistence RPCs and signed, one-time challenges.
- create_execution_intent already persists signal, account, market and risk snapshots. The current migration intentionally leaves claim_execution and record_execution_result disabled.
- execution_revalidation.py defines validation/provider contracts but has no concrete account/market/risk provider wiring in the execution route.
- execution_simulator.py is an in-memory deterministic simulator. Its state cannot be treated as durable application history.
- Existing ExecutionMode has PAPER, while the hardened simulator API uses SIMULATION; the application contract must normalize this before exposing an execution path.

## Proposed state machine

DRAFT -> AWAITING_APPROVAL -> APPROVED -> REVALIDATING -> CLAIMED -> SUBMITTED -> ACCEPTED | PARTIALLY_FILLED | FILLED | REJECTED -> RECONCILIATION_REQUIRED (when outcome is ambiguous).

Terminal non-execution outcomes: REJECTED_BY_USER, BLOCKED, EXPIRED, FAILED_BEFORE_SUBMISSION, CANCELLED.

No state may be advanced by a browser request alone. Each transition must be performed by a server-side operation with owner, approval, intent fingerprint, expiry and idempotency checks.

## API contract (target)

All routes use the existing session cookie and get_current_user; every state-changing route also uses _require_csrf.

- POST /api/execution/simulation/intents: accepts a qualified signal/proposal reference and an idempotency key. It does not accept authoritative account balance, market price, risk approval, execution mode, user ID or approval fields. The server resolves the source proposal and creates the immutable intent from trusted snapshots.
- GET /api/execution/intents/{intent_id}/approval-preview: existing owner-scoped preview remains the review source.
- POST /api/execution/intents/{intent_id}/approval-challenge: existing signed challenge flow remains.
- POST /api/execution/intents/{intent_id}/approval: existing decision persistence remains.
- POST /api/execution/intents/{intent_id}/simulate: requires an unexpired, owner-bound approval; fresh trusted snapshots; current risk-policy version; an atomic claim; and simulation-only adapter routing.
- GET /api/execution/simulation/records: owner-scoped paginated execution history.
- GET /api/execution/simulation/records/{record_id}: owner-scoped execution detail and safe event history.

The old /api/execution/order endpoint must remain fail-closed for live and generic execution requests until its contract is separately replaced and reviewed.

## Entitlement contract

Add a distinct server-defined paper_trade_simulation entitlement. Do not reuse live_trade_execution, and do not infer simulation access from client UI state. The initial product-plan grant must be decided and verified from the live entitlement model before application use. Until that is done, the new route denies access by default.

The user’s current plan and feature rows must be resolved server-side. A missing feature row, entitlement lookup error or unknown feature fails closed.

## Trusted data and account model

The simulator requires a deterministic, user-scoped virtual account. The starting equity and currency must be explicit and stored server-side; no default starting balance is silently assumed. The account must have a durable ID, owner, currency, initial equity, current cash/equity projection, open-position exposure and version.

Market snapshots must come from the existing canonical quote service and include source/provenance, observation time, symbol, price and tradability/freshness evidence. An unavailable, stale, invalid or unprovenanced quote blocks simulation.

Risk is recalculated server-side from the persisted proposal, virtual-account snapshot and fresh market snapshot using a versioned policy. Client-side qualification data is display context only, not authoritative proof.

## Persistence design

Do not enable the existing generic claim_execution or record_execution_result RPCs for this workflow. Add simulation-specific tables/RPCs so simulation permissions and records cannot be confused with live execution.

Required durable concepts:

- simulation_accounts: owner-scoped virtual accounts and explicit starting balance.
- simulation_intents: immutable trade proposal, canonical hash, source signal reference, account reference, expiry and state.
- simulation_approvals: owner, exact intent hash, decision, challenge binding and expiry.
- simulation_orders: unique intent/idempotency key, deterministic simulator order identity and durable status.
- simulation_fills: append-only fill facts (including partial fills).
- simulation_events: append-only lifecycle audit events.

Required database guarantees:

- Unique (user_id, idempotency_key) and unique claim per intent.
- Atomic approval consumption and simulation claim.
- Owner scoping enforced in every read RPC.
- Append-only fills and events.
- State transitions constrained by database functions/triggers.
- Unknown outcomes cannot be overwritten by a new submit; reconciliation must resolve them.
- No direct browser-role table access; narrow service-role RPCs only.

## Adapter boundary

Create an application simulation service that accepts a validated internal command, not an HTTP payload. It must instantiate or access only the deterministic simulation adapter. No dynamic adapter name, import path, broker URL, credential or user-controlled execution mode is accepted.

The simulator's deterministic outcome configuration is test-only. A production simulation outcome policy must be explicit and reproducible; it must not pretend that an unconfigured fill is a real market fill. A marketable-order pricing/fill model must be specified and versioned before claiming realistic fills.

## Acceptance tests

1. Unauthenticated intent creation, approval and simulation are rejected.
2. Missing/invalid CSRF rejects every mutation.
3. User A cannot read, approve, simulate or inspect User B's intent/account/order.
4. Client-supplied owner, balance, market price, risk result, approval, fill or adapter fields are rejected/ignored safely.
5. Proposal fingerprint mismatch blocks approval and simulation.
6. Approval challenge is bound to owner, intent, hash, decision, expiry and one-time JTI.
7. Expired/rejected/already-consumed approval cannot simulate.
8. Stale/unavailable/unprovenanced account, market or risk state blocks before adapter invocation.
9. Risk-policy version mismatch blocks.
10. Concurrent duplicate requests create exactly one simulation order.
11. Process restart preserves orders, fills, event history and idempotency.
12. Partial fills, full fills, rejection, provider-unavailable and ambiguous outcomes are persisted distinctly.
13. Unknown outcomes require reconciliation and cannot be auto-resubmitted.
14. Every API response is owner-scoped and excludes credentials and raw provider exceptions.
15. Live mode, live entitlement and all broker submission paths remain unreachable from simulation routes.
16. A browser-level acceptance test demonstrates the full flow using authenticated application sessions and a disposable database.

## Implementation sequence

1. Confirm this contract and the existing database/provider contracts against current code.
2. Implement explicit virtual-account ownership and initialization; do not invent starting equity.
3. Implement simulation-specific migration and RPCs with local/disposable PostgreSQL integration tests.
4. Implement trusted server-side proposal creation and market/risk snapshot acquisition.
5. Implement simulation-only claim/orchestration and durable result recording.
6. Add owner-scoped read APIs and frontend review/history workflow.
7. Run backend, frontend, security, database concurrency/restart and browser acceptance tests.
8. Request independent review of the complete change set. Do not merge or deploy without explicit authorization.

## Release gates

The implementation is not accepted merely because unit tests pass. It requires green exact-head CI, database integration evidence, authenticated browser-level evidence, independent review, and a separate user authorization before merge or deployment.
