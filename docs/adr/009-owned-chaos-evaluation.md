# ADR-009: Owned fault fixtures and measured RCA classification

Status: Accepted for TASK-06 local implementation

## Context

TASK-05 merged as PR #6 before this branch. TASK-06 requires five reproducible
faults, real end-to-end RCA, accuracy/recovery/token measurements and deterministic
cleanup. Existing MCP scope is intentionally fixed to `platform-aiops`, with logs
limited to three synthetic service containers. Existing demo and GitOps workloads
must survive evaluation unchanged. No paid models or publishing are necessary.

## Decision

Use an explicit operator CLI that creates one disposable, secure standalone Pod at
a time in the existing demo namespace. Reuse the `payment` container name and the
existing read-only triage identity. The operator injects/cleans known synthetic
fixtures; the RCA library never receives lifecycle credentials or a writer. These
temporary fixtures do not modify desired release state, Argo resources, Services,
Deployments or GitOps approval controls. No new chaos controller or dependency is
needed. See [precise injections](../evaluation.md).

Collect a caller-selected validated Pod name through the existing MCP tool set;
project bounded Kubernetes waiting/termination reasons and filter events before
inference. Keep fixture modes, labels, Pod specs and expected answers out of the
prompt. All cases use one schema and prompt with the same complete cause enum.
Require cause in new completions; previously saved reports without it remain
readable as unknown. Score classification plus cited native evidence, never a
model's unsupported self-assessment. Count every planned failure in the denominator.

Pin an exact cached local Qwen model, temperature zero, no cache and one bounded
RCA call per trial. After failed 0.5B runs, the user authorized one free larger
model download up to 2 GB: Qwen 2.5 3B (1,929,912,432 bytes). Verify the official
manifest and every blob and retain the Qwen Research License. No cloud inference
is used. Do not attribute improvement solely to model size: the final profile also
compacts repeated routing metadata and requests concise explanations. Full source
links and sanitized evidence remain in reports. The scorer and case denominator
remain unchanged. A selected route shares a total 30-second inference budget,
allowing one 30-second attempt or two shorter attempts. With the unchanged
25-second MCP deadline and pre-inference elapsed-time check, the approximately
60-second overall bound remains. Refresh the same ten-minute read-only identity
between five-case repetitions, without extending permissions or retrying diagnoses. Preserve actual Ollama token counts separately from
UTF-8 work units. No metrics are invented for missing provider counts or cache hits.
Report diagnosis duration and operator-assisted MTTR with explicit timing bounds.
The known healthy fixture recovery is not model-selected or autonomous remediation.

Serialize lifecycle/cleanup with an OS file lock. Persist exact random ownership
intent before creation, then UID after the API response. Use `finally` on every
trial and refuse cleanup of malformed/foreign ownership. Stop before another fault
if recovery fails; save partial evidence and a failing scorecard. Hard-kill/API
outage recovery is an explicit operator cleanup command, not an agent capability.
Validate every Pod variant against a checked-in strict offline schema and scan the
changed image without gate suppressions. Retain failed benchmark runs and pin the
measured source/image/model identities in exported evidence.

## Consequences

This deliberately tests a small synthetic classification set. An SQLite pool,
local image absence, application delay and resolver blackhole make faults real
and inexpensive without pretending to exercise PostgreSQL, a registry outage,
distributed congestion or CNI policy enforcement. Accurate fixture classification
does not establish general RCA accuracy, production readiness or MTTR targets.

The operator, kubeconfig, local runtime/cache and ownership files remain trusted.
The host-side library boundary is not an OS sandbox. Abrupt process death or an
unreachable API cannot guarantee immediate resource removal; durable bounded
ownership supports safe recovery. No TASK-07/08 work or release publication is
part of this decision.
