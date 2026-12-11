# TASK-08 local validation — 11 December 2026

Branch: `feat/08-finops-autoscaler-reaper`, based on merged TASK-07 main
`cfab8601b39f362b96fe4dc62261a578176f5702`. The user requested the next optional
task after TASK-07 merged. At the initial local checkpoint, publication was held: no TASK-08 push, real PR, merge,
cloud provisioning/deletion, cloud IAM change, paid calls or automation activation
was performed. The separate local MIT-license branch/checkpoint was preserved.

## Actual commands

Executed from this checkout with workspace Python 3.13.15, GNU Make/Git Bash,
Docker Desktop Linux and the existing owned `kind-platform-aiops-task02` context:

```powershell
python -m scripts.finops_prepare --schemas
./scripts/local-windows.ps1 -Targets @('finops-images','finops-smoke')
./scripts/local-windows.ps1 -Targets @('lint','security','test')
```

The first upstream Prometheus v3.16.0 image scan failed on HIGH
CVE-2026-78661: both Go executables bundled x/net v0.61.0. The checked-in
Dockerfile rebuilds both from checksum-locked release source, using pinned Go
1.27.4 and x/net v0.62.0. Both final changed images passed native Trivy with zero
HIGH/CRITICAL findings. No suppression, ignore-unfixed or reduced gate was used.
The database was updated `2026-12-11T01:20:18.653126441Z`; the image helper enforces
an age of at most 48 hours. Exact image IDs/digest and report hashes are recorded
in [sanitized acceptance evidence](task08-acceptance.json).

An initial security run stopped at OPA because two standalone IAM JSON documents
shared a data path. Each now has its own subdirectory, preserving normal recursive
OPA loading. A new regression exposed boto3's shared-session ambient profile
lookup; the SDK now uses an isolated session with disabled profile/config/model
paths and explicit TLS settings. Tests cover environment endpoint/profile/CA/
model-path overrides, transport errors, malformed inventory and exact SDK calls.
These failures were corrected and the affected gates were repeated.

## Real local acceptance

The existing seven original deployments and Argo application/rollout identities,
templates and desired state were healthy before and unchanged after acceptance.
Only the new checkout-owned `platform-finops` namespace was installed. It has two
healthy synthetic worker replicas, a tokenless grant-free identity, a PDB and a
suspended CronJob. The identity is actually denied Deployment patch, Pod delete
and Secret read. No Karpenter/KEDA CRD/controller/NodePool/ScaledObject or cloud
resource was installed. TASK-07 resources were preserved.

Real promtool backfilled 61 one-minute points for one hour into a unique local
TSDB. An actual Prometheus server exposed only a random loopback-published port,
with no scrape or remote-write destinations. Actual PromQL evaluated p95, memory
maximum, source timestamps, completeness and aligned range queries. Synthetic
CPU rose from 100m to 220m; memory from 256Mi to 316Mi. The fifteen-minute trend
projected 250m and 331Mi. From reviewed 500m/512Mi requests, headroom/rounding/
step bounds yielded **400m CPU / 432Mi memory**, two minimum replicas, PDB floor
one and advisory_only=true. No requests were patched or savings measured.

The harness temporarily changed only its owned PDB from minAvailable=1 to 2 with
UID/resourceVersion tests, waited for observed status and verified sizing refusal
at zero allowed disruptions. A real policy/v1 Eviction with server dryRun=All was
rejected with TooManyRequests (429). The budget was restored in finally and both
worker Pod UIDs stayed unchanged. Stale telemetry was separately denied.

A real Kubernetes Job cloned from the suspended nightly CronJob executed the
actual reaper CLI against fresh synthetic inventory in a temporary ConfigMap.
It produced one eligible-expired dry-run candidate and the expected canonical
plan fingerprint. It made zero AWS calls and received no AWS credentials. Job/
ConfigMap cleanup used exact UID/version preconditions; fixture absence was
checked. Only the exact acceptance Docker container was stopped/removed. Raw
Prometheus input/TSDB, PDB snapshot, reports and logs remain in ignored
`.cache/task08/`; the worker/PDB and suspended CronJob remain available locally.

