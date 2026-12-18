# Hotfix runbook: a serious bug in a published release

Use this when a release (say `v0.1.0-beta.1`) has a bug that loses data, stops a card booting, or breaks updates. The owner decides whether it is serious. The reviewer on the `release` environment approves the signing run.

What a card does: it reads `ch-beta` (or `ch-stable`) on `eternal-mu/os`, and installs only a manifest with a higher `build` than the one it runs, signed with the key in its `ota-pubkeys`. The new image goes into the inactive slot. If it never boots to a healthy HOME, the boot script falls back to the old slot after 3 tries. A user can also roll back from Settings. See `docs/ota.md` "Flow".

## 1. Stop more people getting it (minutes)

1. Take the channel offline so cards see "no update right now" (a 404 is not an error on a device, `docs/ota.md` "Hosting"):
   ```
   gh release delete ch-beta --cleanup-tag -R eternal-mu/os
   ```
   This stops installs from the card's Settings. It does not touch cards that already updated.
2. Mark the card image release so nobody downloads it fresh. Edit it to a draft, or keep it public with a warning at the top of the notes:
   ```
   gh release edit v0.1.0-beta.1 --draft -R eternal-mu/os
   gh release edit v0.1.0-beta.1 --notes-file notice.md -R eternal-mu/os
   ```
   A draft hides the GPL source parts too. Prefer the notes edit unless the image is dangerous, and put the source back as soon as you can.
3. Put a short notice on the site (eternal.mu/os, install page) and pin one on the repo issues: what's wrong, who's affected, what to do now. Say what you know and nothing else.

## 2. Ship `0.1.0-beta.2` (about an hour of CI, plus the fix)

1. Fix on `main`, with a test that fails without the fix. Run the unit tests (`python3 -m unittest discover -s tests/unit`).
2. Make sure the build number goes up. `build` is computed from the tag (`docs/ci.md`: `0.1.0-beta.2` = 100002), so a plain next tag works.
3. If you took the beta channel offline, the next release on that tag brings it back. Cut the tag, same as beta.1:
   ```
   git tag v0.1.0-beta.2 && git push origin v0.1.0-beta.2
   ```
4. Open the run (Actions, `release`). Read the `plan` summary (a first line "NOT on main: do not approve" means stop). Check the "Manifest to approve" summary of the `build` job, then **Review deployments, Approve** for `release`. Only the `sign` job sees `OTA_SIGNING_KEY`.
5. If a job failed, use "Re-run failed jobs" first (`docs/ci.md`, "If the runner build fails on the day"). To redo a whole release, `gh release delete v0.1.0-beta.2 --cleanup-tag` and push the tag again.
6. Read the `verify` step of the `publish` job: every blob and `*.sha256` must check out. Then update the card image release notes and the site notice.

## 3. Check it on a device

1. On a card still running the bad build, open Settings, Updates, Check for updates. It should offer beta.2. Install it with power connected.
2. After the restart, About shows `0.1.0-beta.2`. Saves and settings are untouched by an update.
3. If a card won't boot beta.2, it returns to the old slot by itself after 3 tries. If it already booted the bad build and the user wants out, Settings can roll back to the other slot until the next update overwrites it. For a card that won't start at all, point to `docs/user/recovery.md`.

## 4. Afterward

- Edit the old release's notes to say it's superseded, and point to beta.2.
- Write down what went wrong and what test would have caught it. Add the test.
- If the signing key leaked, don't use this runbook: follow `docs/ci.md` "Where the key lives, and rotation".
