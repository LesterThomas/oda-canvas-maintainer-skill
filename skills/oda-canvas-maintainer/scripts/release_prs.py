"""List the PRs that a new release contains, for drafting its release notes.

Read-only. Takes every PR merged since the previous release, whatever branch it
was merged into, and keeps those whose merge commit is in the new release and
not in the previous one. Searching for PRs merged into main misses stacked PRs
(merged into another PR's branch first), and reading the merge commits on main
misses squashed ones, so neither is enough alone.

Usage:
    python release_prs.py --clone <path to a local clone> --since canvas-oda-1.2.5
        [--repo tmforum-oda/oda-canvas] [--to origin/main] [--notes <notes.md>] [--rest]

Run `git fetch origin --tags` in the clone first. Output: one tab-separated
line per PR (number, author, merged date, base branch, title), oldest first.
With --notes, it also lists the PRs missing from a notes file, and the numbers
in the file that aren't in the release.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from datetime import datetime, timezone

import _rest
from _gh import REST_HELP, GhError, gh_json, use_rest

LIMIT = 500


def git(clone: str, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", clone, *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if proc.returncode != 0:
        raise GhError(f"git {' '.join(args[:2])} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--clone", required=True, help="path to a local clone with the tags fetched")
    ap.add_argument("--since", required=True, help="tag of the previous general release")
    ap.add_argument("--to", default="origin/main", help="tag or branch being released")
    ap.add_argument("--repo", default="tmforum-oda/oda-canvas")
    ap.add_argument("--notes", help="release notes file to check for missing PRs")
    ap.add_argument("--rest", action="store_true", help=REST_HELP)
    args = ap.parse_args()
    if args.rest:
        use_rest()

    commits = set(git(args.clone, "rev-list", f"{args.since}..{args.to}").split())
    # A PR can be merged into a branch before the previous release and reach
    # main after it, so search from 90 days earlier; the commits decide.
    since = int(git(args.clone, "log", "-1", "--format=%ct", args.since)) - 90 * 86400
    day = datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%d")
    if args.rest:
        prs = _rest.merged_prs(args.repo, day)  # has no limit
    else:
        prs = gh_json([
            "pr", "list", "-R", args.repo, "--state", "merged", "--limit", str(LIMIT),
            "--search", f"merged:>={day}",
            "--json", "number,title,author,mergedAt,baseRefName,mergeCommit",
        ])
    if not args.rest and len(prs) >= LIMIT:
        print(f"warning: the search reached its limit of {LIMIT} PRs, so some may be missing", file=sys.stderr)

    found = [p for p in prs if (p.get("mergeCommit") or {}).get("oid") in commits]
    for p in sorted(found, key=lambda p: p["mergedAt"]):
        author = (p.get("author") or {}).get("login", "ghost")
        print("\t".join([f"#{p['number']}", f"@{author}", p["mergedAt"][:10], p["baseRefName"], p["title"]]))
    print(f"{len(found)} PRs in {args.since}..{args.to}", file=sys.stderr)

    if args.notes:
        with open(args.notes, encoding="utf-8") as fh:
            noted = {int(n) for n in re.findall(r"#(\d+)", fh.read())}
        numbers = {p["number"] for p in found}
        show = lambda s: ", ".join(f"#{n}" for n in sorted(s)) or "none"
        print(f"Missing from the notes: {show(numbers - noted)}")
        print(f"In the notes but not in the release: {show(noted - numbers)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GhError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
