# TASK-02 local architecture

```mermaid
flowchart LR
    Client[Loopback synthetic client] --> Gateway[gateway /checkout]
    Gateway -->|W3C traceparent| Order[order /order]
    Order -->|W3C traceparent| Payment[payment /pay]
    Gateway & Order & Payment -->|OTLP HTTP traces and JSON logs| Collector
    Collector[Single Collector: memory limit, tail sampling, batching]
    Collector -->|Sampled traces| Tempo
    Collector -->|All request logs| Loki
    Grafana --> Tempo
    Grafana --> Loki
    Smoke[Host smoke verifier] -->|Loopback port-forward: query actual IDs| Tempo & Loki
```

Each checkout creates one server span per service and two client spans on a
healthy or payment-fault request. The gateway returns `X-Trace-ID`. Each completed
request logs `event`, `service`, `status`, validated `fault`, and hexadecimal
`trace_id`/`span_id`. Incoming credentials, raw paths, query strings, and headers
are not logged. Probe requests generate no telemetry.

The SDK records all spans before tail sampling. A 10-second Collector decision
window accommodates the 750 ms payment delay and exporter batching. Error and
latency policies retain the deterministic smoke traces. Healthy sampling is
probabilistic; a missing healthy trace is expected. Logs are not sampled, so some
healthy log entries intentionally have no retained trace.

`deploy/local/*.conf` contains backend configuration. `scripts/manifests.py`
renders namespace, deployments, services, ConfigMaps, and the generated credential
Secret using the strict local schemas. Runtime application images come from the
node's imported manifest digest. `images.lock.json` records the external images;
the Dockerfile uses the matching Python base digest. See
[ADR-005](adr/005-local-demo-telemetry.md) for tradeoffs and trust boundaries.

All services are ClusterIP. Host access is through explicit `127.0.0.1`
port-forwards with the private project kubeconfig and fixed context. Workloads
have no Kubernetes API credentials. The host lifecycle process has Docker and
cluster-administrator access to this disposable cluster. TASK-04 triage uses a
separate restricted identity, matching the narrowed runtime Rego specification.

Tempo/Loki store data on capped emptyDirs, and Grafana stores its SQLite database
the same way. Pod replacement can lose data; `down-local` intentionally destroys
all demo telemetry and credentials. Tail sampling state is also in memory. The
stack is designed for short synthetic runs, not durable retention or load tests.

TASK-04 adds a separate host-side [MCP/RCA boundary](triage.md). Its restricted
ServiceAccount does not inherit this lifecycle process's kubeconfig or authority.
