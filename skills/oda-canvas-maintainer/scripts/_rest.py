"""REST-only data access for the scripts' ``--rest`` mode.

The default mode uses GraphQL and ``gh`` subcommands such as ``gh pr view``,
which some environments block (Claude cloud sessions, for example). The
functions here fetch the same data with ``gh api`` GET requests and return it
in the shape that the GraphQL queries and ``gh --json`` give, so each script's
own logic is the same in both modes.

Where REST can't answer exactly, the value is None or an estimate, and the
script says so in its ``rest_limits`` output. The known gaps are:
  - whether a review thread is resolved. Claude cloud sessions have an extra
    route for this, which is tried first;
  - the overall review decision, which is estimated from the reviews.
"""

from __future__ import annotations

import re
import threading
from functools import lru_cache

from _gh import GhError, gh_json, run_gh

PER_PAGE = 100
WORKERS = 4  # small, to stay clear of GitHub's secondary rate limits
CHANGE_TYPES = {"removed": "DELETED"}  # the other REST names match GraphQL once upper-cased
FAILED = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"}
CLOSES_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
    r"(?:https://github\.com/([\w.-]+/[\w.-]+)/issues/|([\w.-]+/[\w.-]+)?#)(\d+)\b", re.I)


# ---------- requests ----------

def get(path: str, **params):
    args = ["api", "-X", "GET", path]
    for k, v in params.items():
        args += ["-f", f"{k}={v}"]
    try:
        return gh_json(args)
    except GhError as exc:
        raise GhError(f"{path}: {exc}") from exc


def get_all(path: str, key: str | None = None, **params) -> list:
    """Every page of a list. Pages are counted here because `gh api --paginate`
    needs Link headers, which a proxy can drop, and then stops early without an error."""
    out, page = [], 1
    while True:
        data = get(path, per_page=PER_PAGE, page=page, **params)
        rows = (data[key] if key else data) or []
        out += rows
        if len(rows) < PER_PAGE:
            return out
        page += 1


