# Shell

The page of a brain, in plain files with no framework and no build step.

| File | Its one concern |
| --- | --- |
| `package.py` | the five components a page may use |
| `ui/host.html` | the document |
| `ui/shell.js` | sign-in, sidebar, lists and record pages |
| `ui/read.js` | what a view's read answers for one record |
| `ui/shell.css` | how it looks, light and dark, wide and narrow |
| `ui/icons/` | the sidebar's icons, one path-only SVG each; `default.svg` must stay |

**What a package gives it.** An `Entry` puts a list in the sidebar. A `View` draws a record from `frame`, `section`, `kv`,
`thread` and `refs`. A kind with no view is shown as a table of its fields.

**What it may not do.** The page asks the brain as the person signed in, so the brain decides what is seen. It follows only
the installed packages and types the brain marks as its operator's. What a record holds is put on the page as text, and becomes
a link only when it is an `https` address or one on the same site.

**Addresses.** `/panel`, `/panel/list/<Kind>` and `/panel/record/<id>`. The brain serves the page at every address under
`/panel`, so each can be reloaded and shared.
