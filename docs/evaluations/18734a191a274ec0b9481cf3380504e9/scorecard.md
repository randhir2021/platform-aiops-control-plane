# TASK-06 measured scorecard

Run: `18734a191a274ec0b9481cf3380504e9`

Accuracy: **0/10 (0.0%)**. Acceptance: **FAIL**.

Missing/failed/unknown diagnoses count as incorrect. Cache disabled. Token counts are provider-reported; missing counts remain unknown.

MTTR is operator-assisted: confirmed fault through diagnosis, known fixture cleanup and three successful healthy probes. It is not autonomous remediation.

| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | Prompt / output tokens | Cleanup |
| --- | --- | --- | --- | --- | --- |
| oom_killed | 0/2 | 8.901 | 21.486 | 1724 / 82 | yes |
| bad_image | 0/2 | 6.468 | 16.793 | 927 / 105 | yes |
| db_pool_exhaustion | 0/2 | 9.309 | 21.802 | 1625 / 112 | yes |
| latency_spike | 0/2 | 8.975 | 20.599 | 1308 / 157 | yes |
| dns_block | 0/2 | 8.739 | 20.891 | 1345 / 110 | yes |
