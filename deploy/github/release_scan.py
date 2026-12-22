"""Read-only scan of this repository before it is published. Run it through publish_repo.sh.

It writes no file, changes no Git state and contacts nothing. Exit code: 0 every scan ran and found nothing; 1 a scan found
something; 2 a scan could not run. A scan that could not run is never reported as clean.
Findings are given by place: a commit, an object id, or a position in a list you can print yourself. No pattern, matched line, author
address or file name is printed, because a file name can itself be the private detail.

What it does NOT do. A pass means that these searches found nothing, not that nothing is there:
- it finds the token formats in TOKENS, the values of secret-looking names in local .env files, and the personal patterns you listed.
  A password, a key in another format, or private prose that is on none of those lists is not found;
- it reads bytes as they are: nothing inside an archive, an image, an encoding (base64) or a value split over lines is found;
- internal documents are recognised by file name. A copy under another name is not;
- it looks for .env* files in the top folder of this copy only (links are followed), not in other folders;
- it covers commits reachable from local branches, tags and HEAD. What GitHub already holds elsewhere is not looked at.
"""
from __future__ import annotations

import hashlib
import os
import re
import stat
import subprocess
import sys

HELD = "evals/m4/dataset_heldout.json"
HELD_HASHES = "evals/m4/DATASETS.sha256"
PERSONAL = "deploy/github/personal_patterns.local"
TOKENS = re.compile(
    rb"hf_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{20,}|gh[a-z]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}"
    rb"|AIza[0-9A-Za-z_-]{35}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY")
BAD_NAME = re.compile(r"(^|/)\.env($|[./])|\.(pem|key|p12|pfx|sqlite3?|db|local)$|\.(sqlite3?|db)-(wal|shm|journal)$"
                      r"|(^|/)id_(rsa|dsa|ecdsa|ed25519)$", re.I)
#: Internal notes that are kept out of the public repository, in any folder: docs/PROJECT_HANDOFF.md,
#: docs/PROJECT_HANDOFF_PHASE1.md and docs/M5_READINESS_ASSESSMENT.md. .gitignore lists them too, but "git add -f" passes it
INTERNAL = re.compile(r"(^|/)(project_handoff|m5_readiness_assessment)[^/]*$", re.I)
#: Names in a .env file whose value is taken for a secret. An address with a password in it counts under any name
SECRET_NAME = re.compile(r"TOKEN|KEY|SECRET|PASS|PWD|CREDENTIAL|AUTH(?!OR)|DATABASE_URL|DB_URL|DSN|CONNECTION_STRING|WEBHOOK", re.I)
URL_PASSWORD = re.compile(rb"^[A-Za-z][\w+.-]*://[^/\s:@]*:([^/\s@]+)@")
SHORTEST = 8        # a shorter value would match ordinary text; it is counted, not searched
BIG = 50_000_000    # bytes; nothing larger is read into memory, and a file this large is a problem in itself
PUBLIC = "refs/remotes/origin/main"
LIST = "git ls-files -co --exclude-standard | LC_ALL=C sort"
ENV = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0",
       "LC_ALL": "C"}


class CannotScan(Exception):
    """A required step failed. The message never carries file content, a file name or a pattern."""


def git(*args: str, ok=(0,), stdin: bytes | None = None) -> tuple[int, bytes]:
    try:
        r = subprocess.run(["git", *args], input=stdin, capture_output=True, env=ENV)
    except OSError as e:
        raise CannotScan(f"git could not run ({type(e).__name__})") from None
    if r.returncode not in ok:
        raise CannotScan(f"git {args[0]} failed with exit code {r.returncode}")
    return r.returncode, r.stdout


def end(p: subprocess.Popen) -> None:
    """Stop a helper process. Its pipe may already be broken, which must not hide the reason we are stopping."""
    p.kill()
    for pipe in (p.stdin, p.stdout):
        try:
            pipe.close()
        except OSError:
            pass
    p.wait()


def text(b: bytes) -> str:
    return b.decode("utf-8", "surrogateescape")


