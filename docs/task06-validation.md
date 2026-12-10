# TASK-06 local validation — 10 December 2026

Branch: `feat/06-chaos-eval-benchmarks`, based on TASK-05 PR #6 squash merge
`dc436edc7258c7560a1d4164400c6dea9cf9196e`. The initial TASK-06 checkpoint
was local only, without publication or merge. No cloud deployment, paid inference,
purchase, protection change or automation change was performed. TASK-07/08 did
not start. TASK-05's publication exception does not authorize this release.

**Current local acceptance: PASS, 9/10 (90%).** The approved 3B/compact-profile
run completed all ten trials, counted one provider deadline failure as incorrect,
and verified cleanup and workload preservation. PR #7 subsequently squash-merged
at `9a3306e69c82197cbf6fa38a3ef4fb8bfbc61c56` on 10 December 2026,
after successful GitHub validation and the user's explicit immediate-merge
exception. The exception was consumed by TASK-06; post-merge main CI passed.

The initial 0.5B checkpoint did not meet accuracy acceptance; its best run was 2/10. All five faults actually
ran through the existing MCP child and cached local model, with deterministic
owned-Pod cleanup and healthy restoration. Do not describe structural execution
or passing safety tests as a passing RCA benchmark.

## Actual commands

From the repository, with workspace Python 3.13.15 and the existing pinned native
toolchain:

```powershell
./scripts/local-windows.ps1 -Targets @('lint', 'security', 'test')
./scripts/local-windows.ps1 -Targets eval-prepare
./scripts/local-windows.ps1 -Targets eval
```

Preparation also runs `docker build --provenance=false --platform linux/amd64`
under the unique TASK-06 tag, the same offline Trivy HIGH/CRITICAL gate without
finding suppressions, and the existing KinD image import/digest verification.
`eval-runtime.lock.json` records the selected final fixture identity. Raw image
scan output remains ignored at `.cache/local/task06/image-scan.json`.

The evaluation exits nonzero on missed accuracy; GNU Make and the Windows wrapper
correctly propagate that failure. No skipped native checks were counted as passes.
The first affected gateway/RCA/triage run passed 96 tests. The first complete gate
run passed 272 tests; additional ownership/recovery regressions were added afterward.
See the final gate record below for the final test count.

| Final repository check | Actual result |
| --- | --- |
| Ruff lint/format, strict mypy, YAML/Rego formatting | Passed |
| Gitleaks tree/history | No leaks after relabeling a public model hash that prose called an API digest; all rules retained |
| OPA | 10/10 policy tests passed |
| Strict offline Kubeconform | 41/41 resources valid, zero skipped; includes all six fixture Pod variants |
| Trivy configuration/dependencies | Zero HIGH/CRITICAL findings with cached data |
| pytest | 281 passed; whole measured source set 63% coverage; deterministic rubric 100% |
| Changed TASK-06 fixture image | Native offline Trivy passed with zero HIGH/CRITICAL findings |

The final combined lint/security/test invocation passed after the last safety guard
and exported scored evidence. Earlier, Gitleaks flagged a public SHA-256 identity
in prose, not a credential; that wording was corrected and checks rerun. No ignore
rule, scanner bypass or security setting was added. Tests
cover wrong/unknown/cached diagnoses, citation support, missing/duplicate trials,
invalid durations/metrics, strict Pod typos, model/client failures and Ctrl+C,
foreign/malformed ownership, creation-response loss, stale-state refusal,
concurrent lock refusal and stopping/export after recovery failure. Real lifecycle
and inference remain separately measured by `make eval`.

Actual API authorization was verified separately with the existing
`scripts.rca_smoke.kubernetes_denials(provision())` and
`application_denials(...)`: all twelve forbidden Kubernetes requests returned
**403**, and application-level tool/scope escapes were denied. These checks use
the actual short-lived triage credential in memory; no token was printed/saved.

## Live run history

Every row ran the five real faults twice with one uncached RCA call per trial.
The symptom/citation scoring rules were not relaxed to turn failures into passes.

