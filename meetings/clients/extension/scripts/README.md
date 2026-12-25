# extension/scripts

[`check-isolation.js`](check-isolation.js) — the brick's `gate:isolation` (P2) check.
`@vexa/extension` source-bundles sibling capture bricks via `build.mjs`'s esbuild `alias`
map, so the check allows every import that is intra-package, a builtin, a declared dep, or
a `@vexa/*` specifier explicitly wired in `build.mjs` — and flags an undeclared dep or an
import of an **unwired** brick (which would silently fail to bundle).

[`dev-version.mjs`](dev-version.mjs) — the manifest version `build.mjs` stamps on each build, every part a
number Chrome accepts; [`dev-version.test.mjs`](dev-version.test.mjs) holds it at every hour.

[`check-preset-labels.mjs`](check-preset-labels.mjs) — each deployment preset's label in the side panel names the
port it connects to, and the custom-port preset claims no deployment it does not reach.
