# TASK-06 Loom demo script

This is a recording script; no Loom video was recorded or uploaded by the agent.
Allow roughly ten minutes for a live run, or show retained evidence with that
distinction stated aloud. Hide terminals with credentials, kubeconfig content and
unrelated desktop windows. Use only the local synthetic dataset.

| Time | Screen/action | Narration |
| --- | --- | --- |
| 0:00–0:40 | README, ADR-009 and diagram of operator → fixture → read-only MCP → gateway → scorecard | “This local evaluation separates privileged fixture lifecycle from the read-only diagnosis agent. GitOps release review stays separate.” |
| 0:40–1:20 | Existing seven ready deployments; TASK-05 Argo dashboard at localhost:8080 | “These workloads remain healthy and unchanged. Faults use disposable Pods with opaque names.” |
| 1:20–2:00 | `make eval-prepare` result and `eval-runtime.lock.json` | “The image is digest-pinned and scanned using cached data. The model is verified local Qwen 2.5 3B, with no paid inference. Build and startup time are excluded.” |
| 2:00–6:30 | Run `make eval`; show emitted case/correct/cleanup records, then sanitized reports | “OOM is a real cgroup kill. Bad image is missing locally. Two real SQLite leases exhaust the pool. Latency is a measured application delay. DNS uses a Pod-only resolver blackhole. These are deliberately synthetic.” |
| 6:30–7:10 | Latest Markdown scorecard, metadata and per-trial hypotheses | “The denominator includes failures, unknowns and missing trials. Citations must support the predicted class. Tokens are provider-reported. MTTR includes operator-known recovery, not autonomous repair.” |
| 7:10–7:40 | Failed development scorecard next to final result | “We retained an early failure: optional cause output yielded unknown classifications. Schema enforcement and measured log messages changed; the rubric did not change to count those failures as successes.” |
| 7:40–8:00 | No owned evaluation Pods, unchanged deployment templates and healthy Argo application; test/security summary | “Cleanup and preservation are checked. This fixed sample is not evidence of production RCA performance. PR #7 remains subject to benchmark, CI and review-age merge gates.” |

Commands for visible read-only checks, from the repository with pinned tools on PATH:

```powershell
kubectl --kubeconfig .cache/local/kubeconfig --context kind-platform-aiops-task02 -n platform-aiops get deployments
kubectl --kubeconfig .cache/local/kubeconfig --context kind-platform-aiops-task02 -n platform-aiops get pods -l task06-run
kubectl --kubeconfig .cache/local/kubeconfig --context kind-platform-aiops-task02 -n argocd get application task05
```

If interrupted, show `make eval-cleanup` and explain ownership refusal instead of
deleting by a broad selector. Show actual final accuracy and timing; never narrate
the roadmap's 90% acceptance threshold as an observed result before viewing it.
