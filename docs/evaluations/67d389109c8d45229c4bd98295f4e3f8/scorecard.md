# TASK-06 measured scorecard

Run: `67d389109c8d45229c4bd98295f4e3f8`

Accuracy: **0/10 (0.0%)**. Acceptance: **FAIL**.

Missing/failed/unknown diagnoses count as incorrect. Cache disabled. Token counts are provider-reported; missing counts remain unknown.

MTTR is operator-assisted: confirmed fault through diagnosis, known fixture cleanup and three successful healthy probes. It is not autonomous remediation.

| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | Prompt / output tokens | Cleanup |
| --- | --- | --- | --- | --- | --- |
| oom_killed | 0/2 | 6.342 | 17.522 | 793 / 124 | yes |
| bad_image | 0/2 | 6.500 | 16.908 | 791 / 124 | yes |
| db_pool_exhaustion | 0/2 | 8.602 | 21.458 | 986 / 134 | yes |
| latency_spike | 0/2 | 7.250 | 18.655 | 984 / 134 | yes |
| dns_block | 0/2 | 7.432 | 19.921 | 988 / 132 | yes |
