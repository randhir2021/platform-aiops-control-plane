# Local fault evaluation

TASK-06 evaluates evidence-backed cause classification on five synthetic faults.
It reuses the TASK-04 MCP child, OPA/RBAC, redaction, bounded RCA runner and the
TASK-03 gateway. It does not grant remediation authority to either agent. See
[ADR-009](adr/009-owned-chaos-evaluation.md), [measured scorecard](task06-scorecard.md)
and [validation record](task06-validation.md).

```mermaid
flowchart LR
  Operator[Trusted local operator] -->|Create one owned fixture| Pod[Disposable Pod]
  Pod -->|Status, events, logs only| MCP[Read-only MCP + OPA/RBAC]
  MCP --> Gateway[Bounded local Ollama gateway]
  Gateway --> Report[Validated cause + citations]
  Truth[Fixture ground truth] --> Scorer[Deterministic scorer]
  Report --> Scorer
  Operator -->|Cleanup + healthy probes| Recovery[Recovery evidence]
  Recovery --> Scorer
  Scorer --> Scorecard[Markdown scorecard]
```

## Run

Start the existing Docker Desktop Linux engine and owned TASK-02 cluster; retain
TASK-05's healthy local Argo application. Use the existing Python 3.13 environment,
checksum-pinned native tools and cached Trivy database. The evaluator expects
cached Ollama 0.40.21 and the exact `qwen2.5:3b` digest in
`eval-runtime.lock.json`; it never pulls a model. On Windows it verifies the retained
official archive checksum and executable before starting its own loopback runtime.
On other systems, start the already installed local runtime with that cached model.

```bash
make eval-prepare  # build, offline HIGH/CRITICAL image gate, import by manifest digest
make eval          # two repetitions of each fault; exit nonzero below 90%
make eval-cleanup  # recover an interrupted run's exact owned Pod
```

Windows PowerShell:

```powershell
./scripts/local-windows.ps1 -Targets @('eval-prepare', 'eval')
./scripts/local-windows.ps1 -Targets eval-cleanup
```

Preparation writes the locally built manifest identity to `eval-runtime.lock.json`.
That digest is a local KinD image, not a published registry artifact. Rebuild and
rescan after source changes; digest identities can change with the build inputs.
`make eval` requires the prepared image already in the node cache. Runtime/model
download, cluster startup and image build are excluded from diagnosis/recovery
timings. Missing tools, image, model, API or permissions fail; mocks are not a
fallback. The same scoped ten-minute triage identity is refreshed between five-case
repetitions. Each batch remains subject to token expiry and the finite gateway
budget; authentication failures count as failures, without a diagnosis retry.

The user approved one free larger local model download after the 0.5B failures.
The official 3B manifest declares 1,929,912,432 bytes, under 2 GB; all five referenced
blobs were verified. See [download verification](evaluations/qwen2.5-3b-download.json),
[manifest](evaluations/qwen2.5-3b-manifest.json) and
[Qwen Research License](../schemas/licenses/Qwen2.5-3B.txt). Model weights are ignored
local cache files, never Git artifacts. This is not an Apache-2.0 model license.

For another authorized local installation, start the checksum-verified runtime
with `OLLAMA_HOST=127.0.0.1:11434`, `OLLAMA_NO_CLOUD=1` and `OLLAMA_MODELS` pointing
to the repository's ignored `.cache/ollama/models`, then use that runtime's
`ollama pull qwen2.5:3b`. First compare the official manifest size/digest with the
retained manifest; afterward verify every blob size/SHA-256 and the cached tag's
reported identity against `eval-runtime.lock.json`. A changed tag must fail; never
silently substitute another model. Stop only the runtime you started. Normal
`make eval` never downloads or chooses models, and fails before fault creation if
the exact cached identity is missing.

## Actual faults

Each trial first creates a healthy disposable Pod and verifies three HTTP 200
checkout responses below 500ms. The fault Pod has an opaque random name, container
name `payment`, no mounted service-account token, restricted security context,
read-only filesystem, 250m CPU/48Mi memory limits and a private bounded `/tmp`.
The original deployments and Argo desired state are never the fault target.

| Case | Injection and confirmation | Limits |
| --- | --- | --- |
| OOMKilled | A checkout allocates 256Mi inside a 48Mi cgroup; require actual `lastState.terminated.reason=OOMKilled` | Container OOM, not node memory pressure |
| Bad image | Nonexistent all-zero SHA-256 image, `imagePullPolicy: Never`; require `ErrImageNeverPull` | Missing local image, not registry/network authentication failure |
| DB pool exhaustion | Hold both real SQLite connection leases; a bounded queue acquisition times out and checkout returns 503 | Synthetic two-connection SQLite pool, not PostgreSQL or an external database |
| Latency spike | Checkout actually sleeps 800ms; require measured request duration >=700ms | Synthetic application delay, not a distributed bottleneck |
| DNS block | Pod-only `dnsPolicy: None`, loopback blackhole nameserver and one-second resolver timeout; real service lookup fails, checkout returns 503 | Resolver blackhole, not a CNI-enforced NetworkPolicy |

