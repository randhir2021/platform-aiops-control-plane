# Run the local TASK-02 stack

## Prerequisites

Use x86-64 Linux with Python 3.13, Bash, GNU Make, a running Docker engine using
Linux containers, and kubectl 1.34–1.36. Start with roughly 4 CPUs, 8 GiB RAM and
10 GiB free disk for the runtime; these are planning estimates, not measured
minimums. Install the pinned Python dependencies and run the repository bootstrap
to obtain checksum-verified KinD v0.31.0 and validators. Image digests are recorded
in `images.lock.json`; tool checksums are in `scripts/tools.lock.json`.

On Windows, Docker Desktop with a working Linux container backend or a separate
Linux machine is required. WSL alone is not a Docker engine. This repository does
not install Docker/WSL, enable virtualization, or change system security settings.
GNU Make recipes need Bash. The PowerShell launcher selects GNU Make for Windows,
Git Bash, the workspace Python 3.13 venv, and the repository's pinned tools:

```powershell
./scripts/local-windows.ps1 -Targets check
./scripts/local-windows.ps1 -Targets prepare-local
```

The launcher has also exercised `up-local`, `smoke-local`, and repeated
`down-local` on the configured Windows/WSL 2 host. See the validation record for
actual timings and the exact tested image. The launcher restores PATH afterwards,
so the system-wide kubectl remains available to other projects. Run its targets
from PowerShell; do not dot-source it. See the current
[validation record](task02-validation.md).

## Boot, verify, and clean up

```bash
make prepare-local              # optional explicit cold preparation
make up-local                   # preparation also runs automatically
make smoke-local                # repeat end-to-end verification
make down-local                 # safe to repeat; only the owned project cluster
```

An activated virtual environment supplies `python`; otherwise set `PYTHON` to its
interpreter path. Equivalent commands are `python -m scripts.local prepare`,
`python -m scripts.local up`, `python -m scripts.smoke`, and
`python -m scripts.local down`. The bootstrap wrapper `scripts/local.sh` selects
the repository's `.tools/bin` and runs the same lifecycle implementation.

The cluster name is `platform-aiops-task02`, and its kubeconfig is
`.cache/local/kubeconfig`. Commands use the explicit `kind-platform-aiops-task02`
context and never the operator's default context. A preexisting cluster is
rejected. A per-checkout ownership marker prevents deleting an unrelated cluster
with the same name. Keep that marker until cleanup completes. If it is lost,
inspect the named cluster manually rather than disabling the ownership check.

Startup automatically runs the smoke verifier. It checks healthy traffic, each
service error, and the payment delay, then retrieves the payment-error and
payment-delay traces from Tempo and their logs from Loki. It requires all three
services, at least five spans, and matching trace/span IDs in the log bodies.
It also checks Grafana health. An absent runtime or missing evidence fails;
startup errors attempt cleanup and preserve the original error. Successful smoke
forwards terminate automatically. Local ports 18080, 13200, 13100, and 13000 must
be free.

Successful runs write `.cache/local/telemetry.json` containing all five response
statuses/timings and the retained traces/logs. `.cache/local/grafana.json` records
authenticated data-source health and provisioned link checks; the generated
credential stays in memory. `.cache/local/startup.json` contains actual timing,
image references, Docker
resources/version, KinD and kubectl versions. These files are ignored by Git.
Cleanup verifies that the project cluster is absent and removes its kubeconfig
and ownership marker. It retains evidence and shared Docker image/build caches;
it never prunes images, volumes, networks, or other projects.

## Timing and downloads

`prepare-local` inspects/caches the pinned Python and KinD node images and builds
the demo with a fully pinned runtime requirements file. It then runs the local
Trivy image gate and fails on any HIGH/CRITICAL finding, including unfixed ones.
This gate needs the bootstrap's offline scanner cache and runs before any
cluster is created. `make security-image-local` reruns it independently.
Cold image/package
downloads need internet access. A repeated preparation uses Docker's image/build
cache. Base-image pinning and dependency versions fix the inputs; the resulting
local app digest is measured after import, not fabricated in source control.
The Python 3.13 runtime uses a digest-pinned Alpine base and exact patched APK
versions. Pip and its `ensurepip` recovery wheel are removed after installing the
locked application dependencies; package installation is a build-time operation.

