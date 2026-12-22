"""The publish check fails closed. Every repository here is a throwaway one with made-up values; nothing is ever sent."""
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "deploy" / "github"
PERSON = "ZZSYNTHETIC-555-0100"                      # a made-up detail
TOKEN = "hf_" + "Z" * 34                             # joined here, so this file holds no token-like text
HELD = "evals/m4/dataset_heldout.json"
PATTERNS = "deploy/github/personal_patterns.local"
FULL_GO = ("--go", "--heldout=publish")


def git(repo, *a):
    return subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True, text=True).stdout


def commit(repo, message="c"):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "deploy" / "github").mkdir(parents=True)
    for f in ("publish_repo.sh", "release_scan.py"):
        shutil.copy(SRC / f, r / "deploy" / "github" / f)
    (r / ".gitignore").write_text("*.local\n")
    (r / PATTERNS).write_text(PERSON + "\n")
    (r / "a.txt").write_text("nothing to see\n")
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.name", "T")
    git(r, "config", "user.email", "synthetic@example.invalid")
    git(r, "config", "commit.gpgsign", "false")
    commit(r)
    return r


def check(repo, *args, path=None, stdin=""):
    env = {**os.environ, **({"PATH": f"{path}:{os.environ['PATH']}"} if path else {})}
    r = subprocess.run(["bash", "deploy/github/publish_repo.sh", *args], cwd=repo, capture_output=True, text=True, env=env, input=stdin)
    out = r.stdout + r.stderr
    assert PERSON not in out and TOKEN not in out and "synthetic@example.invalid" not in out   # never shown, whatever happens
    if r.returncode:
        assert "CHECK PASSED" not in out or args == FULL_GO
    return r.returncode, out


def line(repo, name):
    """How the check names a file: its place in a list anyone can print."""
    names = subprocess.run("git ls-files -co --exclude-standard | LC_ALL=C sort", cwd=repo, shell=True, capture_output=True, text=True)
    return f"line {names.stdout.splitlines().index(name) + 1}"


def shim(tmp_path, name, body):
    d = tmp_path / "bin"
    d.mkdir(exist_ok=True)
    (d / name).write_text("#!/bin/bash\n" + body)
    (d / name).chmod(0o755)
    return d


def test_no_match_passes(repo):
    code, out = check(repo)
    assert code == 0 and "CHECK PASSED" in out and "CHECK ONLY" in out


@pytest.mark.parametrize("value, what", [(PERSON, "personal detail"), (TOKEN, "token-like text")])
def test_a_match_in_a_file_or_only_in_the_history_is_a_problem(repo, value, what):
    (repo / "leak.txt").write_text(f"x {value} y\n")
    code, out = check(repo)                           # new, not yet committed
    assert code == 1 and f"PROBLEM: {what} in files: {line(repo, 'leak.txt')}" in out and "leak.txt" not in out
    commit(repo)
    oid, at = git(repo, "rev-parse", "HEAD:leak.txt"), git(repo, "rev-parse", "HEAD")
    (repo / "leak.txt").unlink()
    # Much more history after the match: the old check stopped reading early here and then said ok.
    (repo / "big.txt").write_text("".join(f"filler {i}\n" for i in range(60000)))
    commit(repo)
    code, out = check(repo)
    assert code == 1 and f"PROBLEM: {what} in history: object {oid[:10]} in commit {at[:10]}" in out and "leak.txt" not in out and f"ok: no {what} in files" in out


@pytest.mark.parametrize("value", [PERSON, TOKEN])
def test_a_match_in_a_commit_message_a_binary_file_or_another_branch(repo, value):
    git(repo, "commit", "-q", "--allow-empty", "-m", value)
    assert check(repo)[0] == 1
    git(repo, "reset", "-q", "--hard", "HEAD~1")
    assert check(repo)[0] == 0
    (repo / "b.bin").write_bytes(b"\0\1\2" + value.encode() + b"\0")
    assert check(repo)[0] == 1
    (repo / "b.bin").unlink()
    git(repo, "checkout", "-q", "-b", "other")
    (repo / "o.txt").write_text(value)
    commit(repo)
    git(repo, "checkout", "-q", "main")
    assert check(repo)[0] == 1


