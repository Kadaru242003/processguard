#!/usr/bin/env bash
# Checks this repository before it goes on GitHub, and publishes it only when you ask.
#
#   bash deploy/github/publish_repo.sh                      check only: scans, changes nothing, pushes nothing
#   bash deploy/github/publish_repo.sh --go --heldout=publish
#       commits the working tree, scans again, creates github.com/Kadaru242003/processguard as a PUBLIC repository
#       and pushes this branch's history to main. Needs the GitHub CLI (gh) signed in to that account.
#
# The scans never read the sealed held-out questions file: it is excluded from every content search by path.
# It IS in the git history (committed with its hash on Dec 14, before any tuning), so publishing the history
# publishes it. --heldout=publish says you accept that; without it, --go stops.
set -euo pipefail
cd "$(cd "$(dirname "$0")/../.." && pwd)"
OWNER="${GH_OWNER:-Kadaru242003}"
NAME="${GH_REPO:-processguard}"
HELD="evals/m4/dataset_heldout.json"
EXCL=":(exclude)$HELD"
PAT='hf_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{20,}|sk-ant-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|gho_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY'
# Your phone number and home address are kept in a local file that is never published (it is gitignored),
# so this public script does not carry them itself.
PERSONAL_FILE="deploy/github/personal_patterns.local"
UNPUBLISHED=(docs/PROJECT_HANDOFF.md docs/PROJECT_HANDOFF_PHASE1.md docs/M5_READINESS_ASSESSMENT.md)
GO=0; HELDOUT=""
for a in "$@"; do
  case "$a" in --go) GO=1;; --heldout=*) HELDOUT="${a#--heldout=}";; --check) ;; *) echo "unknown option $a" >&2; exit 2;; esac
done
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || { echo "Not a git repository." >&2; exit 2; }
fail=0
bad() { echo "  PROBLEM: $*"; fail=1; }
ok() { echo "  ok: $*"; }

files() {  # every file that would be published: tracked plus new, minus ignored and the unpublished list
  git ls-files -z -co --exclude-standard | tr '\0' '\n' | grep -vxF "$HELD" | grep -vxF -f <(printf '%s\n' "${UNPUBLISHED[@]}") || true
}

scan() {
  echo "1. Files to publish"
  local n; n="$(files | wc -l | tr -d ' ')"; ok "$n files (plus the held-out questions file, if tracked)"
  for f in "${UNPUBLISHED[@]}"; do
    if git ls-files --error-unmatch "$f" >/dev/null 2>&1; then echo "  note: $f is tracked now; --go stops tracking it (it stays on your disk)"; fi
  done

  echo "2. Secrets in the files"
  local hits; hits="$(files | tr '\n' '\0' | xargs -0 grep -lIE "$PAT" 2>/dev/null || true)"
  if [ -n "$hits" ]; then bad "token-like text in: $(echo "$hits" | tr '\n' ' ')"; else ok "no token-like text"; fi
  if git ls-files -co --exclude-standard | grep -qE '(^|/)\.env($|\.)|\.pem$|\.key$|\.sqlite$|\.db$'; then
    bad "an .env, key or database file would be published"; else ok "no .env, key or database file"; fi

  echo "3. Secrets in the history (every commit, every file except the held-out questions)"
  local h; h="$(git log -p --all -- . "$EXCL" | grep -cE "$PAT" || true)"
  if [ "$h" != "0" ]; then bad "$h token-like lines in past commits; do not publish the history"; else ok "none"; fi
  if [ -f .env ]; then
    local vals; vals="$(grep -E '^[A-Za-z_]*(TOKEN|KEY|SECRET)[A-Za-z_]*=' .env | cut -d= -f2- | tr -d "\"' " | awk 'length($0)>=12' || true)"
    local leaked=0
    while IFS= read -r v; do
      [ -z "$v" ] && continue
      if files | tr '\n' '\0' | xargs -0 grep -lIF -- "$v" >/dev/null 2>&1; then leaked=1; fi
      if git log -p --all -- . "$EXCL" | grep -qF -- "$v"; then leaked=1; fi
    done <<< "$vals"
    if [ "$leaked" = 1 ]; then bad "a value from your .env appears in the files or history"; else ok "no value from your .env appears anywhere"; fi
  fi

  echo "4. Personal details"
  if [ ! -s "$PERSONAL_FILE" ]; then
    bad "the local list of personal details ($PERSONAL_FILE) is missing, so this check could not run"
  else
    local p; p="$(files | grep -vxF "$PERSONAL_FILE" | tr '\n' '\0' | xargs -0 grep -lIE -f "$PERSONAL_FILE" 2>/dev/null || true)"
    if [ -n "$p" ]; then bad "phone or home address in: $(echo "$p" | tr '\n' ' ')"; else ok "no phone number or home address in the files"; fi
    if git log -p --all -- . "$EXCL" | grep -qE -f "$PERSONAL_FILE"; then bad "phone or home address in the git history"; else ok "no phone number or home address in the history"; fi
  fi
  echo "  note: commits carry the author email $(git log -1 --format=%ae 2>/dev/null || echo '?'); GitHub shows it on public commits"

  echo "5. Large files (GitHub refuses files over 100 MB)"
  local big; big="$(files | tr '\n' '\0' | xargs -0 -I{} sh -c 'test -f "{}" && s=$(wc -c < "{}") && [ "$s" -gt 50000000 ] && echo "{}"' 2>/dev/null || true)"
  local bigh; bigh="$(git rev-list --objects --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(rest)' | awk '$1=="blob" && $2>50000000 {print $3}' || true)"
  if [ -n "$big$bigh" ]; then bad "files over 50 MB: $big $bigh"; else ok "nothing over 50 MB"; fi

  echo "6. Held-out questions"
  local hc; hc="$(git log --all --format=%h -- "$HELD" | wc -l | tr -d ' ')"
  if [ "$hc" -gt 0 ]; then echo "  in $hc commit(s) of the history: publishing the history publishes them (used once, hash committed Dec 14)"
  else echo "  not in the history"; fi
}

