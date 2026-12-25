"""Full text extraction for PCSG01281 (APP_VER 01.10) into structured JP-ZH bilingual JSON files.

Covers both bundled games strictly separated under `outputs/text_json/` plus a combined index:
1. `nsor` — Savior of Sapphire Wings (蒼き翼のシュバリエ):
   - nsor/event_script.dat (1.10 loose override, 881 blocks, opcodes 121/138/139/140/141)
   - nsor/table_tablepack.hed/.dat (1.10 loose override, 14 player-facing tables; excludes dev flag.dat)
   - nsor/tutorial.dat (1.10 loose override, 52 pages)
   - decrypted eboot.bin (.rodata UTF-8 strings; conservative max_bytes = orig UTF-8 length)
   - sce_sys/trophy/NPWR18000_00/TROPHY.TRP -> TROP.SFM (extract-only)
2. `nsoa` — Stranger of Sword City Revisited (新釈・剣の街の異邦人):
   - event_script.dat (1.10 loose override, 577 blocks, opcodes 81[1-2 parts]/97[+opt u32]/99/111..114)
   - table_tablepack.hed/.dat (1.10 loose override, 11 player-facing tables)
   - image.pac -> help_tutorial.dat (81 pages)
   - decrypted nsoa.self (.rodata UTF-8 strings; conservative max_bytes = orig UTF-8 length)
   - sce_sys/trophy/NPWR10902_00/TROPHY.TRP -> TROP.SFM (extract-only)
3. `shared` — sce_sys/param.sfo (TITLE / STITLE, extract-only)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from chevalier_core import (
    PARAM_SFO_PATH,
    PROFILES,
    PROJECT_ROOT,
    GameAssetStore,
    GameProfile,
    decode_token,
    get_substitution_tables,
    parse_page_container,
    parse_param_sfo,
    parse_trophy_trp,
    parse_ypac,
)

OUT_JSON_DIR = PROJECT_ROOT / "outputs" / "text_json"
ANALYSIS_DIR = PROJECT_ROOT / "analysis"

# Longest-first control token matcher covering all audited Experience engine controls:
# - @%dr / @%d (dynamic color/style prefix)
# - @i\x1f (3-byte item variable marker, bytes 40 69 1F) and any @[A-Za-z][\x01-\x1f] control
# - @-1r / @3r / @0r / @1c (fixed/reset style/color tags, including negative indices like @-1r)
# - @r0 / @r (reset/register tags)
# - @y0..@y99 / @y / @n (party/character/number substitution tokens)
# - %3r (percent-prefixed style tags)
# - standard printf placeholders (%s, %d, %02d, %+d, %%, etc.)
# - literal \n / \r / \t and actual newline/tab characters
CONTROL_RE = re.compile(
    r"@%[0-9.\-+]*[sdxXfuc][a-z]?"
    r"|@[A-Za-z][\x01-\x1f]"
    r"|@-?[0-9]+[a-z]"
    r"|@r[0-9]?"
    r"|@[yn][0-9]*"
    r"|%[0-9]+r"
    r"|%(?:[0-9.\-+]*[sdxXfuc]|%)"
    r"|\\n|\n|\r|\t"
)

PURE_PLACEHOLDER_SPEAKER_RE = re.compile(r"^@[yn][0-9]*$")

# Verified player-facing table schemas: table_name -> (stride, [(field_name, offset, capacity_incl_nul)])
NSOR_TABLEPACK_SCHEMAS: Dict[str, Tuple[int, List[Tuple[str, int, int]]]] = {
    "board.dat": (682, [
        ("title", 34, 38),
        ("desc", 72, 610),
    ]),
    "chrprof.dat": (768, [
        (f"line_{k:02d}", 6 + k * 48, 42) for k in range(16)
    ]),
    "chrtbl.dat": (90, [
        ("surname", 40, 38),
        ("given_name", 78, 12),
    ]),
    "class.dat": (469, [
        ("name", 87, 26),
        ("eng_name", 113, 14),
        ("abbr", 127, 4),
        ("desc", 131, 338),
    ]),
    "enemy.dat": (3088, [
        ("name", 168, 28),
        ("unid_name", 196, 22),
    ] + [(f"skill_{k:02d}", 218 + k * 82, 82) for k in range(35)]),
    "exboard.dat": (668, [
        ("title", 20, 38),
        ("desc", 58, 610),
    ]),
    "floor.dat": (280, [
        ("floor_name", 140, 42),
        ("terrain1", 182, 18),
        ("terrain2", 200, 18),
        ("trap1", 218, 18),
        ("trap2", 236, 18),
        ("area_name", 254, 26),
    ]),
    "item.dat": (596, [
        ("name", 149, 38),
        ("unid_name", 187, 22),
        ("desc", 209, 387),
    ]),
    "partyskill.dat": (130, [
        ("name", 10, 22),
        ("desc", 32, 98),
    ]),
    "race.dat": (126, [
        ("desc", 14, 66),
        ("name", 80, 26),
        ("abbr", 106, 4),
        ("eng_name", 110, 16),
    ]),
    "skill.dat": (128, [
        ("name", 8, 22),
        ("desc", 30, 98),
    ]),
    "spell.dat": (232, [
        ("name", 48, 21),
        ("desc", 69, 163),
    ]),
    "towndefault.dat": (38, [
        ("name", 8, 18),
    ]),
    "trappoint.dat": (140, [
        ("desc", 68, 72),
    ]),
}

NSOA_TABLEPACK_SCHEMAS: Dict[str, Tuple[int, List[Tuple[str, int, int]]]] = {
    "board.dat": (386, [
        ("title", 24, 26),
        ("desc", 50, 336),
    ]),
    "class.dat": (572, [
        ("name", 0, 26),
        ("abbr", 26, 7),
        ("desc", 33, 339),
    ] + [(f"trait_{k}", 374 + k * 28, 26) for k in range(6)]),
    "enemy.dat": (3256, [
        ("name", 202, 27),
        ("unid_name", 229, 27),
    ] + [(f"skill_{k:02d}", 256 + k * 81, 81) for k in range(37)]),
    "floor.dat": (544, [
        ("floor_name", 394, 42),
        ("area_name1", 436, 26),
        ("area_name2", 462, 26),
        ("terrain1", 488, 18),
        ("terrain2", 506, 18),
        ("terrain3", 524, 20),
    ]),
    "item.dat": (248, [
        ("name", 0, 26),
        ("unid_name", 26, 26),
        ("desc", 52, 110),
    ]),
    "preset.dat": (96, [
        ("full_name", 40, 38),
        ("short_name", 78, 18),
    ]),
    "pskill.dat": (292, [
        ("name", 0, 26),
        ("desc1", 26, 130),
        ("desc2", 156, 130),
    ]),
    "race.dat": (172, [
        ("name", 0, 26),
        ("abbr", 26, 4),
        ("desc", 30, 130),
    ]),
    "skill.dat": (174, [
        ("name", 0, 26),
        ("desc", 26, 131),
    ]),
    "skillTree.dat": (168, [
        ("name", 12, 26),
        ("desc", 38, 130),
    ]),
    "spell.dat": (240, [
        ("name", 54, 25),
        ("desc", 79, 161),
    ]),
}

SCHEMAS_BY_GAME = {
    "nsor": NSOR_TABLEPACK_SCHEMAS,
    "nsoa": NSOA_TABLEPACK_SCHEMAS,
}

NSOR_SCRIPT_OPCODES = {
    121: "choice",
    138: "speaker",
    139: "speaker_alt",
    140: "dialogue",
    141: "dialogue_special",
}

NSOA_SCRIPT_OPCODES = {
    81: "choice",
    97: "speaker",
    99: "dialogue",
    111: "voice_line1",
    112: "voice_line2",
    113: "voice_line3",
    114: "voice_line4",
}

EBOOT_SCAN_RANGES = {
    "nsor": (0x1EE000, 0x20C000),
    "nsoa": (0x1BB000, 0x209000),
}

SOURCE_PATH_HINTS = ("E:\\works\\", ".cpp", ".hpp")

INTERNAL_DIAGNOSTIC_HINTS = (
    "fileSeek", "Debug", "DEBUG", "ASSERT",
    "Error:", "ERROR", "WARNING", "メモリの確保", "メモリ不足", "デバッグ",
    "読み込み失敗", "初期化失敗", "ファイルが", "スタック", "未実装",
    "オーバーフロー", "テクスチャ", "バッファ", "間違ってます", "設定されてない",
)


def classify_eboot_lock(text: str) -> Optional[str]:
    """Return explicit lock_reason for build paths / internal diagnostics, or None for player-facing UI."""
    if any(h in text for h in SOURCE_PATH_HINTS):
        return "source_path"
    if any(h in text for h in INTERNAL_DIAGNOSTIC_HINTS):
        return "internal_diagnostic"
    return None


def extract_controls(text: str) -> List[str]:
    return CONTROL_RE.findall(text)


def extract_non_newline_controls(text: str) -> List[str]:
    return [tok for tok in CONTROL_RE.findall(text) if tok not in ("\n", "\r", "\t")]


def make_record(
    rec_id: str,
    game: str,
    source_file: str,
    category: str,
    jp: str,
    encoding: str,
    max_bytes: Optional[int],
    meta: Dict[str, Any],
    speaker: str = "",
    locked: bool = False,
    rebuild_supported: bool = True,
) -> Dict[str, Any]:
    return {
        "id": rec_id,
        "game": game,
        "source_file": source_file,
        "category": category,
        "jp": jp,
        "zh": "",
        "speaker": speaker,
        "encoding": encoding,
        "max_bytes": max_bytes,
        "locked": locked,
        "rebuild_supported": rebuild_supported,
        "controls": extract_controls(jp),
        "jp_sha256": hashlib.sha256(jp.encode("utf-8")).hexdigest()[:16],
        "meta": meta,
    }


def extract_nsor_event_script(raw: bytes, dec_table: bytes) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    pos = 0
    script_idx = 0
    while pos < len(raw):
        tag, csz = struct.unpack_from("<II", raw, pos)
        dec = decode_token(raw[pos + 8:pos + 8 + csz], dec_table)
        pos = (pos + 8 + csz + 3) & ~3

        rpos = 0
        rec_idx = 0
        cur_speaker = ""
        while rpos < len(dec):
            w0, rsz = struct.unpack_from("<II", dec, rpos)
            op = w0 & 0xFFFF
            line_no = w0 >> 16
            body = dec[rpos + 8:rpos + 8 + rsz]
            rpos += 8 + rsz

            if op in NSOR_SCRIPT_OPCODES:
                nul = body.find(b"\x00")
                raw_s = body if nul == -1 else body[:nul]
                text = raw_s.decode("cp932")
                if op in (138, 139):
                    cur_speaker = text
                    if not text.strip() or PURE_PLACEHOLDER_SPEAKER_RE.match(text):
                        rec_idx += 1
                        continue
                else:
                    if not text.strip():
                        rec_idx += 1
                        continue
                rec_id = f"nsor/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op{op}"
                records.append(make_record(
                    rec_id=rec_id,
                    game="nsor",
                    source_file="nsor/event_script.dat",
                    category=NSOR_SCRIPT_OPCODES[op],
                    jp=text,
                    encoding="cp932",
                    max_bytes=None,
                    speaker=cur_speaker if op in (140, 141) else "",
                    meta={
                        "script_index": script_idx,
                        "script_tag": f"0x{tag:08X}",
                        "record_index": rec_idx,
                        "opcode": op,
                        "line_no": line_no,
                        "orig_payload_bytes": rsz,
                    },
                ))
            rec_idx += 1
        script_idx += 1
    return records


def extract_nsoa_event_script(raw: bytes, dec_table: bytes) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    pos = 0
    script_idx = 0
    while pos < len(raw):
        tag, csz = struct.unpack_from("<II", raw, pos)
        dec = decode_token(raw[pos + 8:pos + 8 + csz], dec_table)
        pos = (pos + 8 + csz + 3) & ~3

        rpos = 0
        rec_idx = 0
        cur_speaker = ""
        while rpos < len(dec):
            w0, rsz = struct.unpack_from("<II", dec, rpos)
            op = w0 & 0xFFFF
            line_no = w0 >> 16
            body = dec[rpos + 8:rpos + 8 + rsz]
            rpos += 8 + rsz

            if op == 81:
                # 1 or 2 consecutive 4B-aligned NUL-terminated CP932 strings (male/default & female)
                bpos = 0
                part = 0
                while bpos < len(body):
                    nul = body.find(b"\x00", bpos)
                    raw_s = body[bpos:] if nul == -1 else body[bpos:nul]
                    aligned_end = len(body) if nul == -1 else ((nul + 1 + 3) // 4) * 4
                    text = raw_s.decode("cp932")
                    if text.strip():
                        rec_id = f"nsoa/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op81_p{part}"
                        records.append(make_record(
                            rec_id=rec_id,
                            game="nsoa",
                            source_file="event_script.dat",
                            category="choice_male" if part == 0 else "choice_female",
                            jp=text,
                            encoding="cp932",
                            max_bytes=None,
                            meta={
                                "script_index": script_idx,
                                "script_tag": f"0x{tag:08X}",
                                "record_index": rec_idx,
                                "opcode": 81,
                                "part": part,
                                "line_no": line_no,
                                "orig_payload_bytes": rsz,
                            },
                        ))
                    bpos = aligned_end
                    part += 1
            elif op == 97:
                # 4B-aligned NUL-terminated CP932 string + optional 4-byte u32 speaker/color ID
                nul = body.index(b"\x00")
                aligned_end = ((nul + 1 + 3) // 4) * 4
                rem = len(body) - aligned_end
                if rem not in (0, 4):
                    raise ValueError(f"Unexpected nsoa op 97 trailer len {rem} at s{script_idx} r{rec_idx}")
                text = body[:nul].decode("cp932")
                cur_speaker = text
                if text.strip():
                    trailer_u32 = struct.unpack_from("<I", body, aligned_end)[0] if rem == 4 else None
                    rec_id = f"nsoa/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op97"
                    records.append(make_record(
                        rec_id=rec_id,
                        game="nsoa",
                        source_file="event_script.dat",
                        category="speaker",
                        jp=text,
                        encoding="cp932",
                        max_bytes=None,
                        meta={
                            "script_index": script_idx,
                            "script_tag": f"0x{tag:08X}",
                            "record_index": rec_idx,
                            "opcode": 97,
                            "has_trailer_u32": rem == 4,
                            "trailer_u32": trailer_u32,
                            "line_no": line_no,
                            "orig_payload_bytes": rsz,
                        },
                    ))
            elif op in (99, 111, 112, 113, 114):
                nul = body.find(b"\x00")
                raw_s = body if nul == -1 else body[:nul]
                text = raw_s.decode("cp932")
                if text.strip():
                    rec_id = f"nsoa/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op{op}"
                    records.append(make_record(
                        rec_id=rec_id,
                        game="nsoa",
                        source_file="event_script.dat",
                        category=NSOA_SCRIPT_OPCODES[op],
                        jp=text,
                        encoding="cp932",
                        max_bytes=None,
                        speaker=cur_speaker,
                        meta={
                            "script_index": script_idx,
                            "script_tag": f"0x{tag:08X}",
                            "record_index": rec_idx,
                            "opcode": op,
                            "line_no": line_no,
                            "orig_payload_bytes": rsz,
                        },
                    ))
            rec_idx += 1
        script_idx += 1
    return records


def extract_tablepack(game: str, hed: bytes, dat: bytes, dec_table: bytes) -> Dict[str, List[Dict[str, Any]]]:
    _, _, entries = parse_ypac(hed, dat)
    schemas = SCHEMAS_BY_GAME[game]
    by_table: Dict[str, List[Dict[str, Any]]] = {}
    prefix = "nsor/" if game == "nsor" else ""

    for nm, _, comp in entries:
        if nm not in schemas:
            continue
        stride, fields = schemas[nm]
        dec = decode_token(comp, dec_table)
        if len(dec) % stride != 0:
            raise ValueError(f"{game}/{nm} size {len(dec)} not divisible by stride {stride}")
        nrows = len(dec) // stride
        recs: List[Dict[str, Any]] = []
        stem = nm[:-4]

        for r in range(nrows):
            row = dec[r * stride:(r + 1) * stride]
            for fname, off, cap in fields:
                slot = row[off:off + cap]
                nul = slot.find(b"\x00")
                raw_s = slot if nul == -1 else slot[:nul]
                if not raw_s:
                    continue
                text = raw_s.decode("cp932")
                # Skip blank fullwidth-space separator lines in chrprof & "-" dummy rows in towndefault
                if not text.strip():
                    continue
                if nm == "towndefault.dat" and text == "-":
                    continue
                is_locked = fname == "eng_name"
                meta = {
                    "table": nm,
                    "row": r,
                    "field": fname,
                    "offset": off,
                    "capacity": cap,
                    "stride": stride,
                }
                if is_locked:
                    meta["lock_reason"] = "internal_eng_name"
                recs.append(make_record(
                    rec_id=f"{game}/tablepack/{stem}/{r:04d}/{fname}",
                    game=game,
                    source_file=f"{prefix}table_tablepack.dat/{nm}",
                    category=f"table_{stem}_{fname}",
                    jp=text,
                    encoding="cp932",
                    max_bytes=cap - 1,
                    locked=is_locked,
                    meta=meta,
                ))
        by_table[f"tablepack_{stem}"] = recs
    return by_table


def extract_tutorial(game: str, raw: bytes, source_label: str) -> List[Dict[str, Any]]:
    pages = parse_page_container(raw)
    recs: List[Dict[str, Any]] = []
    for pi, (flag, line_cnt, lines) in enumerate(pages):
        for li, text in enumerate(lines):
            if not text.strip():
                continue
            recs.append(make_record(
                rec_id=f"{game}/tutorial/p{pi:03d}_l{li:02d}",
                game=game,
                source_file=source_label,
                category="tutorial_title" if li == 0 else "tutorial_line",
                jp=text,
                encoding="cp932",
                max_bytes=None,
                meta={
                    "page": pi,
                    "line": li,
                    "page_flag": flag,
                    "page_line_count": line_cnt,
                },
            ))
    return recs


def extract_executable_strings(profile: GameProfile) -> List[Dict[str, Any]]:
    raw = profile.eboot_path.read_bytes()
    lo, hi = EBOOT_SCAN_RANGES[profile.key]
    recs: List[Dict[str, Any]] = []
    pos = lo
    idx = 0
    while pos < min(hi, len(raw)):
        end = raw.find(b"\x00", pos)
        if end == -1 or end >= hi:
            break
        if end > pos:
            chunk = raw[pos:end]
            if any(0xE3 <= b <= 0xEF for b in chunk):
                try:
                    s = chunk.decode("utf-8")
                except UnicodeDecodeError:
                    s = ""
                if s and all(ord(c) >= 0x20 or c in "\n\r\t" for c in s):
                    if any(0x3040 <= ord(c) <= 0x30FF or 0x4E00 <= ord(c) <= 0x9FFF for c in s):
                        lock_reason = classify_eboot_lock(s)
                        is_dbg = lock_reason is not None
                        meta = {
                            "file_offset": f"0x{pos:06X}",
                            "orig_bytes": len(chunk),
                            "is_likely_debug": is_dbg,
                        }
                        if lock_reason is not None:
                            meta["lock_reason"] = lock_reason
                        recs.append(make_record(
                            rec_id=f"{profile.key}/eboot/{idx:04d}_{pos:06x}",
                            game=profile.key,
                            source_file=f"decrypted/{profile.eboot_path.name}",
                            category="eboot_debug" if is_dbg else "eboot_ui",
                            jp=s,
                            encoding="utf-8",
                            max_bytes=len(chunk),
                            locked=is_dbg,
                            meta=meta,
                        ))
                        idx += 1
        pos = end + 1
    return recs


def extract_trophy_sfm(profile: GameProfile) -> List[Dict[str, Any]]:
    items = parse_trophy_trp(profile.trophy_trp_path)
    sfm_bytes = dict(items)["TROP.SFM"]
    root = ET.fromstring(sfm_bytes.decode("utf-8"))
    recs: List[Dict[str, Any]] = []
    trp_label = f"sce_sys/trophy/{profile.trophy_trp_path.parent.name}/TROPHY.TRP/TROP.SFM"

    for tag in ("title-name", "title-detail"):
        el = root.find(tag)
        if el is not None and el.text and el.text.strip():
            recs.append(make_record(
                rec_id=f"{profile.key}/trophy/{tag}",
                game=profile.key,
                source_file=trp_label,
                category="trophy_header",
                jp=el.text,
                encoding="utf-8",
                max_bytes=None,
                rebuild_supported=False,
                meta={"xml_tag": tag},
            ))
    for tr in root.findall("trophy"):
        tid = tr.attrib.get("id", "000")
        for sub in ("name", "detail"):
            el = tr.find(sub)
            if el is not None and el.text and el.text.strip():
                recs.append(make_record(
                    rec_id=f"{profile.key}/trophy/t{tid}_{sub}",
                    game=profile.key,
                    source_file=trp_label,
                    category=f"trophy_{sub}",
                    jp=el.text,
                    encoding="utf-8",
                    max_bytes=None,
                    rebuild_supported=False,
                    meta={"trophy_id": tid, "field": sub, "ttype": tr.attrib.get("ttype", "")},
                ))
    return recs


def extract_param_sfo_records() -> List[Dict[str, Any]]:
    sfo = parse_param_sfo(PARAM_SFO_PATH)
    recs: List[Dict[str, Any]] = []
    for k in ("TITLE", "STITLE"):
        v = sfo.get(k)
        if isinstance(v, str) and v.strip():
            recs.append(make_record(
                rec_id=f"shared/param_sfo/{k}",
                game="shared",
                source_file="sce_sys/param.sfo",
                category="param_sfo",
                jp=v,
                encoding="utf-8",
                max_bytes=127,
                rebuild_supported=False,
                meta={"key": k},
            ))
    return recs


def _guard_non_empty_zh(target_path: Path, force: bool) -> None:
    if force or not target_path.exists():
        return
    try:
        existing = json.loads(target_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"Refusing to overwrite unreadable/corrupted JSON {target_path}: {exc} "
            "(inspect file or pass --force to overwrite)."
        ) from exc
    entries = existing.get("entries", []) if isinstance(existing, dict) else existing
    if not isinstance(entries, list):
        raise RuntimeError(
            f"Refusing to overwrite unexpected JSON structure in {target_path} (pass --force to overwrite)."
        )
    non_empty = sum(1 for e in entries if isinstance(e, dict) and e.get("zh"))
    if non_empty > 0:
        raise RuntimeError(
            f"Refusing to overwrite {target_path} containing {non_empty} non-empty zh translations "
            "(pass --force to overwrite)."
        )


def _guard_all_output_jsons(out_dir: Path, force: bool, target_paths: Optional[List[Path]] = None) -> None:
    """Check every existing output JSON (master, per-game, shared, and all per-source files) BEFORE any write."""
    if force:
        return
    candidates = set(target_paths or [])
    if out_dir.exists():
        for p in out_dir.rglob("*.json"):
            candidates.add(p)
    for p in sorted(candidates):
        _guard_non_empty_zh(p, force=False)


def write_game_bundle(
    game_key: str,
    title_jp: str,
    title_en: str,
    sources: Dict[str, List[Dict[str, Any]]],
    force: bool,
) -> Dict[str, Any]:
    by_src_dir = OUT_JSON_DIR / f"{game_key}_by_source"
    master_path = OUT_JSON_DIR / f"{game_key}_all_text_zh_jp.json"
    planned_paths = [master_path] + [by_src_dir / f"{src_name}.json" for src_name in sources]
    _guard_all_output_jsons(by_src_dir, force, target_paths=planned_paths)
    by_src_dir.mkdir(parents=True, exist_ok=True)

    all_entries: List[Dict[str, Any]] = []
    src_stats: Dict[str, Dict[str, int]] = {}
    for src_name, recs in sources.items():
        all_entries.extend(recs)
        uniq = len({r["jp"] for r in recs})
        chars = sum(len(r["jp"]) for r in recs)
        locked = sum(1 for r in recs if r["locked"])
        src_stats[src_name] = {
            "records": len(recs),
            "unique_jp": uniq,
            "jp_chars": chars,
            "locked": locked,
        }
        payload = {
            "schema_version": "1.1",
            "title_id": "PCSG01281",
            "app_ver": "01.10",
            "game": game_key,
            "game_title_jp": title_jp,
            "game_title_en": title_en,
            "source_group": src_name,
            "record_count": len(recs),
            "entries": recs,
        }
        (by_src_dir / f"{src_name}.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    master_payload = {
        "schema_version": "1.1",
        "title_id": "PCSG01281",
        "app_ver": "01.10",
        "game": game_key,
        "game_title_jp": title_jp,
        "game_title_en": title_en,
        "total_records": len(all_entries),
        "unique_jp": len({r["jp"] for r in all_entries}),
        "total_jp_chars": sum(len(r["jp"]) for r in all_entries),
        "locked_records": sum(1 for r in all_entries if r["locked"]),
        "sources": src_stats,
        "entries": all_entries,
    }
    master_path.write_text(json.dumps(master_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "game": game_key,
        "title_jp": title_jp,
        "title_en": title_en,
        "master_json": str(master_path),
        "total_records": master_payload["total_records"],
        "unique_jp": master_payload["unique_jp"],
        "total_jp_chars": master_payload["total_jp_chars"],
        "locked_records": master_payload["locked_records"],
        "sources": src_stats,
        "entries": all_entries,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract all player-facing text for PCSG01281 (nsor + nsoa) into JP-ZH JSON.")
    parser.add_argument("--force", action="store_true", help="Allow overwriting JSONs that already contain zh text")
    args = parser.parse_args()

    OUT_JSON_DIR.mkdir(parents=True, exist_ok=True)
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    combined_path = OUT_JSON_DIR / "all_text_zh_jp.json"
    # Pre-flight overwrite protection across EVERY existing JSON (master, per-game, shared, per-source)
    _guard_all_output_jsons(
        OUT_JSON_DIR,
        args.force,
        target_paths=[
            combined_path,
            OUT_JSON_DIR / "nsor_all_text_zh_jp.json",
            OUT_JSON_DIR / "nsoa_all_text_zh_jp.json",
            OUT_JSON_DIR / "shared_param_sfo.json",
        ],
    )

    summary: Dict[str, Any] = {
        "title_id": "PCSG01281",
        "app_ver": "01.10",
        "games": {},
    }
    combined_entries: List[Dict[str, Any]] = []

    for key in ("nsor", "nsoa"):
        prof = PROFILES[key]
        _, dec_table = get_substitution_tables(key)
        with GameAssetStore(prof) as store:
            sources: Dict[str, List[Dict[str, Any]]] = {}
            es_raw = store.read("event_script.dat")
            sources["event_script"] = (
                extract_nsor_event_script(es_raw, dec_table)
                if key == "nsor"
                else extract_nsoa_event_script(es_raw, dec_table)
            )
            tp_hed = store.read("table_tablepack.hed")
            tp_dat = store.read("table_tablepack.dat")
            sources.update(extract_tablepack(key, tp_hed, tp_dat, dec_table))
            tut_label = f"nsor/{prof.tutorial_name}" if key == "nsor" else f"image.pac/{prof.tutorial_name}"
            sources["tutorial"] = extract_tutorial(key, store.read(prof.tutorial_name), tut_label)
            sources["eboot_ui"] = extract_executable_strings(prof)
            sources["trophy_sfm"] = extract_trophy_sfm(prof)

        res = write_game_bundle(key, prof.title_jp, prof.title_en, sources, args.force)
        combined_entries.extend(res["entries"])
        summary["games"][key] = {k: v for k, v in res.items() if k != "entries"}
        print(
            f"[{key}] {prof.title_jp}: {res['total_records']:,} records, "
            f"{res['unique_jp']:,} unique JP, {res['total_jp_chars']:,} chars, locked={res['locked_records']}"
        )

    sfo_recs = extract_param_sfo_records()
    combined_entries.extend(sfo_recs)
    (OUT_JSON_DIR / "shared_param_sfo.json").write_text(
        json.dumps({"schema_version": "1.1", "title_id": "PCSG01281", "entries": sfo_recs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Verify global ID uniqueness
    seen_ids = set()
    for e in combined_entries:
        if e["id"] in seen_ids:
            raise RuntimeError(f"Duplicate global record ID: {e['id']}")
        seen_ids.add(e["id"])

    combined_payload = {
        "schema_version": "1.1",
        "title_id": "PCSG01281",
        "app_ver": "01.10",
        "total_records": len(combined_entries),
        "unique_jp": len({r["jp"] for r in combined_entries}),
        "total_jp_chars": sum(len(r["jp"]) for r in combined_entries),
        "locked_records": sum(1 for r in combined_entries if r["locked"]),
        "shared_param_sfo_records": len(sfo_recs),
        "entries": combined_entries,
    }
    combined_path.write_text(json.dumps(combined_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    summary["shared_param_sfo"] = {"records": len(sfo_recs)}
    summary["combined"] = {
        "master_json": str(combined_path),
        "total_records": combined_payload["total_records"],
        "unique_jp": combined_payload["unique_jp"],
        "total_jp_chars": combined_payload["total_jp_chars"],
        "locked_records": combined_payload["locked_records"],
    }
    (ANALYSIS_DIR / "text_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        f"[COMBINED] {combined_payload['total_records']:,} records, "
        f"{combined_payload['unique_jp']:,} unique JP, {combined_payload['total_jp_chars']:,} chars -> {combined_path}"
    )


if __name__ == "__main__":
    main()