def test_a_match_added_only_by_a_merge(repo):
    git(repo, "checkout", "-q", "-b", "side")
    (repo / "s.txt").write_text("s")
    commit(repo)
    git(repo, "checkout", "-q", "main")
    (repo / "m.txt").write_text("m")
    commit(repo)
    git(repo, "merge", "-q", "--no-commit", "--no-ff", "side")
    (repo / "in_merge.txt").write_text(PERSON)
    commit(repo)
    (repo / "in_merge.txt").unlink()
    commit(repo)
    code, out = check(repo)
    assert code == 1 and "personal detail in history: object" in out


def test_a_match_in_a_file_name_is_found_and_not_shown(repo):
    (repo / f"{PERSON}.txt").write_text("x")
    code, out = check(repo)
    assert code == 1 and "as a file or folder name in files" in out


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read every file")
def test_an_unreadable_file_is_an_error(repo):
    (repo / "locked.txt").write_text(PERSON)
    (repo / "locked.txt").chmod(0)
    code, out = check(repo)
    (repo / "locked.txt").chmod(0o644)
    assert code == 2 and f"{line(repo, 'locked.txt')} could not be read" in out and "locked.txt" not in out and "CHECK INCOMPLETE" in out
    assert "ok: no personal detail in files" not in out and "ok: no token-like text in files" not in out


def test_a_missing_empty_or_broken_pattern_file_is_an_error(repo):
    p = repo / PATTERNS
    for text in (None, "", "\n", PERSON + "\n\n", PERSON + "\r\n", PERSON + "\n(open\n", "x*\n"):
        p.unlink(missing_ok=True)
        if text is not None:
            p.write_bytes(text.encode())
        code, out = check(repo)
        assert code == 2 and "CHECK INCOMPLETE" in out and "ok: no personal detail" not in out, repr(text)


@pytest.mark.parametrize("tool, body", [("grep", "exit 2"), ("grep", "exit 1"), ("grep", "echo oops; exit 0"),
                                        ("git", 'case "$1" in cat-file) exit 128;; esac; exec "$REAL_GIT" "$@"'),
                                        ("git", 'case "$1" in rev-list) exit 128;; esac; exec "$REAL_GIT" "$@"'),
                                        ("git", 'case "$1" in ls-tree) exit 128;; esac; exec "$REAL_GIT" "$@"'),
                                        ("git", 'case "$*" in "cat-file --batch") exit 0;; esac; exec "$REAL_GIT" "$@"'),
                                        ("git", 'case "$1" in ls-files) exit 128;; esac; exec "$REAL_GIT" "$@"')])
def test_a_tool_that_fails_is_an_error(repo, tmp_path, monkeypatch, tool, body):
    monkeypatch.setenv("REAL_GIT", shutil.which("git"))
    code, out = check(repo, path=shim(tmp_path, tool, body))
    assert code == 2 and "ERROR, not checked" in out and "CHECK INCOMPLETE" in out


def test_a_crash_of_the_scan_itself_is_an_error_and_shows_nothing(repo):
    scan = repo / "deploy/github/release_scan.py"
    scan.write_text(scan.read_text().replace("def main() -> int:\n", f"def main() -> int:\n    raise ValueError('{PERSON}')\n", 1))
    code, out = check(repo)
    assert code == 2 and "the scan itself stopped (ValueError)" in out and "CHECK INCOMPLETE" in out


def test_a_shallow_clone_is_an_error(repo, tmp_path):
    (repo / "a.txt").write_text("again")
    commit(repo)
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{repo}", "shallow")
    shutil.copy(repo / PATTERNS, tmp_path / "shallow" / PATTERNS)
    code, out = check(tmp_path / "shallow")
    assert code == 2 and "shallow" in out


def test_the_held_out_file_is_excluded_disclosed_and_pinned_to_its_hash(repo):
    held, hashes = repo / HELD, repo / "evals/m4/DATASETS.sha256"
    held.parent.mkdir(parents=True)
    held.write_text(PERSON)                           # present in the excluded file only
    code, out = check(repo)
    assert code == 2 and "has no hash" in out
    hashes.write_text(f"{hashlib.sha256(PERSON.encode()).hexdigest()}  dataset_heldout.json\n")
    commit(repo)
    code, out = check(repo)
    assert code == 0 and f"EXCLUDED from the content scans: {HELD}" in out and "NOT searched" in out
    held.write_text(PERSON + TOKEN)                   # nothing can be hidden in it
    code, out = check(repo)
    assert code == 1 and "differs from its committed SHA-256" in out


