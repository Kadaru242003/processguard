# Release: what would be published, how, and how to go back

**What is public now (checked Dec 24, 2026, by reading only):**

| | Public now | Before it |
|---|---|---|
| GitHub `main` | `37ec0c4b5ddfd7b94c436270ee20285d2665ff2e`, the merge of pull request 1 on Dec 24, 05:12 UTC. Its CI run passed | `b6203e42c748136e542db25a86548cd8e4a5a965` |
| Code that was approved and merged | `b7b406e5ad71acfacdae873315a9969a6f41c544` (the merge changes no file of it) | |
| Hugging Face Space `Kadaru/processguard` | revision `7f171e5a052b51b1d8e9e4b510f8bb32b7f8162d`, Dec 24, 04:49 UTC, built from `b7b406e`: 98 files, all equal to [release/space_files.sha256](release/space_files.sha256) | revision `65b8befd875808ac32e1bf24aa6af8ea3e063041`, built from `b6203e4` |
| How it runs | `public_demo=true`, `model_mode=mock`, Provider: mock, model `grammar-template-v1`, rate limits on. **No AI model is called** | |
| Evidence catalog | content SHA-256 `24a7d0581b18ab1b7992689cc6c7e179d922d250439b55d8aab9e8b32004bda6` | the same |

**Not released:** the corrections of the audit of Dec 24, 2026, on branch `post-release-audit-fixes`. They were not committed, pushed or deployed when this was
written; that needs the owner's explicit decision. Runtime dependencies: none beyond the Python 3.11 standard library. Front-end packages are pinned in
`web/package-lock.json`, and the GitHub Actions to full commits.

From the next deployment on, `/healthz` and `/api/version` show `build`: the commit the files were staged from. The version that is public now does not have it.

## Evaluation material in this release

All question sets, with answers, are already on public GitHub `main`: the 60, 50, 80, 40, 41 and 72. No unseen set exists before or after the push ([status of each set](FINAL_EVIDENCE.md#status-of-the-evaluation-sets)).

## Publish

1. `bash deploy/github/publish_repo.sh`: reads only. It searches every file and every version of it in the history, and checks every path of every commit
   (a renamed or deleted file is still there) for private names and for three internal documents. It must end with CHECK PASSED and exit code 0; a
   check that cannot run counts as a failure. It finds known token formats, the values of a local `.env` (also behind a link; one it cannot read is a failure) and the patterns you list, not every possible secret: its
   limits are at the top of `deploy/github/release_scan.py`. It needs the local file `deploy/github/personal_patterns.local`, which is not in a new worktree.
2. Commit, push the branch and merge it through a pull request; never force. Wait until both CI jobs are green.
3. Check out the merged commit with nothing modified, note the present Space revision (it is the one to go back to), and run
   `bash deploy/hf-space/publish.sh`. It asks for a write token; secrets and variables already set stay.
4. When the Space says Running:
   - `curl -s https://kadaru-processguard.hf.space/healthz` answers with `build` equal to that commit, `"public_demo": true` and `"model_mode": "mock"`.
   - On https://huggingface.co/spaces/Kadaru/processguard the page inside the frame offers "Open the full app", and Demo A runs there.
   - Ask "Lowest OCI with mean ammonia below 4 mg/L and p95 ammonia below 10 mg/L": S100. Ask "What scenario has the lowest OCI with ammonia and TSS
     violations under 30 days?": S125.
   - `/tour`: run all six checks. Check 2 must ask about the sludge pumping, and pressing "Use these limits" must not get past it.
   - Ask "Ammonia violations must not go above 30 days. Lowest OCI?". It must recommend S125.
   - Ask "Ammonia violations under a month, lowest aeration energy". It must ask about that limit.
   - Read one explanation to the end. It may call a pass or fail result stable, never a duration.
   - Download a bundle and run `python3.11 tools/verify_bundle.py FILE --expect ID` in a clone of `main`, with the id shown on the page. Exit code 0; without `--expect` it is 3 (consistent, not authenticated).
5. Write the new Space revision into this file and [FINAL_EVIDENCE.md](FINAL_EVIDENCE.md) ("Which code is where"), and the list of its files into
   `docs/release/space_files.sha256`.

## Go back

- **Space:** in a clone of the Space, `git revert --no-edit HEAD && git push` restores the files of the revision before it; it rebuilds in a few minutes.
  Today that is `7f171e5` back to `65b8bef` (code `b6203e4`). After the next deployment it is back to `7f171e5` (code `b7b406e`).
  Stored analyses on the Space do not survive a rebuild (its storage is temporary).
- **GitHub:** `git revert` the range and push. Never force-push: the history is part of the evidence.
- **Only the model misbehaves:** `bash deploy/hf-space/enable_real_model.sh --off`. The Space restarts on rules only. That is how it runs today, so there is nothing to switch off.

## Known risk while judging

The Space sleeps after 48 hours without a visitor, and the next visitor waits for it to start. Open it once a day until results are out.
