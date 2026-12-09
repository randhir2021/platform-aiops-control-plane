# TASK-02 validation record — 9 December 2026

This records the initial local implementation and subsequent user-authorized
runtime setup. Kubernetes acceptance is not complete.
The branch starts from merged main `5cfccb65733f298430fe327b0c9ec08ff4cd1839`.
No Cloud implementation was resumed or transferred. No push, PR, merge, cloud
resource creation, Kubernetes deployment, or subsequent roadmap task was performed.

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

`python scripts/check.py test` passed: **44 tests, 77% measured combined coverage**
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

## Application image security check

The additional cached-database Trivy image scan **failed** at the HIGH/CRITICAL
threshold: **33 HIGH and 2 CRITICAL findings reported** (30 OS findings and 5
Python findings). This is distinct from the passing filesystem/configuration
security gate above. No scanner exceptions or severity reductions were added.
Findings are untriaged, and scanner-reported severity is not a reachability verdict.

The full report is retained at the ignored local path
`.cache/windows-setup/application-image-scan.json`. The scan covered the actual
application image, including base-image content; backend images remain unscanned.
The initial scan warned about third-party SBOM accuracy. Review the evidence and
remediate or substantiate findings before declaring image security accepted.

## Remaining live acceptance

The required Windows/Docker/Make prerequisites are installed and operational.
Runtime installation is no longer the blocker. The existing no-deployment and
publication hold remains in force; this setup did not start the project cluster.

Still unverified:

1. End-to-end `make up-local`, including backend configuration compatibility,
   admission, readiness, resource sizing, and the imported application digest
   reference. GNU Make `prepare-local` and `check` have now passed on Windows;
   they do not replace the cluster startup test.
2. Complete trace and log retrieval from real Tempo and Loki, tail retention of
   error/slow traces, and Grafana data-source navigation/correlation.
3. Measured startup under five minutes with CPU, memory, versions, image/cache
   conditions, preparation time and total wall time recorded. No startup timings
   have been invented. New nodes pull backend images during that interval.
4. Actual repeated teardown/recreation, credential removal, and cleanup after a
   real partial boot failure. Cleanup logic passed mocked-runtime unit tests.
5. Triage/remediation of the application-image findings and scanning of the
   pinned external backend images. The application-image scan has run and failed;
   it must not be described as clean or skipped.

Once cluster execution is authorized, run `make up-local`,
`make smoke-local`, `make down-local` twice, then recreate once more and retain
the generated evidence. Test a real boot failure and confirm only the owned
cluster is removed. Retain actual startup/cache conditions and rerun all gates.

## Publication queue

Keep this checkpoint local and resume the same implementation chat. TASK-02 is
not ready to be represented as fully accepted while live criteria remain open.
The daily coordinator owns publication at 09:00 Asia/Kolkata, at most one new PR
per local calendar day and one open implementation PR at a time. A published PR
must be at least 24 hours old before human merge eligibility. No later task starts
from this chat.
