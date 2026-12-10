# ADR-010: Crossplane plans and bounded local preview reservations

Status: Accepted for TASK-07 local implementation

## Context

TASK-06 PR #7 merged at `9a3306e69c82197cbf6fa38a3ef4fb8bfbc61c56`.
The user explicitly requested optional TASK-07. Its acceptance requires a single
platform specification to render compliant service/database/cache manifests and
a TTL reaper to clean expired environments. Cloud provisioning is not authorized.
Existing triage and deployment identities must retain their original boundaries.

## Decision

Use a deterministic strict `platform.yaml` contract, a namespaced Crossplane v2
ServiceStack XRD and one Pipeline Composition. Actual Crossplane v2.5.0 rendering
runs the pinned v0.11.3 patch-and-transform function in Docker. It produces a
Deployment, Service, namespaced AWS RDS Instance and ElastiCache ReplicationGroup.
Use provider-upjet-aws v2.10.0 CRDs as the authoritative field schemas. Every
rendered object passes strict offline schemas. The provider's ElastiCache
`atRestEncryptionEnabled` field is a string, while its transit flag is boolean.

Database/cache plans are annotated paused, observation-only, and refer to a
nonexistent namespaced `task07-disabled` ProviderConfig. No provider, Crossplane
controller, credentials, managed resources or cloud account is installed. Kyverno
CEL policies, scoped to the reserved TASK-07 namespace prefix, enforce encryption,
required owner/repository/PR/expiry tags and the
local no-actuation configuration. Native `kyverno test` exercises both positive
and negative cases. These are actual offline policy tests, not claims of live
cloud admission, encrypted local disks or running managed services.

Separate the cloud plan from the local ephemeral environment. The latter is an
empty, restricted namespace reservation named exactly `task07-pr-<number>`.
The trusted lifecycle controller can get/list/create/delete namespaces only.
An independent native ValidatingAdmissionPolicy constrains this identity's writes
to exact owned names, repository/PR labels, restricted Pod Security and a bounded
5-second–24-hour lifetime. It receives no Pod/Secret/exec/patch/finalize authority.
Deployment and triage agents receive none of these credentials. Only the trusted
operator installs RBAC/admission and mints a ten-minute identity for acceptance.
Installation proves an actual denied dry-run before any real namespace creation.

Create is idempotent and never extends an existing TTL. The serialized workflow
caps reservations at twenty. Inventory is bounded and pagination/invalid metadata
fails closed. Reaping deletes only expired owned namespaces using both UID and
resourceVersion preconditions. Close intents may delete a still-active reservation
with the same checks. Conflicts require a fresh inventory; finalizers are never
removed. Deletion is reported as requested/pending until actual absence is checked.

GitHub Actions uses protected `main` code on a dedicated operator-provisioned
local runner. PR code is never checked out or executed. Fixed-origin read-only
GitHub requests bind `platform.yaml` to an immutable same-repository head SHA;
author association, explicit preview label, file type/size and strict contract are
checked. Forks, arbitrary URLs, image sources, commands and provider configuration
are rejected. Schedule/close/open processing is serialized. The workflow is inert
until explicit operator opt-in; no runner, secret, repository variable or schedule
was activated in this task. GitHub transport fixtures do not establish an actual
Actions execution. Existing release desired state still requires reviewed GitOps.

## Consequences

This is a real local renderer and namespace-lifecycle reference, not a provisioned
cloud preview stack. Running service/DB/cache previews, network/database wiring,
cloud teardown/finalizers and managed-service availability remain untested and
require a separately authorized architecture and cloud validation. Namespace
absence does not establish cloud cleanup. No local encryption-at-rest claim is made.

The operator, runner, Docker daemon, binaries and token delivery remain trusted.
The native policy constrains namespace ownership, not a cluster-wide count; a stolen
lifecycle token could create many empty owned namespaces or delete owned previews
early. The application cap and workflow serialization are not admission quotas.
The controller cannot deploy workloads into those namespaces. A dedicated runner
must expose only its projected, rotating lifecycle token and public CA, never an
admin kubeconfig or cloud credentials. Approval of a PR author/label and fixed
GitHub origin is not a cryptographic build provenance guarantee.

The thirty-minute GitHub schedule is best-effort, requires a running opted-in
runner and valid projected token, and is not a cleanup SLA. An API outage or
interrupted process leaves bounded, discoverable ownership metadata for retry.
No TASK-08, production-readiness or benchmark generalization is included.
