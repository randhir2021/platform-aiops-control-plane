# TASK-05 local validation — 10 December 2026

Branch: `feat/05-ai-deployment-agent`, based on TASK-04's merged main
`605009f7cc89f2ee7b25192216f2bf14db708728`. Requirements were read from
Codex Scheduled Tasks, row 13 (private planning source; URL omitted from public documentation).
All dates/times here use Asia/Kolkata. Work uses the existing Python 3.13 workspace
venv, GNU Make/Git Bash launcher, Docker Desktop Linux engine, repository native
tools/cache, and preserved `kind-platform-aiops-task02` cluster.

## Required gates

Actual command:

```powershell
./scripts/local-windows.ps1 -Targets @('lint','security','test')
```

- Lint: Ruff, formatting, strict mypy, YAML lint and OPA formatting passed.
- Security: Gitleaks working tree/history, OPA tests, strict offline kubeconform,
  Trivy configuration and dependency/misconfiguration scans passed. Kubeconform
  validated 35 resources in 11 files, with zero invalid/error/skipped resources.
- Regression tests: **233 passed**, zero skipped. Tests exercise both release and
  rollback, retries after partial uploads/PR-request failures, stale main, modified
  branches, conflicting proposals, pagination, invalid credentials, malformed HTTP
  and JSON, size limits, denied authority, native failure paths, stale/future DB
  metadata, modified archive/layer/key inputs and every golden-signal threshold.
- Unknown spec fields fail every introduced CRD schema. A nested analysis-Job
  container typo also fails strict offline schema validation.

The production GitHub HTTP adapter was exercised against a deterministic loopback
wire fixture with an asserted fixed TLS origin/configuration and injected synthetic
credential. Separate API contract fixtures validate PR/file payloads and idempotency.
**During local acceptance no real GitHub PR was opened, no real token permissions
were verified, and no push or remote write occurred.** Local fixtures are not
evidence that the deployment agent can publish against a real GitHub account.

## Images and toolchain

Actual command:

```powershell
./scripts/local-windows.ps1 -Targets gitops-build
```

The build invokes real Docker builds, native offline Trivy HIGH/CRITICAL gates,
KinD imports and containerd/CRI digest resolution. Six runtime images passed with
zero reported HIGH/CRITICAL findings: application, Argo CD, Redis, Kyverno admission,
Kyverno init and the official Argo Rollouts controller. Actual final manifest
digests are in `gitops-runtime.lock.json`, with source image pins in
`gitops-images.lock.json` and the controller Dockerfiles. Reports are ignored
`.cache/local/task05/*-scan.json`. Previous TASK-02/03/04 image tags were preserved.

Initial upstream scans failed; the findings were corrected rather than waived:

- Redis: patched the reported busybox, OpenSSL, musl and zlib packages with exact
  available fixed versions while retaining package inventories.
- Argo CD: removed unused Git LFS/Kustomize executables carrying reported Go
  dependency/stdlib findings. The allowed source format is a plain JSON directory.
- Kyverno: rebuilt admission/init binaries from checksum-locked v1.20.0 source,
  with go-jose v4.1.6 and x/net v0.62.0, using a pinned Go 1.27.4 builder.
  Unneeded background/cleanup/reporting controllers were not installed.
- Added the already-pinned `structlog` runtime dependency required by the analyzer's
  shared host-library imports; the earlier actual Job failure was not counted as a pass.

No suppression, ignore-unfixed, scanner bypass or package-inventory deletion was
introduced. Trivy's cached DB UpdatedAt is 9 December 2026 01:22:29 UTC; preflight
rejects either UpdatedAt/DownloadedAt older than 48h or future timestamps. These
results say nothing about vulnerabilities absent from that snapshot. The Kyverno
base identifies as Alpine edge; Trivy emitted an OS lifecycle warning. No production
support or readiness claim is made.

Cosign v3.1.6 and Argo CD CLI v3.6.6 are SHA-256 pinned for Windows/Linux in
`scripts/tools.lock.json`. Controller install manifests are checksum-locked in
`scripts/gitops.lock.json`. New CRD schemas derive from those inputs; no schema
download or missing-schema skip is used during normal validation.

## Real local acceptance

Actual operator commands:

```powershell
./scripts/local-windows.ps1 -Targets gitops-install
./scripts/local-windows.ps1 -Targets gitops-smoke
```

The complete runner **passed**, with evidence in ignored
`.cache/local/task05/acceptance.json` and `.cache/task05-smoke-complete.log`.
Partial/failed diagnostic runs above are not counted as passes.

| Actual acceptance | Observed result |
| --- | --- |
| Cosign + Trivy preflight | Three real OCI variants verified and scanned; invalid bundles rejected |
| Deployment-agent credential | Eight actual Kubernetes HTTP 403 responses, including create/patch/update/delete, Secrets, exec, token issuance and another namespace |
| Kyverno admission | Pinned restricted Pod accepted; unpinned, privileged, init-unpinned, malformed digest and ephemeral-unpinned server dry-runs rejected by the policy |
| Healthy canary | Observed 5 → 25 → 100; all three real analysis Jobs succeeded |
| Degraded canary | Failed real analysis, Rollout `Degraded`, `abort=true` |
| Runtime recovery | Stable hash `7f4d847d4c`: 20 replicas; failed hash `574d4fdcf5`: zero replicas |
| HTTP observation after abort | Ten HTTP 200 responses with stable revision through an operator loopback port-forward selecting `delivery` |
| Reviewed-fixture rollback | Final Application `Synced / Healthy`; Rollout `Healthy` |
| Existing demo | All seven deployment UIDs, generations and pod templates unchanged; all ready |

