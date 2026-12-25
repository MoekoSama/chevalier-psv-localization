# Project Instructions — chevalier-psv-localization (PCSG01281)

## Startup
- Read `AGENTS.md`, `README.md`, `MEMORY.md`, and `translations/STATUS_OVERVIEW.md` before making changes.
- Never commit copyrighted game files (`.pac`, `.bin`, `.self`, `.exg`, `.exp`, `.tbl`, `.hed`, `.dat`, `.trp`, `.sfo`, `.png`, `.jpg`, `.mp4`, `.ttf`), third-party translation archives, or `.env` / secrets.

## Translation Workflow
- Edit only `zh`, `translation_status`, and `review_status` inside `translations/{nsor,nsoa}/chunks/chunk_*.json` (never modify `id`, `jp`, `jp_sha256`, `controls`, or `locked` entries).
- Always run `python scripts/sync_translations.py validate --game all` and `python scripts/sync_translations.py status --game all` before committing.
- Preserve all control tokens (including `@-1r`, `@3r`, `@0r`, `@y0..@y11`, `@i\x1f`, `%s`, `%d`, `\n`) and slot byte limits (`max_bytes`).

## Local Rebuild & Verification
- Configure `CHEVALIER_GAME_ROOT` in local `.env` (copied from `.env.example`).
- Merge chunks via `scripts/sync_translations.py merge --strip-workflow-fields`, then rebuild via `scripts/rebuild_text.py` and verify via `scripts/verify_all_pipelines.py`.