def test_the_pattern_file_must_be_ignored_and_untracked(repo):
    assert "is untracked and ignored" in check(repo)[1]
    git(repo, "add", "-f", PATTERNS)
    code, out = check(repo)
    assert code == 1 and "is tracked by Git" in out
    git(repo, "rm", "-q", "--cached", PATTERNS)
    (repo / ".gitignore").write_text("")
    code, out = check(repo)
    assert code == 1 and "is not ignored" in out


def test_a_value_from_a_local_env_file(repo):
    (repo / ".gitignore").write_text("*.local\n.env\n")
    (repo / ".env").write_text("SOME_TOKEN='madeupvalue-123456'\n")
    assert check(repo)[0] == 0
    (repo / "c.txt").write_text("madeupvalue-123456")
    code, out = check(repo)
    assert code == 1 and f"value from your .env in files: {line(repo, 'c.txt')}" in out and "madeupvalue" not in out


@pytest.mark.parametrize("args", [("--chek",), ("--go",), ("--check", "--go"), ("--go", "--check"), ("--heldout=publish",), ("",),
                                  ("--go", "--heldout=no"), ("--go", "--heldout=publish", "--check"), ("go",), ("--check", "--check")])
def test_malformed_arguments_run_nothing(repo, tmp_path, args):
    marker = tmp_path / "called"
    code, out = check(repo, *args, path=shim(tmp_path, "gh", f"touch {marker}"))
    assert code == 2 and "Nothing was run" in out and "MODE" not in out and not marker.exists()


def state(repo):
    every = {p.relative_to(repo).as_posix(): (p.stat().st_mtime_ns, p.stat().st_size, p.read_bytes()) for p in repo.rglob("*") if p.is_file()}
    return git(repo, "rev-parse", "HEAD"), git(repo, "symbolic-ref", "HEAD"), every


@pytest.mark.parametrize("args", [(), ("--check",)])
def test_check_only_changes_and_contacts_nothing(repo, tmp_path, args):
    marker = tmp_path / "called"
    bin_ = shim(tmp_path, "gh", f"touch {marker}")
    for tool in ("curl", "ssh", "wget"):
        shim(tmp_path, tool, f"touch {marker}")
    git(repo, "remote", "add", "origin", "https://example.invalid/x.git")
    (repo / "new.txt").write_text("not committed")
    git(repo, "status", "--porcelain")
    before = state(repo)
    tmp_before = sorted(os.listdir(tmp_path))
    code, _ = check(repo, *args, path=bin_)
    assert code == 0 and state(repo) == before and sorted(os.listdir(tmp_path)) == tmp_before and not marker.exists()


@pytest.fixture
def publishable(repo, tmp_path):
    """A stand-in for GitHub: a bare folder, a fake gh, and a Git setting in this repository that sends the address there."""
    bare = tmp_path / "bare.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    git(repo, "config", f"url.{bare}.insteadOf", "https://github.com/Kadaru242003/processguard.git")
    return repo, bare, shim(tmp_path, "gh", '[ "$1" = api ] && echo Kadaru242003; exit 0')


def heads(bare):
    return git(bare, "for-each-ref", "--format=%(objectname)").split()


def test_go_needs_a_clean_tree_a_passing_check_and_a_typed_name(publishable):
    repo, bare, bin_ = publishable
    for typed in ("", "yes\n", "y\n"):
        code, out = check(repo, *FULL_GO, path=bin_, stdin=typed)
        assert code == 1 and "not confirmed" in out and not heads(bare)
    right = "Kadaru242003/processguard\n"
    (repo / "new.txt").write_text("not committed")
    code, out = check(repo, *FULL_GO, path=bin_, stdin=right)
    assert code == 1 and "uncommitted" in out and not heads(bare)
    (repo / "new.txt").write_text(PERSON)
    commit(repo)
    code, out = check(repo, *FULL_GO, path=bin_, stdin=right)
    assert code == 1 and "CHECK FOUND PROBLEMS" in out and not heads(bare)


def test_go_confirmed_pushes_exactly_the_checked_commit(publishable):
    repo, bare, bin_ = publishable
    code, out = check(repo, *FULL_GO, path=bin_, stdin="Kadaru242003/processguard\n")
    assert code == 0 and "MODE: PUBLISH" in out and heads(bare) == [git(repo, "rev-parse", "HEAD").strip()]


