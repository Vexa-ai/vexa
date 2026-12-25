# Tests of the page

| File | What it proves |
|---|---|
| `read_cases.json` | the cases: a record, what a View asks of it, and the answer |
| `read_test.mjs` | `ui/read.js` answers them: `node --test read_test.mjs` |
| `test_same_reading.py` | the installer's page reader answers them the same way |
| `test_page_is_data.py` | the page has no way to run a record's text, and loads nothing from another site |

None of them needs a brain. The Python ones run on their own: `python3 test_page_is_data.py`.
