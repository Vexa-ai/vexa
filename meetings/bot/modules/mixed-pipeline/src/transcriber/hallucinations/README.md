# hallucinations

Text that speech-to-text is known to invent on the mixed lane. `../hallucination-gate.ts` reads every `*.txt` here, and the build copies the folder into `dist/`.

`mixed.txt` holds one phrase per line. A line that starts with `#` is a comment, one that starts with `re:` is a pattern.

The list is a strict subset of the Google Meet lane's (`gmeet-pipeline/src/hallucinations/`): only what nobody says in a meeting, such as subtitle credits and video outros. This lane carries everyone's speech once, so dropping an ordinary "Thank you." would delete it. `../tests/hallucinations-are-subset.test.ts` holds that: add a phrase there first, then here.
