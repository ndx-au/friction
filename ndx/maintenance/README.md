# Maintaining the Friction fork

Terence accepted ongoing maintenance, upstream updates and rollback on 14 December 2026. Record decisions and review evidence in [P00-S13](https://github.com/ndx-au/hermes-sentinel-friction-design-plugin/issues/35). The initial upstream base is `d91bdf40dda07b56979011ea22b84fdf8a2b7053`. The four reviewed gitlinks are in [rehearse.py](rehearse.py). Keep the historical rehearsal pins stable when testing a later upgrade.

## Reproduce the rehearsal

From a fork clone containing the base and its parent, run with Python 3 and Git 2.23 or later.

```sh
python3 ndx/maintenance/rehearse.py
python3 ndx/maintenance/rehearse.py --check-current
```

The first command fast-forwards a temporary branch from upstream `7da4cd71` to `d91bdf40`, prints the commits, trees and dependency manifests, substitutes a historical Skia pin in the index and requires the same pin check to reject it. Expect one BLOCKED line, a passing restored candidate and the original clean tree after rollback. The temporary clone shares Git objects only. The second command checks the current index against those reviewed pins and exits nonzero on drift. These source checks do not approve a build.

## Prepare a candidate

1. Keep `origin` on ndx-au/friction and `upstream` on friction2d/friction. Fetch both, record their full revisions and preserve the previous qualified source, native binaries, hashes and manifests. Use an isolated worktree and a new branch for each candidate. Never force-push or rewrite shared history.

   ```sh
   git fetch origin main
   git fetch upstream main
   git rev-parse origin/main upstream/main
   git worktree add -b ndx/update-TEST ../friction-update-TEST origin/main
   cd ../friction-update-TEST
   git diff --submodule=short origin/main...upstream/main
   git merge --no-ff --no-commit upstream/main
   ```

2. Review conflicts, upstream file changes, submodule URLs and every gitlink before fetching dependencies. Run the current-index pin check. Stop on drift. An intentional dependency change needs a separate reviewed manifest and matching platform recipe updates. Preserve the historical control and add a rehearsal for the new pins. Update submodules at recorded commits with `git submodule update --init --recursive` and reject missing, changed or conflicted entries in `git submodule status --recursive`.
3. Keep bridge, platform recipes and maintenance changes in separate reviewable commits. Carry the patch series by merging upstream into the candidate. Prefer an upstream implementation once independently qualified. Sign and verify candidate commits, link the upstream diff and record toolchain and dependency versions, build options, protocol version and binary hashes in the tracker.

## Promotion and rollback

Terence must withhold promotion until both clean native builds on Linux x86_64 and macOS arm64 and **all nine [P00 gates](https://github.com/ndx-au/hermes-sentinel-friction-design-plugin/blob/main/ROADMAP.md#phases)** pass on the candidate with independent review in [P00-S06](https://github.com/ndx-au/hermes-sentinel-friction-design-plugin/issues/7). Check protocol negotiation and rejection of unsupported clients, atomic edits, stale state, revision-labelled rendering and editable save-copy. Link the passing and failing controls. Release distribution also requires P04 qualification.

On failure, keep the candidate isolated and disable live writes. If a deployment must be rolled back, stop the candidate after the user preserves unsaved work. Restore the prior qualified binary and matching adapter configuration from the recorded manifest and compare hashes. Reopen a disposable fixture, verify the earlier protocol and repeat the P00 controls before resuming writes. If there is no qualified release, retain the stock editor with live writes disabled. Record the rollback revision and evidence. Never restore a project file as part of a binary rollback.
