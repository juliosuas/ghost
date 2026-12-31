# Screenshots

Checked-in captures used by the README:

- `demo.gif` — animated terminal recording of Ghost 1.0.0 (`doctor` fail-closed, secure `doctor --json`, `import`, `list`, `show`, `export`) captured from a real local run against the synthetic `examples/sample-username-case.json` case
- `demo.cast` — asciinema v2 transcript of the same local run
- `doctor.svg` — `ghost doctor`
- `case-list.svg` — `ghost list`
- `case-show.svg` — `ghost show <id-prefix>`

Reproduce the demo locally without network calls or third-party targets:

```bash
bash examples/self-audit-demo.sh
```