class Grep:
    """One grep with your personal patterns, fed piece by piece. It answers whether anything matched, or raises."""

    def __init__(self) -> None:
        try:
            self.p = subprocess.Popen(["grep", "-a", "-c", "-E", "-f", PERSONAL], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, env=ENV)
        except OSError as e:
            raise CannotScan(f"grep could not run ({type(e).__name__})") from None

    def add(self, data: bytes) -> None:
        try:
            self.p.stdin.write(data + b"\n")
        except OSError:
            pass        # it stopped early; matched() sees its exit code or its missing count

    def matched(self) -> bool:
        out = b""
        try:
            self.p.stdin.close()
        except OSError:
            pass
        out = self.p.stdout.read()
        code = self.p.wait()
        self.p.stdout.close()
        # grep answers 0 (yes) or 1 (no) and a count; anything else means it did not check
        if code not in (0, 1) or not out.strip().isdigit() or (code == 0) != (int(out) > 0):
            raise CannotScan(f"grep failed with exit code {code}")
        return code == 0


def grep(data: bytes) -> bool:
    g = Grep()
    g.add(data)
    return g.matched()


def read_local(path: str, label: str) -> bytes:
    """The text of a settings file that is used here and not published, also when it is a link to a file somewhere else. Neither its
    content nor the place a link leads to is shown. Anything but a readable, regular text file is an error, never an empty one."""
    try:
        s = os.stat(path)           # follows links; a broken link or a loop raises. Looked at first: opening a pipe would wait forever
        if not stat.S_ISREG(s.st_mode):
            raise CannotScan(f"{label} is, or leads to, something other than a file")
        if s.st_size > BIG:
            raise CannotScan(f"{label} is too large to be a settings file")
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise CannotScan(f"{label} could not be read ({type(e).__name__})") from None
    if b"\0" in data:
        raise CannotScan(f"{label} is not plain text (UTF-16 perhaps), so its values cannot be read")
    return data.removeprefix(b"\xef\xbb\xbf")


def read(path: str, label: str) -> bytes:
    """What Git would publish for a path: the text of a link, or the bytes of a file. For settings used here, see read_local."""
    try:
        if os.path.islink(path):
            return os.fsencode(os.readlink(path))
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        raise CannotScan(f"{label} could not be read ({type(e).__name__})") from None


class History:
    """Every object reachable from a local ref or HEAD, and every path of every commit. Contents are read one at a time."""

    def __init__(self) -> None:
        if git("rev-parse", "--is-shallow-repository")[1].strip() != b"false":
            raise CannotScan("this is a shallow clone, so the history is not all here")
        head = ["HEAD"] if git("rev-parse", "--verify", "-q", "HEAD", ok=(0, 1))[0] == 0 else []
        ids = [x.split(b" ", 1)[0].decode() for x in git("rev-list", "--objects", "--all", *head)[1].splitlines()]
        self.kind: dict[str, str] = {}
        self.size: dict[str, int] = {}
        for line in git("cat-file", "--batch-check", stdin="".join(f"{o}\n" for o in ids).encode())[1].splitlines():
            f = line.decode().split()
            if len(f) != 3:
                raise CannotScan("an object of the history could not be read")
            self.kind[f[0]], self.size[f[0]] = f[1], int(f[2])
        if len(self.kind) != len(set(ids)):
            raise CannotScan("some objects of the history could not be read")
        # rev-list names an object once, by one path, so it cannot list the paths: a renamed file keeps its object. Each commit's
        # whole tree is listed instead, merges included, and trees that a tag points at directly
        roots: dict[str, str] = {}
        for line in git("log", "--all", *head, "--format=%T %H")[1].splitlines():
            tree, commit = line.decode().split()
            roots.setdefault(tree, commit)
        for line in git("for-each-ref", "--format=%(objecttype) %(objectname) %(*objecttype) %(*objectname)")[1].splitlines():
            f = line.decode().split()
            for kind, oid in zip(f[::2], f[1::2]):
                if kind == "tree":
                    roots.setdefault(oid, oid)
        self.at: dict[str, str] = {}            # path -> a commit that holds it
        self.paths: dict[str, set[str]] = {}    # object -> every path it was ever stored at
        for tree, commit in roots.items():
            for entry in git("ls-tree", "-r", "-z", "--full-tree", tree)[1].split(b"\0")[:-1]:
                meta, _, name = entry.partition(b"\t")
                oid, name = meta.split()[2].decode(), text(name)
                self.at.setdefault(name, commit)
                self.paths.setdefault(oid, set()).add(name)
        lost = [o for o, k in self.kind.items() if k == "blob" and o not in self.paths]
        for o in lost:                          # a tag that points straight at a file: it has no path, its content is searched
            self.paths[o] = set()
        self.commits = sum(k == "commit" for k in self.kind.values())
        # what a reader of GitHub can already see, as of the last fetch
        self.public: set[str] = set()
        self.public_paths: set[str] = set()
        if git("rev-parse", "--verify", "-q", PUBLIC, ok=(0, 1))[0] == 0:
            self.public = {x.split(b" ", 1)[0].decode() for x in git("rev-list", "--objects", PUBLIC)[1].splitlines()}
            for tree in {x.decode() for x in git("log", PUBLIC, "--format=%T")[1].split()}:
                self.public_paths |= {text(n) for n in git("ls-tree", "-r", "-z", "--name-only", "--full-tree", tree)[1].split(b"\0")[:-1]}

    def contents(self, ids):
        """(id, content), one object in memory at a time."""
        try:
            p = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, env=ENV)
        except OSError as e:
            raise CannotScan(f"git could not run ({type(e).__name__})") from None
        try:
            for o in ids:
                try:
                    p.stdin.write(o.encode() + b"\n")
                    p.stdin.flush()
                except OSError:
                    raise CannotScan("git cat-file stopped before the end") from None
                head = p.stdout.readline().split()
                if len(head) != 3 or head[0].decode() != o or int(head[2]) != self.size[o]:
                    raise CannotScan("an object of the history could not be read")
                data = p.stdout.read(self.size[o] + 1)
                if len(data) != self.size[o] + 1:
                    raise CannotScan("an object of the history could not be read to its end")
                yield o, data[:-1]
        finally:
            end(p)


