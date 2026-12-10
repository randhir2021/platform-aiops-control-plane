# ADR-008: Reviewed GitOps intent and controller-owned canary abort

Status: Accepted for TASK-05 implementation; local acceptance passed

## Context

TASK-04 merged in PR #5 at `605009f` before this branch. A deployment agent must
propose release/rollback changes without inheriting operator Kubernetes authority.
Automatic recovery must not create a general cluster writer or bypass human review.

## Decision

Use a deterministic host-side Python library. An authenticated, trusted host supplies
an immutable principal, allowed actions/artifact digests and an exact reviewed base
commit. Model output cannot supply authority, executable commands, repository paths,
credentials, arbitrary image repositories or network origins. No LLM call is needed
to transform a validated intent into one image-digest change.

Preflight verifies an offline Cosign local-key bundle over a statement binding the
desired image manifest digest to an exact OCI archive checksum. Verify the selected
manifest and every referenced blob, then run the pinned native Trivy against those
bytes. Reject missing tools, invalid signatures/digests, scanner errors/findings,
unrecognized OS results, and databases older than 48 hours or dated in the future.
This is an explicit local-key, offline trust model, without public transparency-log,
keyless identity, registry publication or provenance claims.

The GitHub client uses one fixed TLS origin/repository, a single fixed JSON rollout
path, deterministic branch identity and draft PRs. It checks the base, exact single
file diff, branch content and existing managed PRs before publication. Fail closed
on conflicting/concurrent state, pagination, authorization errors or uncertainty.
Only CI and a human reviewer may authorize the resulting merge. Coordinator daily
spacing and minimum review age remain external publication controls.

The operator installs checksum-verified controller inputs and separate identities.
Argo CD reconciles approved `main` state from a fixed plain JSON directory into
`platform-delivery` only. Its application-controller receives namespaced write
permissions for Services, Rollouts and AnalysisTemplates. The Rollouts controller
runs namespaced and manages ReplicaSets, analysis Jobs and service selectors there.
The deployment-agent ServiceAccount has no Role/RoleBinding and no mounted token.
Analysis Jobs also have no mounted token and cannot authorize a deployment.

Twenty replicas make 5%, 25% and 100% represent 1, 5 and 20 canary replicas.
Three finite analysis Jobs measure synthetic request latency, error rate, traffic
and request-slot saturation against the latest-hash service. Missing, invalid,
stale or wrong-revision evidence fails analysis. Rollouts alone owns automatic
abort: scale the failed revision to zero and return capacity to the preceding
stable ReplicaSet. Its authority is confined to this namespace. It never changes
Git, chooses an arbitrary rollback image or approves a PR.

After abort, desired Git state still names the failed digest. Argo CD self-heal is
disabled; abort changes status/ReplicaSets, not the reviewed pod template. A fresh,
verified rollback PR must be reviewed and merged to reconcile desired state to the
previous image. There is no auto-merge, webhook remediation service or privileged
recovery credential in the agent. An initial deployment has no stable revision
to recover to; a failure after complete promotion also needs a reviewed rollback.

Use Kyverno v1.20 CEL `ValidatingPolicy` (legacy ClusterPolicy execution was
removed) to deny privileged or non-SHA-256-pinned regular/init/ephemeral containers.
Scope the fail-closed webhook to the delivery namespace and a dedicated dry-run
policy-test namespace. Pod Security Admission restricted/v1.35 additionally protects
the delivery namespace. No policy is applied to the existing demo namespace.

## Consequences

This is replica-based capacity progression, without a service mesh or traffic
router; HTTP request percentages are not guaranteed. Synthetic probes and
application-emitted slot counts are not production SLO or CPU/memory measurements.
Trusted host code, operator credentials, signing keys, tool paths and Kubernetes
controllers remain trusted. Library separation is not an OS sandbox. A stolen
repository write token or controller identity is outside the agent's guarantees.

Upstream controller images had HIGH findings in the actual local scan. Keep source
and package inventories: rebuild Kyverno's two admission binaries with fixed
go-jose/x/net, patch Redis OS packages, and remove unused Argo CD Git LFS/Kustomize
executables. Pin all inputs and rescan final images without finding suppressions.
Only admission is installed; background, cleanup, reporting and ApplicationSet
controllers are unnecessary for this task. The local image digests are KinD cache
identities, not published registry artifacts.

Offline schemas come from checksum-verified CRDs and reject unknown typed fields;
free-form upstream map fields retain their documented meaning. Real local controller
tests remain distinct from deterministic nonpublishing GitHub transport fixtures.
See [contracts](../gitops.md) and [actual validation](../task05-validation.md).