echo "ProcessGuard publish check ($(git rev-parse --abbrev-ref HEAD) at $(git rev-parse --short HEAD))"
scan
if [ "$GO" = 0 ]; then
  echo
  if [ "$fail" = 0 ]; then echo "CHECK PASSED. Nothing was changed or pushed."; else echo "CHECK FOUND PROBLEMS. Nothing was changed or pushed."; fi
  exit "$fail"
fi

[ "$fail" = 0 ] || { echo "Stopping: fix the problems above first. Nothing was pushed."; exit 1; }
if [ -n "$(git log --all --format=%h -- "$HELD")" ] && [ "$HELDOUT" != "publish" ]; then
  echo "Stopping: the held-out questions are in the history. Re-run with --heldout=publish to publish them. Nothing was pushed."; exit 1
fi
command -v gh >/dev/null || { echo "Stopping: the GitHub CLI is not installed (brew install gh, then gh auth login). Nothing was pushed."; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "Stopping: the GitHub CLI is not signed in (gh auth login). Nothing was pushed."; exit 1; }
WHO="$(gh api user --jq .login)"
[ "$WHO" = "$OWNER" ] || { echo "Stopping: gh is signed in as $WHO, not $OWNER. Nothing was pushed."; exit 1; }

echo "7. Committing the working tree"
for f in "${UNPUBLISHED[@]}"; do git rm -q --cached --ignore-unmatch "$f"; done
git add -A
if git diff --cached --quiet; then echo "  nothing new to commit"; else git commit -qm "Zyrelyx submission state"; echo "  committed $(git rev-parse --short HEAD)"; fi
fail=0; scan
[ "$fail" = 0 ] || { echo "Stopping after the commit: problems above. Nothing was pushed."; exit 1; }

echo "8. Publishing github.com/$OWNER/$NAME"
if gh repo view "$OWNER/$NAME" >/dev/null 2>&1; then
  echo "  the repository exists; pushing to it"
else
  gh repo create "$OWNER/$NAME" --public --disable-wiki \
    --description "Plain-language questions about simulated wastewater aeration, with every number traced to a stored BSM2 result" \
    --homepage "https://kadaru-processguard.hf.space" >/dev/null
  echo "  created"
fi
git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$OWNER/$NAME.git"
git push -q -u origin HEAD:main
gh repo edit "$OWNER/$NAME" --visibility public --accept-visibility-change-consequences >/dev/null 2>&1 || true
gh repo edit "$OWNER/$NAME" --add-topic wastewater,bsm2,ai-agents,llm-evaluation,mcp,zyrelyx >/dev/null 2>&1 || true
echo "Public: https://github.com/$OWNER/$NAME"
echo "CI runs on this push: https://github.com/$OWNER/$NAME/actions"
