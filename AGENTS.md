# Music Service development

- Keep HTTP handlers, SQLite queries, upload storage, publication snapshots and browser timing logic separate.
- Run `uv run --locked python -m unittest discover -s tests -v` and `npm test` before committing.
- Preserve the split between private and public apps. The public container receives only /published, never /data or admin credentials.
- Treat DB files, audio, backups and secrets as runtime data; never commit them.
- Use backwards-compatible migrations, a single SQLite writer and explicit db-node placement.
