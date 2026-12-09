# TASK-03 local validation — 9 December 2026

This is evidence for the local `feat/03-llm-gateway` implementation based on
`0e656927b114abfe5d6fc2d63aef4275e996c24f` (TASK-02 squash merge). No push, PR,
merge, cloud deployment or branch-protection change was performed. Publication
remains with the daily coordinator: at most one new PR per Asia/Kolkata calendar
day, one open managed implementation PR, and at least 24 hours before human merge
eligibility. TASK-02's exceptions do not apply. TASK-04 and optional tasks have
not started.

## Required repository gates

The final `./scripts/local-windows.ps1 -Targets check` completed around 20:00 IST
using the workspace Python 3.13.15 validation venv and GNU Make/Git Bash.

| Gate | Actual result |
| --- | --- |
| Ruff lint and format, strict mypy, YAML lint, Rego format | Passed |
| Gitleaks working tree and all local Git history | No leaks found |
| Existing read-only OPA policy tests | 7/7 passed; these are TASK-04's specification, not implemented tools |
| Strict offline kubeconform schemas | 21 valid resources; 0 invalid/errors/skipped |
| Trivy configuration and dependency scan | 0 HIGH/CRITICAL against cached data |
| pytest | 103 passed; 0 skipped, including 50 TASK-03 tests |
| pytest coverage | LLM module 94%; full configured source set 80% |
| pytest plus actual real-model smoke coverage | LLM module 94%; combined source set 83% |

Regression checks exercise tenant and global unit/call budget boundaries, charging
failed attempts, no refund, fallback budget exhaustion, tenant/provider/cache
separation, cache expiry/LRU/disabled and byte capacity, redaction on actual wire
and cached output, exact injected keys, safe logs/errors, immutable configuration,
invalid inputs, concurrent busy rejection, provider schema failures, redirects,
429 responses, body limits, compression rejection, duplicate framing headers,
truncation, chunked framing and a real socket timeout.

The redaction fixtures use generated synthetic credential values. No saved GitHub
PAT was read or used. Remote providers were tested using mocks and locally
generated TLS credentials only; **no paid-provider calls were made**. Real loopback
TLS tests verify the OpenAI-style request/auth header, successful certificate
verification and rejection of the wrong hostname. A malformed mocked remote
response triggers fallback through an actual loopback Ollama-protocol peer.
These checks do not certify compatibility with a particular paid service.

## Real Ollama acceptance

The host had approximately 80 GB free disk and 13 GB free physical memory before
setup. No Ollama listener/runtime was present. The official portable Windows
runtime was downloaded into ignored `.cache/ollama/`, checked against the release
checksum list and extracted without a system install or reboot:

- Ollama version: `0.40.21`.
- Archive SHA-256: `fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130`.
- Source: [official release](https://github.com/ollama/ollama/releases/tag/v0.40.21).
- Model: `qwen2.5:0.5b`, 397,821,319 bytes, Q4_K_M, 494.03M parameters.
- Model manifest digest: `a8b0c51577010a279d933d14c2a8ab4b268079d44c5c8830c0a93900f1827c67`.

The process was bound to `127.0.0.1:11434` with `OLLAMA_NO_CLOUD=1`, a
repository-local model cache, one parallel request/loaded model and queue limit
two. The gateway requests `keep_alive=0`; test generation unloads the model.
`make llm-smoke` passed initially. The final run used
`python -m coverage run --append -m scripts.llm_smoke` after the pytest gate:

```json
{"real_fallback": true, "cache_hit": true, "budget_denied": true, "model": "qwen2.5:0.5b", "output_characters": 34, "elapsed_seconds": 1.935}
```

An absent `task03-deliberately-missing` primary model returned a provider failure;
the real Qwen model produced the fallback completion. The identical repeat was
cached. A different prompt was denied after the two-call budget was spent. No
mock replaced inference in this acceptance. The initial pre-interruption run took
1.484 seconds; neither observation is an RCA quality, throughput or MTTR benchmark.
The final run included client work, failed primary, model loading, inference and
the cache/denial assertions; runtime/model download were outside that timing.

After validation the TASK-03-owned Ollama process is stopped; its runtime, model
and logs remain ignored under `.cache/ollama/` for future explicit local runs.
No persistent PATH/service configuration or system security setting was changed.

## Updated application image

Because the existing Dockerfile copies `src/`, a separate local
`platform-aiops-demo:task03` image was built and scanned. The TASK-02 image tag,
manifests and running `platform-aiops-task02-control-plane` were not replaced.

- Final Docker image/index ID: `sha256:392c2254c75bb8f974e881e5134c89f5e8a6043c620d1c6e1c48039888f0696c`.
- Linux application manifest: `sha256:63a13c065e137c0ec4324c5ded2f274be8847a11e301cdc7b14751a5ca1b82e7`.
- Image configuration: `sha256:32f6120c2700bd9d2fcd48367f307d72abb8fbe47f6873adbbe3b0c4a91a516e`.
- Trivy image source `docker`, scanners `vuln`, severity `HIGH,CRITICAL`, exit code
  0; **0 HIGH/CRITICAL** for Alpine 3.24.4 and installed Python packages.
- Cached DB updated `2026-12-09T01:22:29Z`, downloaded `2026-12-09T05:28:56Z`.
- Scanning used offline/no-update flags and no waivers. Findings published after
  that database snapshot are not covered. This does not audit the Ollama native
  binary, model weights, or existing telemetry backend images.

An exploratory image build with `--network=none` failed at the existing pinned APK
installation step. The normal build succeeded using existing locked install
layers; only source was recopied. A fully cold offline image build is not claimed.
No new container/deployment or container security exception was introduced.

Local ignored evidence: `.cache/task03-check.log`, `.cache/task03-llm-smoke.log`,
`.cache/task03-coverage.log`, `.cache/task03-image-build.log`,
`.cache/task03-image-scan.json`, `.cache/ollama/tags.json` and runtime logs.
These are local evidence, not committed runtime/credential artifacts.

## Limitations and publication readiness

Pattern redaction is incomplete; synthetic data is mandatory. Budget units are
not billing tokens or dollars, and ledgers/cache reset with the gateway instance.
The shared cache isolates tenant values but not eviction capacity. A trusted
caller must authenticate tenants. Provider computation may continue after client
timeout. The narrow HTTP adapter and exact model matching deliberately reject
unsupported formats; real paid-provider acceptance is untested.

The first full gate required unsandboxed native-tool execution after a Windows
loader failure in the sandbox. A subsequent final-validation request was blocked
by automatic approval review's account usage limit and executed successfully on
the user's retry after recovery. Neither condition was treated as a passing check.
There is no remaining local validation prerequisite for the implemented scope;
the feature is ready for the daily publication queue and subsequent review.