The four approved synthetic fixture commits were:
`8fb8d947a39859a6f7889ae10e0ed3862411b0a0` (baseline),
`aba2b387567209af5b0b99d6434593c4f2938b9a` (healthy),
`04a8919161a1105aa4f2bc149232f80546223ca8` (degraded), and
`8d8e7a728c53f96e7f05bbbb9f1b1da5238b428a` (rollback).
These are isolated local Git history, not pushes or real GitHub PRs. The final
Application revision is the rollback commit. The agent never received operator
credentials; only operator lifecycle code created the fixture and installed resources.

New vendor roles have default admin/view aggregation labels removed. Actual default
admin/view role inspection found no Kyverno aggregation grants. Controller identity
permissions remain distinct from the unprivileged deployment-agent identity.
The synthetic signing private key was deleted; short-lived tokens were never saved.
Task controllers, healthy task workloads, the read-only fixture and dashboard are
retained for inspection. TASK-04 RBAC and the seven original workloads remain intact.
Ollama was not started or used for this deterministic TASK-05 flow.

## Diagnosed failures and limits

Real integration exposed and corrected issues that isolated tests did not prove:

- Kyverno v1.20 rejects legacy ClusterPolicy execution. The final implementation
  uses the served v1 CEL ValidatingPolicy API and its corresponding offline schema.
- Platform-only export of a BuildKit attestation index omits referenced blobs.
  Final local builds use complete single-platform manifests without those indexes;
  the verifier rejects missing references, alternate Docker scan manifests, links,
  path traversal, duplicate archive names and ambiguous multi-image roots.
- Trivy accepts OCI layouts, not OCI tar inputs on this Windows runtime. Its OCI
  reader also interprets a drive colon as a tag. Verification now snapshots and
  validates uncompressed OCI tar bytes, materializes only validated file names into
  a private layout, scans a relative layout path and gives the native tool a private
  temporary directory. Scanner errors remained failures throughout diagnosis.
- A static HTTP Git fixture did not provide Argo CD's required Git protocol. The
  final synthetic source uses a read-only Git daemon, with receive-pack disabled.
  An explicit Argo comparison-refresh hint is needed for each approved fixture commit.
- Namespaced Rollouts startup requires ingress reads and a field-selected watch of
  its single optional notification Secret. Those narrow reads were added only to
  that controller identity. Agent/analysis identities receive none of them.
- Interrupted tests can require stable-capacity restoration before another update.
  The observer permits ten minutes per phase; runtime progress/analysis limits
  remain 180/45 seconds, respectively. Earlier observer timeouts were failures.

This is replica-based canary capacity, not exact weighted HTTP routing. Synthetic
request-slot saturation is not host CPU/memory telemetry. Application-emitted
revision/timestamp/saturation signals are assertions, not independent trusted SLO
measurements. There is no production readiness, RCA accuracy, MTTR, paid-model,
benchmark, cloud, or registry-publication claim. See [contracts](gitops.md) and
[ADR-008](adr/008-policy-gated-gitops-canary.md).

## Dashboard and publication

Argo CD Core's operator dashboard was started on
[http://127.0.0.1:8080](http://127.0.0.1:8080) and returned HTTP 200. It uses the
existing local Kubernetes operator identity, without a separate admin-password
login. It is loopback-only, separate from the deployment agent. Restart with
`./scripts/local-windows.ps1 -Targets gitops-dashboard`; the initially started
process ID is in ignored `.cache/local/task05/dashboard.pid`.

**Initial checkpoint: publication was held.** No push, real/test PR, merge, cloud deployment, protection
change or automation change was performed. TASK-05 GitHub CI was not run because
this branch was not published. TASK-04 PR #5 consumed 10 December's
publication allowance and its one-time exception. The coordinator's next possible
publication window is **09:00 IST, 11 December 2026**, after passing checks, with at
most one managed PR per local date and one open managed implementation PR. A future
PR must age at least 24h before human merge; never auto-merge. TASK-06 remains
unstarted until TASK-05 actually merges. Optional TASK-07/08 still require instruction.

After the local checkpoint, the user explicitly instructed **"open pr and merge"**
on 10 December. That new authorization supersedes the initial local-only, date and
PR-age holds for this TASK-05 release. Publication proceeds through an implementation
PR, with passing GitHub CI and a checked head before squash merge. The prior hold
above remains a historical record, not the current release instruction. Actual PR,
CI and merge outcomes are available in GitHub. This authorization does not change
repository protection, enable auto-merge/automations, authorize cloud deployment,
or start TASK-06. Deployment-agent release-intent PR acceptance remains fixture-only.

Publication subsequently completed as [PR #6](https://github.com/randhir2021/platform-aiops-control-plane/pull/6),
with passing GitHub CI and GitGuardian, then normal squash merge to
`dc436edc7258c7560a1d4164400c6dea9cf9196e`. Local main was synchronized cleanly.
The user then explicitly instructed TASK-06 to start. TASK-05's release exception
is consumed and does not publish, merge or waive acceptance for TASK-06.
