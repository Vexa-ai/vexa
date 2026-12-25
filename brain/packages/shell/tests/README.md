# shell/tests

Every `*_test.js` here runs alone with `node`, and every `*_test.py` with `python3`, from the top of the repository; the
lines below name some of them and what each shows. The ones that draw in a browser (boardfit, createdialog, listpage,
peoplefit, phone, render, settingspage, tablepage) need Playwright's headless Chromium (PLAYWRIGHT_BROWSERS_PATH, or its
cache folder); without it each says it did not run and fails.

    node brain/packages/shell/tests/ui_test.js        the sidebar and the substrate filter, against plain records
    node brain/packages/shell/tests/compose_test.js   checking and drawing pages: Sample's and People's, every component
    node brain/packages/shell/tests/checked_test.js   a statement's one test (same, exists, not_ended, as_written) and its keyed checked write
    node brain/packages/shell/tests/refbutton_test.js  the one ref press: files the job (words ref_tool, ref_tool_list), copies a line with its id (else which tool to call), a dark pill that fades after ~5 s
    node brain/packages/shell/tests/copyfallback_test.js  the one copy helper: clipboard, else execCommand from a hidden textarea, else the text shown selected in the pill
    node brain/packages/shell/tests/platforms_test.js the meeting services from the one installed platforms table: each host, none else; no table, no list
    node brain/packages/shell/tests/phone_test.js     every page fits a 375 px phone (headless Chromium)
    node brain/packages/shell/tests/peoplefit_test.js  People in an 860 px card: fits, near-empty columns dropped, times one line
    node brain/packages/shell/tests/recordpages_test.js  the whole page of a Person and of a Company, as People ships them: head, facts, each section, the aside, and an empty record
    node brain/packages/shell/tests/listpage_test.js  a list page: one card, tabs with counts, New view, avatars, Copy ref, the phone layout (headless Chromium)
    node brain/packages/shell/tests/rulepress_test.js  the press that keeps or drops a proposed rule
    node brain/packages/shell/tests/braces_toast_fold_test.js  shell.css closes every brace, the toast and a card's pill have a class each, the Settings fold stays closed on other pages
    node brain/packages/shell/tests/boardfit_test.js  a board at 1280 and 390: tabs one row, empty stages small, compact cards
    node brain/packages/shell/tests/viewwords_test.js the reader's ViewWords: one merge order, only words taken, Layer's four shapes
    node brain/packages/shell/tests/live_test.js      a list's live rows keep to view.live.within: past it, “No word since”, out of the strip
    node brain/packages/shell/tests/viewdue_test.js   an Entry's view.as (due, money) and view.group "due" reach its list's table; load.py refuses a bad view.as
    node brain/packages/shell/tests/foot_test.js      an Entry's view.foot: a quiet line under its list, dated by its rows' latest day; load.py refuses a bad foot
    node brain/packages/shell/tests/stagelabel_test.js  a list's stage tabs say the view's own words for its stages
    node brain/packages/shell/tests/boardowner_test.js  a board's owner tabs by the owing record's id (list_view.board.owner)
    node brain/packages/shell/tests/unpin_test.js       a pinned page's cross in the sidebar unpins it
    node brain/packages/shell/tests/named_test.js     brain.named: q finds per name at once, the exact find only for the rest
    node brain/packages/shell/tests/sources_test.js   view.reads (each source's last read, rows, ok / failed / late) and view.summary (a count a stage, stuck apart), from run facts
    python3 brain/packages/shell/tests/layers_test.py  one framework: each layer declares nothing a lower one has; no fact kind in the Shell
    node brain/packages/shell/tests/badge_test.js     a source's badge and the source list, and the rules of shell.css that draw them
    node brain/packages/shell/tests/tooldoor_test.js  a declared tool pressed on a page: one POST to /v1/tool, and what comes back
