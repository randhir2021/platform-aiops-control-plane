# Platform AIOps Control Plane

A local-first DevOps portfolio demonstrating policy-gated AI assistance, read-only
incident triage, and reviewed GitOps delivery. **Current scope: TASK-08 local
predictive sizing, autoscaling plans and a dry-run cloud-stack reaper.** TASK-07
merged in PR #8 with local Crossplane rendering and owned namespace TTL checks.
TASK-06 merged in PR #7 with live classification acceptance at 9/10 (90%). TASK-05 merged in
PR #6. Three instrumented sample services, local observability, a bounded LLM
gateway, scoped MCP/RCA and policy-gated canaries remain included. See
[evaluation contracts](docs/evaluation.md), [actual TASK-06 validation](docs/task06-validation.md),
[GitOps contracts](docs/gitops.md) and [triage contracts](docs/triage.md).
TASK-07 renders service/DB/cache plans without cloud provisioning; see
[IDP contract](docs/idp.md) and [actual validation](docs/task07-validation.md).
TASK-08 adds advisory resource proposals, real local Prometheus/PDB checks,
render-only Karpenter/KEDA manifests and a suspended nightly reaper. No cloud
autoscaling, stack deletion or realized savings is claimed. See the
[FinOps contract](docs/finops.md) and [actual validation](docs/task08-validation.md).

## Quick start

Use Python 3.13, Git, and GNU Make on x86-64 Linux:

```bash
python -m venv .venv
source .venv/bin/activate
bash scripts/bootstrap.sh
make check
pre-commit install
```

Bootstrap needs internet access; subsequent lint, security, and test checks use
installed tools and cached scanner data offline. Native binaries are pinned and
SHA-256 verified. No root permissions or cloud account are required. See
[Cloud environment setup](docs/cloud-environment.md).

On Windows, activate a Python 3.13 virtual environment, install
`requirements-dev.txt`, run `python -m pip install --no-deps -e .`, then
`python scripts/bootstrap.py`, then `python -m scripts.idp_prepare`. Without Make, use `python scripts/check.py lint`,
`security`, and `test`.

After local Docker/WSL and GNU Make setup, Windows PowerShell can use
`./scripts/local-windows.ps1 -Targets check` or `-Targets prepare-local`. The
launcher selects Git Bash, the workspace Python 3.13 venv, repository-pinned
kubectl/KinD, and Docker Desktop. It restores PATH after each invocation.

## Commands

| Command | Purpose |
| --- | --- |
| `make lint` | Ruff lint/format, strict mypy, YAML lint, Rego format |
| `make security` | Gitleaks working tree/history, OPA tests, strict local Kubernetes schemas, Trivy HIGH/CRITICAL findings |
| `make test` | pytest regression tests with coverage reporting |
| `make check` | All three gates; stops on failure |
| `make prepare-local` | Cache inputs, build the demo image, and fail on HIGH/CRITICAL image findings |
| `make security-image-local` | Rescan the built application image using the offline database |
| `make up-local` | Prepare, create KinD, validate/deploy, verify traces/logs, measure startup |
| `make smoke-local` | Repeat synthetic traffic and retrieve correlated telemetry |
| `make down-local` | Remove this checkout's demo cluster and credentials |
| `make llm-smoke` | Explicit real loopback Ollama fallback/cache/budget acceptance |
| `make rca-smoke` | Explicit local RBAC setup, actual authorization denials, MCP and Ollama RCA |
| `make gitops-prepare` | Cache checksum-locked official controller installation inputs |
| `make gitops-build` | Build, scan and import remediated pinned local TASK-05 images |
| `make gitops-install` | Trusted operator installation in separate local task namespaces |
| `make gitops-smoke` | Real signed-artifact, admission, Git reconciliation and canary-abort acceptance |
| `make gitops-dashboard` | Operator-only Argo CD Core UI on http://127.0.0.1:8080 |
| `make eval-prepare` | Build, offline-scan and import the disposable fault fixture by digest |
| `make eval` | Run five real faults twice through MCP/Ollama; export a measured scorecard |
| `make eval-cleanup` | Recover the exact recorded evaluation Pod after an interrupted run |
| `make idp-prepare` | Prepare checksum-locked Crossplane/Kyverno tools and CRDs |
| `make idp-images` | Pull immutable render images and enforce fresh offline image scans |
| `make finops-prepare` | Verify checksum-pinned Karpenter/KEDA CRDs and offline native schemas |
| `make finops-images` | Build, scan both TASK-08 images and import only the operator into existing KinD |
| `make finops-smoke` | Real local PromQL, PDB eviction denial and offline dry-run reaper Job acceptance |
| `make idp-render` | Actual Crossplane rendering, strict offline schemas and Kyverno |
| `make idp-smoke` | Operator-only namespace RBAC/admission/TTL acceptance and cleanup |
| `make idp-reap` | Reap expired owned namespaces using injected lifecycle identity |

The demo needs a running x86-64 Linux Docker engine, Bash, GNU Make, kubectl
1.34–1.36, and the pinned KinD tool installed by bootstrap. Nothing creates cloud
resources. Read the [local stack runbook](docs/local-stack.md) for fault flags,
credentials, cleanup, timing boundaries, and Windows prerequisites. See the
[actual TASK-02 validation record](docs/task02-validation.md) before treating
integration or startup targets as achieved.

