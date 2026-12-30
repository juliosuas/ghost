# Migration from 0.1.0 to 1.0.0

Ghost 1.0.0 keeps the 0.1.0 case store and the portable JSON case file. Upgrade the package, then run the same CLI commands. No dump and reload is required.

## Existing SQLite files open in place

Point 1.0.0 at the same database you used with 0.1.0. That is `<home>/data/ghost.db`, or the file named by `DATABASE_URL`. The first CLI case command, `ghost doctor`, or API request calls `open_store()`.

`SqliteStore.init()` opens that file in place. It creates missing tables, adds `scope` and `authorized_use` on `investigations` if those columns are absent, and records schema version 2. Existing rows stay readable by `ghost list`, `ghost show`, and `ghost export`.

If a legacy in-package `ghost/data/ghost.db` is still present, the destination file is missing, and `DATABASE_URL` is unset, Ghost copies that file with the SQLite backup API and leaves the original in place.

## JSON case files still import

`ghost import` still accepts 0.1.0 portable case files, including `examples/sample-username-case.json`. 1.0.0 also requires `completed_at`. Extra keys are still allowed. Re-importing the same id still needs `--replace`.

## Python callers

Code that imported `ghost.backend.db` should open a store instead:

```python
from ghost.backend.store import open_store

store = open_store()
case = store.get(case_id)
```

`ghost.core.config.DATA_DIR` and `INVESTIGATIONS_DIR` are gone. Read paths from `current_layout()`.

Collectors now implement `collect()` and return `CollectorResult`. The old `*Module.run()` entry points are removed.

## Importing ghost.core.config no longer creates the home directory

In 0.1.0, importing `ghost.core.config` created the home directory as a side effect. In 1.0.0 that import only loads environment values. Directories and the database open on first use.

## Malformed ghost import now fails cleanly

`ghost import` parses the file through `Case.from_mapping`. Invalid files exit with a clean error and write nothing.