# ------------------------------------------------------------------------------------ names anywhere in the history (Dec 22, review)
NAMES = [(f"notes/{PERSON}.txt", "personal detail as a file or folder name"), (f"{PERSON}/a.txt", "personal detail as a file or folder name"),
         (".env", "env, key, database or .local file"), ("cfg/.env.production", "env, key, database or .local file"),
         ("x/list.local", "env, key, database or .local file"), ("server.key", "env, key, database or .local file"),
         ("Server.PEM", "env, key, database or .local file"), ("data/h.sqlite", "env, key, database or .local file"),
         ("h.db", "env, key, database or .local file"), ("h.db-wal", "env, key, database or .local file"),
         ("docs/PROJECT_HANDOFF.md", "internal document"), ("docs/PROJECT_HANDOFF_PHASE1.md", "internal document"),
         ("docs/M5_READINESS_ASSESSMENT.md", "internal document"), ("old/project_handoff.md", "internal document")]


def add(repo, name, text="harmless\n"):
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    git(repo, "add", "-f", name)        # past .gitignore, as "git add -f" would
    git(repo, "commit", "-qm", "c")


@pytest.mark.parametrize("name, what", NAMES)
@pytest.mark.parametrize("gone", ["renamed", "deleted", "same content was there first"])
def test_a_forbidden_name_in_an_earlier_commit_is_found_whatever_happened_to_it(repo, name, what, gone):
    """The case the review reproduced: Git stores the content once, so a renamed file was listed by one of its names only."""
    if gone == "same content was there first":
        add(repo, "zz_harmless.txt")
    add(repo, name)
    code, out = check(repo)
    assert code == 1 and f"PROBLEM: {what} in files" in out
    if gone == "renamed":
        git(repo, "mv", name, "aa_harmless.txt")
    else:
        git(repo, "rm", "-q", name)
    git(repo, "commit", "-qm", "c")
    (repo / name).unlink(missing_ok=True)
    code, out = check(repo)
    assert code == 1 and f"PROBLEM: {what} in history: commit " in out and f"ok: no {what} in files" in out
    assert name == ".env" or name not in out          # ".env" is also a word of the report itself


def test_every_name_of_one_content_is_counted(repo):
    for n in ("a.key", "b.key", "c/c.key"):
        add(repo, n)
    for n in ("a.key", "b.key", "c/c.key"):
        git(repo, "mv", n, n.replace(".key", ".md"))
    git(repo, "commit", "-qm", "c")
    code, out = check(repo)
    assert code == 1 and "path 3" in out and "path 4" not in out and "(0 already on public main as last fetched, 3 not)" in out


def test_a_forbidden_name_on_another_branch_behind_a_tag_or_only_in_a_merge(repo):
    what = "PROBLEM: env, key, database or .local file in history"
    git(repo, "checkout", "-q", "-b", "side")
    add(repo, "s.key")
    git(repo, "mv", "s.key", "s.txt")
    git(repo, "commit", "-qm", "c")
    git(repo, "checkout", "-q", "main")
    assert what in check(repo)[1]
    git(repo, "tag", "old", "side")
    git(repo, "branch", "-qD", "side")
    assert what in check(repo)[1]                     # only the tag holds it now
    git(repo, "tag", "-d", "old")
    assert check(repo)[0] == 0
    git(repo, "checkout", "-q", "-b", "other")
    add(repo, "o.txt", "o")
    git(repo, "checkout", "-q", "main")
    add(repo, "m.txt", "m")
    git(repo, "merge", "-q", "--no-commit", "--no-ff", "other")
    (repo / "in_merge.key").write_text("harmless")
    git(repo, "add", "-f", "in_merge.key")
    git(repo, "commit", "-qm", "merge")
    git(repo, "mv", "in_merge.key", "in_merge.txt")
    git(repo, "commit", "-qm", "c")
    assert what in check(repo)[1]


def test_what_is_already_public_is_told_apart_and_still_a_problem(repo):
    add(repo, "a.key")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    code, out = check(repo)
    assert code == 1 and "(1 already on public main as last fetched, 0 not)" in out
    add(repo, "b.key")
    assert "(1 already on public main as last fetched, 1 not)" in check(repo)[1]


def test_a_replace_ref_hides_nothing(repo):
    (repo / "leak.txt").write_text(TOKEN)
    commit(repo)
    bad = git(repo, "rev-parse", "HEAD:leak.txt").strip()
    good = git(repo, "rev-parse", "HEAD:a.txt").strip()
    git(repo, "replace", bad, good)
    assert "token-like text in history" in check(repo)[1]


