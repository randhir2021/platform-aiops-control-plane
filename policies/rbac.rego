package platform.triage

import rego.v1

# Runtime OPA and namespaced Kubernetes RBAC share this narrow capability set.
default allow := false

allow if {
	input.verb in {"get", "list"}
	input.resource in {"pods", "events"}
	input.namespace == "platform-aiops"
}

allow if {
	input.verb == "get"
	input.resource == "pods/log"
	input.namespace == "platform-aiops"
}