def _parallel(fn, items: list) -> list:
    """[fn(i) for i in items], a few at a time. Plain threads, because concurrent.futures imports the
    standard `queue` module, and queue.py in this folder hides it."""
    results, errors = [None] * len(items), []
    todo, lock = iter(enumerate(items)), threading.Lock()

    def work() -> None:
        while not errors:
            with lock:
                n, item = next(todo, (None, None))
            if n is None:
                return
            try:
                results[n] = fn(item)
            except Exception as exc:  # re-raised below, in the caller's thread
                errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(min(WORKERS, len(items)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        raise errors[0]
    return results


# ---------- REST objects in GraphQL shape ----------

def _author(user: dict | None) -> dict | None:
    """REST names an app's account differently from GraphQL ("github-actions[bot]", or "Copilot"
    for two different apps). The app's own page has the name GraphQL uses."""
    if not user:
        return None
    m = re.search(r"/apps/([\w-]+)$", user.get("html_url") or "")
    return {"login": m.group(1) if m else user["login"]}


def _comment(c: dict) -> dict:
    return {"author": _author(c.get("user")), "body": c.get("body") or "",
            "createdAt": c["created_at"], "url": c.get("html_url")}


def _review(r: dict) -> dict:
    return {"author": _author(r.get("user")), "state": r["state"].upper(), "body": r.get("body") or "",
            "submittedAt": r.get("submitted_at"), "url": r.get("html_url")}


def _nodes(rows: list) -> dict:
    return {"totalCount": len(rows), "nodes": rows}


def _labels(item: dict) -> dict:
    return {"nodes": [{"name": l["name"]} for l in item["labels"]]}


def _state(item: dict) -> str:
    merged = item.get("merged_at") or (item.get("pull_request") or {}).get("merged_at")
    return "MERGED" if merged else item["state"].upper()


def _reference(item: dict) -> dict:
    """An issue or PR named by a timeline event."""
    is_pr = bool(item.get("pull_request")) or item.get("type") == "pull_request"
    url = item.get("html_url")
    if not url:
        url = f"{item['repository']['html_url']}/{'pull' if is_pr else 'issues'}/{item['number']}"
    ref = {"__typename": "PullRequest" if is_pr else "Issue", "number": item["number"],
           "title": item.get("title"), "url": url, "state": _state(item)}
    if is_pr:
        ref["mergedAt"] = item.get("merged_at") or (item.get("pull_request") or {}).get("merged_at")
        ref["merged"] = bool(ref["mergedAt"])
    return ref


def _timeline(repo: str, number: int) -> list[dict]:
    return get_all(f"repos/{repo}/issues/{number}/timeline")


def _cross_references(events: list[dict]) -> list[dict]:
    return [{"__typename": "CrossReferencedEvent", "createdAt": e["created_at"], "source": _reference(e["source"]["issue"])}
            for e in events if e.get("event") == "cross-referenced" and (e.get("source") or {}).get("issue")]


def _connections(events: list[dict]) -> list[dict]:
    """Issue/PR links made by hand and not removed since."""
    linked: dict[str, dict] = {}
    for e in events:
        if e.get("event") in ("connected", "disconnected") and e.get("subject"):
            ref = _reference(e["subject"])
            linked.pop(ref["url"], None)
            if e["event"] == "connected":
                linked[ref["url"]] = {"__typename": "ConnectedEvent", "createdAt": e["created_at"], "subject": ref}
    return list(linked.values())


# ---------- one issue or PR (gather_item, find_related, canvas_pr_checks) ----------

@lru_cache(maxsize=None)
def issue(repo: str, number: int) -> dict:
    """The issue, or the issue side of a PR (REST gives every PR one)."""
    return get(f"repos/{repo}/issues/{number}")


def _comments(repo: str, item: dict) -> dict:
    rows = get_all(f"repos/{repo}/issues/{item['number']}/comments") if item.get("comments") else []
    return _nodes([_comment(c) for c in rows])


def fetch_thread(owner: str, name: str, number: int) -> dict:
    repo = f"{owner}/{name}"
    item = issue(repo, number)
    return {"__typename": "PullRequest" if item.get("pull_request") else "Issue", "number": number,
            "title": item["title"], "url": item["html_url"], "state": _state(item), "body": item.get("body") or "",
            "author": _author(item.get("user")), "comments": _comments(repo, item)}


def _review_threads(repo: str, number: int, head: str) -> tuple[list[dict], bool]:
    """Review threads, and whether their resolved and outdated states are known for certain."""
    rows = get_all(f"repos/{repo}/pulls/{number}/comments")
    if not rows:
        return [], True
    threads: dict[int, list[dict]] = {}
    for c in sorted(rows, key=lambda c: (c["created_at"], c["id"])):
        threads.setdefault(c.get("in_reply_to_id") or c["id"], []).append(c)
    known: dict[int, dict] = {}
    try:
        # Only Claude cloud sessions have this route; GitHub itself answers 404.
        for t in get(f"repos/{repo}/pulls/{number}/ccr/review_threads") or []:
            state = {"isResolved": t["resolved"], "isOutdated": t["outdated"]}
            known.update({cid: state for cid in t["comment_ids"]})
    except (GhError, KeyError, TypeError):
        known = {}
    out = []
    for comments in threads.values():
        first = comments[0]
        # GitHub stops moving a comment to new commits once its lines change, so an older commit_id
        # means outdated. A few outdated threads look current in REST.
        guess = {"isResolved": None, "isOutdated": first["commit_id"] != head
                 or (first.get("line") is None and first.get("subject_type") != "file")}
        out.append({**next((known[c["id"]] for c in comments if c["id"] in known), guess), "path": first["path"], "line": first.get("line"),
                    "comments": _nodes([_comment(c) for c in comments])})
    return out, all(t["isResolved"] is not None for t in out)


def _review_decision(reviews: list[dict]) -> str | None:
    """Estimate from each reviewer's latest verdict; REST doesn't say what the branch rules require."""
    latest: dict[str, str] = {}
    for r in reviews:
        if (r["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED")
                and r.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")):
            latest[(r.get("user") or {}).get("login")] = r["state"]
    for verdict in ("CHANGES_REQUESTED", "APPROVED"):
        if verdict in latest.values():
            return verdict
    return None


def _review_required(repo: str, pr: dict) -> bool:
    """Whether an open PR with no verdict is blocked, and no required CI check can be the reason."""
    if pr["state"] != "open" or pr.get("mergeable_state") != "blocked":
        return False
    protection = get(f"repos/{repo}/branches/{pr['base']['ref']}").get("protection") or {}
    required = protection.get("required_status_checks") or {}
    return not (required.get("contexts") or required.get("checks"))


def _checks(repo: str, sha: str) -> dict | None:
    runs = get_all(f"repos/{repo}/commits/{sha}/check-runs", key="check_runs")
    statuses = get_all(f"repos/{repo}/commits/{sha}/status", key="statuses")
    nodes = [{"__typename": "CheckRun", "name": r["name"], "status": r["status"].upper(),
              "conclusion": (r.get("conclusion") or "").upper() or None, "detailsUrl": r.get("details_url")} for r in runs]
    nodes += [{"__typename": "StatusContext", "context": s["context"], "state": s["state"].upper(),
               "targetUrl": s.get("target_url")} for s in statuses]
    if not nodes:
        return None
    results = [n.get("conclusion") or n.get("state") for n in nodes]
    state = ("FAILURE" if any(r in FAILED for r in results) else
             "PENDING" if any(r in (None, "PENDING") for r in results) else "SUCCESS")
    return {"state": state, "contexts": {"nodes": nodes}}


def _closing_issues(repo: str, pr: dict) -> list[dict]:
    """Issues in the same repo that merging the PR closes: linked by hand, or by a keyword in its description."""
    found = {c["subject"]["number"]: c["subject"] for c in _connections(_timeline(repo, pr["number"]))
             if c["subject"]["__typename"] == "Issue" and f"/{repo}/".lower() in c["subject"]["url"].lower()}
    # GitHub ignores the keywords unless the PR targets the default branch.
    if pr["base"]["ref"] == pr["base"]["repo"]["default_branch"]:
        text = re.sub(r"<!--.*?-->|```.*?```|`[^`\n]*`", " ", pr.get("body") or "", flags=re.S)
        for url_repo, short_repo, number in CLOSES_RE.findall(text):
            if (url_repo or short_repo or repo).lower() != repo.lower() or int(number) in found:
                continue
            try:
                item = issue(repo, int(number))
            except GhError:
                continue
            if not item.get("pull_request"):
                found[int(number)] = _reference(item)
    return [{k: i[k] for k in ("number", "title", "url", "state")} for i in found.values()]


def fetch_item(owner: str, name: str, number: int) -> tuple[bool, dict, list[str]]:
    """(is_pr, node, limits): node has the fields of gather_item's PR_QUERY or ISSUE_QUERY."""
    repo, limits = f"{owner}/{name}", []
    item = issue(repo, number)
    is_pr = bool(item.get("pull_request"))
    node = {"number": number, "title": item["title"], "url": item["html_url"], "body": item.get("body") or "",
            "state": _state(item), "createdAt": item["created_at"], "updatedAt": item["updated_at"],
            "closedAt": item.get("closed_at"), "author": _author(item.get("user")),
            "authorAssociation": item.get("author_association"), "labels": _labels(item),
            "comments": _comments(repo, item)}
    if not is_pr:
        events = _timeline(repo, number)
        links = _cross_references(events) + _connections(events)
        node["stateReason"] = (item.get("state_reason") or "").upper() or None
        node["timelineItems"] = {"nodes": sorted(links, key=lambda e: e["createdAt"])}
        return is_pr, node, limits

    pr = get(f"repos/{repo}/pulls/{number}")
    reviews = get_all(f"repos/{repo}/pulls/{number}/reviews")
    threads, state_known = _review_threads(repo, number, pr["head"]["sha"])
    if not state_known:
        limits.append("REST doesn't show whether review threads are resolved: isResolved and unresolvedThreads "
                      "are null, and isOutdated can miss an outdated thread. Check the threads on the PR page.")
    limits.append("reviewDecision is estimated from the reviews; branch rules may need more approvals.")
    files = [{"path": f["filename"], "additions": f["additions"], "deletions": f["deletions"],
              "changeType": CHANGE_TYPES.get(f["status"], f["status"].upper())}
             for f in get_all(f"repos/{repo}/pulls/{number}/files")]
    node.update({
        "isDraft": pr["draft"], "mergedAt": pr.get("merged_at"),
        "baseRefName": pr["base"]["ref"], "headRefName": pr["head"]["ref"],
        "baseRefOid": pr["base"]["sha"], "headRefOid": pr["head"]["sha"],
        "additions": pr["additions"], "deletions": pr["deletions"], "changedFiles": pr["changed_files"],
        "mergeable": {True: "MERGEABLE", False: "CONFLICTING"}.get(pr.get("mergeable"), "UNKNOWN"),
        "reviewDecision": _review_decision(reviews) or ("REVIEW_REQUIRED" if _review_required(repo, pr) else None),
        "files": {"totalCount": pr["changed_files"], "nodes": files},
        "reviews": _nodes([_review(r) for r in reviews]),
        "reviewThreads": _nodes(threads),
        "closingIssuesReferences": {"nodes": _closing_issues(repo, pr)},
        "commits": {"nodes": [{"commit": {"statusCheckRollup": _checks(repo, pr["head"]["sha"])}}]},
    })
    return is_pr, node, limits


def pr_diff(owner: str, name: str, number: int) -> str:
    return run_gh(["api", "-X", "GET", f"repos/{owner}/{name}/pulls/{number}",
                   "-H", "Accept: application/vnd.github.v3.diff"])


def pr_refs(repo: str, number: int) -> dict:
    """The fields canvas_pr_checks reads with `gh pr view --json`."""
    pr = get(f"repos/{repo}/pulls/{number}")
    return {"title": pr["title"], "headRefOid": pr["head"]["sha"],
            "baseRefOid": pr["base"]["sha"], "baseRefName": pr["base"]["ref"]}


def pr_files(repo: str, number: int) -> list[dict]:
    return get_all(f"repos/{repo}/pulls/{number}/files")


# ---------- open items and workflow runs (queue) ----------

def fetch_open(repo: str, with_prs: bool, with_issues: bool) -> tuple[list, list]:
    """Open PRs and issues with the fields of queue.py's query. One timeline request per item
    (more if it is long) gives its comments, reviews and cross-references together."""
    listing = dict(state="open", sort="created", direction="asc")
    prs = get_all(f"repos/{repo}/pulls", **listing) if with_prs else []
    issues = [i for i in get_all(f"repos/{repo}/issues", **listing) if not i.get("pull_request")] if with_issues else []

    def build(item: dict) -> dict:
        events = _timeline(repo, item["number"])
        return {
            "number": item["number"], "title": item["title"], "url": item["html_url"],
            "createdAt": item["created_at"], "updatedAt": item["updated_at"], "body": item.get("body") or "",
            "isDraft": item.get("draft") or False, "author": _author(item.get("user")), "labels": _labels(item),
            "comments": {"nodes": [_comment(e) for e in events if e.get("event") == "commented"]},
            "reviews": {"nodes": [_review(e) for e in events if e.get("event") == "reviewed"]},
            "reviewRequests": {"nodes": [{"requestedReviewer": _author(u)} for u in item.get("requested_reviewers") or []]},
            "timelineItems": {"nodes": _cross_references(events)},
        }

    built = _parallel(build, prs + issues)
    return built[:len(prs)], built[len(prs):]


def branch_runs(repo: str, limit: int = 200) -> tuple[str, list[dict]]:
    """(default branch, its latest workflow runs, newest first) in the shape of `gh run list --json`."""
    default = get(f"repos/{repo}")["default_branch"]
    runs: list[dict] = []
    for page in range(1, limit // PER_PAGE + 1):
        rows = get(f"repos/{repo}/actions/runs", branch=default, per_page=PER_PAGE, page=page)["workflow_runs"]
        runs += rows
        if len(rows) < PER_PAGE:
            break
    return default, [{"workflowName": r["name"], "conclusion": r["conclusion"], "status": r["status"],
                      "createdAt": r["created_at"], "url": r["html_url"], "event": r["event"]} for r in runs]


# ---------- merged PRs (release_prs) ----------

def merged_prs(repo: str, day: str) -> list[dict]:
    """PRs merged on or after `day` (YYYY-MM-DD), in the shape of `gh pr list --json`.

    A PR is updated when it is merged, so the list, newest update first, can stop at the first older one."""
    out, page = [], 1
    while True:
        rows = get(f"repos/{repo}/pulls", state="closed", sort="updated", direction="desc", per_page=PER_PAGE, page=page)
        for p in rows:
            if (p.get("merged_at") or "") >= day:
                author = _author(p.get("user")) or {"login": "ghost"}
                if (p.get("user") or {}).get("type") == "Bot":
                    author["login"] = f"app/{author['login']}"  # as `gh pr list` writes it
                out.append({"number": p["number"], "title": p["title"], "author": author, "mergedAt": p["merged_at"],
                            "baseRefName": p["base"]["ref"], "mergeCommit": {"oid": p["merge_commit_sha"]}})
        if len(rows) < PER_PAGE or rows[-1]["updated_at"] < day:
            return out
        page += 1


# ---------- search (find_related) ----------

def search(query: str, repos: list[str], limit: int) -> list[dict]:
    """Issues and PRs matching every term, in the shape of `gh search issues --include-prs --json`."""
    scope = " OR ".join(f"repo:{r}" for r in repos)
    data = get("search/issues", q=f"{query} ({scope}) (is:issue OR is:pull-request)",
               advanced_search="true", per_page=limit)
    return [{"number": i["number"], "title": i["title"], "url": i["html_url"], "state": _state(i).lower(),
             "repository": {"nameWithOwner": i["repository_url"].split("/repos/", 1)[1]},
             "isPullRequest": bool(i.get("pull_request")), "createdAt": i["created_at"], "updatedAt": i["updated_at"]}
            for i in data["items"]]


def unsearchable(repos: list[str]) -> list[str]:
    """Repos the account can't search. GitHub leaves them out of a multi-repo search without saying so."""
    out = []
    for r in repos:
        try:
            get("search/issues", q=f"is:issue repo:{r}", per_page=1)
        except GhError as exc:
            if "HTTP 422" not in str(exc):  # what GitHub answers for a repo you can't search
                raise
            out.append(r)
    return out
