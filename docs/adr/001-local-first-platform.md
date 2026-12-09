# ADR-001: Local-first reference platform

Status: Accepted

## Context

The portfolio needs reproducible failure scenarios and measurable troubleshooting
without requiring a paid cloud account or risking shared infrastructure.

## Decision

Use KinD as the initial execution target. TASK-02 adds gateway, order, and payment
services plus telemetry. Keep deployment manifests in `deploy/`, Python in
`src/platform_aiops/`, policy in `policies/`, and deterministic tests in `tests/`.
Do not create cloud resources during repository validation.

## Consequences

Local hardware and container tooling are prerequisites for later integration tests.
Cloud-specific components remain optional extensions. The TASK-01 namespace is a
baseline manifest; it does not constitute a running cluster or application.
