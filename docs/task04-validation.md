# TASK-04 local validation — 9 December 2026

TASK-03 PR #4 was squash-merged as `4e8055dcd7310ad0e998500c77b6ffdc41250210`
before `feat/04-readonly-mcp-rca` was created. All TASK-04 work stayed in the
existing local checkout. No push, TASK-04 PR, cloud deployment, protection change,
paid-model request or automation change was performed during that validation.
Publication was held at the time of this record. TASK-04 subsequently passed release
checks and was squash-merged as PR #5 at `605009f` under the user's one-time exception.
That exception is consumed. TASK-05 later received its own authorization and merged
as PR #6 at `dc436ed`; TASK-06 has a separate local-only publication hold.

## Repository gates

Final `./scripts/local-windows.ps1 -Targets check` used the workspace Python
3.13.15 venv, GNU Make/Git Bash, `.tools/bin` and cached `.cache/trivy` data.

| Check | Actual result |
| --- | --- |
| Ruff lint/format, strict mypy, YAML lint, Rego format | Passed |
| Gitleaks working tree and all local history | No leaks detected |
| OPA policy tests | 10/10 passed |
| Strict offline Kubernetes schemas | 24 valid; zero invalid/errors/skipped |
| Trivy dependencies/configuration, including triage RBAC | Zero HIGH/CRITICAL |
| pytest | 168 passed, zero skipped; 65 new TASK-04 cases |
| Unit-test coverage | Triage 93%, MCP 82%, RCA 54%, gateway 93%; full source set 72% |

Coverage is from the full pytest run, not an invented RCA quality score. The real
MCP child and live runner were exercised separately below. Tests include actual
loopback TLS GETs, chunked responses, certificate rejection, a real three-second
deadline, oversized/truncated bodies, redirects, compression, duplicate framing,
duplicate/non-finite JSON, policy/Role parity, denied operations before I/O,
strict arguments, MCP lifecycle/framing/session limits, evidence projection and
redaction, numeric resource-name preservation, unsupported citations, invalid
model output, gateway cache/schema/budget accounting, missing traces and runner
failure behavior. Existing TASK-01–03 regressions also passed.

Three strict RBAC schemas were downloaded from the same already pinned
`yannh/kubernetes-json-schema` commit documented in `schemas/README.md`:

| Schema | SHA-256 |
| --- | --- |
| serviceaccount-v1.json | 8193d6c3561475c6d3d5c44e1faedb1df53905373d904bc17015694326d659cf |
| role-rbac-v1.json | dfe8fb03b1642f985b57b12edd1727b6867c13ed4b6761ef81bdd51b1d236711 |
| rolebinding-rbac-v1.json | 87ab620d0adddcd2803b92357fce2854af752326df8c5408a7588aae98b3031d |

## Actual Kubernetes and MCP acceptance

Used the existing `platform-aiops-task02` KinD cluster and its explicit private
context. Added only the namespaced triage ServiceAccount, Role and RoleBinding.
The operator helper issued an ephemeral token in memory; the MCP process received
that restricted identity, not the administrator kubeconfig or Grafana credential.
No token was printed or persisted.

Actual Kubernetes requests using that token returned **403**, independently of
the application, for all twelve acceptance cases:

- Secrets, kube-system pods, all-namespace pods, nodes and ConfigMaps.
- Pod watch and a server-dry-run pod PATCH.
- Pod exec, attach, proxy and port-forward subresources.
- ServiceAccount token creation.

These were actual HTTP requests, not `can-i` output, admin impersonation or mock
authorization decisions. Application checks also denied an exec tool, another
namespace and log-follow arguments. RBAC cannot distinguish log-follow from a
granted pods/log GET; application schema/query enforcement supplies that limit.

The actual stdio client initialized the actual MCP subprocess and retrieved one
pod page, one event page and log snapshots for gateway/order/payment: five
evidence sources total. An owned operator-only port-forward generated one
synthetic payment-error request, returning 503 and a trace ID. The RCA run
required that trace to appear in observed logs. Existing deployment images,
workloads, Grafana secret and TASK-02 telemetry evidence files were preserved.
The temporary fault port-forward and each MCP child terminated after use.

