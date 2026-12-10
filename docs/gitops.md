# TASK-05 GitOps and canary contracts

The deployment library imports no Kubernetes client, lifecycle script, kubeconfig,
shell executor or model. It offers `GitOpsAgent.propose(authority, intent, verify)`.
The host must authenticate its caller before constructing `Authority`. This is a
library trust boundary, matching TASK-03/04; there is no HTTP authentication server.
Do not deserialize Authority, verifier callbacks or transport configuration from
model/user JSON. A model may suggest a release; only the host can authorize it.

## Trusted host call

`Intent` accepts exactly release/rollback, the current and desired digest, and a
40-character base commit. Images are restricted to the local demo repository and
complete lowercase SHA-256 digests. Principal actions and allowed digests come from
trusted immutable configuration. Rollback is subject to the same preflight as release.
No-op, unauthorized, stale-base and malformed requests fail before Git writes.

Construct `GitHubTransport` with a short-lived injected `SecretStr` credential for
the single repository. A fine-grained GitHub App installation token needs Contents
read/write and Pull requests read/write; it does not need Actions, Administration,
merge or Kubernetes privileges. Remove the environment value after loading it.
Never put a token in argv, configuration files or logging. Host code can still misuse
its own token: Python objects and application checks do not constrain stolen tokens.

Configure the verifier from `platform_aiops.preflight`: pinned Cosign/Trivy paths,
the repository scanner cache, a trusted public key and its independently configured
SHA-256 fingerprint. Bind each allowed image to operator-controlled local OCI archive,
signed artifact statement and Sigstore bundle paths. The callback must call
`verify_artifact`; a success stub is not a verifier. Signing authority/private keys
do not belong in the deployment agent. Only the acceptance operator generates a
disposable encrypted synthetic key, deletes it in `finally`, and retains public evidence.

Cosign v3.1.6 verifies the bundle with the pinned local key and explicitly omits
transparency-log verification because signing is fully offline. This does not prove
builder identity, provenance, registry ownership or signature publication. The signed
statement binds the exact OCI archive to the desired manifest. Recursive SHA-256
verification binds all referenced manifest/config/layer bytes. Trivy scans that same
snapshot, with no download, suppression or ignore-unfixed flag. Missing metadata,
future timestamps, or UpdatedAt/DownloadedAt older than 48h deny preflight. Refresh
the cache through the existing bootstrap when required; never change the clock or
age limit to pass. A fresh database can still miss unknown vulnerabilities.

Errors contain closed codes, not tool output, HTTP bodies, tokens or validation input.
Native verification/scan each has a 120s timeout. Uncompressed OCI tar archives are at most 512MiB,
statements 4KiB, signature bundles 64KiB. Paths and tools are trusted host inputs.

## PR contract and retries

The only remote destination is `api.github.com` with verified TLS, no proxy or redirect.
The repository is fixed; the only changed file is `deploy/gitops/rollout.json` and
the only edit is its sole `canary` container image. The client preserves the reviewed
base document. It branches at the exact expected main commit, uses the Contents API
file-SHA guard, checks one commit/one modified file and exact output bytes, and
rechecks main before creating a draft PR. Remote responses are bounded to 256KiB;
socket timeout is 5s (OS DNS resolution is not a hard wall-clock deadline).

Branches are `aiops/task05-<24 hex intent hash>`. Repeating an unchanged intent returns
the matching open PR after re-verification. A branch created before a failed upload,
or an uploaded file before a failed PR request, can resume safely. Conflicts, foreign
heads, moved main, an unrelated open managed proposal, paginated results, network
uncertainty or authorization errors require inspection/retry, never force-push or
deletion. There is no automatic retry loop. GitHub cannot atomically lock all later
branch/main changes; required checks and human review must assess the final head.
Trusted hosts must serialize proposals. Separate client instances can race the
list/create sequence; the GitHub API provides no atomic repository-wide PR lock.
The publication coordinator remains responsible for global spacing/open-PR rules.

No real GitHub operation is part of this task's acceptance. Deterministic local
transport fixtures, including a loopback HTTP fixture, verify the request contract
and error paths. A successful fixture is not a published PR or proof of real token
permissions. The initial implementation phase did not push, create test PRs or merge.
Later implementation-PR publication and merge require separate user authorization;
they do not establish that the deployment agent created a real release-intent PR.

## Controllers, analysis and automatic recovery

Operator-owned resources live in `deploy/gitops-operator`; reconciled desired state
lives in `deploy/gitops`. Install namespaces, controller RBAC and policy before
creating the Application. Production-shaped source configuration names only this
repository, `main`, the JSON directory and `platform-delivery`. The local acceptance
substitutes one fixed cluster-local, read-only `git://` fixture URL in operator configuration.
It does not fetch arbitrary intent/model URLs or publish repository changes.