The startup clock begins after preparation and stops only after telemetry is
retrieved. It includes KinD creation, local image import, backend image pulls,
readiness, traffic, and the tail-sampling wait. Backend images are pulled by the
fresh node using their true registry digests; host Docker archives are not used
as substitutes for those registry index digests. Fresh nodes therefore still
need registry access. This is not an offline cluster bootstrap.

The evidence records both preparation and total wall time. A cached node/app
build is different from a warm containerd backend cache; do not describe one as
the other. To claim fully cached startup, measure with the actual node image
cache conditions and state how that cache was prepared. The five-minute target
is enforced on the recorded startup interval, and a slower run fails with its
evidence retained. The corrected application completed startup and telemetry
verification in 142.133 seconds on the documented Windows/WSL 2 host, with
4.145 seconds of preparation. This used cached host inputs and a fresh KinD node
whose backend images were not preloaded. It is not a fully cold toolchain/download
benchmark or a fully warm node-cache benchmark. See the validation record.

## Inspect Grafana and generate traffic

```bash
export KUBECONFIG="$PWD/.cache/local/kubeconfig"
kubectl --context kind-platform-aiops-task02 -n platform-aiops \
  port-forward --address 127.0.0.1 service/grafana 3000:3000
```

Open `http://127.0.0.1:3000` and sign in as `demo-admin`. Retrieve the generated
password locally in a separate terminal; do not paste it into chats or commits:

```bash
kubectl --kubeconfig .cache/local/kubeconfig --context kind-platform-aiops-task02 \
  -n platform-aiops get secret grafana-admin -o jsonpath='{.data.password}' | base64 --decode
```

The password is generated in memory on each boot and injected through stdin; it
is never a command-line literal or stored in a checked-in file. Grafana's Tempo
and Loki data sources are provisioned. Explore logs with
`{service_namespace="platform-aiops"}` and use the derived TraceID link for a
retained trace. Correlation is backed by JSON trace/span IDs and OTLP identifiers.

In another terminal, forward gateway port 8080 to loopback 18080 using the same
kubeconfig/context. Then issue:

```bash
curl -i http://127.0.0.1:18080/checkout
curl -i -H 'X-Demo-Fault: payment-error' http://127.0.0.1:18080/checkout
```

| `X-Demo-Fault` | Response | Behavior |
| --- | --- | --- |
| `none` or absent | 200 | gateway → order → payment |
| `gateway-error` | 503 | gateway fails before calling order |
| `order-error` | 503 | order fails before calling payment; gateway propagates status |
| `payment-error` | 503 | payment fails; order and gateway propagate status |
| `payment-delay` | 200 | payment sleeps 750 ms; full trace retained by latency policy |
| Any other value | 400 | no injection or downstream request |

Only exact role-specific paths are accepted: `/checkout`, `/order`, `/pay`.
`/healthz` is uninstrumented. Fault injection requires `DEMO_FAULTS_ENABLED=true`,
set explicitly in the demo manifests; otherwise non-`none` faults return 400.
`SERVICE_NAME`, `PORT` (default 8080), and `DOWNSTREAM_URL` configure each process.
Gateway/order require a downstream URL. Upstream calls time out after two seconds;
unavailable upstreams return 502 and timeouts return 504. Recreating the cluster
restores the documented configuration.

## Local validation and limitations

Run `make lint`, `make security`, and `make test` (or `python scripts/check.py`
with each gate on Windows). Offline security renders the actual resource shapes
into a schema-only fixture, validates every new kind with checked-in strict
schemas, scans those rendered resources, and scans pinned Python dependencies
and the Dockerfile. A schema fixture uses the locked Python base image in place
of the locally built app; never deploy `.cache/local-stack.yaml`. Startup renders
again with the actual app digest and validates that runtime manifest before
applying it. Tests include real loopback HTTP and OTLP protobuf transport.

The static gates do not replace live runtime validation. The application image
has its own offline gate, and the live smoke test checks real Tempo/Loki queries,
retained error/slow traces, Grafana backend health, and provisioned correlation
links. It does not automate visual browser navigation or scan the external
backend images. Loki/Tempo are unauthenticated within this
trusted cluster. Workload security restrictions and the privileged KinD node
boundary are described in [ADR-005](adr/005-local-demo-telemetry.md).