## Actual local structured RCA

Reused the existing ignored portable Ollama 0.40.21 and cached `qwen2.5:0.5b` model.
The runtime archive checksum was rechecked:
`fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130`.
The TASK-04-owned process used numeric loopback, cloud disabled, one parallel
request/loaded model, queue limit two and the existing repository model cache.

Initial real completions failed the strict output contract. They were rejected
as `invalid_output`; no canned result or JSON-repair loop replaced them. Passing
the bounded inline schema through the existing gateway made real constrained
generation meet the contract. Schema bytes use the existing attempt/work-unit
ledger and cache key; the gateway still owns all generation policy and fallback.

Final explicit `python -m scripts.rca_smoke` passed around 21:41 IST:

| Observation | Actual result |
| --- | --- |
| Actual restricted Kubernetes negative requests | 12/12 forbidden |
| Actual MCP evidence sources | 5 |
| Real Ollama schema-valid response | hypothesis |
| Known evidence IDs | e1, e2, e3, e4, e5 |
| Identical analysis repeat | Gateway cache hit |
| Complete `rca.run` through MCP and gateway | hypothesis |
| Entire acceptance duration | 11.848 seconds |

The duration includes operator RBAC/token setup, denial requests, synthetic
traffic, actual collection, generation, cached repeat and the complete runner.
It excludes runtime/model download and initial cluster startup. The runtime and
model were already cached. **This is boundary/structure acceptance, not causal
accuracy, token-billing, throughput, MTTR or TASK-06 benchmark evidence.**

## Changed application image

The Dockerfile copies the Python source, so the final source was built separately
as `platform-aiops-demo:task04`. No new container or deployment was added, and
TASK-02/03 image tags were preserved. The Dockerfile and existing workload security
controls retain digest pinning, non-root execution, dropped capabilities, read-only
filesystem and resource limits.

- Final Docker image/index ID:
  `sha256:f02a9adee2087bcc1efb38ff23304104eef879aba4f6b9b4e32aeef3dcbe8ab0`.
- Offline Trivy image scan, source Docker, vulnerability scanner: **zero
  HIGH/CRITICAL**, exit 0, Alpine 3.24.4 and installed Python packages.
- Cached DB snapshot: 9 December 2026; no waivers or ignored unfixed findings.
- Normal build reused pinned dependency-install layers. No cold fully offline
  image-build guarantee is claimed. Native Ollama/model weights and existing
  telemetry backend images are outside this application-image scan.

After live acceptance, four additional negative cases covered an API ignoring
log byte/line limits, oversized headers, and deeply nested model JSON. The final
full gates and separate image scan above include those defensive checks. They
do not change the accepted valid-request path or expand permissions.

## Retained state and limits

The dedicated triage RBAC remains in the local namespace for repeat validation;
issued tokens are short-lived and were not saved. Public CA and redacted projected
acceptance evidence remain under ignored `.cache/local/task04/`. Existing cluster
workloads/telemetry were not removed. The TASK-04-owned Ollama process is stopped
after acceptance; its cached runtime/model remain available for future explicit runs.

Logs: `.cache/task04-check.log`, `.cache/task04-rca-smoke.log`,
`.cache/task04-image-build.log`, `.cache/task04-image-scan.json`, and
`.cache/local/task04/acceptance.json`. Credentials and raw provider output are not
validation artifacts. Native Windows tools needed execution outside the sandbox
after its loader blocked OPA; those blocked attempts were not counted as passes.

Synthetic data remains mandatory. Redaction is incomplete, routing names remain
intact, host/operator code and configuration are trusted, and stdio does not
isolate the operator's filesystem from a malicious local process. RBAC cannot
enforce query/body/time limits or prevent misuse of an exfiltrated pods/log token.
Schema validation and known citations do not establish causal correctness or
defeat semantic prompt injection. Remote structured-output compatibility is
untested. See [the complete contracts and limitations](triage.md).