Logs contain measured duration and natural error messages, not the expected cause
field. Successful requests exceeding a 200ms fixture budget emit a latency warning.
MCP projects only container readiness/restarts/waiting/termination reasons, scoped
events and bounded logs. It omits Pod specs, fixture environment and owner labels. Inference additionally
omits repeated source URLs and top-level routing names; complete source links
and sanitized records remain in the report for citation auditing.
Targeted collection reads the opaque Pod, filters events to that Pod and reads logs
only when its allowed service container is ready. No model-selected tools run.

## Scoring and timing

Every incident uses the same prompt, complete list of cause labels, symptom
definitions and required structured-response schema. The schema is included in
both the prompt and decoder format, following [Ollama structured-output guidance](https://docs.ollama.com/capabilities/structured-outputs). The expected case is supplied
only to the scorer. There is no per-case prompt, answer repair, retry until correct,
keyword classifier replacing inference or cache hit counted as a diagnosis.

Correct means a schema-valid hypothesis with the expected cause, unique valid
evidence citations, and a cited observation containing the matching natural
symptom. Latency additionally requires a parsed numeric duration >=700ms. Unknown,
wrong labels, unsupported citations, transport/model errors, missing planned trials
and failed recovery all count as incorrect. All planned cases must run and clean up;
the seven original deployment identities/templates and TASK-05 desired state must
remain unchanged and healthy. Partial scorecards cannot pass. The deterministic
rubric measures classification and citation support, not semantic correctness of
every word of model prose. Review the exported hypotheses alongside the score.

The default denominator is ten: two runs of all five faults. At least nine must
be correct. This small, fixed synthetic sample is not a population accuracy estimate,
production readiness claim or evidence of general incident RCA ability.

The selected route has a total provider-attempt deadline budget of 30 seconds;
the 3B evaluator uses one local attempt with no fallback. MCP remains bounded at
25 seconds and the full RCA target remains approximately 60 seconds, subject to
OS scheduling. Concise responses and compact routing metadata reduce inference
work without changing the symptom data or the rubric.

Diagnosis seconds start at confirmed fault observation and include MCP collection,
OPA/API reads, local model loading/inference and output validation. This is not
automated time-to-detect. Operator-assisted MTTR starts at the same point and ends
after known-fixture cleanup, a new healthy Pod and three passing checkout probes.
The operator knows how each fixture was injected; the model does not choose or
execute remediation. Recovery duration includes wrong diagnoses when recovery
succeeds. Missing timing stays unknown. Means use recorded durations only.

Prompt/output tokens come from Ollama's `prompt_eval_count`/`eval_count`, separately
from gateway work-unit budgets. Missing metrics stay unknown; cache hits expose no
new token usage. No monetary cost estimate or remote inference is performed.

## Ownership and failure behavior

An OS file lock serializes evaluation, preparation and manual cleanup. A second
run or cleanup cannot interrupt an active evaluator. Before creating any Pod, the
operator persists a strict name/run ownership intent under ignored
`.cache/local/task06/active.json`. After creation it records the UID atomically.
Cleanup checks the exact name, namespace, random run label and recorded UID. A
changed owner/UID or malformed record causes refusal, never adoption or broad
label/namespace deletion. An API response lost after creation remains recoverable
using the saved intent and run label. Trusted local files/operators are in scope;
this is not an isolation boundary against an administrator racing or modifying them.

Every trial uses `finally` cleanup and healthy restoration, including failed RCA
and normal Ctrl+C. Recovery failure stops the suite before the next fault. An
unreachable API cannot be cleaned: retain the ownership record, restore local API
access, then run `make eval-cleanup`. An OS kill/power failure cannot execute
`finally`; the same recovery command removes the exact recorded Pod after the OS
releases the lock. It does not scan/delete unrecorded or foreign resources. Retain
the record when investigating cleanup refusal. Normal exit closes only the owned
port-forward and, if started by this run, the owned Ollama process. A preexisting
runtime is left running. After an OS kill, separately inspect any surviving child
processes before stopping them; cleanup does not kill processes by name.

Reports, partial scorecards and normalized-LF source hashes are saved per run under ignored
`.cache/local/task06/<run-id>/`. Credentials never enter argv, these files or model
prompts. The triage token is short-lived and passed to the MCP child in memory via
a minimal environment. Export selected sanitized reports/metadata and Markdown
for review; retain failed development runs rather than replacing their results.

References: [Ollama token metrics](https://docs.ollama.com/api/generate),
[Pod lifecycle](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/),
[Pod DNS configuration](https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/).