class Report:
    def __init__(self) -> None:
        self.problems = self.errors = 0

    def bad(self, m: str) -> None:
        self.problems += 1
        print(f"  PROBLEM: {m}")

    def error(self, m: str) -> None:
        self.errors += 1
        print(f"  ERROR, not checked: {m}")

    def step(self, title: str, fn) -> None:
        print(title)
        try:
            fn()
        except CannotScan as e:
            self.error(str(e))


def some(places, limit: int = 8) -> str:
    p = list(dict.fromkeys(places))
    return ", ".join(p[:limit]) + (f" and {len(p) - limit} more" if len(p) > limit else "")


def env_secrets() -> tuple[list[str], set[bytes], int, int]:
    """(the .env files found here, the values to look for, how many were too short to look for, how many folders have such a name)"""
    try:
        named = sorted(p for p in os.listdir(".") if p.lower().startswith(".env"))      # broken links too
    except OSError as e:
        raise CannotScan(f"the folder could not be listed ({type(e).__name__})") from None
    folders = [p for p in named if os.path.isdir(p) and not os.path.islink(p)]          # often a Python environment
    found, values, short = [p for p in named if p not in folders], set(), 0
    for path in found:
        for m in re.finditer(rb"(?m)^\s*(?:export\s+)?([\w.-]+)\s*[=:](.*)$", read_local(path, "a local .env file")):
            v = m.group(2).strip()
            quoted = re.match(rb"""(["'])(.*?)\1""", v)
            v = quoted.group(2) if quoted else re.split(rb"\s+#", v)[0].strip()
            inner = URL_PASSWORD.match(v)
            if not v or not (inner or SECRET_NAME.search(m.group(1).decode())):
                continue
            for x in {v, inner.group(1)} if inner else {v}:
                if len(x) < SHORTEST:
                    short += 1
                else:
                    values.add(x)
    return found, values, short, len(folders)


