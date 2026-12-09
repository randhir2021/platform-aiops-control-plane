# Codex Cloud environment

1. Connect `randhir2021/platform-aiops-control-plane` in Codex Cloud settings.
2. Create an environment for this repository using Python 3.13 and GNU Make.
3. During environment preparation, run `bash scripts/bootstrap.sh`. The installer
   needs PyPI, GitHub releases, and Trivy's OCI database/check registries.
4. Verify `make lint`, `make security`, and `make test`, then publish the environment.
5. Start a fresh cloud task with High reasoning for each roadmap item after the
   preceding PR merges. Refresh cached environments when tool pins change.

The bootstrap must come from the foundation branch until TASK-01 is merged. A
seed-only `main` contains the contributor rules but not the toolchain. After merge,
refresh and republish the environment against `main`.

Enable automatic Code Review for this repository in Codex settings and verify the
personal review preference and trigger. Review settings and environment publication
must be checked in the UI; repository files cannot activate them.

Do not add cloud credentials for TASK-01. It only validates files locally. Offline
checks use checked-in Kubernetes schemas and the scanner data cached at bootstrap.
