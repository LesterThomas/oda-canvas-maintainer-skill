---
name: releases
description: How to prepare a general release of the canvas-oda chart, from the release branch and notes to checking the published release.
last_updated: 2026-12-09
---

# General releases of `canvas-oda`

A general release publishes the current `main` under a version with no suffix, for example `canvas-oda-1.2.6`. `CONTRIBUTING.md` → **Making a general release** on the repo's `main` is the source of truth. Read it first, and tell the maintainer if it disagrees with this file.

**Who does what.** You prepare the branch, the notes and the PR text locally, and check each stage. The maintainer runs every command that changes GitHub: push, PR, test run, merge, and editing the release. Write those commands as `comment-templates.md` → **Command lines for the maintainer** describes.

In the examples, `<v>` is the new version (`1.2.6`), `<v_>` is the same with underscores (`1_2_6`), and `<prev>` is the previous general release (`1.2.5`).

## 1. Check that `main` is ready

- The latest **API Gateway and Helm Chart Release Workflow** run on `main` passed, and any `dockerbuild-release-*` runs have finished. *Why:* a release publishes whatever is on `main`, so a broken `main` becomes a broken release.
- The chart version on `main` is a pre-release of `<v>` (`<v>-rc10`), and `canvas-oda-<v>` doesn't exist yet.
- Ask whether any open PR should go in first.

## 2. Create the release branch

Name it `release_<v_>_prep`. Cut it from the latest `origin/main` in a separate worktree, so the maintainer's own checkout isn't disturbed. Ask where their `oda-canvas` clone is if you don't know.

```bash
git -C <clone> fetch origin --tags
git -C <clone> worktree add -b release_<v_>_prep --no-track ../oda-canvas-release-<v> origin/main
```

## 3. Draft the release notes

1. List the PRs in the release:

   ```bash
   python skills/oda-canvas-maintainer/scripts/release_prs.py --clone <clone> --since canvas-oda-<prev>
   ```

   *Why a script:* searching for PRs merged into `main` misses stacked PRs, and reading the merge commits misses squashed ones. For 1.2.6, each missed PRs that the other found.
2. Read the previous release (`gh release view canvas-oda-<prev>` is read-only) and follow its format:
   - **General Notes:** "This is a general release.", then a short paragraph on what matters most to someone who installs the Canvas. Say which new things the chart does *not* install;
   - **Improvements**, **Fixes** and **Documentation**, plus **Testing and CI** when there is enough for it;
   - one line per PR: `- <edited title> (#<n>, @<author>)`.
3. Write each line for a reader of the release, not as the PR title: what changed, in plain words. Open the PR when its title doesn't say. Group PRs that make up one change on one line (`#643, #644 and #645`).
4. Credit the contributor. For a PR opened by a coding agent, credit the person who directed it ("@ferenc-hechler with Copilot").
5. Leave out only housekeeping: release PRs, reverts of them, and merges of `main` into a feature branch.
6. Save it as `<drafts_dir>/oda-canvas-release-<v>.notes.md`. Run the script again with `--notes <file>`, and account for every PR it says is missing.
7. **Show the notes in full in chat, and ask the maintainer to review them.** They must agree to the wording before it goes on the release.

## 4. Make the changes on the branch

- **`charts/canvas-oda/Chart.yaml`:** set `version: <v>` with no suffix, and add `# version: <v>     - <month year> release: <main changes>` at the top of the history comments. Don't change any sub-chart or image version. *Why:* what is released should be what was tested as the last pre-release.
- **`README.md`:** add `<v>` at the top of the release table, with a short description.
- **Wording that the release makes out of date:** look for `<prev>` named as the latest release, for "not yet released", and for "next release", in `README.md`, `CONTRIBUTING.md`, `installation/README.md` and `docs/`. *Why:* for 1.2.6 this was missed, and needed a second PR after the release.

Render the chart (`helm dependency update`, then `helm template`), and compare it with the last pre-release. Only the version and generated secrets should differ. Commit on the branch.

## 5. Raise the PR

Save the PR text as `<drafts_dir>/oda-canvas-release-<v>.pr.md`. Say what changed, that merging it publishes the release, and that the notes are added afterwards. Then give the maintainer:

```bash
git -C <worktree> push -u origin release_<v_>_prep
gh pr create -R tmforum-oda/oda-canvas --base main --head release_<v_>_prep --title "Release <v>" --body-file "$HOME/.oda-canvas-maintainer/drafts/oda-canvas-release-<v>.pr.md"
```

The PR needs another maintainer's approval (`labels-and-metadata.md`).

## 6. Test

The PR itself runs only a smoke test. Give the maintainer the command for the **full regression run on the release branch**, and check the result before recommending the merge:

```bash
gh workflow run trigger_tests.yml -R tmforum-oda/oda-canvas --ref release_<v_>_prep
```

Only a full run on `main` (`--ref main`) updates the BDD badges, so suggest one as well. `CONTRIBUTING.md` asks for it before the release.

**When a run fails, read the log of the failing step before advising.**

- **It failed before the Canvas was installed** (for example a 403 from a Helm repo): the cause is outside the release. Check whether the upstream project has moved or retired the address before suggesting a wait or a re-run. Fix the workflow in a **separate PR, merged to `main` first**, then update the release branch from `main` and run the tests again. *Why:* the release PR stays a version change only, and the chart release workflow on `main` usually needs the same fix.
- **A scenario failed:** search the issues for a known flaky test, and compare with other recent runs. Recommend a re-run only with that evidence. Anything else is a possible defect in the release. Say so, and draft an issue for it.

## 7. Before the merge

- If anything was merged to `main` since the branch was cut, update the branch from `main`, and run `release_prs.py --notes` again so the notes include it.
- Confirm the approval, the checks and the full run. Say plainly if the full run wasn't done.

## 8. After the merge: check, then add the notes

**Merging publishes the release. Never suggest `gh release create`.** The chart releaser creates `canvas-oda-<v>` with the chart attached, and it skips a version that already has a release. Creating one by hand first could stop the chart being published.

1. Check the **API Gateway and Helm Chart Release Workflow** run for the merge commit, including `check-new-release`, which installs the published chart.
2. Check that the release exists, is neither a draft nor a pre-release, and has `canvas-oda-<v>.tgz` attached, and that `https://tmforum-oda.github.io/oda-canvas/index.yaml` lists it.
3. Run `release_prs.py --to canvas-oda-<v> --notes` one last time, and tell the maintainer about any line added since they reviewed the notes.
4. Give the maintainer the command that replaces the placeholder text with the notes:

   ```bash
   gh release edit canvas-oda-<v> -R tmforum-oda/oda-canvas --notes-file "$HOME/.oda-canvas-maintainer/drafts/oda-canvas-release-<v>.notes.md" --latest
   ```

   Include `--latest`. *Why:* the workflow should mark the release as Latest, but for 1.2.6 a bug left 1.2.5 there (fix in oda-canvas#703). The flag does no harm when it's already set.
5. When they have run it, check `gh api repos/tmforum-oda/oda-canvas/releases/latest`, and that the notes are on the release.
6. List what is left: follow-up PRs, issues to raise, the badge run, and the release worktree to remove.

## Change log

- 2026-12-09 — added — general release process — Lester's steps for `canvas-oda-1.2.6`, plus what went wrong on the way (oda-canvas#700, #701, #703)