def main() -> int:
    r = Report()
    listed: list[str] = []                      # everything in the list that would be published, in LIST's order
    here: list[str] = []                        # those that exist and are small enough to read
    big_files: list[str] = []
    history: list[History] = []
    ok = {"files": False, "history": False}
    number = lambda p: f"line {listed.index(p) + 1}"  # noqa: E731
    tokens: dict[str, list[str]] = {"files": [], "history": []}
    values: dict[str, list[str]] = {"files": [], "history": []}
    env: list = []

    def load_files() -> None:
        listed.extend(sorted({p for p in text(git("ls-files", "-z", "-co", "--exclude-standard")[1]).split("\0") if p}, key=os.fsencode))
        for p in listed:
            if os.path.lexists(p):
                (big_files if not os.path.islink(p) and os.path.getsize(p) > BIG else here).append(p)
        if not here:
            raise CannotScan("no file was found to scan")
        ok["files"] = True
        gone = len(listed) - len(here) - len(big_files)
        print(f"  {len(here) + len(big_files)} files" + (f", {gone} deleted in the working tree" if gone else ""))
        print(f"  \"line N\" below means line N of: {LIST}")

    def load_history() -> None:
        history.append(History())
        ok["history"] = True
        h = history[0]
        print(f"  {h.commits} commits, {sum(k == 'blob' for k in h.kind.values())} file versions, {len(h.at)} different paths, on all local refs")
        if not h.public:
            print("  note: origin/main is not known here, so findings cannot be marked as already public")

    def place_of(o: str) -> str:
        h = history[0]
        if h.kind[o] != "blob":
            return f"{h.kind[o]} {o[:10]}"
        p = min(h.paths[o], default=None)
        return f"object {o[:10]}" + (f" in commit {h.at[p][:10]}" if p else "")

    def settle(what: str, place: str, hits: list[str], already: int = 0) -> None:
        if hits:
            hits = list(dict.fromkeys(hits))
            r.bad(f"{what} in {place}: {some(hits)}" + (
                "" if place == "files" else f" ({already} already on public main as last fetched, {len(hits) - already} not)"))
        elif not ok[place]:
            raise CannotScan(f"not everything in {place} could be read, so {what} cannot be ruled out")
        else:
            print(f"  ok: no {what} in {place}")

    def settle_objects(what: str, ids: list[str]) -> None:
        settle(what, "history", [place_of(o) for o in ids], sum(o in history[0].public for o in ids) if ids else 0)

    def settle_paths(what: str, rule) -> None:
        settle(what, "files", [number(p) for p in listed if os.path.lexists(p) and rule(p)])
        hits = [p for p in history[0].at if rule(p)] if history else []
        # each path counts, also when several share a commit
        settle(what, "history", [f"commit {history[0].at[p][:10]}, path {i + 1}" for i, p in enumerate(sorted(hits, key=os.fsencode))],
               sum(p in history[0].public_paths for p in hits) if hits else 0)

    def blobs_to_read() -> list[str]:
        h = history[0]
        return [o for o, k in h.kind.items() if k != "tree" and h.size[o] <= BIG and HELD not in h.paths.get(o, ())]

    def held_out() -> None:
        """The one file that is not content-scanned. It must be exactly the committed one, so nothing can hide in it."""
        h = history[0] if history else None
        old = [o for o, p in h.paths.items() if HELD in p] if h else []
        if HELD not in listed and not old:
            if not h:
                raise CannotScan("the history could not be read, so its versions are unknown")
            print(f"  {HELD} is not here; nothing is excluded")
            return
        print(f"  EXCLUDED from the content scans: {HELD} ({len(old)} version(s) in the history). Its text is NOT searched.")
        print("  Publishing this repository publishes its questions and answers.")
        hashes = read(HELD_HASHES, HELD_HASHES) if os.path.lexists(HELD_HASHES) else b""
        want = next((x.split()[0].decode() for x in hashes.splitlines() if x.split()[1:] == [b"dataset_heldout.json"]), None)
        if want is None:
            raise CannotScan(f"{HELD_HASHES} has no hash for the excluded file")
        same = all(h.size[o] <= BIG for o in old) and all(hashlib.sha256(c).hexdigest() == want for _, c in h.contents(old)) if old else True
        if HELD in here:
            same = same and hashlib.sha256(read(HELD, HELD)).hexdigest() == want
        if same and HELD not in big_files:
            print("  ok: every version of it has the SHA-256 committed on Dec 14")
        else:
            r.bad("the excluded file differs from its committed SHA-256, so unchecked content would be published")

    def look(place: str, items, personal: bool) -> bool:
        """One pass over the contents. Tokens and .env values are noted per item; returns whether any personal pattern matched."""
        g = Grep() if personal else None
        try:
            for name, c in items:
                if TOKENS.search(c):
                    tokens[place].append(name)
                if env and any(v in c for v in env[1]):
                    values[place].append(name)
                if g:
                    g.add(c)
        except BaseException:
            if g:
                end(g.p)
            raise
        return g.matched() if g else False

    unreadable: set[str] = set()

    def file_contents():
        for p in here:
            if p in (HELD, PERSONAL) or p in unreadable:
                continue
            try:
                c = read(p, number(p))
            except CannotScan as e:
                unreadable.add(p)
                ok["files"] = False
                r.error(str(e))
                continue
            yield p, c

    found_personal: dict[str, list[str]] = {}
    looked: set[str] = set()

    def contents() -> None:
        usable = False
        try:
            env.extend(env_secrets())
        except CannotScan as e:         # step 8 reports it again; the other searches still run
            r.error(str(e))
        try:
            personal_file()
            usable = True
        except CannotScan as e:
            r.error(str(e))
        for place in ("files", "history"):
            if place == "history" and not history:
                continue
            items = (lambda: file_contents()) if place == "files" else (lambda: history[0].contents(blobs_to_read()))
            try:
                hit = look(place, items(), usable)
                looked.add(place)
                # Only when something matched, one search per item to say where
                if usable:
                    found_personal[place] = [n for n, c in items() if grep(c)] if hit else []
            except CannotScan as e:
                ok[place] = False
                r.error(str(e))
        print("  done" if ok["files"] and ok["history"] and usable else "  not complete")

    def report(what: str, hits: dict[str, list[str]]) -> None:
        if looked != {"files", "history"}:
            for place in looked:
                if hits[place]:
                    r.bad(f"{what} in {place}, in at least {len(hits[place])} place(s)")
            raise CannotScan(f"not all contents were read, so {what} cannot be ruled out")
        settle(what, "files", [number(p) for p in hits["files"]])
        settle_objects(what, hits["history"])

    def env_values() -> None:
        if not env:
            raise CannotScan("the local .env files could not be read")
        if env[3]:
            print(f"  note: {env[3]} folder(s) named .env* were NOT looked into")
        if not env[0]:
            print("  no .env file here, so there was nothing to compare. A .env in another folder is not looked at")
            return
        if env[2]:
            print(f"  note: {env[2]} value(s) shorter than {SHORTEST} characters were NOT searched")
        report("value from your .env", values)

    def personal_file() -> None:
        if not os.path.lexists(PERSONAL):
            raise CannotScan(f"{PERSONAL} is missing")
        lines = read_local(PERSONAL, PERSONAL).split(b"\n")
        if lines and lines[-1] == b"":
            lines.pop()
        if not lines:
            raise CannotScan(f"{PERSONAL} is empty")
        if any(not x.strip() for x in lines):
            raise CannotScan(f"{PERSONAL} has a blank line, which matches everything or nothing")
        if any(b"\r" in x for x in lines):
            raise CannotScan(f"{PERSONAL} has Windows line endings, so its patterns would never match")
        if grep(b""):
            raise CannotScan(f"{PERSONAL} has a pattern that matches an empty line")
        if git("ls-files", "--error-unmatch", "--", PERSONAL, ok=(0, 1))[0] == 0:
            r.bad(f"{PERSONAL} is tracked by Git and would be published")
        elif git("check-ignore", "-q", "--", PERSONAL, ok=(0, 1))[0] == 1:
            r.bad(f"{PERSONAL} is not ignored by Git")
        else:
            print(f"  ok: the private list ({len(lines)} pattern(s)) is untracked and ignored")

    def personal() -> None:
        for place in ("files", "history"):
            if place not in found_personal:
                raise CannotScan(f"personal details were not looked for in {place}")
        report("personal detail", found_personal)
        every = {*listed, *(history[0].at if history else ())}
        g = Grep()
        for p in every:
            g.add(os.fsencode(p))
        named = {p for p in every if grep(os.fsencode(p))} if g.matched() else set()
        settle_paths("personal detail as a file or folder name", named.__contains__)
        n = len(set(git("log", "--all", "--format=%ae%n%ce")[1].split()))
        print(f"  note: commits carry {n} author or committer address(es); GitHub shows them on public commits")

    def large() -> None:
        settle("file over 50 MB (its content was not searched)", "files", [number(p) for p in big_files])
        settle_objects("file over 50 MB (its content was not searched)",
                       [o for o, k in history[0].kind.items() if k != "tree" and history[0].size[o] > BIG] if history else [])

    r.step("1. Files that would be published (tracked, or new and not ignored)", load_files)
    r.step("2. History: every object, and every path in every commit", load_history)
    r.step("3. The held-out questions file", held_out)
    r.step("4. Reading the contents, and your private list", contents)
    r.step("5. Tokens and keys of known formats", lambda: report("token-like text", tokens))
    r.step("6. Files that should never be published, by name", lambda: settle_paths("env, key, database or .local file", BAD_NAME.search))
    r.step("7. Internal documents, by name", lambda: settle_paths("internal document", INTERNAL.search))
    r.step("8. Values from a local .env", env_values)
    r.step("9. Personal details", personal)
    r.step("10. Large files", large)
    print(f"\n{r.problems} problem(s), {r.errors} check(s) that could not run")
    print("A pass covers these searches only; what they cannot find is listed at the top of release_scan.py.")
    return 2 if r.errors else 1 if r.problems else 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception as e:  # noqa: BLE001  a crash is "could not check", never "clean" and never "found something"
        print(f"  ERROR, not checked: the scan itself stopped ({type(e).__name__})")
        code = 2
    sys.exit(code)
