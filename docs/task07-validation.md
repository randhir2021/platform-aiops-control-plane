# TASK-07 local validation — 10 December 2026

Branch: `feat/07-idp-crossplane-ephemeral`, based on merged TASK-06 main
`9a3306e69c82197cbf6fa38a3ef4fb8bfbc61c56`. The user explicitly requested this
optional task. **Local acceptance passed. At the initial checkpoint, publication was held: no push, real PR,
merge, cloud provisioning or hosted Actions execution had occurred.** TASK-06's
immediate-merge exception is consumed and does not authorize TASK-07 release.
No TASK-08 work, model calls/downloads, purchases or repository setting changes
were performed. The previous TASK-06 measured benchmark remains 9/10; this task
does not claim a new RCA benchmark or production readiness.

## Actual commands and results

Executed from the repository on Windows with the existing Python 3.13.15 workspace
venv, GNU Make/Git Bash wrapper, Docker Desktop Linux engine and owned
`kind-platform-aiops-task02` context:

```powershell
python -m scripts.idp_prepare --schemas
./scripts/local-windows.ps1 -Targets @('idp-images','idp-render','idp-smoke','lint','security','test')
# After adding namespace-scope/Actions-event regressions:
./scripts/local-windows.ps1 -Targets @('idp-render','idp-smoke','lint','security','test')
```

Preparation verified official SHA-256-pinned Crossplane CLI v2.5.0 and Kyverno CLI
v1.20.0 binaries and locked upstream Crossplane/provider CRDs. Actual Crossplane
rendering ran the pinned v0.11.3 patch-and-transform container and v2.5.0 render
engine. All five resulting objects (XR, Deployment, Service, RDS Instance,
ElastiCache ReplicationGroup) passed strict offline schemas and native Kyverno.
Cloud resources were paused/observation-only plans, never applied/provisioned.

Final required gates passed:

- `make lint`: Ruff checks/format, strict mypy on 32 source files, YAML and Rego.
- `make security`: working-tree/history Gitleaks, 10/10 OPA tests, 33 native
  Kyverno test cases, 51/51 strict offline Kubernetes resources, and Trivy
  configuration/filesystem scans with zero HIGH/CRITICAL findings.
- `make test`: **338 passed**. Coverage is reported as 60% across source and
  operator scripts; the real acceptance is executed separately, outside pytest.
  There is no fabricated 90% coverage claim or new coverage threshold.

Of the 33 Kyverno cases, 31 check passing/denied cloud-plan encryption/tagging/
pause/provider combinations and two assert that unrelated namespaces are skipped.
Negative tests cover missing/false encryption, transit, public DB/password mode,
every mandatory tag missing/empty, actuation/unpause/provider changes. Strict
schema regressions reject unknown typed fields for all seven new custom resource
fixtures, including the XR and both managed resource kinds. Upstream Composition
function input remains free-form; actual composed objects are checked separately.

Both new immutable Docker images passed native Trivy v0.77.0 against the cached
DB updated `2026-12-09T01:22:29.458653649Z`, within the enforced 48-hour limit:

| Image | Version | HIGH/CRITICAL |
| --- | --- | --- |
| Crossplane render engine | v2.5.0 | 0 (Go executable target) |
| patch-and-transform function | v0.11.3 | 0 (Debian and Go executable targets) |

Exact digests, report checksums and target counts are retained in
[sanitized acceptance evidence](task07-acceptance.json). Raw JSON image reports,
render output and final command log remain in ignored `.cache/task07/`.
Application source/Dockerfiles were unchanged; no application image rebuild was
needed. Offline scanner results cannot cover vulnerabilities disclosed later.

## Actual local API acceptance

The operator installed only the new system namespace, tokenless lifecycle SA,
namespace-only ClusterRole/Binding and native admission policy/binding. No
Crossplane controller/provider/cloud identity or existing Kyverno webhook change
was installed. A ten-minute lifecycle token existed only in process memory.

