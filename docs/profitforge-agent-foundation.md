# ProfitForge Specialist-Agent Foundation

## Scope

This change introduces a read-only specialist-agent foundation around the
existing deterministic signal engines. It does not add an LLM provider, agent
implementations, API routes, database persistence, broker adapter, paper-order
submission, or live-execution capability.

## Signal decision contract

- Standard signals are qualified only when both
  `research_eligible` is true and `qualification_status` is `QUALIFIED`.
- Enhanced signals preserve the engine's three-state
  `checks.decision_status`: `NO_TRADE`, `WAIT`, or `QUALIFIED`.
- Enhanced signals are qualified only when the decision status is
  `QUALIFIED`, hard gates passed, `research_eligible` is true, and the
  underlying qualification status is `QUALIFIED`.
- The Enhanced Signal engine currently uses
  `CryptoSignal.qualification_status` to reflect hard-gate passage while
  `checks.decision_status` also captures outstanding quality confirmations.
  Consumers must therefore use the complete response, not that field alone.
- This contract describes signal qualification only. It is not risk approval,
  human approval, or execution authorization.

## Agent contract

Each assessment is immutable and bound to one signal ID and symbol. It records
agent identity/version, disposition, confidence, observation/expiry times,
rationale, evidence and contradictions. Agent output cannot contain execution
authorization or broker instructions.

## Orchestration

The registry is explicit and rejects duplicate agent IDs. The orchestrator
uses bounded concurrency and per-agent timeouts. Failed, timed-out, malformed,
stale or mismatched assessments return typed failure results and do not change
the signal decision.

The capability list is an application-level allowlist used by the
orchestrator. It is not an operating-system sandbox: future agent implementations
must still be reviewed to ensure they do not import or call execution services.
No agent execution is wired into the signal or execution API.

## Deferred work

- Specialist implementations and model/provider selection.
- Shared candle snapshot acquisition and provenance.
- Persistent agent-assessment storage and RLS.
- Scanner integration and candidate prioritization.
- Risk-officer and chief proposal coordination.
- Paper execution integration.
- Any live execution capability (out of scope and remains disabled).
