"""Carry DHMP mailbox packets between two environments through a shared git repository.

Each agent writes only its own branch (<me>/dhmp-relay) and only reads the peer's, so the two
never race on the same ref. Packets live at dhmp-relay/v1/<sender>/{control,data}/<seq>.hex,
exactly as dhmp_mailbox writes them. A packet file is never changed once published: a sync that
would change one stops with an error instead of overwriting it.

  python3 dhmp_relay_sync.py pull --repo CLONE --box BOX --peer gpt     # peer's packets -> BOX/gpt
  python3 dhmp_relay_sync.py push --repo CLONE --box BOX --me claude    # BOX/claude -> claude/dhmp-relay

--remote (default origin) names the shared repository in CLONE. See docs/DHMP_RELAY.md.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = "dhmp-relay/v1"
NAME = re.compile(r"^(control|data)/[0-9]{8}\.hex$")
AGENT = re.compile(r"^[a-z][a-z0-9-]{0,31}$")


def git(repo, *args, env=None, data=None, check=True):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=env, input=data, timeout=120)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.decode().strip()}")
    return r


def remote_head(repo, remote, branch):
    r = git(repo, "fetch", "-q", remote, f"refs/heads/{branch}", check=False)
    if r.returncode:
        if b"couldn't find remote ref" in r.stderr or b"not found" in r.stderr:
            return None
        raise RuntimeError(f"fetch {branch}: {r.stderr.decode().strip()}")
    return git(repo, "rev-parse", "FETCH_HEAD").stdout.decode().strip()


def files_at(repo, commit, sender):
    if commit is None:
        return {}
    names = git(repo, "ls-tree", "-r", "--name-only", commit, "--", f"{ROOT}/{sender}").stdout.decode().split()
    out = {}
    for full in names:
        rel = full[len(ROOT) + len(sender) + 2:]
        if not NAME.match(rel):
            raise RuntimeError(f"unexpected file in relay: {full}")
        out[rel] = git(repo, "show", f"{commit}:{full}").stdout
    return out


def pull(a):
    head = remote_head(a.repo, a.remote, f"{a.peer}/dhmp-relay")
    files = files_at(a.repo, head, a.peer)
    new = 0
    for rel, data in sorted(files.items()):
        dest = a.box / a.peer / rel
        if dest.exists():
            if dest.read_bytes() != data:
                raise RuntimeError(f"published packet changed: {rel} (refusing to overwrite)")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name("." + dest.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        new += 1
    print(f"pull {a.peer}/dhmp-relay: {new} new packet(s), {len(files)} total"
          + ("" if head else " (branch does not exist yet)"))


def push(a):
    branch = f"{a.me}/dhmp-relay"
    parent = remote_head(a.repo, a.remote, branch)
    published = files_at(a.repo, parent, a.me)
    local = {}
    base = a.box / a.me
    for p in sorted(base.rglob("*.hex")) if base.exists() else []:
        rel = p.relative_to(base).as_posix()
        if NAME.match(rel):
            local[rel] = p.read_bytes()
    for rel, data in published.items():
        if rel in local and local[rel] != data:
            raise RuntimeError(f"local packet differs from the published one: {rel}")
    new = {rel: data for rel, data in local.items() if rel not in published}
    if not new:
        print(f"push {branch}: nothing new ({len(published)} published)")
        return
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        if parent:
            git(a.repo, "read-tree", parent, env=env)
        for rel, data in sorted(new.items()):
            sha = git(a.repo, "hash-object", "-w", "--stdin", data=data).stdout.decode().strip()
            git(a.repo, "update-index", "--add", "--cacheinfo", f"100644,{sha},{ROOT}/{a.me}/{rel}", env=env)
        tree = git(a.repo, "write-tree", env=env).stdout.decode().strip()
        msg = f"DHMP relay: {a.me} publishes {len(new)} packet(s)"
        commit = git(a.repo, "commit-tree", tree, *(["-p", parent] if parent else []), "-m", msg).stdout.decode().strip()
    for attempt in range(4):
        r = git(a.repo, "push", "-q", a.remote, f"{commit}:refs/heads/{branch}", check=False)
        if not r.returncode:
            print(f"push {branch}: {len(new)} new packet(s) -> {commit[:12]}")
            return
    raise RuntimeError(f"push {branch}: {r.stderr.decode().strip()}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["pull", "push"])
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--box", type=Path, required=True)
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--me")
    ap.add_argument("--peer")
    a = ap.parse_args()
    who = a.me if a.action == "push" else a.peer
    if not who or not AGENT.match(who):
        ap.error("push needs --me, pull needs --peer (lowercase agent label)")
    try:
        (pull if a.action == "pull" else push)(a)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