Argo CD cannot write into `platform-aiops`. Its cluster entry explicitly sets only
`platform-delivery`, disables cluster-resource management and respects RBAC. AppProject
allows only Rollout, AnalysisTemplate and Service. No pruning or self-heal is enabled.
The namespaced Rollouts controller has no cloud, ingress-write or service-mesh grants.
Its required startup informers have read-only ingress access and get/list/watch
restricted to the single optional `argo-rollouts-notification-secret` name; no such
Secret is provisioned. The agent and analysis Jobs receive none of these permissions.
Kyverno is a separately trusted admission installation with upstream controller RBAC;
its webhook policy matches only the two TASK-05 namespaces. The empty policy-test
namespace permits a real Kyverno privileged-container denial without PSA intercepting
the probe first; acceptance uses server dry-runs and creates no probe Pods.

At each 5/25/100 step an immutable, tokenless Job sends 20 synthetic requests to the
Rollouts-managed latest-hash service, with one-second request timeouts and 50ms pacing.
Each response must contain the expected pod-template hash, a timestamp at most five
seconds old, and a finite saturation value. The Job computes end-to-end p95 latency,
error fraction and observed request rate. Promotion requires all of:

| Signal | Required bound |
| --- | --- |
| Request evidence | At least 20 requests, correct revision, fresh valid signals |
| Traffic | At least 5 requests/second |
| Errors | At most 1% |
| p95 latency | At most 500ms |
| Saturation | At most 0.8 of the demo's eight in-flight request target |

The timestamp/revision/saturation are application assertions, not independent trusted
telemetry. Twenty probes are a demo check, not statistical SLO assurance. There is
no Prometheus deployment or production golden-signal claim. The stable and canary
services isolate analysis; `delivery` selects all serving replicas. Twenty replicas
give nominal capacity weights of 1/5/20. There is no exact HTTP traffic weighting.

Any failed analysis or analysis infrastructure error aborts; `failureLimit=0`,
`consecutiveErrorLimit=0`, Job backoff=0, active deadline=45s. Progress timeout=180s
also aborts. The controller returns to the last stable ReplicaSet, scales the failed
canary to zero, and leaves the Rollout Degraded/aborted. This is the automatic
runtime revert. No agent, model or recovery process writes desired deployment state.
The failed digest remains in Git until a newly verified rollback PR is reviewed and
merged. Recovery cannot restore an initial deployment without a stable revision,
or automatically undo a regression discovered after full promotion.

## Explicit local lifecycle

Use the existing Python 3.13 workspace venv, GNU Make launcher and KinD cluster:

```powershell
./scripts/local-windows.ps1 -Targets gitops-prepare
./scripts/local-windows.ps1 -Targets gitops-build
./scripts/local-windows.ps1 -Targets gitops-install
./scripts/local-windows.ps1 -Targets gitops-smoke
./scripts/local-windows.ps1 -Targets check
```

Preparation downloads only checksum-locked official manifests; normal gates never
download schemas. Bootstrap now also installs checksum-pinned Cosign and the Argo CD
CLI. The build
command uses pinned controller bases/source/package versions, scans final images,
imports them and writes the actual local manifest digests to `gitops-runtime.lock.json`
and the rollout/analysis manifests. Rebuilding changes those files for review.
No registry is started or published to. Local digests require these KinD cache imports.

Installation refuses to adopt pre-existing task namespaces without this checkout's
ownership marker. It installs only new task resources and does not create the
Application until explicit acceptance. Acceptance builds healthy/degraded image
variants, signs and scans all their exact OCI bytes, checks actual deployment-agent
403 responses and admission denials, serves synthetic history with receive-pack disabled, observes real
Argo CD/Rollouts behavior and saves `.cache/local/task05/acceptance.json`. Operator
commits in that isolated fixture simulate reviewed merges; they are not real GitHub
PR acceptance, publication, or a bypass for the actual repository's review policy.

Stop only owned port-forwards/test processes and retain the healthy task resources
for inspection. No automatic destructive cleanup is provided. To retire this task,
an operator must inspect the ownership marker and remove the task Application first
without cascading deletion, then its known resources/namespaces and specific policy.
CRDs and shared controller RBAC require an explicit dependency check before removal.
Never run `down-local` to clean up TASK-05: that would remove the preserved demo.

Read [the validation record](task05-validation.md) for actual results and limitations.

## Argo CD dashboard access

This is Argo CD Core, with no separately installed API/login server. Start its
operator dashboard with `make gitops-dashboard`, or on Windows
`./scripts/local-windows.ps1 -Targets gitops-dashboard`, then open
[http://127.0.0.1:8080](http://127.0.0.1:8080). The verified v3.6.6 native CLI
uses the project kubeconfig and explicit context/namespace. It listens only on
loopback and uses the operator's existing Kubernetes authority, without a separate
admin-password login. The dashboard belongs to the operator, not the deployment
agent. Do not expose it on another address or use its actions to bypass Git review.
Ctrl+C stops a foreground dashboard. This task's initially started hidden dashboard
has its process ID in ignored `.cache/local/task05/dashboard.pid`; verify that the
ID still names this `argocd` process before stopping it. Dashboard logs are ignored.
