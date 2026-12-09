# ADR-003: Prepare online, validate offline

Status: Accepted

## Context

Cloud task execution may have no network access. Validation cannot silently skip
native scanners, policy checks, or Kubernetes schema validation.

## Decision

Bootstrap installs pinned Python dependencies and checksum-verified official
releases of the native validators: kubeconform, OPA, Gitleaks, and
Trivy. Tools live in `.tools/bin/` without root access. Commit the Kubernetes
schemas needed by existing manifests. Prepare Trivy's vulnerability database and
misconfiguration bundle before restricting networking. Make delegates to one
portable Python validation runner, also callable directly on Windows.

## Consequences

Bootstrap requires networking; checks do not download data. New resource kinds
need reviewed schemas. Missing tools/data fail validation. Offline vulnerability
results are only as current as the last bootstrap; refresh the environment when
dependencies, scanner versions, or advisories change.
