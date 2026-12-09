# ADR-004: Sequential task delivery with review gates

Status: Accepted

## Context

Later features depend on the merged foundation and must not race ahead on stale
branches or claim evaluations that have not run.

## Decision

Deliver TASK-01 through TASK-06 in order, one feature branch and PR at a time. Use
a fresh task for each feature after its predecessor merges. Optional TASK-07 and
TASK-08 follow the critical path. Require lint, security, and test checks, human
review, and resolution of P0/P1 findings. Squash merge into protected `main`.

## Consequences

No autonomous merge or daily implementation dispatcher is enabled by default.
PRs include actual validation evidence and updated ADRs. Automatic Codex review
is configured separately in account/repository settings; checking in `AGENTS.md`
provides guidance but does not itself enable or technically enforce that review.
