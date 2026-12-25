# @vexa/remote-browser

One idea: **a person signs in once in a browser they can see; the small part of the browser profile that holds that sign-in is saved; a later browser is started with it and is already signed in.** A bot can then join a meeting as a signed-in account.

What "the small part" is has one definition, the `session-profile.v1` contract: the cookie and local-storage files of a Chromium profile, about 200 KB, with size limits. Nothing outside it is ever saved, uploaded, downloaded or written. Of that, a stored session carries no saved passwords, no autofill data and no tab state.

Who may write the store: the operator's sign-in (`make login`) uploads with a key that can write. A bot restores with a read-only key and never writes the store; what it has to write back it sends to meeting-api, which accepts only profile paths.

## The tree

```
remote-browser/
  README.md                       this file
  package.json  tsconfig.json
  src/
    index.ts                      the door
    types.ts                      AuthPlatform, LoginStatus
    login.ts                      provisionLogin, a person signs in over VNC and the session is saved
    provision-cli.ts              the command `make login` runs
    browser.ts                    launchPersistentBrowser, the one place a browser is launched on a profile
    args.ts                       the launch flags, and why some are left out
    sandbox.ts                    the browser's environment and sandbox
    navigation.ts                 where a signed-in browser may go
    validate.ts                   validateLoggedIn, is this browser signed in
    session/
      profile.ts                  what a session is: SESSION_PROFILE and the path test
      profile-files.ts            a session on disk: collect it, read it, write it, all checked against the profile
      preferences.ts              the Preferences file made safe: no old tabs reopened, no password manager
      real-dir.ts                 refuses a path that passes through a symlink
      s3-store.ts                 the durable copy in S3: restore (bot) and upload (operator sign-in)
      local-store.ts              the sign-in's backup copy in a local folder (provisionLogin's backupDir)
      profile-dir.ts              the live profile folder: one per browser, stale ones swept, locks cleared
      errors.ts                   SessionSyncError: which step failed, restore or save
      tests/                      the tests of session/
    session-profile.v1.schema.json  a verbatim copy of the contract's schema
    tests/                        the tests of the files above
```

## Reading order

`session/profile.ts` (what a session is) → `session/profile-files.ts` (how it is taken from and put into a folder) → `session/s3-store.ts` (where it is kept) → `login.ts` (how it gets there) → `browser.ts` (how it is used).

Inside `session/`, dependencies point at `profile.ts`: the stores know `profile-files`, which knows `profile`, `preferences` and `real-dir`. Nothing in `session/` knows Playwright.

## Failures

| What | How it shows |
|---|---|
| A restore cannot read the store, or the restored set has one bad entry | throws `SessionSyncError('session-restore')`; nothing is written. A bot must not join signed-out without saying so. |
| An upload fails | logged as a warning, returns 0. Closing a browser must never hang on an upload. |
| A profile file is a symlink, too large, or over the limits | skipped and logged; never read. |

## Verify

```bash
pnpm --filter @vexa/remote-browser build
pnpm --filter @vexa/remote-browser test
node scripts/check-isolation.js    # imports only what it declares
```
