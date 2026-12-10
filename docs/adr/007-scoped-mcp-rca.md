# ADR-007: Scoped stdio MCP and finite RCA

Status: Accepted for local TASK-04 implementation; validated 9 December 2026

## Context

TASK-03 merged as `4e8055d` before this branch started. TASK-04 must turn ADR-002's
read-only policy into actual tools without inheriting TASK-02's operator authority.
Logs and model output remain untrusted, and TASK-05/06 remain out of scope.

## Decision

Use a narrow MCP 2025-11-25 stdio implementation and existing Python libraries,
without adding a service listener, SDK dependency or container. Support discovery
and five fixed read tools only. Evaluate the existing OPA policy at runtime and
grant a matching namespaced Kubernetes Role to a separate ServiceAccount. Narrow
the original capability baseline to get/list pods/events and get pods/log; watch
and list/watch logs have no demonstrated need. Default deny all other operations.

Keep admin provisioning and fault fixtures in operator scripts, outside imports
of the triage/RCA packages. Use short-lived tokens and verified numeric loopback
TLS, never admin fallback. Project and redact evidence before MCP return. Keep
validated Kubernetes routing names intact, treating only synthetic data as supported.

Use deterministic evidence collection through an actual MCP client and one
TASK-03 Gateway completion. Request JSON mode, then enforce strict schemas and
existing evidence IDs locally. Do not let model text select tools or request a
repair/retry. Bound sessions, calls, object counts, bytes, context and deadlines.

## Consequences

RBAC cannot constrain log-follow or query-size/time limits; the application does.
The operator's local OS account remains trusted and is not isolated by stdio.
No new deployment/container security exception is introduced. Strict offline
schemas cover all new RBAC kinds. Unit/wire tests and real restricted-credential
Kubernetes/MCP/Ollama acceptance are distinct evidence. A schema-valid hypothesis
is not proven causation, and no TASK-06 benchmark or direct remediation exists.
TASK-04 was subsequently squash-merged in PR #5 at `605009f`. Its historical
local validation record remains below; TASK-05 requires separate publication authorization.

See [contracts and limits](../triage.md) and [actual validation](../task04-validation.md).
