# TASK-06 measured scorecard

Run: `50f3a758e13a46fa9d3a95c57beee92e`

Accuracy: **0/10 (0.0%)**. Acceptance: **FAIL**.

Missing/failed/unknown diagnoses count as incorrect. Cache disabled. Token counts are provider-reported; missing counts remain unknown.

MTTR is operator-assisted: confirmed fault through diagnosis, known fixture cleanup and three successful healthy probes. It is not autonomous remediation.

| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | Prompt / output tokens | Cleanup |
| --- | --- | --- | --- | --- | --- |
| oom_killed | 0/2 | 10.210 | 21.824 | unknown | yes |
| bad_image | 0/2 | 6.702 | 16.139 | unknown | yes |
| db_pool_exhaustion | 0/2 | 6.741 | 18.115 | 1358 / 92 | yes |
| latency_spike | 0/2 | 6.916 | 19.855 | 1352 / 103 | yes |
| dns_block | 0/2 | 9.300 | 20.443 | unknown | yes |
