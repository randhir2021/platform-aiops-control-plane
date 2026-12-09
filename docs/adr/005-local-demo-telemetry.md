# ADR-005: Disposable KinD demo with OpenTelemetry

Status: Accepted; locally exercised on 9 December 2026

## Context

TASK-02 needs a reproducible service chain, realistic trace/log correlation, and
bounded fault scenarios without a cloud account. The initial Windows environment
had no Docker engine, WSL installation, or GNU Make. The user subsequently
authorized their installation; runtime setup results are recorded in
[the validation record](../task02-validation.md). Subsequent user-authorized local
deployment exercised the service chain and telemetry, including the corrected
image after remediation of its reported HIGH/CRITICAL findings.

## Decision

Use a Bash entry point delegating to a portable Python lifecycle script. Terraform
adds provider/state machinery without managing an additional infrastructure
boundary in this task. Keep a single KinD v0.31.0 control-plane node on Kubernetes
1.35.0, with an isolated kubeconfig and a fixed project cluster name.

Build gateway, order, and payment from the same Python image, running separate
processes/deployments with explicit roles. Manually instrument HTTP server/client
spans using the OpenTelemetry SDK and W3C Trace Context. Send correlated JSON logs
to stdout and OTLP/HTTP. Do not collect host/container logs or mount the Docker
socket into a workload. Fault flags are a closed enum, disabled outside the
explicitly enabled demo deployment.

Use one Collector replica so all spans of a trace reach the same tail sampler.
Retain errors, traces slower than 500 ms, and 10% of healthy traffic. Export traces
to Tempo 2.10 and logs to Loki's native OTLP endpoint. Provision Grafana data sources
for both. No metrics backend is introduced in TASK-02.

Pin registry images by verified registry manifest/index digests. Import the local
application image using KinD, then obtain its manifest digest from containerd;
Docker's image configuration digest is not an equivalent reference. Explicitly
register the named digest alias in containerd and verify CRI can resolve it;
the tested KinD import registered only the tag. Fresh nodes
pull backend images by their pinned registry digests during the measured startup.

Render manifests from one implementation for both offline validation and runtime.
The offline fixture substitutes the locked Python base digest for the unbuilt app
image solely to validate the same resource shapes. It is never deployed. Runtime
startup requires the imported app digest and revalidates all actual resources.
Generate a new Grafana credential at boot and pass the Secret only through stdin.
Smoke verification authenticates to Grafana using that credential in memory,
checks both backend health endpoints, and checks the provisioned trace/log links.
Escape Grafana's derived-field dollar macro in YAML so provisioning preserves it.

Use the pinned Python 3.13 Alpine runtime with exact patched APK package versions.
The Debian baseline contained unresolved OS findings; application pins were
already current, while pip carried older vendored copies. Remove pip and its
`ensurepip` recovery wheel after installing locked wheels. Preserve package
inventories and scan the final filesystem without suppressions. The offline image
gate now fails preparation before cluster creation on HIGH/CRITICAL findings.

## Consequences

All seven workloads run non-root, with a read-only root filesystem, dropped
capabilities, seccomp, no service-account token, probes, resource bounds, and
bounded writable emptyDirs. KinD's control-plane container itself requires the
privileged Linux container support intrinsic to KinD; these workload restrictions
do not apply to that node. This is a trusted, disposable developer sandbox, not a
multi-tenant or production security boundary. No agent RBAC is added in this task.

Only loopback port-forwards expose services to the host. Loki and Tempo have no
authentication inside the cluster. Default KinD networking does not provide
enforced network isolation between workloads. Do not place sensitive data or
untrusted workloads in this cluster. Telemetry is ephemeral and deleted on cleanup.

Offline checks remain network independent after tool/cache preparation. They check
actual resource shapes, not the operational validity of backend configurations.
The real smoke check must retrieve matching span IDs and log records from Tempo
and Loki; unit tests and SDK wire tests cannot replace that check.

The five-minute target includes cluster creation, local app import, backend pulls,
readiness, traffic, sampling wait, and retrieval. Preparation and total wall time
are reported separately. No startup result is claimed until measured on a capable
host; the validation record contains the observed conditions and timings.
Follow the publication coordinator's daily spacing and review-age rules;
this implementation chat keeps all work local.
