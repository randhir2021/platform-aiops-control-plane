# Offline Kubernetes schemas

The Pod, Namespace, ConfigMap, Secret, Service, Deployment, ServiceAccount, Role, and
RoleBinding schemas are the strict
standalone schemas for Kubernetes
1.35.0, from [yannh/kubernetes-json-schema](https://github.com/yannh/kubernetes-json-schema),
commit `7464e8eb55dab7063a4e6cb6cd6e2ed19f399580`. The upstream license is included.

Add schemas for new resource kinds alongside their manifests. Kubeconform uses
only this directory and must fail when a schema is missing. Never enable
`-ignore-missing-schemas` to make a new resource pass validation.

TASK-05 adds Rollout/AnalysisTemplate (Argo Rollouts v1.11.0), Application/AppProject
(Argo CD v3.6.6), and ValidatingPolicy (Kyverno v1.20.0, served v1 API) schemas.
`scripts/gitops.lock.json` records official manifest URLs and SHA-256 checksums;
`python -m scripts.gitops_prepare --schemas` reproducibly derives the standalone
schemas from those verified CRDs. Typed objects reject additional properties;
upstream free-form maps remain maps. Kubernetes ObjectMeta comes from the existing
strict 1.35.0 schema. Normal security gates use only checked-in schemas, with no
remote fallback. Regression tests prove unknown spec fields fail every new kind.
The source projects' license texts are retained in `licenses/`.

TASK-06 adds `pod-v1.json` from that same immutable upstream commit. SHA-256:
`ab3eec94c85e6b166a62312ddb919fb747a53d1f5701a77befb17419361b52b0`.
All six evaluation Pod variants are validated offline with strict schemas.

TASK-07 adds Crossplane v2.5.0 XRD v2, Composition v1 and Function v1, plus
provider-upjet-aws v2.10.0 namespaced RDS Instance and ElastiCache ReplicationGroup
v1beta1 schemas. Official URLs/SHA-256 are in `scripts/idp.lock.json`;
`python -m scripts.idp_prepare --schemas` verifies inputs and derives strict
standalone schemas. The local ServiceStack schema combines the checked-in XRD
with the explicit Crossplane render fields (composition/resource references and
conditions); unknown typed spec fields fail. Composition function input is an
upstream preserved object; the actual composed resources are independently
validated by `make idp-render` rather than pretending that free-form input has
already been validated. Upstream license texts are retained in `licenses/`.

ClusterRole/Binding and ValidatingAdmissionPolicy/Binding schemas come from the
same immutable Kubernetes 1.35.0 commit above. Exact URLs/checksums are recorded
in `scripts/idp-native-schemas.lock.json`. No remote fallback or missing-schema
exemption is used.

TASK-08 adds NodePool v1 from Karpenter v1.15.2 and ScaledObject v1alpha1 from
KEDA v2.21.1. `scripts/finops.lock.json` records official immutable-version URLs
and SHA-256 checksums. `python -m scripts.finops_prepare --schemas` verifies them
and derives strict typed object schemas with the same Kubernetes ObjectMeta.
It also verifies the PDB, CronJob and Job strict native schemas from the immutable
Kubernetes commit above. Security checks use these files offline and regression
tests reject unknown spec fields in both CRDs, the PDB and CronJob. CRDs remain
uninstalled; validating a plan does not validate a running controller or AWS API.
Upstream license texts are retained in `schemas/licenses/`.
