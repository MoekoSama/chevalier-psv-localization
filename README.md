# PCSG01281 — Savior of Sapphire Wings & Stranger of Sword City Revisited Localization Workspace

Clean Git localization workspace (pure Python toolchain, technical analysis, charmap specs, and 500-entry status-tagged JP-ZH text chunks) for **PCSG01281** (`APP_VER 01.10`, PlayStation Vita, Experience Inc.), covering both bundled titles cleanly separated:

1. **`nsor`** — *Savior of Sapphire Wings* (`蒼き翼のシュバリエ`, `eboot.bin` + `nsor/` + `NPWR18000_00`) — **50,789** records (`102` chunks)
2. **`nsoa`** — *Stranger of Sword City Revisited* (`新釈・剣の街の異邦人`, `nsoa.self` + root `/` + `NPWR10902_00`) — **24,653** records (`50` chunks)
3. **`shared`** — `sce_sys/param.sfo` (`TITLE` / `STITLE`) — **2** records

> **Copyright & Hygiene**: This repository contains **zero** copyrighted game archives, executables, fonts, media/images, third-party translations, or secrets. Point `.env` to your own local read-only game dump to extract images, rebuild fonts, or repack text assets.

## Translation & Review Status

See [`translations/STATUS_OVERVIEW.md`](translations/STATUS_OVERVIEW.md) for full details. Every record carries explicit `translation_status` (`pending_translation` / `translated` / `locked`), `review_status` (`pending_translation` / `needs_review` / `approved` / `not_applicable`), and `review_flags`:

| Game | Total Records | Pending Translation | Flagged `needs_review` | Locked (`lock_reason`) | Chunk Dir |
| --- | ---: | ---: | ---: | ---: | --- |
| `nsor` (`蒼き翼のシュバリエ`) | 50,789 | 50,770 | 72 | 19 | `translations/nsor/chunks/` |
| `nsoa` (`新釈・剣の街の異邦人`) | 24,653 | 24,627 | 3,135 | 26 | `translations/nsoa/chunks/` |
| `shared` (`param.sfo`) | 2 | 2 | 2 | 0 | `translations/shared/param_sfo.json` |
| **Total** | **75,444** | **75,399** | **3,209** | **45** | **152 chunks (max 427 KB)** |

## Repository Structure

- `scripts/` — Pure Python 3.12 (`Pillow`, `numpy`) bidirectional toolchain:
  - `chevalier_core.py` — PSARC v1.4, 01.10 loose-override `GameAssetStore`, YPAC v1/v2, Token-LZSS + `0xFFFFFFFF` raw-header, page-table container, `.env` loader.
  - `extract_all_text.py` & `rebuild_text.py` — Full pre-write overwrite protection, `@i\x1f` item-variable control enforcement, wrong-game rejection, and atomic staged rebuild with `build_manifest.json`.
  - `exg_codec.py`, `extract_all_images.py`, `rebuild_exg.py` — Bidirectional `EXGr` (`fmt=0` BGRA32 & `fmt=7` 8-bit BMP+Alpha) with strict full-palette guard.
  - `exf1_font_tool.py` — Dual-layer `EXF1` + `table_sjis2uni.tbl`/`table_uni2sjis.tbl` builder (`6,792` chars incl. GB2312 + punct + `啰`/`呣`, `u2s_asymmetric = 0`, `s2u_compat_aliases = 377`).
  - `sync_translations.py` — 500-entry chunk splitter, review-flag tagger, validator, status reporter, and lossless merger.
  - `verify_all_pipelines.py` — Automated end-to-end & R01–R07 regression suite (`ALL_PASS`).
- `translations/` — Status-tagged 500-entry chunks (`nsor/`, `nsoa/`, `shared/`), `charmap_spec.json`, and `STATUS_OVERVIEW.md`.
- `analysis/` — Technical report (`game_analysis_report.md`), verification JSONs, and clean audit metadata (`audit_summary/`).

## Quick Start

```powershell
# 1. Configure local read-only game path (never commit .env)
Copy-Item .env.example .env

# 2. Check translation & review status across chunks
python scripts/sync_translations.py status --game all
python scripts/sync_translations.py validate --game all

# 3. Merge chunks back into local master JSON for binary rebuild
python scripts/sync_translations.py merge --game nsor --out outputs/text_json/nsor_all_text_zh_jp.json --strip-workflow-fields
python scripts/sync_translations.py merge --game nsoa --out outputs/text_json/nsoa_all_text_zh_jp.json --strip-workflow-fields

# 4. Run full offline verification suite (requires local game dump configured in .env)
python scripts/verify_all_pipelines.py
```

## Validation Scope

- **Offline Static & Round-Trip**: 100% PASS across PSARC v1.4, YPAC v2, Token-LZSS, all 25 binary tables, both `event_script.dat` formats, both tutorials, both decrypted executables, R01–R07 regressions on both games, 2,910-image independent pixel audit, and 6,792-char `EXF1` + TBL builds.
- **Runtime (Vita3K / PS Vita hardware)**: Not yet verified in a live emulator or console session.