Missing tools, scanner data, or schemas fail checks. No global coverage percentage
is imposed yet; behavioral changes require meaningful positive and negative tests.
Schema validation does not replace Kubernetes admission or integration tests.

## Measured local benchmark

Latest live run: **9/10 (90%), PASS**, using pinned local Qwen 2.5 3B and
compact symptom context. All five real faults ran twice and cleaned up. One
DB-pool provider deadline failure remains incorrect; no retry or error exclusion
was used. This meets the roadmap's fixed synthetic classification threshold.
Earlier failed profiles remain in the validation history.

| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | Prompt / output tokens | Cleanup |
| --- | --- | --- | --- | --- | --- |
| oom_killed | 2/2 | 26.466 | 39.848 | 1320 / 171 | yes |
| bad_image | 2/2 | 23.435 | 33.409 | 999 / 179 | yes |
| db_pool_exhaustion | 1/2 | 28.404 | 41.210 | unknown | yes |
| latency_spike | 2/2 | 22.344 | 34.570 | 1164 / 145 | yes |
| dns_block | 2/2 | 23.185 | 35.531 | 1169 / 121 | yes |

Timings start at confirmed fault observation; MTTR includes known-fixture recovery
and three healthy probes. Tokens are provider-reported, with unavailable usage
left unknown. This small development set does not establish general production
RCA accuracy or autonomous recovery performance. See
[scorecard](docs/task06-scorecard.md), [actual history and limits](docs/task06-validation.md)
and [Loom recording script](docs/task06-demo-script.md). No video was uploaded.

## Architecture

See [LLM gateway architecture and usage](docs/llm-gateway.md) and its
[actual TASK-03 validation](docs/task03-validation.md). Only synthetic data is
supported; redaction is pattern-based, budgets are per-instance work units, and
remote generation is denied without explicit trusted configuration.

The following diagram describes the **target architecture**. TASK-01 supplies the
policy specification and validation pipeline; TASK-02 adds the local demo described
in [its architecture](docs/local-architecture.md). TASK-03 adds the isolated LLM
library; TASK-04 adds the host-side MCP/RCA boundary. TASK-05 implements the local
GitOps/canary boundary described in [ADR-008](docs/adr/008-policy-gated-gitops-canary.md).
TASK-06 adds the explicit operator-owned evaluation in [ADR-009](docs/adr/009-owned-chaos-evaluation.md).

```mermaid
C4Context
    title Platform AIOps Control Plane - Target System Context
    Person(operator, "Operator", "Requests triage and reviews GitOps proposals")
    System(platform, "AIOps Control Plane", "Policy-gated LLM gateway and bounded agents")
    System_Ext(sandbox, "KinD Sandbox", "Sample services, telemetry, and read-only MCP tools")
    System_Ext(github, "GitHub", "Protected main, reviewed pull requests, CI")
    System_Ext(gitops, "Argo CD and Rollouts", "Reconcile approved Git state")
    Rel(operator, platform, "Requests evidence-based triage")
    Rel(platform, sandbox, "Reads scoped telemetry and events")
    Rel(platform, github, "Proposes changes through pull requests")
    Rel(operator, github, "Reviews and approves changes")
    Rel(gitops, github, "Reads approved desired state")
    Rel(gitops, sandbox, "Reconciles workloads")
```

The agent cannot bypass the PR boundary. Logs and model output are untrusted;
triage never receives secrets, exec, wildcard permissions, or write verbs.

## Layout and roadmap

`src/platform_aiops/` holds Python packages, `scripts/` validation tooling,
`tests/` regression tests, `deploy/` Kubernetes manifests, `policies/` Rego, and
`schemas/` offline Kubernetes schemas. Architecture decisions are in `docs/adr/`.

| Task | Deliverable | Status |
| --- | --- | --- |
| TASK-01 | Scaffold, ADR-001–004, security baseline, CI | Merged |
| TASK-02 | KinD, instrumented gateway/order/payment, Grafana/Loki/Tempo | Locally deployed and tested; reported app-image findings resolved |
| TASK-03 | LLM gateway, budgets, cache, PII redaction, Ollama fallback | Merged in PR #4 |
| TASK-04 | Read-only MCP, RBAC, bounded structured RCA | Merged in PR #5 |
| TASK-05 | GitOps PR agent, canary policies, supply-chain verification | Merged in PR #6; local acceptance passed |
| TASK-06 | Five fault scenarios, measured RCA/MTTR/token scorecard | Merged in PR #7; 9/10 local benchmark |
| TASK-07 | Optional Crossplane self-service and ephemeral environments | Merged in PR #8; local render and namespace TTL acceptance passed |
| TASK-08 | Optional right-sizing, autoscaling, dry-run resource reaper | Local acceptance passed; cloud plans uninstalled, reaper suspended |

See [AGENTS.md](AGENTS.md), [SECURITY.md](SECURITY.md), and the
[PR template](.github/pull_request_template.md) before contributing. Work on one
task at a time and merge its reviewed PR before starting the next task.
