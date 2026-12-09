# ADR-006: Bounded host-side LLM gateway

Status: Accepted for local TASK-03 implementation

## Context

TASK-03 needs policy-gated generation, explicit budgets, bounded caching, PII and
credential redaction, and Ollama fallback. TASK-04 tooling does not exist yet.
Untrusted prompt/model text must not select credentials, change policy, authorize
tools, or enter application logs. Paid-provider testing is not authorized.

## Decision

Use an in-process Python library with strict immutable Pydantic policy, explicit
tenant/global lifetime attempt and work-unit budgets, and an in-memory tenant-keyed
LRU/TTL cache. Trusted callers supply tenant identity. Serialize admission and
reject busy requests without queuing. Reserve before every attempt, never refund
failed/unknown usage, and allow at most one configured loopback Ollama fallback.
Cache hits do not spend generation budget. Denials do not trigger fallback.

Redact supported PII/credential patterns and exact injected provider keys before
transmission and output caching/return. Store hashed redacted request keys. Log
only fixed events, configured provider names and closed outcomes. This is scoped
to synthetic demos; pattern redaction cannot guarantee general anonymization.

Use the standard library for a narrow bounded HTTP/1.1 JSON transport with an
async wall-clock deadline. For remote HTTPS, pin a numeric connection IP in trusted
configuration while verifying the origin's TLS hostname. Avoid unbounded resolver
threads, redirects and environment proxies. Ollama accepts numeric loopback HTTP
only. Validate provider envelopes; treat completion text as untrusted data with no
execution path. Leave the TASK-02 services and cluster configuration unchanged.

## Consequences

No dependencies, new containers, cloud resources, or network listener are added.
Budget/caches are not durable or distributed. Work units are not provider billing
tokens or a dollar cap. Remote calls require explicit tenant opt-in and injected
credentials; acceptance uses only local generated TLS credentials and real local
Ollama. Operators must refresh remote connection IPs and implement authentication
before exposing the library through a service. Cancellation cannot ensure the
provider stops work. The library cannot enforce its own policy against a malicious
Python caller with process access. Cache capacity is shared across tenants.

Document the full limits in [gateway architecture](../llm-gateway.md), and actual
offline/TLS/real-model/image evidence in [validation](../task03-validation.md).
TASK-04 and optional TASK-07/08 remain planned. Keep this feature local until the
separate daily publication coordinator queues it; no TASK-02 exceptions apply.
