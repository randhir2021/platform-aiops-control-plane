# TASK-08 FinOps contract

This local reference produces resource advice, cloud-only autoscaling plans and
dry-run preview-stack cleanup plans. It never grants cluster/cloud writes to an
AI agent. [ADR-011](adr/011-advisory-finops-bounded-cloud-reaper.md) records the
architecture and [validation](task08-validation.md) separates real local checks
from AWS SDK transport fixtures and untested cloud behavior.

## Sizing inputs and behavior

`platform_aiops.finops` accepts strict frozen inputs; extra fields are rejected.
`finops_metrics.Prometheus` reads only `127.0.0.1:<numeric port>`, without proxies
or redirects. The finite query set selects `task08_cpu_millicores` and
`task08_memory_bytes`, with exactly namespace `platform-finops`, workload
`finops-demo`, container `worker`. These are **synthetic adapter gauges**, not
cAdvisor measurements of the existing seven workloads. The source must supply
one-minute samples. No arbitrary model query, URL or command is accepted.

Require exactly one matching series per query, finite nonnegative values, a
complete one-hour window (60–61 samples), thirteen aligned five-minute points and
source timestamps no more than ninety seconds behind each evaluation. Reject
warnings/partial results, stale/missing/ambiguous metrics or inconsistent p95/
peak values. Collection must be within thirty seconds of recommendation. An
invalid source results in an error, never zero utilization or a downsize.

Project fifteen minutes using least-squares trend, conservatively bounded by
p95, all sampled maxima and the one-hour memory maximum. Multiply CPU by 1.25
and memory by 1.30. Round upward to 25m / 16Mi, with minima 25m / 64Mi. Limit
downsize to twenty percent per proposal. Reject a proposal exceeding fifty
percent growth; route that capacity decision to manual review. Recent OOM input
prevents downsizing. Current requests, minimum replicas and recent-OOM evidence
are reviewed operator input, not automatically discovered from metrics.

Require a PDB snapshot no older than sixty seconds: exact selector
`app=finops-demo`, matching observed generation, all desired replicas healthy,
correct desiredHealthy and at least one available disruption. Round percentage
budgets upward as Kubernetes does. Reject a zero safety floor, an exhausted
budget or a proposed minimum below the current floor. Both minAvailable and
maxUnavailable forms are supported. Empty/foreign selectors are denied.

Output is an advisory JSON artifact with proposed requests, minimum replicas,
forecast and disruption floor. It has no apply/patch/scale/evict operation and
does not create a PR. An operator must review a scoped GitOps change with fresh
workload/PDB evidence. TASK-05's image-only PR client remains unchanged.

## Autoscaling plans and local fixtures

`deploy/finops-plans/` contains NodePool v1 and ScaledObject v1alpha1 resources,
validated strictly/offline using verified upstream CRDs. Never apply that
directory as part of local acceptance. Karpenter selects Spot arm64 Graviton
families c7g/m7g/r7g and references an uninstalled `task08-render-only`
EC2NodeClass. Capacity is limited to 8 CPU / 16Gi, expiration is Never and
voluntary disruption budget is zero. There is no On-Demand fallback or tested
Spot-interruption handling. KEDA stays paused, with minimum two, maximum six,
fallback two and bounded HPA scaling/stabilization. Its Prometheus service is a
future wiring contract; the local acceptance server is an isolated Docker process.

`deploy/finops/` is trusted operator installation only: a separately owned
restricted namespace, tokenless/grant-free ServiceAccount, two synthetic worker
replicas, minAvailable=1 PDB, policy ConfigMap and suspended CronJob. Workers
reuse the existing synthetic canary HTTP service. They are not a CPU/memory load
benchmark. Rolling updates allow zero unavailable and one surge replica. PDBs
protect eviction, not direct deletes, scaling or Spot loss; no HA claim is made.

## Stack reaper authority

