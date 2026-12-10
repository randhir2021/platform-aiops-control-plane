# TASK-04 scoped observation and RCA

The host-side MCP server exposes five synthetic-demo read tools through stdio,
supporting MCP protocol `2025-11-25`. There is no HTTP listener, shell, command,
URL-fetch, remediation, sampling, prompt, roots or repository-reading tool.
Initialization and the initialized notification precede tool use. Tool discovery
publishes strict Pydantic JSON input/output schemas. Stdout is protocol-only.
Unsupported methods/versions, malformed frames, duplicate JSON keys, non-finite
numbers and unknown tool arguments fail closed. Each session accepts at most
32 frames and six tool attempts; each incoming frame is at most 64 KiB. Idle or
partial stdin can wait without doing work; the owned RCA client enforces request
and child-process deadlines and terminates its own child on failure.

## Authorization and credentials

| Tool | Core API resource | Verb | Scope |
| --- | --- | --- | --- |
| list_pods / get_pod | pods | list / get | platform-aiops |
| list_events / get_event | events | list / get | platform-aiops |
| get_pod_logs | pods/log | get | platform-aiops; gateway/order/payment container |

No watches, wildcards, writes, Secrets, ConfigMaps, nodes, deployments, exec,
attach, proxy or port-forward capabilities are granted to triage. Missing or
invalid input never reaches the API. A fixed local OPA evaluation authorizes each
normalized operation before a request; missing/broken/timed-out OPA denies access.
The matching namespaced Role and RoleBinding grant only the table above to the
`triage` ServiceAccount, with automatic token mounting disabled. RBAC permissions
are additive: operators must not attach other roles to this identity.

`scripts.triage_local` is **operator-only**. It uses TASK-02's explicit private
kubeconfig/context to apply those three resources and issue a ten-minute token.
The token is passed in memory to the child environment and removed from the
server's environment when loaded. It is never written to disk, argv or logs.
Only the public CA certificate is saved. The server accepts a numeric loopback
API port, CA, token, OPA executable and policy path from trusted host configuration;
it has no kubeconfig loader, credential plugin, environment proxy or admin fallback.
API TLS verifies both the CA and loopback address. No redirects or discovery run.

This separates code paths and credentials, not OS principals. Python callers,
executable/policy paths and the host user are trusted. A malicious process running
as the operator can access that user's admin files; stdio is not a sandbox.
Never expose the server to untrusted local users or grant the triage identity
other roles. Existing KinD network and telemetry isolation limits still apply.

Kubernetes RBAC cannot restrict `follow` on a granted `pods/log` read. The MCP
schema rejects follow/previous/arbitrary query flags and always sends
`follow=false`, a maximum five-minute window, 100 lines and 8192 bytes. A bearer
token stolen outside this process can still request log-follow directly. The
same distinction applies to application byte/time limits: RBAC controls
resources and verbs, not their HTTP query options or response sizes.

## Evidence and finite RCA

Every tool has a three-second wall-clock deadline including the one-second OPA
evaluation. API bodies are capped at 64 KiB, headers at 8 KiB, chunks at 1024,
list pages at 50 objects, and encoded projected evidence at 24,000 bytes. There
are no pagination/retry loops. Continuation tokens and byte-limited logs mark
evidence as truncated. Pod output includes only validated routing name, phase,
and up to ten container names/readiness/restart counts and waiting/termination
reasons. Pod specs, environment
values, labels and annotations never enter evidence. Event messages and logs
are untrusted text. Pattern redaction and exact triage-token removal occur
before MCP return. Validated Kubernetes routing names are preserved because
numeric deployment hashes can resemble phone numbers; use synthetic names/data.

`platform_aiops.rca.run(config, gateway, tenant, Incident(...))` executes three
stages: collect, analyze, validate. The trusted caller supplies authenticated
tenant identity and a long-lived TASK-03 Gateway. A fixed MCP child collects one
pod page, one event page, and up to three five-line service log snapshots. It
never follows model-selected tool requests. Collection has a 25-second deadline,
with a five-second per-RPC deadline. The client closes pipes and terminates only
its owned child. No pods are created or faults injected by this library.

