# Checks

- `check`: the one command. It runs the gates and unit tests, then every test of `core/tests` on a throwaway Postgres, then starts the image.
- `nightly`: every line that has a check, with one scoreboard.
- [`gates/`](gates/): the checks that need no database.
- [`seals/`](seals/): the recorded state they compare with.
- `quality.txt`: the pinned tools of the quality gate.