| Run | Correct/planned | Owned cleanup | Original workloads/Argo preserved | Observation |
| --- | --- | --- | --- | --- |
| [18734a19](evaluations/18734a191a274ec0b9481cf3380504e9/scorecard.md) | 0/10 | 10/10 | Yes | Optional cause omitted; old-style fluent explanations did not satisfy classification contract |
| [2fc22db0](evaluations/2fc22db0639b41aeada9cfee5b441dca/scorecard.md) | 2/10 | 10/10 | Yes | Required cause; only OOM classifications correct; unknowns/incorrect citations failed |
| [67d38910](evaluations/67d389109c8d45229c4bd98295f4e3f8/scorecard.md) | 0/10 | 10/10 | Yes | Schema-first response remained inconsistent; insufficient outcomes/wrong labels failed |
| [50f3a758](evaluations/50f3a758e13a46fa9d3a95c57beee92e/scorecard.md) | 0/10 | 10/10 | Yes | Final schema-grounded cached-model run; insufficient/invalid/wrong predictions failed |
| [ccd24b7e](evaluations/ccd24b7e59b54ff08a36e9bdea62403f/scorecard.md) | **9/10 (90%), PASS** | 10/10 | Yes | Approved 3B/compact profile; one DB-pool provider deadline miss counted incorrect |

Each linked directory includes actual sanitized reports and metadata. The initial
run predates source-hash recording and identifies a dirty base HEAD; later runs
record source fingerprints. Subsequent normalized-LF hashes distinguish source
content from checkout line endings. There is no claim that early experiments are
reproduced by the final prompt; they are retained development failures.

After those runs, saved-evidence diagnostic replays compared schema grounding,
JSON-only decoding, a compact prompt, both generate/chat APIs and uniform category
examples. They still failed classification. [Their actual outputs](evaluations/development-replays/)
are development evidence only: they do not inject faults, collect fresh MCP data,
measure recovery or count toward end-to-end acceptance. No alternate paid/cloud
model was used. At that checkpoint only `qwen2.5:0.5b` was cached. The user subsequently
authorized one free larger local model download up to 2 GB; see the approved
model profile below.

## Measurement boundaries and retained limits

The runtime is existing portable Ollama 0.40.21, checked against the retained
official archive checksum. Cached model SHA-256 identity:
`a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67`.
All cached model/config/template/system/license blobs were separately SHA-256
checked against their manifest references; every reference matched. The current
Ollama cache tag wraps the original manifest as an additional layer, so the tag
file hash differs from the API's original-manifest identity. No model/cache data
was rewritten to improve results.

Actual fault mechanics, timing bounds, rubric and cleanup failure recovery are
documented in [the runbook](evaluation.md). DB exhaustion uses real SQLite leases;
DNS uses a Pod-only resolver blackhole; image failure is local cache absence.
There is no claim of a PostgreSQL outage, registry outage, CNI enforcement or
production incident. Diagnosis time includes model loading and MCP; MTTR includes
known-fixture operator recovery and three healthy probes, not autonomous repair.
Tokens are actual provider counts; unknown metrics remain unknown. This is a small
fixed development set with no held-out accuracy or production MTTR inference.

The original seven Deployment UIDs/generations/templates and TASK-05 Application/
Rollout UIDs/specs are compared before/after each complete run. Application health
must remain Healthy/Synced and original Deployments ready. No existing Deployment,
Service, Argo desired state or RBAC capability was broadened by fault injection.
The explicit operator reapplies the existing triage RBAC to issue its scoped token.

The [Loom script](task06-demo-script.md) is provided; no video was recorded/uploaded.
The script states failed accuracy and the synthetic/operator-assisted limits.
Passing offline checks do not waive the missed benchmark acceptance. At the
initial checkpoint publication remained held; no subsequent roadmap task was
authorized by that checkpoint.

The initial checkpoint native image scan covered exactly Docker image
`sha256:3fdc3ef58ec8140b30ead7dab505903dffbfb8ed00bce2c2acba5e01db5483bd`;
its scanner metadata identity equaled the Docker identity and contained zero
HIGH/CRITICAL findings. Trivy 0.77.0 used database UpdatedAt
`2026-12-09T01:22:29Z`; vulnerabilities published after that snapshot are outside
this result. The final fixture/model lock is checked in.

A final occupied-port refusal guard was added after the last scored run; it changes
operator setup safety, not the RCA prompt/rubric or fixture image. Its negative
regression and a separate real healthy-fixture lifecycle check are recorded at the
local checkpoint. No scored run is represented as having exercised later source.
Usage is unknown on failed output paths that do not retain completion metrics; no
full cost/token total is claimed for suites with unavailable usage, including the
passing run with one failed provider call.

Final native lifecycle verification completed two consecutive healthy-fixture cycles
with six passing checkout probes, zero remaining evaluation Pods, seven original
Deployments preserved and TASK-05 Argo state preserved. See
[the actual lifecycle result](evaluations/final-lifecycle.json). The preexisting
Argo dashboard process remained running and returned HTTP 200 on port 8080. Owned
Ollama and evaluation forwards were stopped; cached inputs were retained.

## Draft publication authorization and merge gate