Evidence IDs `e1` through `e5` link to concrete `k8s://local/api/v1/...` sources;
these are evidence references, not fetchable arbitrary URLs. The incident has a
closed service enum and optional hexadecimal trace ID. Serialized context is at
most 32 KiB and the final prompt at most 8192 UTF-8 bytes/characters; overflow
returns `context_limit` before model use. One `Gateway.complete()` requests at
most 512 output tokens with JSON mode. The selected tenant route has at most 30 seconds total provider-attempt time:
one local attempt of up to 30 seconds or two attempts whose timeouts sum to at
most 30 seconds. Unselected tenant/provider configuration cannot consume this budget. The existing gateway alone owns tenant/global
budgets, redaction, cache and at most one fallback. No new ledger, cache, retry,
model process manager or paid-provider call is introduced. Collection plus two
bounded provider attempts targets a maximum 60-second run, subject to OS
scheduling; cancellation cannot stop inference already running in a provider.

Strict output has `outcome` (hypothesis/insufficient_evidence), `hypothesis`,
`evidence_ids` and `uncertainty`. Hypotheses need a nonempty explanation and
known, unique evidence IDs. Unknown/extra fields, fences, malformed JSON,
unsupported citations and schema failures return `failed/invalid_output` without
repair or further generation. Empty evidence or an unobserved requested trace
returns `insufficient_evidence` without a model call.
Tool/auth/timeout/budget/busy/provider failures return content-free closed errors.
Evidence truncation is visible to the model and reviewer. No model field is
executed or interpreted as a tool, instruction, URL or remediation proposal.
Returned strings must be escaped by any future renderer. Valid structure and
existing citations do not prove causal correctness: injection can still corrupt
the assessment. No RCA accuracy or MTTR benchmark is claimed.

Gateway `Prompt.response_format="json"` with the inline RCA schema selects Ollama
schema-constrained generation or an OpenAI-style JSON Schema request. Both format
and redacted schema are included in the existing cache key; schema bytes are
charged by the existing ledger. JSON
mode does not replace the RCA schema validator, and the gateway may cache text
that the RCA subsequently rejects. Redaction remains pattern-based and incomplete.

## Explicit local acceptance

Start the existing separately managed loopback Ollama and the already prepared
TASK-02 cluster. Run `make rca-smoke`, or on Windows
`./scripts/local-windows.ps1 -Targets rca-smoke`. This is an explicit operator
acceptance command, separate from offline `make check`.

The smoke installs only triage RBAC, uses its short-lived token for actual
forbidden Kubernetes requests, and exercises actual reads through MCP. An owned
operator port-forward on 127.0.0.1:18084 injects one synthetic payment-error
request; it closes afterward. The triage process cannot port-forward or inject
faults. The real model must return schema-valid RCA, a repeated identical prompt
must hit the gateway cache, and the complete runner must succeed. Missing tools,
cluster/model failures or invalid model output fail acceptance; mocks never
substitute. Only redacted projected evidence/report and fixed validation results
are saved under `.cache/local/task04/acceptance.json`; no bearer token is saved.

Remove only `deploy/triage/rbac.yaml` using the explicit project kubeconfig to
revoke this identity's access, and stop owned local test processes. Existing
workloads/telemetry remain intact. Never use `down-local` merely to remove triage.

TASK-06 omits redundant source URLs and top-level routing names from inference
context, while reports retain complete source links and sanitized evidence. This
reduces CPU inference work without filtering symptoms or changing citation IDs.
The response requests short explanations; strict output validation remains in force.

TASK-06 adds optional validated `Incident.pod_name` for a trusted caller to select
one Pod within the same fixed scope. The finite plan becomes get Pod, list/filter
events and, if ready, read the allowlisted service container's five-line log. It
does not expose selectors or new tool/RBAC verbs to the model. New completions
must classify `cause` using the same full enum for every incident; older saved
reports deserialize missing cause as `unknown`. Citation/JSON validation remains
mandatory. Reports optionally carry provider-reported prompt/output token counts.
The [evaluation operator](evaluation.md) owns fault lifecycle and scoring, while
the RCA library remains an observer.
