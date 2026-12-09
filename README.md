# Platform AIOps Control Plane

A local-first DevOps portfolio demonstrating policy-gated AI assistance, read-only
incident triage, and reviewed GitOps delivery. **Current scope: TASK-01 foundation.**
The application stack, agents, and benchmark results are not implemented yet.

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
`python scripts/bootstrap.py`. Without Make, use `python scripts/check.py lint`,
`security`, and `test`.

## Commands

| Command | Purpose |
| --- | --- |
| `make lint` | Ruff lint/format, strict mypy, YAML lint, Rego format |
| `make security` | Gitleaks working tree/history, OPA tests, strict local Kubernetes schemas, Trivy HIGH/CRITICAL findings |
| `make test` | pytest regression tests with coverage reporting |
| `make check` | All three gates; stops on failure |

Missing tools, scanner data, or schemas fail checks. No global coverage percentage
is imposed yet; behavioral changes require meaningful positive and negative tests.
Schema validation does not replace Kubernetes admission or integration tests.

## Architecture

The following diagram describes the **target architecture**. TASK-01 supplies only
the namespace, policy specification, documentation, and validation pipeline.

```mermaid
flowchart LR
    User[Operator] --> Platform[Platform AIOps Control Plane]
    Platform --> Observe[Read-only MCP / telemetry adapters]
    Observe --> Sandbox[KinD: gateway, order, payment]
    Platform --> AI[Policy-gated LLM gateway]
    AI --> OPA[OPA: quotas and authorization]
    Platform --> PR[GitOps pull request]
    Human[Human reviewer] --> PR
    PR --> Git[Protected Git repository]
    Git --> CD[Argo CD / Rollouts]
    CD --> Sandbox
```

The agent cannot bypass the PR boundary. Logs and model output are untrusted;
triage never receives secrets, exec, wildcard permissions, or write verbs.

## Layout and roadmap

`src/platform_aiops/` holds Python packages, `scripts/` validation tooling,
`tests/` regression tests, `deploy/` Kubernetes manifests, `policies/` Rego, and
`schemas/` offline Kubernetes schemas. Architecture decisions are in `docs/adr/`.

| Task | Deliverable | Status |
| --- | --- | --- |
| TASK-01 | Scaffold, ADR-001–004, security baseline, CI | Foundation PR |
| TASK-02 | KinD, instrumented gateway/order/payment, Grafana/Loki/Tempo | Planned |
| TASK-03 | LLM gateway, budgets, cache, PII redaction, Ollama fallback | Planned |
| TASK-04 | Read-only MCP, RBAC, bounded structured RCA | Planned |
| TASK-05 | GitOps PR agent, canary policies, supply-chain verification | Planned |
| TASK-06 | Five fault scenarios, measured RCA/MTTR/token scorecard | Planned |
| TASK-07 | Optional Crossplane self-service and ephemeral environments | Later |
| TASK-08 | Optional right-sizing, autoscaling, dry-run resource reaper | Later |

See [AGENTS.md](AGENTS.md), [SECURITY.md](SECURITY.md), and the
[PR template](.github/pull_request_template.md) before contributing. Work on one
task at a time and merge its reviewed PR before starting the next task.
