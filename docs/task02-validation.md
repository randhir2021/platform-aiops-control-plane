# TASK-02 validation record — 9 December 2026

This records local implementation, user-authorized runtime setup and deployment,
functional acceptance, and remediation of the reported application-image findings.
The branch starts from merged main `5cfccb65733f298430fe327b0c9ec08ff4cd1839`.
No Cloud implementation was resumed or transferred. Deployment was limited to the
disposable local KinD cluster. No push, PR, merge, cloud resource creation, or
subsequent roadmap task was performed.

## Initial environment and runtime prerequisite check

- Windows PowerShell, Python 3.13.15 in the existing workspace virtual environment.
- Docker executable/engine: absent from PATH; no Docker installation found in the
  standard Program Files location.
- `wsl --status`: Windows Subsystem for Linux is not installed.
- GNU Make and Terraform: absent from PATH. Terraform is unnecessary for the chosen
  Bash/Python KinD implementation.
- Git Bash: present; `bash -n scripts/local.sh` passed outside the sandbox.
- `python -m scripts.local preflight`: fails closed with
  `Required local tool unavailable: docker; see docs/local-stack.md`.
- No runtime installation, virtualization change, or system security change was
  attempted. No local cluster was created.

## Lint check

`python scripts/check.py lint` passed: Ruff lint/format, strict mypy, YAML lint,
and OPA format. OPA initially could not launch inside the Windows sandbox
(`WinError 623`, Illegal System DLL Relocation); the complete gate passed when
rerun with approved execution outside that sandbox. This did not require changing
the checks or the binary.

## Security check

`python scripts/check.py security` passed outside the sandbox:

- Gitleaks working tree and all local Git history: no leaks.
- OPA authorization regression tests: 7/7 passed.
- Kubeconform strict offline validation: 21 resources valid, no invalid resources,
  errors, or skips. This includes the existing namespace and all rendered kinds,
  including the generated Secret shape.
- Trivy rendered Kubernetes configuration: no HIGH/CRITICAL findings.
- Trivy filesystem scan: no HIGH/CRITICAL findings for runtime/dev Python locks,
  Dockerfile, or namespace configuration, using the prepared offline database and
  check bundle. Trivy warned that Python license detection was unavailable because
  it did not locate a site-packages directory; vulnerability scanning ran.

The kubeconform fixture uses the locked Python base image as a schema-only
substitute for the unbuilt application image. Runtime startup refuses to proceed
without an actual imported application digest and validates its real manifests
before applying them. No running image or Kubernetes admission result is claimed.

## Test check

The final `make check` run passed: **53 tests, 78% measured combined coverage**
(90% for the demo service module). Tests exercise actual loopback HTTP calls
through gateway/order/payment, incoming W3C context, parent/child span linkage,
trace/span-correlated JSON and SDK log records, all fault cases, the 750 ms delay,
invalid inputs, upstream errors/timeouts, and actual protobuf OTLP HTTP exports to
a local test receiver. Lifecycle tests check cleanup ownership, idempotence,
failure cleanup, digest handling, restricted workload invariants, and strict
schema rejection. Backend evidence parsers reject mismatched spans/logs.

These are local process and test-receiver results. They are not evidence that
Collector tail sampling, Tempo/Loki storage/querying, or Grafana works in KinD.

## User-authorized runtime setup

On 9 December the user requested installation and setup of the missing tooling.
The Windows administrator prompt was used for the required WSL/Make installation.
The Docker installer was checked against its package SHA-256 and its valid Docker
Authenticode signature. KinD and kubectl downloads were checksum-verified.

| Component | Verified version or configuration |
| --- | --- |
| Windows | Windows 11 Pro, build 26300, 32 GB host RAM |
| WSL | 3.0.5.0, default WSL version 2 |
| Ubuntu | 24.04.5 LTS; default normal user `dell` |
| Docker Desktop | 4.102.0; WSL 2 engine and Ubuntu integration |
| Docker Engine | 29.10.1, linux/amd64 |
| Runtime allocation | 4 CPUs, 8 GiB configured memory, 2 GiB WSL swap |
| GNU Make | Windows 4.4.1; Ubuntu 4.3 |
| KinD | Repository-local checksum-pinned v0.31.0 |
| kubectl | Repository-local v1.35.12; global v1.37.1 preserved |
| Python | Existing Windows workspace venv, 3.13.15 |

Docker's previous settings were backed up before selecting the WSL 2 backend.
`%USERPROFILE%/.wslconfig` contains the resource caps. No Windows restart was
performed or needed to make the installed runtime operate; a Windows pending
maintenance restart was already present before setup. Ubuntu includes Make, Git,
curl, and CA certificates. Normal-user Docker integration was verified from WSL.
No Linux sudo password was generated or stored; administrative Linux maintenance
can be performed explicitly with `wsl -d Ubuntu-24.04 -u root`.

`python -m scripts.local preflight` now passes. The new PowerShell launcher
`scripts/local-windows.ps1` supplies the project tool paths, Git Bash, and Python
to real GNU Make, then restores PATH. The following ran successfully:

- `./scripts/local-windows.ps1 -Targets prepare-local`: downloaded the pinned
  Python/node images and built `platform-aiops-demo:task02`.
- `./scripts/local-windows.ps1 -Targets check`: lint, offline security, and all
  44 tests passed, with 77% combined coverage.
- A disposable application-image container passed Linux imports, UID 65532,
  read-only root filesystem (`EROFS`), health/payment calls, and the default fault
  guard, with networking disabled and all capabilities dropped. It was removed.
