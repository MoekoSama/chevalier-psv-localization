# Project Memory — PCSG01281 (Savior of Sapphire Wings + Stranger of Sword City Revisited)

## 2026-12-25 — Initial Full Analysis, Text/Image/Font Pipelines

### Verified Target & 2-in-1 Layout
- Read-only source: `e:\PSV游戏\苍翼的骑士\PCSG01281\` and `e:\PSV游戏\苍翼的骑士\解密eboot\PCSG01281\`.
- Title ID: `PCSG01281`, Content ID: `JP0091-PCSG01281_00-EXPDRPG2019NSORV`, `APP_VER 01.10` (`VERSION 01.00`, SDK `03.570`).
- Reused/adapted verified Experience Inc. PSV codecs from `e:\Gemini\pcsg00398-xblood-inf\scripts\` (`exg_codec.py`, `rebuild_exg.py` copied directly; `chevalier_core.py`, `extract_all_text.py`, `rebuild_text.py`, `extract_all_images.py`, `exf1_font_tool.py`, `verify_all_pipelines.py` authored for PCSG01281's 2-in-1 structure).
- **2-in-1 bundle**:
  1. `nsor` (*Savior of Sapphire Wings* / `蒼き翼のシュバリエ`): `eboot.bin` (`2,818,040 B` decrypted), asset root `app0:nsor/`, trophy `NPWR18000_00`.
  2. `nsoa` (*Stranger of Sword City Revisited* / `新釈・剣の街の異邦人`): `nsoa.self` (`2,546,932 B` decrypted, launched by `eboot.bin`), asset root `app0:` root, trophy `NPWR10902_00`.

### Critical Format Findings & Pitfalls Avoided
1. **01.10 Loose-File Overrides**: Because this dump has `APP_VER 01.10` merged in, loose files override older entries inside `image.pac`:
   - `nsor`: `nsor/event_script.dat`, `nsor/table_tablepack.hed/.dat`, `nsor/tutorial.dat`, `nsor/graphic_ed_ep_111.exg`.
   - `nsoa`: `event_script.dat`, `table_tablepack.hed/.dat`, `graphic_pc_portrait.hed/.dat`.
   - When deploying translated/rebuilt files later, either replace these loose files or update both loose files and `image.pac` consistently.
2. **PSARC v1.4 & Substitution Tables**:
   - All 4 `.pac` archives (`nsor/image.pac` 460, `nsor/sound.pac` 188, `image.pac` 508, `sound.pac` 2,349) use PSARC v1.4 (`zlib`, `flags=1`, uppercase MD5, `0` bad digests).
   - Both `eboot.bin` (`0x20AB4C`/`0x20AC4C`) and `nsoa.self` (`0x1DE584`/`0x1DE684`) carry the exact same 256-byte Token-LZSS substitution table pair (`enc[0x00]=0x33`).
   - Three tablepack entries (`nsor/alchemy.dat`, `nsoa/pcvoice.dat`, `nsoa/soundTable.dat`) use uncompressed raw-header mode (`token_count == 0xFFFFFFFF`).
3. **Script Opcode & Tablepack Details**:
   - `nsor/event_script.dat` (881 blocks): record header `u16 opcode + u16 line_no + u32 payload_size`. Text ops: `121` (choice), `138/139` (speaker; pure `@y\d+` placeholders excluded from translation while preserved as speaker context), `140/141` (dialogue). Control tokens include negative-index tags like `@-1r` and `@y0..@y11`.
   - `nsoa/event_script.dat` (577 blocks): `op=81` stores 1 or 2 consecutive 4B-aligned NUL-terminated CP932 strings (male/default + female protagonist choices); `op=97` stores a 4B-aligned CP932 speaker string plus an optional trailing 4-byte `u32` ID/color (`1,600` with trailer, `623` without); `op=99/111..114` store dialogue/voice lines.
   - All 25 player-facing binary tables (`14` in `nsor`, `11` in `nsoa`) passed 100% byte-exact non-empty identity writeback. Internal dev tables (`nsor/flag.dat`, `table_bgm/se/voice.gpd` `DebugText`) are excluded from player text.
4. **EXGr Graphics (`2,910` total PNGs)**:
   - `nsor`: `1,442` PNGs (`731` loose EXG + `673` YPAC EXG + `3` loose PNG + `35` trophy).
   - `nsoa`: `1,410` PNGs (`554` loose EXG + `802` YPAC EXG + `4` loose PNG + `50` trophy).
   - Shared `sce_sys`: `58` native PNGs (`icon0`, `pic0`, LiveArea, 53 manual pages).
   - Zero `EFC` truncated containers and zero container tails; all 84 `fmt=0` BGRA frames no-op round-trip 100% byte-identical.
5. **EXF1 Fonts & Strictly Bijective TBLs**:
   - `nsor`: `fontdata01` (`30×30`, `hw=15`, `7,809` orig -> `11,189` rebuilt), `fontdata02` (`20×20`, `hw=10`, `7,809` -> `11,189`).
   - `nsoa`: `fontdata01` (`32×32`, `hw=22`, `7,788` orig -> `11,168` rebuilt; note original `fontdata01` omits 21 ASCII letters), `fontdata02` (`24×24`, `hw=17`, `7,809` -> `11,189`).
   - Both games achieve 100% GB2312 + Chinese punctuation (`6,790` chars) + original UTF-8 corpus (`1,299` nsor / `1,391` nsoa) coverage with `asymmetric_u2s_entries = 0` and `0x8140` preserved untouched.

### Pending / Not Yet Performed
- Translation of the frozen `75,444`-record JP-ZH JSON baseline (`nsor`: `50,789`, `nsoa`: `24,653`, `param.sfo`: `2`).
- Full PSARC/loose-override repack and live runtime verification on Vita3K or PS Vita hardware.

## 2026-12-25 — Independent offline audit and Sword City transfer boundaries

- See [audit review](analysis/audit/review.md) and [evidence](analysis/audit/). The previous "full" and "bijective" claims need qualification. The 75,444 baseline IDs reproduce, but include diagnostic and extract-only records. Full-width/ASCII UI candidates and incorrectly locked navigation, memory-save and ranking messages need review. The generated SJIS tables preserve 379 noncanonical aliases per game.
- PCSG00878 01.20 and bundled nsoa 01.10 have identical hashes for 18 selected root resources and the trophy archive. Executable offsets differ. All 10 loose overrides differ from the PAC entries. The loose portrait archive adds 37 frames. Loader precedence is still unverified in game.
- The supplied Switch 1.0.1 project has translations only in the five by_module TSVs. The aggregate JSON and TSV are blank in zh. Of 24,653 nsoa rows, 24,287 have candidates and 24,280 passed temporary write/readback. No translations were installed. The 373 outstanding rows, including trophies, are in analysis/audit/pending.tsv. Preserve the 14 item controls (40 69 1F), extend the font for U+5570 and U+5463 or rephrase, and protect translated per-source files before re-extraction.
- All 2,910 effective static images passed independent pixel checks and 2,316 EXGr containers passed byte-exact unchanged rebuild. Switch artwork requires adaptation. Full palettes can silently alter new colors. No console or emulator validation was performed.

- [Main-agent audit handoff](analysis/audit/PCSG01281-Main-Agent-Handoff.md) includes all 373 pending rows. Review the union of exceptions.tsv and kana.tsv by PSV ID (3,161 positions). Six kana cases fall outside the original 3,155 flags, including the mixed-language E116 line. These review flags do not change offline write counts.

## 2026-12-25 — Audit Remediation (R01–R07), Baseline Re-export & Expanded Regression

All confirmed engineering defects from `analysis/audit/PCSG01281-Main-Agent-Handoff.md` were verified against source code, remediated, and validated via the expanded `scripts/verify_all_pipelines.py` suite (see `analysis/roundtrip_verification.json`). Audit archive files under `analysis/audit/` were preserved untouched.

### Decisions & Remediations
1. **R01 (Accepted & Fixed)**: `extract_all_text.py` now pre-scans ALL output JSONs (`all_text_zh_jp.json`, per-game masters, `shared_param_sfo.json`, and every `*_by_source/*.json`) before any write and aborts on non-empty `zh` OR unreadable/corrupted JSON unless `--force` is passed. `extract_all_images.py` now refuses to overwrite existing PNGs without `--force`.
2. **R02 (Accepted & Fixed)**: Added `@[A-Za-z][\x01-\x1f]` to `CONTROL_RE`, capturing all 14 three-byte `@i\x1f` (`40 69 1F`) item markers in `nsoa` (confirmed 0 other low-control-byte tokens across all 75,444 records) and rejecting drop/mutate/duplicate/reorder mutations.
3. **R03 & R04 (Accepted & Fixed)**: `rebuild_text.py` now rejects wrong-game JSONs unless `--allow-mixed-game`, supports `--expect-min-replaced`, builds and validates all targets in memory first, stages to a sibling temp directory with structural readback (`build_manifest.json` + custom-SJIS-safe `parse_page_container`), and promotes atomically (0 partial files left on failure).
4. **R05 (Accepted & Fixed)**: `exg_codec.py` & `rebuild_exg.py` now raise `ValueError` by default when an indexed `fmt=7` frame has 0 free palette slots for new colors (preventing silent distortion on 256/256 palettes like `graphic_comtex_comtex.exg`), adding explicit opt-in `--allow-nearest-locked` and `--max-edit-diff` plus edited-region max/alpha/MAE reporting.
5. **R06 (Accepted & Fixed)**: Extended `exf1_font_tool.py` with `"啰"` (`U+5570`) and `"呣"` (`U+5463`) -> `6,792` target chars (`3,403` CP932 + `3,380` free + `9` reclaimed unused IBM slots) across all 4 fonts (`nsor` & `nsoa`). Replaced over-claimed "strict bijection" wording with explicit dual metrics: `u2s_asymmetric_entries = 0` and `s2u_compat_aliases = 377`.
6. **R07 (Partially Accepted — Scoped Fix)**: Tightened `DEBUG_HINTS` to unlock the 4 player-facing messages (`nsor` `0x202778`/`0x203124`, `nsoa` `0x1D8A08`/`0x1D9CBC`) while keeping all 27 real build paths/internal diagnostics and 18 `eng_name` fields locked (`45` total locked, each annotated with `meta.lock_reason`). Intentionally did NOT bulk-import the 1,800+ ASCII/non-Japanese heuristic executable candidates into main translation JSON to prevent symbol corruption; the 7 short UI labels (`LV??`, `PlayTime`, `BONUS POINT`, `Main Hand`, `Off Hand`, `BGM`, `SE`) stay in the review queue for visual/runtime judgment.
7. **Re-export Decisions**:
   - **Text JSON**: Re-exported (`--force`) to update `@i\x1f` controls, unlock the 4 player messages, and record `lock_reason`; all `75,444` IDs and `jp` texts remain 100% unchanged and `zh` stays empty (no unapproved Switch text imported).
   - **Images (2,910 PNGs)**: NOT re-exported — independent pixel audit (`analysis/audit/pixels/summary.json`) already proved 0 pixel diffs across all 2,910 PNGs and 100% byte-exact round-trip across all 2,316 EXGr containers.
   - **Fonts & TBLs**: Rebuilt for both `nsor` and `nsoa` (`6,792` chars incl. `啰`/`呣`, `u2s_asymmetric=0`, `s2u_compat_aliases=377`); visually verified updated preview banners.
8. **R08 / Remaining Scope**: 01.10 loose-override runtime precedence, Switch `nsoa` translation import & 3,161-row union review, Switch 15-image adaptation, and live Vita3K / PS Vita verification remain pending.
