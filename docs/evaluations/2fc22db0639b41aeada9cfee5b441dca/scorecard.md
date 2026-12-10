# TASK-06 measured scorecard

Run: `2fc22db0639b41aeada9cfee5b441dca`

Accuracy: **2/10 (20.0%)**. Acceptance: **FAIL**.

Missing/failed/unknown diagnoses count as incorrect. Cache disabled. Token counts are provider-reported; missing counts remain unknown.

MTTR is operator-assisted: confirmed fault through diagnosis, known fixture cleanup and three successful healthy probes. It is not autonomous remediation.

| Fault | Correct / planned | Mean diagnosis s | Mean operator-assisted MTTR s | Prompt / output tokens | Cleanup |
| --- | --- | --- | --- | --- | --- |
| oom_killed | 2/2 | 6.434 | 20.222 | 787 / 114 | yes |
| bad_image | 0/2 | 7.527 | 17.612 | 1054 / 119 | yes |
| db_pool_exhaustion | 0/2 | 9.306 | 22.936 | 1504 / 120 | yes |
| latency_spike | 0/2 | 8.729 | 21.144 | 1367 / 122 | yes |
| dns_block | 0/2 | 5.988 | 18.896 | 980 / 104 | yes |