After checkpoint `947d78c`, the user explicitly requested a PR, instructed merge
only after everything succeeds, and reaffirmed at least 90% benchmark success.
This authorizes publishing one draft TASK-06 PR; it does not waive accuracy,
security checks, repository review controls or the roadmap's 24-hour review age.
No auto-merge setting is enabled. Merge requires all five real faults, a complete
live scorecard with at least 9/10 correct diagnoses, verified cleanup/preservation,
passing repository and GitHub checks on the reviewed head, and applicable review
requirements. Failed runs remain part of the evidence history. TASK-07/08 remain
out of scope. Publication itself granted no model-download permission. The user later explicitly
authorized the one-model download in response to the separate approval question.

## Approved larger local model and bounded profile

The user approved one free larger local Ollama model, up to 2 GB. The operator
downloaded Qwen 2.5 3B from the official registry: **1,929,912,432 bytes**, without
cloud inference, purchase or a new native runtime. The retained pinned Ollama
0.40.21 archive/executable checks passed. The official model-manifest identity and
all five referenced blob sizes/SHA-256 hashes matched. See
[download receipt](evaluations/qwen2.5-3b-download.json),
[original manifest](evaluations/qwen2.5-3b-manifest.json) and
[Qwen Research License](../schemas/licenses/Qwen2.5-3B.txt). The 0.5B cache was
preserved; weights are not committed.

Balanced saved-evidence calibration (not acceptance) initially timed out at 15s
on all five cases. A 30s attempt with the verbose profile yielded 2/5. Compact
context plus concise response instructions yielded 5/5 in approximately 17-23s.
All three actual calibration outputs are retained with the development replays.
Routing source URLs/top-level names are omitted only from inference; reports
retain concrete source links and sanitized records. Symptoms, citation validation,
case labels, cache-disabled policy and scoring rules did not change. This is a
combined model/profile change, not a controlled claim about model size alone.

The selected tenant route now shares the existing total 30-second inference
budget: one attempt up to 30s or two attempts whose timeouts sum to <=30s. The
25s MCP deadline and approximately 60s overall RCA bound remain. Five boundary
regressions exercise accepted/rejected single/fallback routes and unrelated
provider isolation; provenance compaction has its own regression. No direct
cluster-write authority is added. The same scoped ten-minute triage identity is
refreshed between five-case repetitions without retrying failed diagnoses.

## Fresh live acceptance with the approved profile

`./scripts/local-windows.ps1 -Targets @('eval-prepare', 'eval')` rebuilt and scanned
the changed image, then ran all five fresh faults twice through real MCP and local
Ollama. Run `ccd24b7e59b54ff08a36e9bdea62403f` returned exit 0 and **9/10 (90%)**.
OOM, bad image, latency and DNS were 2/2; DB pool was 1/2. The first DB-pool
provider request expired at its bound, returned unavailable, and remains incorrect.
There was no per-trial retry, cache-hit diagnosis or missing-trial exclusion.
All ten cleanups and healthy restorations passed. The seven original Deployment
UIDs/generations/templates and Argo Application/Rollout state passed preservation.
All recorded agent/runner source fingerprints matched the final source at export.

The final combined `lint security test` invocation passed with **281 tests** and
63% total measured coverage; deterministic rubric coverage remains 100%. The
changed fixture image is pinned in `eval-runtime.lock.json`; native Trivy reported
zero HIGH/CRITICAL findings against the retained database. As with earlier runs,
newer vulnerabilities and native model/runtime vulnerability auditing are outside
that scan. Model weights were checksum-verified, not claimed to have a publisher
signature or security audit.

Only the final model/profile is represented by this passing score. The earlier
failed live runs and saved-evidence calibration remain visible. The ten-trial
sample is small and in development; future evidence/load may yield a different
rate. No production accuracy, autonomous MTTR or causal quality of every word of
model prose is inferred. The original approximately 60s RCA bound and all
security/citation/scoring gates remain in force. Normal GitHub validation on the
published head was required before merge. The later explicit TASK-06-only user
exception waived review age; it did not waive checks or authorize later releases.

After acceptance, the renewed triage identity again received all twelve actual
Kubernetes 403 denials and passed the application-denial checks. Final reads
confirmed zero evaluation Pods, seven ready original Deployments and a healthy,
synced TASK-05 application. See [final lifecycle result](evaluations/qwen3b-final-lifecycle.json).
The native Trivy report's image identity matched the exact Docker image
`sha256:913b62b28867bcdeb9ed36136080582734712e427e2d8ffee01facf598f23196`
with zero HIGH/CRITICAL findings; [image verification](evaluations/qwen3b-image-verification.json)
records that identity, database timestamp and raw-report checksum.
