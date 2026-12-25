- **Brain chart: no separate worker pod, and migrate takes its connection limits.** `worker.enabled` started a pod that could
  never run (the worker is a thread inside brain-api); the `worker` values and their template are gone. New
  `migrate.appConnLimit` and `migrate.dbConnLimit` (empty by default) reach the migrate Job, which sets them as the app role's
  and the database's connection limits; a value that is not a whole number from 1 to 9999 stops the render.
