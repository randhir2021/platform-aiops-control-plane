package platform.triage

import rego.v1

# This capability baseline is tested before the actual MCP RBAC arrives in TASK-04.
default allow := false

allow if {
	input.verb in {"get", "list", "watch"}
	input.resource in {"pods", "pods/log", "events"}
	input.namespace == "platform-aiops"
}
