# ODA Canvas Maintainer Skill

An Agent Skill that helps maintainers of the [TM Forum ODA Canvas](https://github.com/tmforum-oda/oda-canvas) and related `tmforum-oda` repositories triage issues and review pull requests.

The skill reads issues, PRs, diffs, CI results and review threads from GitHub. It then drafts comments, reviews (with a recommended verdict), inline comments, follow-up issues and backlog clean-ups. It **never writes to GitHub**: the maintainer reviews every draft and performs every action themselves. The bundled scripts enforce this with a read-only `gh` allowlist.

Its review knowledge lives in [`skills/oda-canvas-maintainer/guidance/`](skills/oda-canvas-maintainer/guidance/), with one Markdown file per type of guidance. When the maintainer gives feedback while using the skill, the matching guidance file is updated, so reviews keep improving. Git history is the learning log.

**Status:** Phase 2 (core skill) is built and in personal use. See [`spec/spec.md`](spec/spec.md) for the design, [`spec/tasks.md`](spec/tasks.md) for the build plan, and [`research/`](research/) for the evidence behind the seed guidance.

## What it does

| Ask | It produces |
| --- | --- |
| "What needs my attention on the Canvas repos?" | A ranked queue: unreviewed external PRs first |
| "Review https://github.com/tmforum-oda/oda-canvas/pull/613" | A Maintainer Brief: alignment and quality assessment, verdict, draft summary and inline comments, follow-up issues, and the `gh` command to post it |
| "Help me reply to issue #583" | A triage brief: classification, duplicates, labels and a draft reply |
| "Sweep the backlog" | Batches of about 10 stale issues, each classified with a drafted close, refresh or needs-info comment |
| "Let's make release 1.2.7 of the Canvas" | The release branch, drafted release notes and PR text, checks at each stage, and the commands to run |
| "What have you learned about how I review?" | A summary of learned rules, plus lessons found by comparing drafts with what was actually posted |

A PR is judged on two criteria only: **alignment with the objectives of the ODA** (including the AI-Native Canvas and the ADRs in `oda-ca-docs/Decision-Log`), and **good-enough quality**.

## Companion skill: ODA video comments

[`skills/oda-video-comments/`](skills/oda-video-comments/) drafts replies to viewer comments on the ODA Canvas video series on the **Inside Telco Architecture** YouTube channel.

- It reads the YouTube Studio comments inbox in Chrome, with the Claude in Chrome extension.
- It checks technical answers against the same sources as the maintainer skill: that skill's guidance, the `tmforum-oda` repos through read-only `gh`, and the ADR logs.
- It drafts plain-text replies, each with a direct link to the comment.

It **never posts, hearts, pins, hides or reports anything on YouTube**; the maintainer does every update. It has the same learning loop: after the replies are posted, it reads them back from Studio, compares each with its draft using `scripts/reply_diff.py`, and proposes guidance changes.

- YouTube style rules are learned into its own `guidance/`.
- Canvas facts are learned into the maintainer skill's guidance, so both skills benefit.

Ask, for example, "any new comments on my videos?" or "I've posted the replies, what did I change?". Drafts are saved to `~/.oda-canvas-maintainer/video-drafts/`.

## Install (personal use, Windows)

Link the skill folder into Claude Code's skills directory, so guidance updates land in this repo:

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\oda-canvas-maintainer" -Target "D:\Dev\tmforum-oda\oda-canvas-maintainer-skill\skills\oda-canvas-maintainer"
```

For the companion video-comments skill, add a second junction alongside it. It finds the maintainer skill as its sibling folder:

```powershell
New-Item -ItemType Junction -Path "$env:USERPROFILE\.claude\skills\oda-video-comments" -Target "D:\Dev\tmforum-oda\oda-canvas-maintainer-skill\skills\oda-video-comments"
```

On macOS or Linux, use `ln -s <repo>/skills/oda-canvas-maintainer ~/.claude/skills/oda-canvas-maintainer`, and the same for `oda-video-comments`.

**Requirements:**
- the `gh` CLI, authenticated with `gh auth login` and with read access to `tmforum-oda`;
- Python 3.10+, standard library only.

**REST mode:** the scripts use GraphQL and `gh` subcommands by default. Where those are blocked, as in Claude cloud sessions, add `--rest` to any script in `skills/oda-canvas-maintainer/scripts/` to use only `gh api` REST calls. It is still read-only and gives the same output, with these differences:
- it makes more requests: `queue.py` needs at least one per open item;
- the overall review decision is an estimate, and whether review threads are resolved may be unknown. `gather_item.py` lists such gaps under `rest_limits`.

**Optional config:** copy [`assets/config.example.yaml`](skills/oda-canvas-maintainer/assets/config.example.yaml) to `~/.config/oda-canvas-maintainer/config.yaml` and edit it. Drafts are saved to `~/.oda-canvas-maintainer/drafts/`.

## Layout

```
skills/oda-canvas-maintainer/     # same layout as oda-agent-skills-marketplace (future home, creator plugin)
├── SKILL.md                      # workflow, fixed principles, brief format, learning loop
├── guidance/                     # LIVING: updated from maintainer feedback
├── references/sources.md         # verified best-practice sources (static)
├── scripts/                      # read-only helpers (gather_item, canvas_pr_checks, draft_diff…); --rest for REST only
└── assets/config.example.yaml
research/                         # Phase 1 evidence behind the seed guidance
spec/                             # spec.md + tasks.md
dashboard/                        # maintainer progress dashboard (data, page, Pages build)
```

## Maintainer dashboard

**[ODA Canvas maintainer progress](https://lesterthomas.github.io/oda-canvas-maintainer-skill/)** shows the issues closed and the PRs merged, approved or commented on by LesterThomas across `tmforum-oda` since 28 September 2026, and how many issues and PRs were open on each day of the last 6 months.

- `dashboard/collect_activity.py` gathers the activity with read-only `gh` GraphQL queries into `dashboard/maintainer-activity.json` (one row per action).
- `dashboard/collect_backlog.py` works out the open issue and PR counts per repository and day from each item's created and closed dates, into `dashboard/open-backlog.json`.
- `dashboard/index.html` is the page. `dashboard/site/` wraps it into a standalone site for GitHub Pages.
- `.github/workflows/dashboard.yml` refreshes the data every Monday, commits it when it changed, and republishes the site. Run it by hand from the Actions tab with **Run workflow**.
