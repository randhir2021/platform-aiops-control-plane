# ADR-011: Advisory sizing and an operator-owned dry-run cloud reaper

Status: Accepted for TASK-08 local implementation

## Context

TASK-07 merged in PR #8 at `cfab8601b39f362b96fe4dc62261a578176f5702`.
The user requested the next task on 11 December 2026, authorizing optional
TASK-08. Its deliverables are Spot/Graviton Karpenter NodePool and KEDA plans,
a p95-driven predictive sizing recommender, and a nightly stack reaper. Required
guards are PDB safety, dry-run by default and zero IAM wildcards. Cloud resources,
paid calls and publication are outside this implementation authorization.

## Decision

Keep the sizing controller advisory. Use a deterministic least-squares trend
over thirteen five-minute points to project fifteen minutes, bounded below by
observed maxima and p95. Add CPU/memory headroom, round upward, limit each proposed
downsize to twenty percent and reject increases over fifty percent for manual
review. Preserve current requests after an operator-reported recent OOM. This is
an explainable reference algorithm; it is not a trained demand model or a
measured forecast-accuracy result. Do not add another LLM call or widen TASK-05's
single-image GitOps PR contract to arbitrary manifest changes.

Read actual Prometheus HTTP/PromQL on numeric loopback only. Use a deliberately
named synthetic adapter with one-minute CPU/memory gauges scoped to a single
workload. Require complete cardinality, fresh source samples, the full one-hour
window, aligned samples and finite values. Production cAdvisor/container metrics,
recording rules, aggregation across replicas, authenticated remote telemetry,
OOM-history ingestion and workload-specific calibration remain future work.

Bind a proposal to a trusted operator's fresh PDB snapshot. Check exact selector,
observed generation, percentage rounding, healthy replicas, minimum capacity and
available disruptions. This snapshot is host-supplied evidence, not a signed or
transactional change authorization. The advisor has no Kubernetes client. Only
the explicit local acceptance harness uses operator credentials, in a separate
checkout-owned namespace, to install its own fixtures and perform a UID/version
guarded PDB change and a server dry-run eviction. Restore the budget in finally;
never evict a real worker. Preserve the original seven deployments and Argo state.

Provide strict offline Karpenter v1.15.2 / KEDA v2.21.1 plans. Karpenter selects
arm64 Spot c7g/m7g/r7g, limits aggregate planned capacity, disables expiration and
sets voluntary disruption budget to zero. It references an absent, explicitly
render-only AWS EC2NodeClass. KEDA is paused, with two-to-six replicas, conservative
HPA rate/stabilization limits and a two-replica fallback. Neither controller nor
CRD is installed. Before activation, AWS IAM/network/AMI/architecture and real
telemetry wiring need a separately reviewed integration.

Use a separate optional Python AWS SDK dependency and operator image for the
CloudFormation reaper. Never provision cloud permissions for triage/deployment
agents. Plans contain an exact reviewed account, region, immutable stack ARN and
canonical expiry for at most twenty preview stacks. Collect no global inventory.
Verify fixed ownership tags, preview/protection tags, lifetime, stable status and
termination protection. Missing, foreign, paginated or stale inventory fails
closed; ineligible known stacks are retained with a reason.

Default to a dry-run plan. Deletion requires all three explicit operator inputs:
live inventory, an execute-enabled reviewed policy and a fresh approved plan.
Re-describe the whole allowlist, verify its canonical fingerprint, candidates and
decisions before any delete, and pass a deterministic request token. The SDK uses
only injected credential triplets and an isolated session with no ambient profile,
config or model-path loading. Fix the regional TLS endpoint and trusted CA behavior;
disable proxy overrides and retries. Suppress SDK errors/payloads at the CLI.

Ship exact-resource IAM samples with ownership and exact-expiry tag conditions.
They define only CloudFormation DescribeStacks/DeleteStack authority; they do not
constitute a reviewed CloudFormation service role or complete infrastructure IAM.
No cloud policy or identity is installed. The nightly Kubernetes CronJob is
suspended, tokenless, credential-free, Forbid-concurrent and dry-run. A real local
Job cloned from it uses fresh synthetic offline inventory. SDK Stubber regression
fixtures verify the live adapter's request shapes without contacting AWS.

## Consequences

There is no autonomous resource patch, node provisioning, cloud deletion or
realized cost saving. All desired-state changes require human-reviewed GitOps.
The trusted operator, Docker daemon, local API credentials and future cloud
credential delivery remain outside the AI boundary. Existing agents and CI/
preview workflow permissions are unchanged.

[PDBs](https://kubernetes.io/docs/tasks/run-application/configure-pdb/) round both
percentage budget types upward and protect voluntary eviction. They do not stop
direct deletes, HPA/Deployment scaling or involuntary failures. Independent
replica/rollout guards are necessary; one local node is not HA. A zero
[Karpenter disruption budget](https://karpenter.sh/docs/concepts/disruption/)
does not prevent Spot interruption, repair or all forceful methods. Disabling
expiration avoids its separate trigger; no resilience claim follows.

[AWS authorization](https://docs.aws.amazon.com/service-authorization/latest/reference/list_cloudformation.html)
supports exact stack resources and resource-tag conditions. Enforce those
conditions and quiesce concurrent writers before a separately authorized pilot.
DeleteStack has no atomic resourceVersion/status condition: a re-read cannot
eliminate all races. Stack service roles, retained resources, termination/deletion
failures and completion polling require real cloud validation. Multi-stack calls
are sequential, not transactional; a later error can follow an earlier accepted
request. Idempotency tokens are not proof of deletion completion.

Prometheus v3.16.0's image scan found CVE-2026-78661 in x/net v0.61.0.
Rebuild both binaries from checksum-pinned source using the pinned Go builder
and x/net v0.62.0; keep HIGH/CRITICAL gates enabled. Actual PromQL/PDB/Job checks
and fresh scans supplement unit tests. They do not establish production readiness,
cloud IAM correctness, Spot resilience, forecast accuracy, financial savings or
any new RCA/MTTR benchmark.