Real Kubernetes API results:

- Seven HTTP 403 denials: foreign namespace name, foreign ownership, excessive
  lifetime, dry-run delete of the existing demo namespace, Pod creation, Secret
  access and namespace patch. Destructive foreign probes used `dryRun=All`.
- A wrong-UID delete of an owned preview returned a real conflict; the namespace
  survived. Deletion requests bind both UID and resourceVersion.
- Repeated ensure retained the same UID and expiry instead of extending TTL.
- After a real six-second wait, the reaper selected the five-second reservation,
  waited for actual namespace absence, and preserved the sixty-second reservation.
- Final cleanup removed both exact test namespaces, without finalizer removal.
  The existing seven Deployment UIDs/generations/templates and Argo desired state
  matched before/after; all original workloads remained ready. No test namespace
  remains. The existing dashboard process was not stopped.

The two initial admission attempts exposed asynchronous policy propagation and
missing-key CEL errors (422). No real test namespace had been created at those
failures. Installation now proves a forbidden dry-run before writes; explicit
metadata checks produce intended denials. The first render also caught the
provider's string-typed ElastiCache encryption flag; the composition/policy were
corrected to match the locked CRD, rather than relaxing schema validation.
Windows image-target trials caught a missing explicit Trivy cache path and native
UTF-8 decoding/output issues. Those were fixed, with an actual UTF-8 subprocess
regression and JSON scan reports, before the final successful gate run.

## Nonpublishing GitHub and remaining limits

Deterministic local transport/event fixtures cover authenticated fixed-origin
reads, immutable head/path binding, author/repository/label checks, malformed and
oversized inputs, HTTP 301/401/403/404/429/500 errors, open/closed/scheduled routing,
and failure before creation when rendering is rejected. They did **not** create
a GitHub PR, call the live GitHub API, execute hosted Actions or provision a runner.
The Actions YAML is checked in for review, with operator opt-in disabled by default.
Hosted Linux CI had not run at the initial checkpoint; the subsequent PR #8
run and discovered portability issue are recorded below.

The live environment is an empty namespace reservation plus real validated cloud
plans, not a running service/database/cache preview stack. No cloud teardown,
database connectivity, local storage encryption or cleanup SLA was established.
The scheduled workflow needs an explicitly installed isolated runner and rotating
projected lifecycle credential. A stolen lifecycle token retains a bounded class
of namespace writes and can cause namespace exhaustion or early deletion of owned
previews; the application count cap is not an admission quota. See the exact
[contract](idp.md) and [trust decision](adr/010-render-only-crossplane-owned-previews.md).

Publication requires a new explicit instruction, fresh applicable checks, GitHub
validation and human review under the roadmap's publication/review policy. This
local checkpoint does not enable any automatic publisher or merge.

## Subsequent TASK-07 publication authorization

After the local checkpoint, the user explicitly instructed: "open pr, merge after
ci success". This authorizes this task's publication and normal squash merge once
all applicable GitHub checks succeed, superseding the earlier local-only hold and
publication/review timing for this release. It does not waive technical/security
checks or repository protection, enable auto-merge, activate the preview runner,
authorize cloud provisioning or start TASK-08. The PR records the actual CI and
merge outcome; the local evidence above remains the pre-publication record.

## PR #8 Linux CI portability correction

The first hosted run passed lint, security and all 337 original regression tests,
then failed `make idp-images` because standalone Make targets could not resolve
the installed `trivy` binary on PATH. No security gate was skipped or waived.
The shared local command launcher now prepends the repository tool directory and
resolves executables explicitly, matching the existing check runner on both
Windows and Linux. A real native-tool regression starts with an empty PATH and
proves the pinned validator still resolves. Local image/render/live TTL acceptance
and lint/security/test gates were rerun with 338 tests. Hosted CI must pass on
the corrected head before merge; the PR is the release-outcome record.
