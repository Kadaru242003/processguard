# Release: what would be published, how, and how to go back

**Released on Dec 22, 2026:** commit `32042b2` was pushed to GitHub `main` (both CI jobs passed) and deployed as Space revision `ae986f6`. A live DeepSeek
test then found four defects ([postmortem](DEEPSEEK_SMOKE_TEST_POSTMORTEM.md)). **The version that corrects them has not been released.** That needs the owner's explicit decision.

| | Now public | Candidate |
|---|---|---|
| GitHub `main` | `32042b2` | the version after it, on branch `final-submission`, not committed when this was written |
| Hugging Face Space | revision `ae986f6`, built from `32042b2` | the 92 files in [release/space_files.sha256](release/space_files.sha256), one of them new (`processguard/configscope.py`) |

The candidate builds on `32042b2`, so GitHub is a plain fast-forward. Runtime dependencies: none beyond the Python 3.11 standard library. Front-end packages are
pinned in `web/package-lock.json`.

## Checked on the candidate (Dec 22, 2026, working folder)

| Check | Result |
|---|---|
| Python, macOS | 1284 passed, 6 skipped |
| Python, Linux containers (arm64, and x86-64 under emulation) | 1283 passed, 7 skipped |
| Browser tests, macOS Chromium (`tools/browser_tests.sh`) | 26 of 26 |
| Production build | passes |
| Ten recorded live scenarios, replayed offline (`tools/replay_live.py`) | the false sentence is refused; Q1 gives S125; no reply is a new model run |
| Red-team scripts | 15 of 17 print the record; the two others print what `tools/redteam/supplement_2026_12_22.json` explains |
| M2 gates | 8 of 9; outcome classes 58 of 60, as on `32042b2`; correct explanations refused 4 of 80, was 3 (see [FINAL_EVIDENCE.md](FINAL_EVIDENCE.md)) |
| Development benchmark, practice set, the 72, rules-only | 38 of 40; 36 of 41 on behaviour; 64 of 72; as on `32042b2` |
| A bundle with one value edited | fails "Source values" and "Recompute" |

**Not checked:** the model reader on this code (it needs a paid run), and browsers other than Chromium.

## Evaluation material in this release

All question sets, with answers, are already on public GitHub `main`: the 60, 50, 80, 40, 41 and 72. No unseen set exists before or after the push ([status of each set](FINAL_EVIDENCE.md#status-of-the-evaluation-sets)).

## Publish

1. `bash deploy/github/publish_repo.sh`: reads only. It searches every file and every version of it in the history, and checks every path of every commit
   (a renamed or deleted file is still there) for private names and for three internal documents. It must end with CHECK PASSED and exit code 0; a
   check that cannot run counts as a failure. It finds known token formats, the values of a local `.env` (also behind a link; one it cannot read is a failure) and the patterns you list, not every possible secret: its
   limits are at the top of `deploy/github/release_scan.py`. It needs the local file `deploy/github/personal_patterns.local`, which is not in a new worktree.
2. `git push origin final-submission:main` (fast-forward; never force). Wait until both CI jobs are green.
3. `bash deploy/hf-space/publish.sh` from the same commit. It asks for a write token; secrets and variables already set stay.
4. When the Space says Running:
   - `curl -s https://kadaru-processguard.hf.space/healthz` answers.
   - `/tour`: run all six checks. Check 2 must ask about the sludge pumping, and pressing "Use these limits" must not get past it.
   - Ask "Ammonia violations must not go above 30 days. Lowest OCI?". It must recommend S125. A question back means that `32042b2` is still running.
   - Ask "Ammonia violations under a month, lowest aeration energy". It must ask about that limit.
   - Read one explanation to the end. It may call a pass or fail result stable, never a duration.
   - Download a bundle and run `python3.11 tools/verify_bundle.py FILE` in a clone of `main`.
5. Write the new Space revision into [FINAL_EVIDENCE.md](FINAL_EVIDENCE.md) ("Which code is where").

## Go back

- **Space:** in a clone of the Space, `git revert --no-edit HEAD && git push` restores the files of the revision before it (`ae986f6`); it rebuilds in a few minutes.
  Stored analyses on the Space do not survive a rebuild (its storage is temporary).
- **GitHub:** `git revert` the range and push. Never force-push: the history is part of the evidence.
- **Only the model misbehaves:** `bash deploy/hf-space/enable_real_model.sh --off`. The Space restarts on rules only.

## Known risk while judging

The Space sleeps after 48 hours without a visitor, and the next visitor waits for it to start. Open it once a day until results are out.
