# Offline Kubernetes schemas

The Namespace, ConfigMap, Secret, Service, Deployment, ServiceAccount, Role, and
RoleBinding schemas are the strict
standalone schemas for Kubernetes
1.35.0, from [yannh/kubernetes-json-schema](https://github.com/yannh/kubernetes-json-schema),
commit `7464e8eb55dab7063a4e6cb6cd6e2ed19f399580`. The upstream license is included.

Add schemas for new resource kinds alongside their manifests. Kubeconform uses
only this directory and must fail when a schema is missing. Never enable
`-ignore-missing-schemas` to make a new resource pass validation.
