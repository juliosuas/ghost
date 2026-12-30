# Migrate from 0.1.0 to 1.0.0

Ghost 1.0.0 keeps the 0.1.0 product. Existing case files stay usable.

## SQLite

Open the same `ghost.db`. Schema version remains 2. If an older file lacks `scope` or `authorized_use`, Ghost adds those columns on open. No manual dump is required.

## JSON case files

`ghost import` still accepts 0.1.0 export files and `examples/sample-username-case.json`. A malformed file now exits 1 with a clean error. Nothing is imported.

## Storage startup

Importing `ghost.core.config` no longer creates `GHOST_HOME`. Run a CLI command, start the API, or run `ghost doctor` to create the home directory.

## Commands

CLI command names are unchanged: `investigate`, `interactive`, `doctor`, `list`, `show`, `export`, `import`, `ingest`, `delete`.

## Rollback

Install 0.1.0 again. The SQLite file remains readable because 1.0.0 does not bump the schema version.
