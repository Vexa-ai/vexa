# Stand-in for the native addon

`stand-in-sdk.cjs` answers the calls the worker makes on the compiled wrapper, so `../bot.test.mjs` can
run the bot entry as a process with no SDK, meeting or credentials. It links and contains nothing of
Zoom's. Files in a directory of the test's choosing drive it (waiting room, admit, refuse, end), and it
writes there what it was given. How it behaves is an assumption about the SDK, not evidence of it.
