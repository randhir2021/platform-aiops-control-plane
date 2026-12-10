# TASK-07 local platform contract and preview lifecycle

Edit the root `platform.yaml`: fixed API/kind, a short service name,
`owner: platform-team`, a 5–86400 second TTL and the reviewed demo image digest.
Unknown fields, duplicate YAML keys, aliases, unreviewed images and oversized
documents fail. This file carries no credentials, commands, URLs or provider choice.
PR number and expiry are trusted lifecycle context. Default TTL is explicitly 3600
seconds in the example; there is no hidden TTL extension on synchronize/retry.

```powershell
./scripts/local-windows.ps1 -Targets @('idp-prepare','idp-images','idp-render')
./scripts/local-windows.ps1 -Targets @('idp-smoke')
./scripts/local-windows.ps1 -Targets @('lint','security','test')
```

On Linux use the corresponding Make targets after `bash scripts/bootstrap.sh`.
Preparation downloads only version/checksum-locked official tooling and CRDs.
`idp-images` pulls exact immutable image digests and scans against a database no
older than 48 hours. Refresh scanner data using the existing bootstrap when stale.
The renderer uses the operator's existing Docker context; no Docker configuration
is changed. Both renderer and function run locally and stop after rendering.

`idp-render` writes `.cache/task07/xr.yaml` and `rendered.yaml`, runs actual
Crossplane functions, checks all five output objects against offline schemas,
then evaluates Kyverno. It does not apply the output. `Ready: False` and the
renderer's synthetic condition timestamps represent simulation, not cluster health.
The output contains a Deployment/Service and paused, observation-only RDS/cache
plans. There is no running database/cache, local disk encryption claim or cloud
provisioning. Never apply the entire render output expecting a working environment.

`idp-smoke` is the explicit trusted operator installation/acceptance command for
the existing owned KinD context. It installs only `deploy/idp-operator` resources,
proves the namespace admission boundary, obtains a ten-minute SA token in memory,
and creates two empty namespaces with random PR numbers. It tests TTL and UID
conflicts, cleans both namespaces, and compares the original seven Deployment
UIDs/generations/templates and Argo desired state before/after. Results and exact
temporary namespace ownership are saved in ignored `.cache/task07/` files.
Permanent task resources are one system namespace, one tokenless ServiceAccount,
one ClusterRole/Binding and one ValidatingAdmissionPolicy/Binding. Existing Kyverno
webhook scope and existing agents/RBAC are unchanged.

The lifecycle API client accepts only injected loopback TLS configuration, public
CA and a short-lived token. It never reads ambient kubeconfig. Reaper inventories
only the fixed ownership label, rejects pagination or malformed metadata, preserves
unexpired reservations, and uses exact UID/resourceVersion delete preconditions.
Do not force-delete namespaces or remove finalizers. If cleanup is interrupted,
run `make idp-reap` with a fresh projected identity (the same three environment
values described below), or use the next scheduled run;
expired reservations remain discoverable. Confirm absence separately from a
successful deletion request. Missing/API/conflict errors fail the job and are
observable in its status; no broad retry-delete loop is used.

## Actions deployment contract (not enabled locally)

`.github/workflows/preview.yml` handles labeled same-repository PR open/sync/close,
manual PR reconciliation and thirty-minute reaping. It has read-only GitHub
permissions and a single non-cancelling concurrency group. It always checks out
protected `main`, then reads only `platform.yaml` at the verified PR head through
the fixed GitHub API. The current PR must be from an OWNER/MEMBER/COLLABORATOR;
open PRs require `task07-preview`. No fork checkout, shell interpolation of PR
fields, arbitrary download URL or PR-provided Python/action is executed.

An operator would separately provision a dedicated Linux runner with label
`task07-local-preview`, Python 3.13/pinned dependencies/tools, the verified Docker
images, and three host-injected environment values:

- `TASK07_API_PORT`: existing loopback KinD TLS API port.
- `TASK07_CA_FILE`: public cluster CA path.
- `TASK07_TOKEN_FILE`: projected, rotating namespace-lifecycle token file outside Git.

The runner must have no admin kubeconfig/cloud credentials and must not run
untrusted workflows. A token broker/projected identity and runner isolation are
operator prerequisites, not provisioned features here. Only after reviewing that
installation would an operator set `TASK07_LOCAL_PREVIEWS=enabled` as a repository
variable. This task did none of those external actions. A static ten-minute token
cannot sustain scheduled operation. Schedule delays/outages can exceed TTL; there
is no cleanup SLA. Label removal alone does not trigger cleanup; PR close or TTL
does. Expired/terminating reservations cannot be revived by retrying an open event.

Actual local evidence is in [TASK-07 validation](task07-validation.md); authority
and remaining limits are specified in [ADR-010](adr/010-render-only-crossplane-owned-previews.md).
