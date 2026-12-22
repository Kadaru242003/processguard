# Release: what would be published, how, and how to go back

Nothing below has been done. Publishing needs the owner's explicit decision.

| | Now public | Candidate |
|---|---|---|
| GitHub `main` | `9d35b6e` | branch `final-submission`: code `2aa6c71`, then documentation only |
| Hugging Face Space | revision `e9a80c7`, built from `9db056b` | the 91 files in [release/space_files.sha256](release/space_files.sha256) |

The candidate descends from both, so GitHub is a plain fast-forward. The Space changes 27 files and gains 8
(`binding`, `clauses`, `compose`, `direction`, `passfail`, `scope`, `standing` in `processguard/`, and `OpenParts.tsx`).
Runtime dependencies: none beyond the Python 3.11 standard library. Front-end packages are pinned in `web/package-lock.json`.

## Verified before release (Dec 22, 2026, fresh clone of `2aa6c71`)

| Check | Result |
|---|---|
| Python, macOS | 1042 passed, 6 skipped |
| Python, Linux container (arm64) | 1041 passed, 7 skipped |
| Browser tests, macOS Chromium (`tools/browser_tests.sh`) | 26 of 26 |
| Production build | passes |
| Red-team scripts | 17 of 17 print exactly what was recorded |
| M2 gates | 8 of 9; outcome classes 58 of 60, as on `886607e` (see [FINAL_EVIDENCE.md](FINAL_EVIDENCE.md)) |
| Development benchmark, rules-only | 38 of 40, 0 wrong executions |
| Practice set, rules-only | 36 of 41 on behaviour, 0 hard misses |
| Bundles made by `9db056b` | still verify with the candidate's checker |
| A bundle with one value edited | fails "Source values" and "Recompute" |

The Python files ran as four groups side by side, whole files together. **Not checked:** the model reader on this code (it needs a
paid run), x86 Linux, and browsers other than Chromium.

## Publish

1. `bash deploy/github/publish_repo.sh`: a check that changes nothing. Every line must say ok. It needs the local file
   `deploy/github/personal_patterns.local`, which is not in a new worktree.
2. `git push origin final-submission:main` (fast-forward; never force). Wait until both CI jobs are green.
3. `bash deploy/hf-space/publish.sh` from the same commit. It asks for a write token; secrets and variables already set stay.
4. When the Space says Running:
   - `curl -s https://kadaru-processguard.hf.space/healthz` answers.
   - `/tour`: run all six checks. Check 2 must ask about the sludge pumping, and pressing "Use these limits" must not get past it.
   - Ask "Ammonia violations must not go above 30 days. Lowest OCI?". It must recommend S125. S075 means the old code is still running.
   - Download a bundle and run `python3.11 tools/verify_bundle.py FILE` in a clone of `main`.
5. Write the new Space revision into [FINAL_EVIDENCE.md](FINAL_EVIDENCE.md) ("Which code is where").

## Go back

- **Space:** in a clone of the Space, `git revert --no-edit HEAD && git push` restores the files of `e9a80c7`; it rebuilds in a few minutes.
  Stored analyses on the Space do not survive a rebuild (its storage is temporary).
- **GitHub:** `git revert` the range and push. Never force-push: the history is part of the evidence.
- **Only the model misbehaves:** `bash deploy/hf-space/enable_real_model.sh --off`. The Space restarts on rules only.

## Known risk while judging

The Space sleeps after 48 hours without a visitor, and the next visitor waits for it to start. Open it once a day until results are out.
