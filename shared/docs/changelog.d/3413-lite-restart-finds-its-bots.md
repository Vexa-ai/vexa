- **Lite: a runtime that restarts alone still finds the bots it started.** On the process backend, a restart of
  the runtime process lost its records of the running bots, so it could no longer report, watch or stop them, and
  a bot that died later left its meeting open until a sweep caught it. Each bot now has a small record beside its
  log (its process id and user, when that process started, and its launch settings, never its environment); a
  runtime that does not run as root keeps them only in a log folder that it owns and nobody else can write. A restarted
  runtime reads them: it reports those bots, sees them end (as `failed`, since their exit code cannot be read) and
  stops them with their whole process group.