## Required gates and regression evidence

The final `finops-smoke`, `lint`, `security`, `test` run passed on the final source:

- Lint: Ruff checks/format on 94 Python files, strict mypy on 39 source files,
  YAML checks and OPA format.
- Security: working-tree and all-history Gitleaks, 10/10 OPA cases, 33/33 native
  Kyverno cases, **59/59 strict offline resources** with zero skipped schemas,
  and configuration/dependency scans with zero HIGH/CRITICAL findings.
- Tests: **418 passed**, including 80 new TASK-08 cases. Reported pytest coverage
  is 58% across source and operator scripts; actual local acceptance runs
  separately. Sizing module coverage is 98%, metrics adapter 92% and cloud reaper
  80%. No 90% coverage or forecast-accuracy claim is made.
- Both final changed images passed fresh native Trivy scans; the real local
  acceptance passed again after SDK isolation and fixture-absence checks.

The preceding complete run passed 406 tests before the additional SDK isolation
and telemetry-window cases were added. No skipped check is counted as passing.

Behavioral coverage includes conservative trend arithmetic, headroom, memory
spikes, OOM retention, excessive growth refusal, stale/NaN/sparse/gapped telemetry,
foreign/missing/partial series, PDB rounding, selectors, generation and availability.
Cloud tests cover exact account/region/ARN authority, expiry/ownership/protection,
lifetime, unsafe states, stale/paginated/malformed inventory, changed plans,
default write denial, request-token idempotency, missing temporary identity and
SDK failures. Actual SDK Stubber transport fixtures validate request shapes and
**do not establish live AWS authentication, IAM enforcement or deletion behavior**.

Offline schemas cover every new manifest. Unknown spec fields are rejected for
both CRDs, PDB and CronJob; no remote fallback or missing-schema exemption is used.
Manifest checks keep minimum replicas above the PDB floor, KEDA paused, the reaper
suspended/dry-run/tokenless and IAM exact-resource with no wildcard permissions.
Normal gates include pinned SDK dependency scanning and configuration scanning.

## Limits and publication hold

No production utilization, demand forecast accuracy, load test, HA/Spot resilience,
realized savings or cloud cleanup completion was measured. The adapter data is
synthetic, not cAdvisor measurements. OOM/current requests are reviewed operator
input. The live advisor does not discover arbitrary workloads or open resource
PRs; desired-state changes remain reviewed GitOps. The earlier RCA classification
benchmark remains 9/10 on ten synthetic trials; TASK-08 does not rerun or generalize it.

Karpenter/KEDA plans remain uninstalled; the AWS EC2NodeClass, telemetry service
wiring, ARM image build, controller IAM and scaling behavior require future work.
Reaper IAM samples were not installed/simulated in AWS. Existing stack service
roles/underlying deletion permissions, races, retained resources and asynchronous
completion require a separately authorized pilot. A zero NodePool budget/PDB does
not prevent involuntary Spot loss or every scaling/deletion path.

No model was started and no paid/cloud resources were used. Existing workflows,
repository protection and schedules are unchanged. The implementation is a local
reference, not production-ready. No further roadmap task or publication is
authorized by this initial checkpoint.

## Subsequent TASK-08 publication authorization

On 11 December 2026, the user explicitly instructed: "create a pr and merge".
This authorizes TASK-08 branch publication and a normal squash merge after all
applicable checks pass, superseding the initial local-only hold and the review
timing for this release. Required repository checks and protection remain in
force; auto-merge is not enabled. A fresh local lint/security/test run passed
with 418 tests before publication. The PR records the actual hosted CI and merge
outcome. The acceptance JSON is the original local-checkpoint evidence.

This release instruction does not authorize cloud provisioning/deletion,
Karpenter/KEDA installation, reaper activation, paid operations, repository
setting changes or a further roadmap task. The separate MIT-license checkpoint
remains outside this task's diff.
