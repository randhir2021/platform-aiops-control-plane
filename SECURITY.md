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
before integrating the API.

## TASK-04 triage boundary

Use only synthetic cluster data and authenticated trusted host callers. The MCP
process receives a short-lived namespaced triage identity, never lifecycle/admin
credentials. OPA and Kubernetes RBAC both authorize the narrow reads described in
[the triage contracts](docs/triage.md). Do not attach additional roles to this
identity. Application schemas reject log-follow, but Kubernetes RBAC cannot
distinguish it from an allowed pods/log GET if a token is stolen. Host processes
running as the operator are not isolated from that user's admin files by stdio.

Projected evidence is redacted before model transmission/persistence; validated
resource routing names remain intact. Redaction is incomplete. Model JSON and
citations are validated and never executed; prompt injection can still corrupt
conclusions. No tools accept shell commands, remediation or arbitrary URLs.

## TASK-05 deployment boundary

Deployment intent is a strict host-side library input. Only an authenticated trusted
host constructs authority, artifact allowlists, credentials and verifier/transport
configuration. The agent has no Kubernetes client or cluster credentials. Its
ServiceAccount has no grants and no mounted token. Treat model suggestions as data.
The GitHub client may propose one digest change in one fixed file/repository;
the host must use the real preflight, and CI plus human review govern merge.

Preflight binds a locally trusted Cosign signature to exact OCI manifest/archive
bytes and runs native offline Trivy on the snapshot. Missing/invalid/stale inputs
fail closed. Offline local-key verification omits transparency-log verification;
it does not establish builder identity or registry provenance. Signing keys are
operator-only. Cached vulnerability data has a maximum age of 48h for preflight.

Only separately provisioned, namespaced Argo controllers may reconcile workloads.
Rollouts' predefined failed-analysis abort restores stable runtime capacity without
editing Git; desired-state rollback still requires a verified, reviewed PR. Analysis
Jobs have no token. Kyverno's fail-closed CEL policy rejects privileged/unpinned
regular/init/ephemeral containers in the task namespaces. Existing demo resources
are outside that policy scope. See [exact authority and limits](docs/gitops.md)
and [ADR-008](docs/adr/008-policy-gated-gitops-canary.md).

## TASK-06 evaluation boundary

Only the explicit operator harness creates/deletes disposable fault Pods. Neither
the RCA agent nor its MCP child receives those credentials or selects recovery
commands. Preserve existing deployments/GitOps desired state. Serialize lifecycle,
persist exact name/run/UID ownership before and after creation, refuse changed
ownership and stop on failed cleanup. Interrupted runs require bounded operator
recovery; never delete the namespace or broad label sets to clean up a test.
Fixture environment/ground truth cannot enter model evidence. Count unknowns,
errors and missing trials as failures; retain actual failed runs. Read
[the evaluation contract](docs/evaluation.md) before running fault injection.

## TASK-07 IDP boundary

`platform.yaml` is bounded data, never executable code or authority. Crossplane
rendering and native Kyverno tests run locally; cloud plans remain paused and
observation-only with no installed provider/credentials. No claim of local disk
encryption or running managed services follows from compliant plans.

Only a separate trusted lifecycle identity may create/delete exact owned PR
namespace reservations. Native admission independently enforces name/ownership,
restricted Pod Security and bounded lifetime. It has no Pod/Secret/exec/patch or
finalizer authority. Existing agents receive no additional grants. Deletes bind
UID and resourceVersion; malformed inventory, pagination and conflicts fail closed.
Deletion requested/pending is not proof of absence or cloud teardown.

The optional Actions workflow is disabled until operator opt-in and uses protected
base code, read-only GitHub access and a dedicated runner with projected lifecycle
credentials. It never checks out PR code. Operator/runner/Docker trust and residual
namespace denial-of-service risk remain explicit in [ADR-010](docs/adr/010-render-only-crossplane-owned-previews.md).

## TASK-08 FinOps boundary

Resource sizing is deterministic advice from a fixed numeric-loopback Prometheus
API and a trusted operator's fresh, scoped PDB snapshot. Synthetic gauges, a
one-hour window and a 15-minute projection do not establish real utilization,
savings or forecast accuracy. Missing/stale/ambiguous telemetry, stale PDB status,
unhealthy replicas and exhausted disruption budgets prevent proposals. Current
requests and recent-OOM evidence come from reviewed operator input. No agent gets
an apply/patch/scale/evict capability or a cloud identity. Desired-state edits
continue to require reviewed GitOps; TASK-05's image-only PR contract is unchanged.

Karpenter/KEDA resources are render-only plans; no controllers/CRDs/EC2NodeClass
are installed. KEDA is paused. PDBs constrain voluntary eviction, not Spot loss,
direct deletion, HPA scaling or all rollout changes. Static minimum replicas and
zero-unavailable rolling updates add independent guards, not an HA guarantee.

The separately trusted cloud reaper requires an exact account/region/stack ARN
allowlist, reviewed expiry and ownership tags, bounded lifetime, stable status,
disabled termination protection and fresh inventory. Dry-run is default. Execution
additionally requires a reviewed execute-enabled policy and a fresh approved plan;
every stack is described again before any delete. Changed input fails closed.
The SDK accepts only injected access key/secret/session token values, disables
ambient profiles/config/model paths, fixes the regional TLS endpoint, disables
proxy overrides/retries and never logs SDK payloads/credentials. No secrets belong
in policy/plan files, manifests or argv. Explicit temporary identity delivery and
rotation remain operator responsibilities; a session token's presence alone does
not locally authenticate or establish its expiry.

Sample IAM policies contain no wildcards and bind the exact stack plus all
ownership/expiry tags. They were not installed or evaluated by AWS. Before any
separately authorized cloud pilot, review the stack's contents, existing service
role and all underlying resource-delete permissions. CloudFormation has no atomic
version/status precondition for DeleteStack: quiesce competing writers and enforce
the reviewed tag conditions in IAM. Deletion is asynchronous, can partially fail,
and is reported only as requested. No force deletion, retain-resource override or
termination-protection change exists. The nightly CronJob is suspended, tokenless,
credential-free and dry-run; the reference does not enable an automated destroyer.
See [the exact contract](docs/finops.md) and [ADR-011](docs/adr/011-advisory-finops-bounded-cloud-reaper.md).
