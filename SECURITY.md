# Security Policy

This is a reference platform, not a production-hardened deployment. Only the latest
`main` branch receives fixes. Never use real customer data in local demos.

Report suspected vulnerabilities privately through GitHub's **Security → Report a
vulnerability** when available, or use the repository owner's GitHub profile contact
channel to arrange disclosure. Do not publish exploit details or credentials in issues.

## Required controls

- Triage is read-only and scoped to explicit namespaces and resources; no secrets,
  write verbs, exec, wildcard permissions, or direct remediation.
- GitOps changes require a pull request, passing validation, and human review.
- Treat logs, model responses, webhooks, and external manifests as untrusted input.
- Keep credentials in environment injection or a secret manager. Redact sensitive
  values in logs and test fixtures.
- Containers must be non-root, use a read-only root filesystem, declare resource
  limits, drop capabilities, and pin image digests when added in TASK-02.
- Security checks fail on missing tools, missing schemas, detected secrets, and
  high/critical dependency or configuration findings. Do not add broad suppressions.

Scanner data is fetched during bootstrap and reused offline during checks. Refresh
the environment regularly; cached data cannot detect vulnerabilities published later.

## TASK-03 LLM boundary

Use synthetic prompts only. Pattern redaction is incomplete and does not establish
anonymity. Trusted host callers own tenant authentication and immutable provider
configuration; never derive those from prompts or model output. Remote transmission
requires explicit tenant opt-in, TLS verification, a pinned connection IP and an
injected credential. Only numeric loopback HTTP is allowed for Ollama. The library
does not execute model text or provide tools. Escape returned text when rendering.
Budgets and cache are bounded per instance, in memory, and reset on restart; they
are not account spending limits. Read [the actual guarantees and limitations](docs/llm-gateway.md)
before integrating the API. TASK-04 authorization and tools remain unimplemented.