@pytest.mark.parametrize("name", ["DB_PASSWORD", "SMTP_PASS", "PGPASSWORD", "AWS_CREDENTIAL", "BASIC_AUTH", "API_KEY", "export MY_TOKEN", "app.secret",
                                  "ADMIN_PWD", "DATABASE_URL", "SENTRY_DSN", "SLACK_WEBHOOK"])
def test_secret_names_in_a_local_env_file(repo, name):
    (repo / ".gitignore").write_text("*.local\n.env*\n")
    (repo / ".env.production").write_text(f"PG_MODEL=nothing to see\n{name}=\"madeup value 12\"  # a comment\n")
    assert check(repo)[0] == 0                        # an ordinary setting is not a secret, though the repository holds its words
    add(repo, "c.txt", "x madeup value 12 y")
    code, out = check(repo)
    assert code == 1 and "value from your .env in history" in out and "madeup" not in out


def test_a_password_inside_an_address_under_any_name_and_a_value_too_short(repo):
    (repo / ".gitignore").write_text("*.local\n.env\n")
    (repo / ".env").write_text("MAIN=postgres://user:madeuppw99@host.invalid/db\nX_PASSWORD=abc\nAUTHOR=nothing to see\n")
    code, out = check(repo)
    assert code == 0 and "1 value(s) shorter than 8 characters were NOT searched" in out
    add(repo, "c.txt", "madeuppw99")
    assert "value from your .env in history" in check(repo)[1]


def test_a_large_file_is_a_problem_and_is_never_read_into_memory(repo):
    small = (repo / "deploy/github/release_scan.py").read_text().replace("BIG = 50_000_000", "BIG = 40_000")
    (repo / "deploy/github/release_scan.py").write_text(small)
    add(repo, "big.bin", TOKEN + "x" * 40_000)
    code, out = check(repo)
    assert code == 1 and "file over 50 MB (its content was not searched) in files" in out and "token-like text in files" in out
    assert "PROBLEM: token-like" not in out and "PROBLEM: file over 50 MB (its content was not searched) in history" in out


def test_publish_mode_stops_on_a_forbidden_historical_name(publishable):
    repo, bare, bin_ = publishable
    add(repo, "docs/PROJECT_HANDOFF.md")
    git(repo, "mv", "docs/PROJECT_HANDOFF.md", "docs/plain.md")
    git(repo, "commit", "-qm", "c")
    code, out = check(repo, *FULL_GO, path=bin_, stdin="Kadaru242003/processguard\n")
    assert code == 1 and "internal document in history" in out and not heads(bare)


def test_a_push_that_is_not_a_fast_forward_is_refused(publishable):
    repo, bare, bin_ = publishable
    right = "Kadaru242003/processguard\n"
    assert check(repo, *FULL_GO, path=bin_, stdin=right)[0] == 0
    was = heads(bare)
    git(repo, "commit", "-q", "--amend", "-m", "another history")
    code, _ = check(repo, *FULL_GO, path=bin_, stdin=right)
    assert code != 0 and heads(bare) == was


# -------------------------------------------------------------------- local settings behind a link (Dec 22, last review). Made-up values only
SECRET = "madeup-pw-7731"
SETTINGS = f"PG_MODEL=nothing to see\nDATABASE_URL=postgres://user:{SECRET}@host.invalid/db\n"


@pytest.fixture
def settings(repo, tmp_path):
    """A repository that ignores .env*, and a settings file outside it."""
    (repo / ".gitignore").write_text("*.local\n.env*\n")
    commit(repo)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "settings").write_text(SETTINGS)
    return repo, outside / "settings"


def looked(repo, tmp_path):
    """The check, which must show neither the value nor where the settings are, and must not bring them into the repository."""
    before = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*"))
    code, out = check(repo)
    assert SECRET not in out and "elsewhere" not in out and "host.invalid" not in out
    assert sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*")) == before
    return code, out


def incomplete(code, out):
    """Not a pass, and no line that calls a content clean of something that was never looked up."""
    return code == 2 and "CHECK INCOMPLETE" in out and "CHECK PASSED" not in out and "ok: no value from your .env" not in out


