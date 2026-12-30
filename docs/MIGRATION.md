# Migration from 0.1.0 to 1.0.0

Ghost 1.0.0 keeps the 0.1.0 case store and the portable JSON case file. Upgrade the package, then run the same CLI commands. No dump and reload is required.

## Existing SQLite files open in place

Point 1.0.0 at the same database you used with 0.1.0. That is `<home>/data/ghost.db`, or the file named by `DATABASE_URL`. The first CLI case command, `ghost doctor`, or API start calls `init_db()`.

`init_db()` opens that file in place. It creates missing tables, adds `scope` and `authorized_use` on `investigations` if those columns are absent, and records schema version 2. Existing rows stay readable by `ghost list`, `ghost show`, and `ghost export`.

If a legacy in-package `ghost/data/ghost.db` is still present, the destination file is missing, and `DATABASE_URL` is unset, Ghost copies that file with the SQLite backup API and leaves the original in place. Reports that remain under the package `investigations/` directory are not copied. `ghost doctor` warns when those files exist.

## JSON case files still import

`ghost import` still accepts 0.1.0 portable case files, including `examples/sample-username-case.json`. 1.0.0 also requires `completed_at`. Extra keys are still allowed. Re-importing the same id still needs `--replace`.

`ghost export` writes the stored case fields, findings, and the entities and relationships loaded from SQLite. Correlations and AI analysis are not stored in SQLite, so a round-trip export omits them.

## Importing ghost.core.config no longer creates the home directory

In 0.1.0, importing `ghost.core.config` created `GHOST_HOME` (or the platformdirs home) as a side effect. In 1.0.0 that import only loads environment values. Directories, the database file, and the legacy copy happen on first use: a CLI command, API startup, `ghost doctor`, or an explicit `ensure_storage()` call.

Scripts that imported config and then assumed the home directory already existed should call `ensure_storage()` or run a CLI command that opens storage.

## Malformed ghost import now fails cleanly

`ghost import` now parses the file through `Case.from_mapping`. Invalid UTF-8 and invalid JSON exit with a Click error and no traceback. A JSON array, missing required keys, wrong field types, and unsafe case ids also fail cleanly; those mapping errors include `Nothing was imported.` SQLite is left unchanged.

Valid files still import. After a failed import, `ghost list` shows the same cases as before the command.
