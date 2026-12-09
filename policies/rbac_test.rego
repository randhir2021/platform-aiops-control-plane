package platform.triage_test

import data.platform.triage.allow
import rego.v1

test_allow_scoped_read if {
	allow with input as {"verb": "get", "resource": "pods/log", "namespace": "platform-aiops"}
}

test_deny_write if {
	not allow with input as {"verb": "patch", "resource": "pods", "namespace": "platform-aiops"}
}

test_deny_exec if {
	not allow with input as {"verb": "get", "resource": "pods/exec", "namespace": "platform-aiops"}
}

test_deny_secrets if {
	not allow with input as {"verb": "get", "resource": "secrets", "namespace": "platform-aiops"}
}

test_deny_wildcard if {
	not allow with input as {"verb": "*", "resource": "*", "namespace": "platform-aiops"}
}

test_deny_other_namespace if {
	not allow with input as {"verb": "get", "resource": "pods", "namespace": "kube-system"}
}

test_deny_missing_input if {
	not allow with input as {}
}
