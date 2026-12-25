"""Rebuilder for all editable PCSG01281 binary text assets (both `nsor` and `nsoa`).

Audit-hardened guarantees:
- Validates every translation strictly against the immutable baseline extracted from read-only game files.
- Rejects duplicate IDs, unknown IDs, tampered `jp`, embedded NULs, locked-entry edits,
  control-token mismatches (including @-1r, @3r, @0r, @y0..@y11, @n, %s, %d, \n), and byte overflows.
- Preserves untouched binary fields, 4B alignment, nsoa op81 dual-part choices, and nsoa op97 u32 trailers.
- Reports extract-only IDs (`trophy_sfm`, `param_sfo`) explicitly without silently dropping them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from chevalier_core import (
    PROFILES,
    GameAssetStore,
    GameProfile,
    build_page_container,
    decode_token,
    encode_token,
    get_substitution_tables,
    parse_page_container,
    parse_ypac,
    rebuild_ypac,
)
from extract_all_text import (
    NSOA_SCRIPT_OPCODES,
    NSOR_SCRIPT_OPCODES,
    SCHEMAS_BY_GAME,
    extract_controls,
    extract_executable_strings,
    extract_non_newline_controls,
    extract_nsoa_event_script,
    extract_nsor_event_script,
    extract_param_sfo_records,
    extract_tablepack,
    extract_trophy_sfm,
    extract_tutorial,
)


def make_custom_cp932_encoder(charmap_path: Optional[Path]) -> Callable[[str], bytes]:
    char_to_sjis: Dict[str, int] = {}
    if charmap_path is not None:
        raw = json.loads(charmap_path.read_text(encoding="utf-8"))
        char_to_sjis = {k: int(v) for k, v in raw["char_to_sjis"].items()}

    def encode_str(text: str) -> bytes:
        out = bytearray()
        for ch in text:
            if ch in char_to_sjis:
                code = char_to_sjis[ch]
                out.extend(bytes([code]) if code < 0x100 else code.to_bytes(2, "big"))
            else:
                out.extend(ch.encode("cp932"))
        return bytes(out)

    return encode_str


def _build_authoritative_baseline(game: str) -> Dict[str, Dict[str, Any]]:
    prof = PROFILES[game]
    _, dec_table = get_substitution_tables(game)
    recs: List[Dict[str, Any]] = []
    with GameAssetStore(prof) as store:
        es_raw = store.read("event_script.dat")
        recs.extend(
            extract_nsor_event_script(es_raw, dec_table)
            if game == "nsor"
            else extract_nsoa_event_script(es_raw, dec_table)
        )
        for tbl_recs in extract_tablepack(
            game, store.read("table_tablepack.hed"), store.read("table_tablepack.dat"), dec_table
        ).values():
            recs.extend(tbl_recs)
        tut_label = f"nsor/{prof.tutorial_name}" if game == "nsor" else f"image.pac/{prof.tutorial_name}"
        recs.extend(extract_tutorial(game, store.read(prof.tutorial_name), tut_label))
        recs.extend(extract_executable_strings(prof))
        recs.extend(extract_trophy_sfm(prof))
    recs.extend(extract_param_sfo_records())
    return {r["id"]: r for r in recs}


def load_translations(
    json_path: Path,
    game: str,
    strict_controls: bool = True,
    strict_newlines: bool = False,
    allow_locked: bool = False,
    allow_mixed_game: bool = False,
) -> Tuple[Dict[str, str], List[str]]:
    baseline = _build_authoritative_baseline(game)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        declared_game = data.get("game")
        if declared_game is not None and declared_game != game and not allow_mixed_game:
            raise ValueError(
                f"Input JSON declares game={declared_game!r}, incompatible with target --game {game!r} "
                "(pass --allow-mixed-game only when intentionally filtering a multi-game bundle)."
            )
        entries = data["entries"]
        is_combined_bundle = declared_game is None
    else:
        entries = data
        is_combined_bundle = False

    seen = set()
    trans: Dict[str, str] = {}
    unhandled_extract_only: List[str] = []
    skipped_other_game = 0

    for item in entries:
        rid = item["id"]
        if rid in seen:
            raise ValueError(f"Duplicate translation ID: {rid}")
        seen.add(rid)
        item_game = item.get("game")
        if item_game not in (None, game, "shared"):
            if allow_mixed_game or is_combined_bundle:
                skipped_other_game += 1
                continue
            raise ValueError(
                f"Record {rid} belongs to game={item_game!r}, incompatible with target --game {game!r} "
                "(pass --allow-mixed-game to filter mixed inputs)."
            )
        if rid not in baseline:
            raise ValueError(f"Unknown translation ID for game={game}: {rid}")
        base = baseline[rid]
        if "jp" in item and item["jp"] != base["jp"]:
            raise ValueError(f"Source jp tampering detected on {rid}")

        zh = item.get("zh", "")
        if not zh:
            continue
        if "\x00" in zh:
            raise ValueError(f"Embedded NUL character forbidden in {rid}")
        if base["locked"] and not allow_locked and zh != base["jp"]:
            raise ValueError(f"Attempted edit of locked record {rid}")
        if not base["rebuild_supported"]:
            unhandled_extract_only.append(rid)
            continue

        if strict_controls:
            if strict_newlines:
                if extract_controls(zh) != extract_controls(base["jp"]):
                    raise ValueError(
                        f"Control/newline mismatch on {rid}: {extract_controls(zh)} != {extract_controls(base['jp'])}"
                    )
            else:
                if extract_non_newline_controls(zh) != extract_non_newline_controls(base["jp"]):
                    raise ValueError(
                        f"Control token mismatch on {rid}: "
                        f"{extract_non_newline_controls(zh)} != {extract_non_newline_controls(base['jp'])}"
                    )
        trans[rid] = zh

    if entries and not trans and not unhandled_extract_only and skipped_other_game == len(entries):
        raise ValueError(
            f"All {skipped_other_game} records in {json_path} belonged to other games; 0 records matched --game {game!r}."
        )

    return trans, unhandled_extract_only


def _pad4_cstr(enc: bytes) -> bytes:
    out = enc + b"\x00"
    rem = len(out) % 4
    if rem:
        out += b"\x00" * (4 - rem)
    return out


def rebuild_nsor_event_script(
    orig_raw: bytes,
    trans: Dict[str, str],
    encode_cp932: Callable[[str], bytes],
    enc_table: bytes,
    dec_table: bytes,
) -> Tuple[bytes, int]:
    out_file = bytearray()
    pos = 0
    script_idx = 0
    replaced = 0

    while pos < len(orig_raw):
        tag, csz = struct.unpack_from("<II", orig_raw, pos)
        orig_comp = orig_raw[pos + 8:pos + 8 + csz]
        pos = (pos + 8 + csz + 3) & ~3

        dec = decode_token(orig_comp, dec_table)
        rpos = 0
        rec_idx = 0
        modified = False
        new_dec = bytearray()

        while rpos < len(dec):
            w0, rsz = struct.unpack_from("<II", dec, rpos)
            op = w0 & 0xFFFF
            body = dec[rpos + 8:rpos + 8 + rsz]
            rpos += 8 + rsz

            new_body = body
            if op in NSOR_SCRIPT_OPCODES:
                rid = f"nsor/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op{op}"
                if rid in trans:
                    new_body = _pad4_cstr(encode_cp932(trans[rid]))
                    modified = True
                    replaced += 1
            new_dec.extend(struct.pack("<II", w0, len(new_body)))
            new_dec.extend(new_body)
            rec_idx += 1

        comp_blob = encode_token(bytes(new_dec), enc_table, compress=True) if modified else orig_comp
        out_file.extend(struct.pack("<II", tag, len(comp_blob)))
        out_file.extend(comp_blob)
        while len(out_file) % 4 != 0:
            out_file.append(0)
        script_idx += 1

    return bytes(out_file), replaced


def rebuild_nsoa_event_script(
    orig_raw: bytes,
    trans: Dict[str, str],
    encode_cp932: Callable[[str], bytes],
    enc_table: bytes,
    dec_table: bytes,
) -> Tuple[bytes, int]:
    out_file = bytearray()
    pos = 0
    script_idx = 0
    replaced = 0

    while pos < len(orig_raw):
        tag, csz = struct.unpack_from("<II", orig_raw, pos)
        orig_comp = orig_raw[pos + 8:pos + 8 + csz]
        pos = (pos + 8 + csz + 3) & ~3

        dec = decode_token(orig_comp, dec_table)
        rpos = 0
        rec_idx = 0
        modified = False
        new_dec = bytearray()

        while rpos < len(dec):
            w0, rsz = struct.unpack_from("<II", dec, rpos)
            op = w0 & 0xFFFF
            body = dec[rpos + 8:rpos + 8 + rsz]
            rpos += 8 + rsz

            new_body = body
            if op == 81:
                parts: List[bytes] = []
                bpos = 0
                part = 0
                part_mod = False
                while bpos < len(body):
                    nul = body.find(b"\x00", bpos)
                    raw_s = body[bpos:] if nul == -1 else body[bpos:nul]
                    aligned_end = len(body) if nul == -1 else ((nul + 1 + 3) // 4) * 4
                    rid = f"nsoa/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op81_p{part}"
                    if rid in trans:
                        parts.append(_pad4_cstr(encode_cp932(trans[rid])))
                        part_mod = True
                        replaced += 1
                    else:
                        parts.append(body[bpos:aligned_end])
                    bpos = aligned_end
                    part += 1
                if part_mod:
                    new_body = b"".join(parts)
                    modified = True
            elif op == 97:
                rid = f"nsoa/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op97"
                if rid in trans:
                    nul = body.index(b"\x00")
                    aligned_end = ((nul + 1 + 3) // 4) * 4
                    trailer = body[aligned_end:]
                    new_body = _pad4_cstr(encode_cp932(trans[rid])) + trailer
                    modified = True
                    replaced += 1
            elif op in (99, 111, 112, 113, 114):
                rid = f"nsoa/event_script/s{script_idx:04d}_{tag:08x}_r{rec_idx:04d}_op{op}"
                if rid in trans:
                    new_body = _pad4_cstr(encode_cp932(trans[rid]))
                    modified = True
                    replaced += 1

            new_dec.extend(struct.pack("<II", w0, len(new_body)))
            new_dec.extend(new_body)
            rec_idx += 1

        comp_blob = encode_token(bytes(new_dec), enc_table, compress=True) if modified else orig_comp
        out_file.extend(struct.pack("<II", tag, len(comp_blob)))
        out_file.extend(comp_blob)
        while len(out_file) % 4 != 0:
            out_file.append(0)
        script_idx += 1

    return bytes(out_file), replaced


def rebuild_tablepack(
    game: str,
    orig_hed: bytes,
    orig_dat: bytes,
    trans: Dict[str, str],
    encode_cp932: Callable[[str], bytes],
    enc_table: bytes,
    dec_table: bytes,
) -> Tuple[bytes, bytes, int]:
    _, _, entries = parse_ypac(orig_hed, orig_dat)
    schemas = SCHEMAS_BY_GAME[game]
    replacements: Dict[str, bytes] = {}
    replaced = 0

    for nm, _, comp in entries:
        if nm not in schemas:
            continue
        stride, fields = schemas[nm]
        dec = bytearray(decode_token(comp, dec_table))
        nrows = len(dec) // stride
        stem = nm[:-4]
        mod = False

        for r in range(nrows):
            base_off = r * stride
            for fname, off, cap in fields:
                rid = f"{game}/tablepack/{stem}/{r:04d}/{fname}"
                if rid not in trans:
                    continue
                enc = encode_cp932(trans[rid])
                if len(enc) > cap - 1:
                    raise ValueError(f"Slot overflow on {rid}: {len(enc)} > {cap - 1} bytes")
                slot_start = base_off + off
                dec[slot_start:slot_start + cap] = enc + b"\x00" * (cap - len(enc))
                mod = True
                replaced += 1

        if mod:
            replacements[nm] = encode_token(bytes(dec), enc_table, compress=True)

    new_hed, new_dat = rebuild_ypac(orig_hed, orig_dat, replacements)
    return new_hed, new_dat, replaced


def rebuild_tutorial(
    game: str,
    orig_raw: bytes,
    trans: Dict[str, str],
    encode_cp932: Callable[[str], bytes],
) -> Tuple[bytes, int]:
    pages = parse_page_container(orig_raw)
    replaced = 0
    new_pages = []
    for pi, (flag, line_cnt, lines) in enumerate(pages):
        new_lines = list(lines)
        for li in range(len(new_lines)):
            rid = f"{game}/tutorial/p{pi:03d}_l{li:02d}"
            if rid in trans:
                new_lines[li] = trans[rid]
                replaced += 1
        new_pages.append((flag, line_cnt, new_lines))
    if replaced == 0:
        return orig_raw, 0
    return build_page_container(new_pages, encode_cp932), replaced


def rebuild_executable(
    profile: GameProfile,
    trans: Dict[str, str],
) -> Tuple[bytes, int]:
    raw = bytearray(profile.eboot_path.read_bytes())
    base_recs = extract_executable_strings(profile)
    replaced = 0
    for rec in base_recs:
        rid = rec["id"]
        if rid not in trans:
            continue
        off = int(rec["meta"]["file_offset"], 16)
        max_b = int(rec["max_bytes"])
        enc = trans[rid].encode("utf-8")
        if len(enc) > max_b:
            raise ValueError(f"Executable slot overflow on {rid}: {len(enc)} > {max_b} bytes")
        raw[off:off + max_b + 1] = enc + b"\x00" * (max_b + 1 - len(enc))
        replaced += 1
    return bytes(raw), replaced


def rebuild_game_text(
    game: str,
    json_path: Path,
    charmap_path: Optional[Path],
    out_dir: Path,
    strict_controls: bool = True,
    strict_newlines: bool = False,
    allow_locked: bool = False,
    allow_mixed_game: bool = False,
    expect_min_replaced: int = 0,
) -> Dict[str, Any]:
    prof = PROFILES[game]
    enc_table, dec_table = get_substitution_tables(game)
    encode_cp932 = make_custom_cp932_encoder(charmap_path)
    trans, unhandled = load_translations(
        json_path,
        game=game,
        strict_controls=strict_controls,
        strict_newlines=strict_newlines,
        allow_locked=allow_locked,
        allow_mixed_game=allow_mixed_game,
    )

    # Phase 1: Build and validate ALL outputs purely in memory BEFORE touching `out_dir`
    with GameAssetStore(prof) as store:
        source_kinds = {
            "event_script.dat": store.source_kind("event_script.dat"),
            "table_tablepack.hed": store.source_kind("table_tablepack.hed"),
            "table_tablepack.dat": store.source_kind("table_tablepack.dat"),
            prof.tutorial_name: store.source_kind(prof.tutorial_name),
        }
        es_orig = store.read("event_script.dat")
        es_new, es_rep = (
            rebuild_nsor_event_script(es_orig, trans, encode_cp932, enc_table, dec_table)
            if game == "nsor"
            else rebuild_nsoa_event_script(es_orig, trans, encode_cp932, enc_table, dec_table)
        )
        hed_new, dat_new, tp_rep = rebuild_tablepack(
            game, store.read("table_tablepack.hed"), store.read("table_tablepack.dat"),
            trans, encode_cp932, enc_table, dec_table,
        )
        tut_new, tut_rep = rebuild_tutorial(game, store.read(prof.tutorial_name), trans, encode_cp932)

    eb_new, eb_rep = rebuild_executable(prof, trans)
    total_replaced = es_rep + tp_rep + tut_rep + eb_rep
    if total_replaced < expect_min_replaced:
        raise ValueError(
            f"Replaced record count {total_replaced} is below --expect-min-replaced {expect_min_replaced}"
        )

    artifacts: Dict[str, bytes] = {
        "event_script.dat": es_new,
        "table_tablepack.hed": hed_new,
        "table_tablepack.dat": dat_new,
        prof.tutorial_name: tut_new,
        prof.eboot_path.name: eb_new,
    }

    # Phase 2: Stage in sibling temporary directory, verify readback, then atomically promote
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    stage_dir = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}_stage_", dir=str(out_dir.parent)))
    try:
        manifest_files = {}
        for fname, blob in artifacts.items():
            p = stage_dir / fname
            p.write_bytes(blob)
            rb = p.read_bytes()
            if len(rb) != len(blob) or rb != blob:
                raise IOError(f"Staged readback mismatch on {fname}")
            manifest_files[fname] = {
                "bytes": len(blob),
                "sha256": hashlib.sha256(blob).hexdigest(),
                "baseline_source": source_kinds.get(fname, f"decrypted/{prof.eboot_path.name}"),
            }
        # Quick structural readback check on staged YPAC & custom-SJIS tutorial
        parse_ypac((stage_dir / "table_tablepack.hed").read_bytes(), (stage_dir / "table_tablepack.dat").read_bytes())
        parse_page_container(
            (stage_dir / prof.tutorial_name).read_bytes(),
            decode_fn=lambda b: b.decode("latin1"),
        )

        build_manifest = {
            "title_id": "PCSG01281",
            "app_ver": "01.10",
            "game": game,
            "replaced": {
                "event_script": es_rep,
                "table_tablepack": tp_rep,
                "tutorial": tut_rep,
                prof.eboot_path.name: eb_rep,
            },
            "total_replaced": total_replaced,
            "unhandled_extract_only": unhandled,
            "files": manifest_files,
        }
        (stage_dir / "build_manifest.json").write_text(
            json.dumps(build_manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        out_dir.mkdir(parents=True, exist_ok=True)
        for fname in list(artifacts.keys()) + ["build_manifest.json"]:
            (stage_dir / fname).replace(out_dir / fname)
    finally:
        if stage_dir.exists():
            shutil.rmtree(stage_dir, ignore_errors=True)

    return {
        "game": game,
        "replaced": {
            "event_script": es_rep,
            "table_tablepack": tp_rep,
            "tutorial": tut_rep,
            prof.eboot_path.name: eb_rep,
        },
        "total_replaced": total_replaced,
        "unhandled_extract_only": unhandled,
        "out_dir": str(out_dir),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild binary text assets for PCSG01281 (`nsor` or `nsoa`).")
    parser.add_argument("--game", choices=("nsor", "nsoa"), required=True)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--charmap", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--no-strict-controls", action="store_true")
    parser.add_argument("--strict-newlines", action="store_true")
    parser.add_argument("--allow-locked", action="store_true")
    parser.add_argument("--allow-mixed-game", action="store_true")
    parser.add_argument("--expect-min-replaced", type=int, default=0)
    args = parser.parse_args()

    res = rebuild_game_text(
        game=args.game,
        json_path=args.json,
        charmap_path=args.charmap,
        out_dir=args.out_dir,
        strict_controls=not args.no_strict_controls,
        strict_newlines=args.strict_newlines,
        allow_locked=args.allow_locked,
        allow_mixed_game=args.allow_mixed_game,
        expect_min_replaced=args.expect_min_replaced,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
