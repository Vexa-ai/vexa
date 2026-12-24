# The first real flow (slice d of the working version, 20 Nov 2026)

A mocked person signs in, takes the default setup by one press, creates a node and shares it with a second person; the second sees it, a third does not. Automated over HTTP by `core/tests/api/records/test_flow.py` (same calls the panel makes).

## Reach the stand from the Mac

    ssh -fNL 18640:127.0.0.1:18640 the build host
    open http://localhost:18640/

The stand is brought up on a build host, from a checkout of this repository with `core/api/stand-up.sh db`, `api`, `seed` (see `core/api/README.md`). The Postgres container dies by itself after 6 hours.

## The panel since 20 Nov 17:2xZ

The frame now has the real panel's shape: a sidebar from the brain (Home, New meeting, Research, People, Calls, Emails, Companies, pins, Blockers, Shared by you), a top bar (back, forward, pin, copy link, share) and the page area. "Take the starter setup" and "New note" are buttons on the top bar's right; "Share" is the top bar's share icon; "Open by id" is the URL `/#/node/<id>`. The steps below hold with those names; `flow_test.py` did not change (19/19).

## The clicks

Each person lives in one browser tab (the token is in that tab's sessionStorage), so a second tab, or a second browser profile, is a second person.

**Tab 1, the first person**
1. Open `http://localhost:18640/`. The panel shows "Sign in as" (dev stand only: the mock picker; identity's sign-in is a separate module).
2. Type a name under "Or a new person" (for example `Dee`) and press **Come in**. The panel gets a token from the stand-in signer and the person creates their own node, with the id identity gave them.
3. Press **Take the starter setup**. One press: a home group (sees itself, the person a member) and a copy of the operator's starter setup at its version, with its origin, seen by the home group. The "Start" box goes away; "My space" lists Person, Group, Setup.
4. Under "New note" type a title and text, press **Create**. The note opens on the right, drawn by the Document template in a sandboxed frame ("Shared with: change · <you>").
5. In the select above the page pick **Ben**, press **Share (see)**. "shared" shows; the page's "Shared with" now lists Ben's `see`. Copy the node id from the page heading.

**Tab 2, the second person**
6. Open a new tab at `http://localhost:18640/`, press **Ben**.
7. Paste the node id under "Open by id", press **Open**: the note is drawn. No share box (Ben may see, not change). It is also in Ben's "My space".

**Tab 2 again, the third person**
8. Press **Sign out**, press **Cy**, paste the same id, press **Open**: "Not found", the same as for an id that does not exist.

## Checked on 20 Nov 2026 (the build host, brain-api v1 on 127.0.0.1:18640, core-company + seed)

- `flow_test.py`: 19/19.
- The clicks above in the desktop app's built-in browser through the tunnel: Dee came in, took the starter setup, created "Dee's plan", shared with Ben; Ben (second tab) opened it by id, drawn by the Document template, no share box; Cy got "Not found". From the frame, reading the page iframe's storage throws `SecurityError` (the page runs in an opaque origin).
