# Development and CI notes

The primary program author is AI. Human reviewers define requirements, review contracts, and verify evidence. Read the language manual and capability index before proposing changes. Reuse existing capabilities; do not silently translate AXIOM programs into another language. Record whether each change is proposed, implemented, executed, or independently verified.

## GitHub Actions budget

Treat runner usage as a limited resource. The baseline workflow is manually dispatched, Linux-only, headless, limited to five minutes, and cancels superseded runs on the same ref. Run locally first; dispatch only for meaningful checkpoints. Do not schedule recurring jobs, enable automatic push/PR runs, add OS matrices, upload large artifacts, or use paid runners without the owner's approval. Review Actions usage before increasing coverage. Screen, Windows, sanitizer and extended fuzzing runs are separate opt-in validation work.

## Baseline

The supplied 2026-11-30 archive is v0.5. Do not claim v0.5.5 or the GCD prover correction until that source is supplied and tested. Keep positive and negative regression cases when proof rules change.
