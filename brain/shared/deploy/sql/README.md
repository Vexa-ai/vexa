# Bookkeeping SQL

The migrate tool's own record of the steps it applied, kept apart from the core schema (`bookkeeping.sql`), and how it
takes the locks a step names in its header, all or none (`step-locks.sql`).

On a fresh install migrate also makes the worker's three collections where they are missing, as the operator, and gives the worker's
identity change on them (`worker-collections.sql`); a second run writes nothing.