@pytest.mark.parametrize("how", ["regular file", "link to a file outside", "link to a link", "relative link", "link to another .env file here"])
def test_a_value_of_the_local_settings_is_found_however_they_are_stored(settings, tmp_path, how):
    repo, target = settings
    env = repo / ".env"
    if how == "regular file":
        env.write_text(SETTINGS)
    elif how == "link to a file outside":
        env.symlink_to(target)
    elif how == "link to a link":
        (target.parent / "second").symlink_to(target)
        env.symlink_to(target.parent / "second")
    elif how == "relative link":
        env.symlink_to(os.path.relpath(target, repo))
    else:
        (repo / ".env.shared").write_text(SETTINGS)
        env.symlink_to(".env.shared")
    code, out = looked(repo, tmp_path)
    assert code == 0 and "ok: no value from your .env in files" in out and "ok: no value from your .env in history" in out
    (repo / "README.md").write_text(f"connect with {SECRET}\n")
    code, out = looked(repo, tmp_path)
    assert code == 1 and f"PROBLEM: value from your .env in files: {line(repo, 'README.md')}" in out
    commit(repo)
    (repo / "README.md").unlink()
    code, out = looked(repo, tmp_path)
    assert code == 1 and "PROBLEM: value from your .env in history" in out


@pytest.mark.parametrize("how", ["broken link", "loop", "loop of two", "link to a folder", "unreadable target", "unreadable file", "pipe", "UTF-16"])
def test_settings_that_cannot_be_read_are_never_a_pass(settings, tmp_path, how):
    repo, target = settings
    env = repo / ".env"
    (repo / "README.md").write_text(f"connect with {SECRET}\n")     # what a pass would have hidden
    if how.startswith("unreadable") and os.geteuid() == 0:
        pytest.skip("root can read every file")
    if how == "broken link":
        env.symlink_to(target.parent / "gone")
    elif how == "loop":
        env.symlink_to(".env")
    elif how == "loop of two":
        env.symlink_to(".env.b")
        (repo / ".env.b").symlink_to(".env")
    elif how == "link to a folder":
        env.symlink_to(target.parent)
    elif how == "unreadable target":
        env.symlink_to(target)
        target.chmod(0)
    elif how == "unreadable file":
        env.write_text(SETTINGS)
        env.chmod(0)
    elif how == "pipe":
        os.mkfifo(env)                                # opening it would wait forever
    else:
        env.write_bytes(SETTINGS.encode("utf-16"))
    code, out = check(repo)
    assert incomplete(code, out), out
    assert SECRET not in out and "elsewhere" not in out


def test_the_other_searches_still_run_when_the_settings_cannot_be_read(settings, tmp_path):
    repo, _ = settings
    (repo / ".env").symlink_to("gone")
    (repo / "t.txt").write_text(TOKEN)
    code, out = check(repo)
    assert incomplete(code, out) and "PROBLEM: token-like text in files" in out


def test_a_byte_order_mark_does_not_hide_the_first_name(settings, tmp_path):
    repo, _ = settings
    (repo / ".env").write_bytes(b"\xef\xbb\xbfA_TOKEN=" + SECRET.encode() + b"\n")
    (repo / "README.md").write_text(SECRET)
    assert "PROBLEM: value from your .env in files" in looked(repo, tmp_path)[1]


def test_a_folder_named_env_is_said_not_to_be_searched(settings, tmp_path):
    repo, _ = settings
    (repo / ".env").mkdir()                           # often a Python environment
    code, out = looked(repo, tmp_path)
    assert code == 0 and "1 folder(s) named .env* were NOT looked into" in out


def test_a_published_link_is_searched_as_git_stores_it(settings, tmp_path):
    repo, target = settings
    (repo / ".env").write_text(SETTINGS)
    (repo / "notes").symlink_to(target)               # Git publishes the path, not what is behind it
    assert looked(repo, tmp_path)[0] == 0
    (repo / "notes").unlink()
    (repo / "notes").symlink_to(f"/nowhere/{SECRET}")
    code, out = looked(repo, tmp_path)
    assert code == 1 and "value from your .env in files" in out


def test_the_private_list_may_be_a_link_and_is_checked_all_the_same(repo, tmp_path):
    real, here = tmp_path / "list", repo / PATTERNS
    here.unlink()
    here.symlink_to(real)
    assert check(repo)[0] == 2                        # broken link
    real.write_text(PERSON + "\r\n")                  # would never match
    assert check(repo)[0] == 2
    real.write_text(PERSON + "\n")
    assert check(repo)[0] == 0
    (repo / "x.txt").write_text(PERSON)
    assert check(repo)[0] == 1