`examples/finops/reaper-policy.json` is intentionally synthetic and execute-disabled.
Use exact CloudFormation stack ARNs, account and `ap-south-1`; no ListStacks,
wildcards, arbitrary endpoints, prefixes alone or tag-only discovery. A grant
binds canonical UTC ExpiresAt. A stack must have exact ManagedBy/Repository/
Environment/Protected tags, matching reviewed expiry, no termination protection,
CREATE_COMPLETE / UPDATE_COMPLETE / UPDATE_ROLLBACK_COMPLETE status, and a
5-minute–24-hour creation-to-expiry lifetime. Expiry must have passed. Describe
all and only granted stacks with inventory age at most five minutes. Pagination,
duplicate/foreign/missing stacks and malformed metadata fail closed. Known
ineligible stacks receive a retention reason.

The default CLI emits a dry-run plan. Offline input and live inventory are
mutually exclusive. Live reads require injected access key, secret key and session
token through protected environment injection, never shell literals/argv/Git/logs.
The SDK fixes the TLS endpoint, explicitly verifies CA trust, disables ambient
profiles/config/model paths, ignores endpoint/proxy overrides and performs no
automatic retries. It retains only stack identity, timestamps, status, protection
and tags; it never persists SDK parameters/outputs or includes them in AI evidence.

Execution is an explicit, separately authorized operator action. Require `--live`,
`--execute`, a reviewed policy with allow_execute=true and `--approved-plan` pointing
to a fresh reviewed dry-run artifact. The entire inventory is re-described before
the first delete. Fingerprint, candidates and decisions must match the plan. Each
DeleteStack call binds an exact granted ARN and deterministic task08 plan token.
No change to termination protection, force/retain option or arbitrary AWS operation
is available. Report `delete_requested_not_confirmed`; an error can leave earlier
requests pending. The API is not transactional and does not poll completion.

`policies/aws/describe/policy.json` grants only exact-stack DescribeStacks;
`execute/policy.json` adds DeleteStack. Both require exact ownership and expiry
resource tags and have zero wildcard actions/resources. Separate directories
prevent conflicting JSON data when OPA loads `policies/`. These policies are
examples, never installed. Verify all account/stack/expiry values against reviewed
inventory; review any existing CloudFormation service role and underlying delete
permissions before a real pilot. A re-read alone cannot eliminate status/resource
races. IAM expiry/ownership conditions and quiesced writers are required; no AWS
simulation, auth test, stack provisioning or deletion was performed here.

## Local operation

Use the existing workspace Python 3.13 environment, Docker Desktop Linux, pinned
native tools and `kind-platform-aiops-task02`. No model is needed. SDK dependencies
are pinned in `requirements-finops.txt`, included by development requirements
and the separate operator image; the original agent image dependencies stay intact.

```powershell
python -m scripts.finops_prepare --schemas
./scripts/local-windows.ps1 -Targets @('finops-images','finops-smoke')
./scripts/local-windows.ps1 -Targets @('lint','security','test')
```

`finops-images` builds/scans both new images against a DB at most 48 hours old,
imports only the operator image and records its actual KinD manifest digest.
The Docker immutable IDs are recorded separately; they are not interchangeable
with a registry provenance claim. Local image names are not published to Docker
Hub. `finops-smoke` refuses foreign namespace/resource collisions, backfills one
hour of synthetic gauges with real promtool and queries the real Prometheus API.
It performs an actual 429 server dry-run eviction, restores the owned PDB in
finally, verifies unchanged Pod UIDs, and runs a real offline reaper Job cloned
from the suspended CronJob. Job/ConfigMap fixture deletion binds UID/version;
only its exact Docker container is stopped/removed. Reports/data remain in
ignored `.cache/task08/`. Existing seven deployments and Argo state are compared.

For a separately maintained fresh local adapter and trusted PDB snapshot:

```bash
python -m scripts.finops --prometheus-port 19090 --pdb <fresh-pdb.json> --policy examples/finops/sizing-policy.json
python -m platform_aiops.cloud_reaper --policy examples/finops/reaper-policy.json --inventory <fresh-synthetic-inventory.json>
```

The acceptance Prometheus is stopped afterwards; saved snapshots expire quickly
and are evidence, not reusable live inputs. The CronJob's 01:00 Asia/Kolkata
schedule is suspended, has Forbid concurrency, a five-minute start deadline,
90-second active deadline and no retry. Unsuspending without a separately reviewed
identity would fail closed; this task does not activate a schedule. TASK-07's
namespace reaper remains independent. No cloud teardown/savings guarantee follows
from a dry-run candidate or a deleted local fixture.
