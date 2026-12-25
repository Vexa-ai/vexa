# small

The smallest Base and Shell that Starter fits: five components, no words of their own beyond the page's. The installer's verbs are
tested on them, so a change to the open Base or Shell in `brain/packages` moves none of those tests, and `alone.py --page` shows
its page. They are never installed on a brain a person uses.

`shell/tests/read_cases.json` holds records and the readings expected of them: `shell/ui/read.js` and the installer's page reader
(`doubles/page_reader.py`) both answer it.
