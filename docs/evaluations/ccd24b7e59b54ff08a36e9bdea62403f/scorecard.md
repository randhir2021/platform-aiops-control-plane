# TASK-06 measured scorecard

Run: `ccd24b7e59b54ff08a36e9bdea62403f`

Accuracy: **9/10 (90.0%)**. Acceptance: **PASS**.

Missing/failed/unknown diagnoses count as incorrect. Cache disabled. Token counts are provider-reported; missing counts remain unknown.

MTTR is operator-assisted: confirmed fault through diagnosis, known fixture cleanup and three successful healthy probes. It is not autonomous remediation.

| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | Prompt / output tokens | Cleanup |
| --- | --- | --- | --- | --- | --- |
| oom_killed | 2/2 | 26.466 | 39.848 | 1320 / 171 | yes |
| bad_image | 2/2 | 23.435 | 33.409 | 999 / 179 | yes |
| db_pool_exhaustion | 1/2 | 28.404 | 41.210 | unknown | yes |
| latency_spike | 2/2 | 22.344 | 34.570 | 1164 / 145 | yes |
| dns_block | 2/2 | 23.185 | 35.531 | 1169 / 121 | yes |