- `kind get clusters`: no clusters. `docker ps`: no running workload containers.

These checks establish tool and image-build readiness. They do not measure
Kubernetes startup or prove Collector/Tempo/Loki integration. No cloud resources,
project Kubernetes workloads, push, PR, or merge was initiated during setup.

## Application image security fix

The original image scan failed with **33 HIGH and 2 CRITICAL findings**: 30 from
the Debian base and 5 from pip's vendored msgpack, setuptools, and urllib3. The
application's own urllib3 pin was already 2.8.0; pip separately carried 2.7.0.
The original report remains at `.cache/windows-setup/application-image-scan.json`
as baseline evidence, not the current result.

The corrected image uses a digest-pinned Python 3.13.18 Alpine base, exact patched
BusyBox/OpenSSL/SQLite APK versions, and the unchanged application dependency
pins. Pip and the separate `ensurepip` recovery wheel are physically removed
after installation. Package databases are retained. No finding suppressions,
`--ignore-unfixed`, or severity reductions were used.

The exact deployed digest was scanned using the same cached Trivy database:

`docker.io/library/platform-aiops-demo@sha256:596764c614ed9bb41476e9c4834980bf018bcf19e5ce1767bc14425a54938ae5`

Result: **zero HIGH/CRITICAL findings**, exit 0. Scanner ImageID, local Docker
identity, and the deployed manifest digest matched. The database was updated on
9 December 2026 at 01:22 UTC and downloaded at 05:28 UTC. This does not certify
absence of vulnerabilities reported after that database snapshot.

The standard-mode verification included a non-root/read-only container control,
absence of pip/ensurepip/setuptools/msgpack and bundled pip wheels, failed attempts
to invoke pip or ensurepip, native Pydantic import, protobuf round-trip, TLS CA
loading, SQLite 3.54.1, and normal/error service behavior. A fresh read-only source
review found no concrete regression. It noted that concurrent external builds
could replace the shared local tag; this task used one builder and verified the
exact scanned/deployed identity. No multi-builder guarantee is claimed.

Before/after scans, runtime control, review, and execution logs are retained in
the target-bound Codex Security artifact collection under `artifacts/image-fix/`.
`make security-image-local` reruns the fail-closed image gate. `prepare-local`
and `up-local` enforce it before creating a cluster.

## Live deployment and acceptance

The user explicitly authorized local deployment and testing after runtime setup.
All seven workloads became Ready with zero restarts. Inspection of admitted pods
confirmed digest pins, UID 65532, read-only roots, dropped capabilities, no service
account tokens, seccomp, no host networking/PID access, and CPU/memory bounds.

Two integration defects were reproduced and corrected: KinD's imported tag needed
an explicit digest alias for CRI, and Grafana provisioning needed an escaped dollar
macro to retain the trace link. The first failed rollout timed out and automatically
removed the cluster, kubeconfig, and ownership marker. Two successive `down-local`
calls passed, followed by successful clean recreation. No shared Docker caches or
unrelated clusters were pruned.

Observed timings on Windows 11/WSL 2, Docker 29.10.1, 4 CPUs, 8 GiB configured RAM,
KinD 0.31.0, Kubernetes 1.35.0, kubectl 1.35.12, and real GNU Make 4.4.1:

| Run | Preparation | Startup through telemetry | Total wall time | Result |
| --- | --- | --- | --- | --- |
| Digest fix, before Grafana link fix | 2.518 s | 140.077 s | 143.462 s | Telemetry passed; link defect found separately |
| Grafana link fix, Debian image | 3.828 s | 139.589 s | 143.915 s | Functional checks passed; image findings remained |
| Security-patched Alpine image | 4.145 s | **142.133 s** | **146.887 s** | Image gate, telemetry, and Grafana checks passed |

These starts used cached host node/base images and application build layers, with
a fresh KinD node and backend registry pulls inside the startup interval. Upstream
registry/proxy caches were not controlled. Runtime installation and initial cold
downloads were not timed; a fully warm backend-node cache was not measured. Total
wall time includes final environment metadata collection after telemetry.

The patched run returned these real responses:

| Fault | HTTP status | Observed latency |
| --- | --- | --- |
| none | 200 | 0.035 s |
| payment-error | 503 | 0.011 s |
| payment-delay | 200 | 0.796 s |
| order-error | 503 | 0.012 s |
| gateway-error | 503 | 0.007 s |

Tempo and Loki returned all three services with matching trace/span IDs for the
error and slow cases. At least five spans were required per retained trace.
Grafana's authenticated Tempo/Loki health checks returned OK, and the provisioned
trace/log links were checked through its API. `make smoke-local` passed again on
the running patched stack; no smoke port-forward processes remained afterwards.

Raw functional evidence is in `.cache/local/{startup,telemetry,grafana}.json` and
the ignored `.cache/acceptance/` history. Security verification artifacts are in
the managed collection described above. The stack is left running locally.

## Limits and publication readiness

The reported application-image findings are resolved and local functional gates
passed. The external Collector/Loki/Tempo/Grafana and KinD node images were not
vulnerability-audited in this application-image fix. Browser UI clicks were not
automated; Grafana health and provisioned link behavior were checked by API.

## Publication queue

Keep this checkpoint local. It is ready for the coordinator's review with the
scope and limits above; no automatic publication or merge is authorized here.
The daily coordinator owns publication at 09:00 Asia/Kolkata, at most one new PR
per local calendar day and one open implementation PR at a time. A published PR
must be at least 24 hours old before human merge eligibility. No later task starts
from this chat.
