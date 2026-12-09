# ADR-002: Separate observation from change

Status: Accepted

## Context

An agent consuming untrusted logs or model output must not acquire authority to
modify workloads or read credentials through a troubleshooting tool.

## Decision

Triage tools allow only explicit read verbs and resources within the project
namespace. Deny secrets, exec, wildcard grants, and writes. TASK-04 must implement
the corresponding Kubernetes RBAC and enforce the policy at the tool boundary.
Deployment intent produces GitOps pull requests; it never grants direct cluster
write access to the triage agent.

## Consequences

Remediation takes a reviewed merge rather than an imperative agent action. The
initial Rego policy is an executable authorization specification, not a substitute
for Kubernetes RBAC or service authentication. Negative authorization tests are
required before any tool integration.
