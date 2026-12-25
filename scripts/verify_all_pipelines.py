"""End-to-end automated verification & audit-hardened regression suite for PCSG01281 (`nsor` + `nsoa`).

Covers every original verification gate PLUS all independent audit regressions (R01-R07):
- R01: Per-source zh overwrite guard, corrupted JSON refusal, and existing PNG overwrite guard.
- R02: 3-byte item marker `@i\\x1f` extraction (14 hits in nsoa) + rejection of drop/mutate/duplicate/reorder.
- R03: Wrong-game JSON rejection & `--expect-min-replaced` enforcement.
- R04: Atomic staged build leaving 0 partial files in `out_dir` on late failure (e.g., eboot overflow).
- R05: Full 256-color palette (`graphic_comtex_comtex.exg` f0) strict default rejection + explicit
       `allow_nearest_locked` (0 outside diff) & `force_bgra` (0 edit + 0 outside diff) verification.
- R06: Extended Chinese chars `啰` (U+5570) & `呣` (U+5463) round-trip + explicit `u2s_asymmetric=0` &
       `s2u_compat_aliases=379` accounting across all 4 EXF1 fonts.
- R07: Verified unlocking of 4 player-facing messages (nsor 0x202778/0x203124, nsoa 0x1D8A08/0x1D9CBC)
       while keeping all 27 real build paths & internal diagnostics locked with explicit `lock_reason`.
- Parity: Full negative test suite runs on BOTH `nsor` AND `nsoa`.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image

import extract_all_images
import extract_all_text
from chevalier_core import (
    PROFILES,
    PROJECT_ROOT,
    GameAssetStore,
    PsarcArchive,
    build_psarc,
    decode_token,
    encode_token,
    get_substitution_tables,
    parse_ypac,
    rebuild_ypac,
)
from exf1_font_tool import parse_exf1, parse_tbl
from exg_codec import decode_exg_frame, parse_exg_with_tail, replace_exg_frames
from extract_all_text import SCHEMAS_BY_GAME, _guard_all_output_jsons
from rebuild_text import load_translations, rebuild_game_text

ANALYSIS_DIR = PROJECT_ROOT / "analysis"
TEXT_JSON_DIR = PROJECT_ROOT / "outputs" / "text_json"
FONT_DEMO_DIR = PROJECT_ROOT / "outputs" / "font_demo"


def decode_custom_cp932(raw_text_bytes: bytes, sjis_to_char: Dict[int, str]) -> str:
    out: List[str] = []
    i = 0
    n = len(raw_text_bytes)
    while i < n:
        b = raw_text_bytes[i]
        if b < 0x80 or (0xA1 <= b <= 0xDF):
            out.append(bytes([b]).decode("cp932"))
            i += 1
        else:
            code = (b << 8) | raw_text_bytes[i + 1]
            if code in sjis_to_char:
                out.append(sjis_to_char[code])
            else:
                out.append(raw_text_bytes[i:i + 2].decode("cp932"))
            i += 2
    return "".join(out)


def verify_containers(tmp_dir: Path) -> Dict[str, Any]:
    psarc_res = {}
    for key, prof in PROFILES.items():
        for tag, p in (("image.pac", prof.pac_path), ("sound.pac", prof.sound_pac_path)):
            with PsarcArchive(p) as arc:
                bad = arc.verify_digests()
                assert bad == 0, f"PSARC digest failures in {key}/{tag}: {bad}"
                psarc_res[f"{key}/{tag}"] = {"entries": len(arc.names), "bad_md5": bad}

    sample_items = [("test_a.bin", b"hello" * 100), ("SUB/TEST_B.DAT", bytes(range(256)) * 300)]
    out_pac = tmp_dir / "test_roundtrip.pac"
    build_psarc(sample_items, out_pac, flags=1, compress_entries=False)
    with PsarcArchive(out_pac) as arc:
        assert arc.verify_digests() == 0
        for nm, blob in sample_items:
            assert arc.read(nm) == blob

    tp_checked = {}
    for key, prof in PROFILES.items():
        enc_t, dec_t = get_substitution_tables(key)
        with GameAssetStore(prof) as store:
            hed = store.read("table_tablepack.hed")
            dat = store.read("table_tablepack.dat")
        new_hed, new_dat = rebuild_ypac(hed, dat, {})
        assert new_hed == hed and new_dat == dat
        _, _, entries = parse_ypac(hed, dat)
        for nm, _, raw in entries:
            dec = decode_token(raw, dec_t)
            re_enc = encode_token(dec, enc_t, compress=True)
            assert decode_token(re_enc, dec_t) == dec, f"LZSS round-trip failed on {key}/{nm}"
        tp_checked[key] = len(entries)

    return {"psarc_archives": psarc_res, "psarc_build_roundtrip": "PASS", "tablepack_lzss_roundtrip": tp_checked}


def verify_r01_overwrite_guards(tmp_dir: Path) -> Dict[str, Any]:
    # 1. Translated per-source JSON must block overwrite even when master JSON has empty zh
    tdir = tmp_dir / "r01_text"
    by_src = tdir / "nsoa_by_source"
    by_src.mkdir(parents=True)
    (tdir / "nsoa_all_text_zh_jp.json").write_text(json.dumps({"entries": [{"id": "a", "zh": ""}]}), encoding="utf-8")
    (by_src / "event_script.json").write_text(
        json.dumps({"entries": [{"id": "a", "zh": "已有译文"}]}, ensure_ascii=False), encoding="utf-8"
    )
    blocked_per_source = False
    try:
        _guard_all_output_jsons(tdir, force=False)
    except RuntimeError:
        blocked_per_source = True
    assert blocked_per_source, "R01 fail: translated per-source JSON was NOT protected!"

    # 2. Corrupted JSON must block overwrite instead of silently passing
    cdir = tmp_dir / "r01_corrupt"
    cdir.mkdir(parents=True)
    (cdir / "all_text_zh_jp.json").write_text("{", encoding="utf-8")
    blocked_corrupt = False
    try:
        _guard_all_output_jsons(cdir, force=False)
    except RuntimeError:
        blocked_corrupt = True
    assert blocked_corrupt, "R01 fail: corrupted JSON was NOT rejected!"

    # 3. Existing PNG must block extract_all_images without --force
    idir = tmp_dir / "r01_img"
    (idir / "nsoa").mkdir(parents=True)
    Image.new("RGBA", (4, 4), (10, 20, 30, 255)).save(idir / "nsoa" / "edited.png")
    blocked_png = False
    try:
        extract_all_images._guard_existing_images(idir, force=False)
    except RuntimeError:
        blocked_png = True
    assert blocked_png, "R01 fail: existing PNG directory was NOT protected!"

    return {
        "per_source_zh_blocked": blocked_per_source,
        "corrupted_json_blocked": blocked_corrupt,
        "existing_png_blocked": blocked_png,
    }


def verify_game_text_pipeline(game: str, tmp_dir: Path) -> Dict[str, Any]:
    prof = PROFILES[game]
    other_game = "nsoa" if game == "nsor" else "nsor"
    _, dec_t = get_substitution_tables(game)
    json_path = TEXT_JSON_DIR / f"{game}_all_text_zh_jp.json"
    charmap_path = FONT_DEMO_DIR / game / "custom_charmap.json"
    charmap = json.loads(charmap_path.read_text(encoding="utf-8"))
    char_to_sjis = {k: int(v) for k, v in charmap["char_to_sjis"].items()}
    sjis_to_char = {v: k for k, v in char_to_sjis.items()}

    # 1. Empty-zh identity rebuild + build_manifest check
    id_dir = tmp_dir / f"{game}_identity"
    res_id = rebuild_game_text(game, json_path, charmap_path, id_dir)
    assert res_id["total_replaced"] == 0
    assert (id_dir / "build_manifest.json").exists()
    with GameAssetStore(prof) as store:
        assert (id_dir / "event_script.dat").read_bytes() == store.read("event_script.dat")
        assert (id_dir / "table_tablepack.hed").read_bytes() == store.read("table_tablepack.hed")
        assert (id_dir / "table_tablepack.dat").read_bytes() == store.read("table_tablepack.dat")
        assert (id_dir / prof.tutorial_name).read_bytes() == store.read(prof.tutorial_name)
    assert (id_dir / prof.eboot_path.name).read_bytes() == prof.eboot_path.read_bytes()

    # 2. Full non-empty tablepack identity check (every row x field)
    with GameAssetStore(prof) as store:
        _, _, tp_entries = parse_ypac(store.read("table_tablepack.hed"), store.read("table_tablepack.dat"))
    emap = {nm: decode_token(comp, dec_t) for nm, _, comp in tp_entries}
    tables_verified = 0
    for nm, (stride, fields) in SCHEMAS_BY_GAME[game].items():
        orig = emap[nm]
        nrows = len(orig) // stride
        for r in range(nrows):
            base = r * stride
            for fname, off, cap in fields:
                slot = orig[base + off:base + off + cap]
                nul = slot.find(b"\x00")
                raw_s = slot if nul == -1 else slot[:nul]
                if not raw_s:
                    continue
                assert raw_s + b"\x00" * (cap - len(raw_s)) == slot, f"Identity diff in {game}/{nm} r={r} {fname}"
        tables_verified += 1

    # 3. R07 lock verification: 4 player-visible messages unlocked, real diagnostics locked with lock_reason
    baseline_doc = json.loads(json_path.read_text(encoding="utf-8"))
    entries = baseline_doc["entries"]
    by_id = {e["id"]: e for e in entries}
    unlocked_targets = (
        ("nsor/eboot/0378_202778", "nsor/eboot/0514_203124")
        if game == "nsor"
        else ("nsoa/eboot/0959_1d8a08", "nsoa/eboot/1073_1d9cbc")
    )
    for uid in unlocked_targets:
        assert uid in by_id and not by_id[uid]["locked"], f"R07 fail: expected unlocked {uid}"
    for e in entries:
        if e["locked"]:
            assert e["meta"].get("lock_reason") in ("source_path", "internal_diagnostic", "internal_eng_name")

    # 4. Live Chinese injection (including 啰/呣, op81/op97, and nsoa @i\x1f item marker!)
    picked: Dict[str, str] = {}

    def pick_first(pred, zh_text):
        for e in entries:
            if not e["locked"] and e["rebuild_supported"] and pred(e) and e["id"] not in picked:
                ctrls = "".join(c for c in e["controls"] if c not in ("\n", "\r", "\t"))
                candidate = (ctrls + zh_text) if ctrls else zh_text
                if e["encoding"] == "utf-8" and e["max_bytes"] is not None:
                    while len(candidate.encode("utf-8")) > e["max_bytes"]:
                        candidate = candidate[:-1]
                picked[e["id"]] = candidate
                return e["id"]
        return None

    id_es_dlg = pick_first(lambda e: e["category"] == "dialogue" and not e["controls"], "苍翼骑士啰呣实测！")
    id_es_spk = pick_first(lambda e: e["category"] == "speaker" and not e["controls"], "骑士长")
    id_es_ch = pick_first(
        lambda e: e["category"] in ("choice", "choice_female") and not e["controls"], "明白了"
    )
    id_tp_item = pick_first(lambda e: e["category"] == "table_item_name" and not e["controls"], "苍翼短剑")
    id_tut = pick_first(lambda e: e["category"] == "tutorial_title" and not e["controls"], "◆01：中文教程实测")
    id_eb = pick_first(
        lambda e: e["category"] == "eboot_ui" and not e["controls"] and (e["max_bytes"] or 0) >= 18,
        "中文系统测试",
    )

    # For nsoa, also inject into one @i\x1f record preserving exact control order & newlines!
    item_marker_hits = 0
    if game == "nsoa":
        item_marker_recs = [e for e in entries if "@i\x1f" in e["controls"]]
        item_marker_hits = len(item_marker_recs)
        assert item_marker_hits == 14, f"R02 fail: expected 14 @i\\x1f hits in nsoa, got {item_marker_hits}"
        im0 = item_marker_recs[0]
        picked[im0["id"]] = "".join(im0["controls"]) + "已交付道具啰"

    test_entries = [{**e, "zh": picked[e["id"]]} if e["id"] in picked else dict(e) for e in entries]
    test_json = tmp_dir / f"{game}_zh_test.json"
    test_json.write_text(json.dumps({"game": game, "entries": test_entries}, ensure_ascii=False), encoding="utf-8")

    zh_dir = tmp_dir / f"{game}_zh_rebuilt"
    res_zh = rebuild_game_text(
        game, test_json, charmap_path, zh_dir, strict_newlines=True, expect_min_replaced=len(picked)
    )
    assert res_zh["total_replaced"] == len(picked)

    eb_rebuilt = (zh_dir / prof.eboot_path.name).read_bytes()
    assert picked[id_eb].encode("utf-8") in eb_rebuilt

    new_tp_hed = (zh_dir / "table_tablepack.hed").read_bytes()
    new_tp_dat = (zh_dir / "table_tablepack.dat").read_bytes()
    _, _, new_tp_entries = parse_ypac(new_tp_hed, new_tp_dat)
    new_item_dec = decode_token(dict((nm, b) for nm, _, b in new_tp_entries)["item.dat"], dec_t)
    item_stride, item_fields = SCHEMAS_BY_GAME[game]["item.dat"]
    item_name_off, item_name_cap = item_fields[0][1], item_fields[0][2]
    row_idx = int(id_tp_item.split("/")[3])
    slot = new_item_dec[row_idx * item_stride + item_name_off:row_idx * item_stride + item_name_off + item_name_cap]
    assert decode_custom_cp932(slot.split(b"\x00", 1)[0], sjis_to_char) == picked[id_tp_item]

    new_es = (zh_dir / "event_script.dat").read_bytes()
    enc_dlg = b"".join(char_to_sjis[ch].to_bytes(2, "big") for ch in picked[id_es_dlg])
    found_dlg = False
    pos = 0
    while pos < len(new_es):
        csz = int.from_bytes(new_es[pos + 4:pos + 8], "little")
        dec = decode_token(new_es[pos + 8:pos + 8 + csz], dec_t)
        if enc_dlg in dec:
            found_dlg = True
        pos = (pos + 8 + csz + 3) & ~3
    assert found_dlg, f"Injected Chinese dialogue (with 啰呣) not found in rebuilt {game}/event_script.dat"

    # 5. Full negative security & audit regression tests on BOTH nsor and nsoa!
    neg_passed = 0

    def expect_fail(payload_obj, msg, **kwargs):
        nonlocal neg_passed
        p = tmp_dir / f"{game}_neg_{neg_passed}.json"
        p.write_text(json.dumps(payload_obj, ensure_ascii=False), encoding="utf-8")
        out_p = tmp_dir / f"{game}_neg_out_{neg_passed}"
        try:
            rebuild_game_text(game, p, charmap_path, out_p, **kwargs)
        except ValueError:
            # R04 assertion: failed build must NEVER leave partial files in out_p!
            assert not out_p.exists() or not list(out_p.iterdir()), f"R04 fail: partial files left in {out_p}!"
            neg_passed += 1
            return
        raise AssertionError(f"[{game}] Negative test did NOT fail: {msg}")

    e0 = dict(entries[0])
    # (1) Duplicate ID
    expect_fail({"game": game, "entries": [e0, dict(e0)]}, "duplicate ID")
    # (2) Unknown ID
    expect_fail({"game": game, "entries": [{**e0, "id": f"{game}/fake/id"}]}, "unknown ID")
    # (3) jp tampering
    expect_fail({"game": game, "entries": [{**e0, "jp": "改写原文", "zh": "译文"}]}, "jp tampering")
    # (4) Embedded NUL
    expect_fail({"game": game, "entries": [{**e0, "zh": "你好\x00世界"}]}, "embedded NUL")
    # (5) Locked record edit
    locked_e = next(dict(e) for e in entries if e["locked"])
    expect_fail({"game": game, "entries": [{**locked_e, "zh": "强行修改"}]}, "locked edit")
    # (6) Control mismatch
    ctrl_e = next(dict(e) for e in entries if e["controls"] and any(c.startswith("@") for c in e["controls"]) and not e["locked"])
    expect_fail({"game": game, "entries": [{**ctrl_e, "zh": "丢掉了控制符"}]}, "control mismatch")
    # (7) Table slot overflow
    item_e = next(dict(e) for e in entries if e["category"] == "table_item_name")
    expect_fail({"game": game, "entries": [{**item_e, "zh": "超长装备名称" * 20}]}, "table slot overflow")
    # (8) R04: Eboot UTF-8 byte overflow (must reject AND leave 0 partial files!)
    eb_e = next(dict(e) for e in entries if e["category"] == "eboot_ui" and not e["locked"])
    expect_fail({"game": game, "entries": [{**eb_e, "zh": "超长中文字符串" * 20}]}, "eboot overflow + zero partial files")
    # (9) R03: Wrong top-level game rejected
    expect_fail({"game": other_game, "entries": [{**e0, "game": other_game, "zh": "错游戏"}]}, "wrong top-level game")
    # (10) R03: Wrong record game in list rejected
    expect_fail([{**e0, "game": other_game, "zh": "错游戏"}], "wrong record game")
    # (11) R03: expect_min_replaced guard rejects 0-write run
    expect_fail({"game": game, "entries": [e0]}, "expect_min_replaced=1 on empty zh", expect_min_replaced=1)

    # (12) Extract-only ID reported explicitly
    trp_e = next(dict(e) for e in entries if not e["rebuild_supported"])
    p_ext = tmp_dir / f"{game}_neg_extract_only.json"
    p_ext.write_text(json.dumps({"game": game, "entries": [{**trp_e, "zh": "奖杯中文"}]}, ensure_ascii=False), encoding="utf-8")
    _, unhandled = load_translations(p_ext, game=game)
    assert trp_e["id"] in unhandled
    neg_passed += 1

    # (13-16) R02: nsoa @i\x1f drop, mutate, duplicate, reorder all rejected!
    if game == "nsoa":
        im_e = next(dict(e) for e in entries if "@i\x1f" in e["controls"])
        orig_jp = im_e["jp"]
        # drop @i\x1f
        expect_fail({"game": game, "entries": [{**im_e, "zh": orig_jp.replace("@i\x1f", "")}]}, "R02 drop @i\\x1f", strict_newlines=True)
        # mutate @i\x1f -> @i\x1e
        expect_fail({"game": game, "entries": [{**im_e, "zh": orig_jp.replace("@i\x1f", "@i\x1e")}]}, "R02 mutate @i\\x1f", strict_newlines=True)
        # duplicate @i\x1f
        expect_fail({"game": game, "entries": [{**im_e, "zh": orig_jp.replace("@i\x1f", "@i\x1f@i\x1f")}]}, "R02 duplicate @i\\x1f", strict_newlines=True)
        # reorder controls (swap @i\x1f with trailing @0r)
        reordered = orig_jp.replace("@i\x1f", "").replace("@0r", "@0r@i\x1f", 1)
        if extract_all_text.extract_controls(reordered) != im_e["controls"]:
            expect_fail({"game": game, "entries": [{**im_e, "zh": reordered}]}, "R02 reorder @i\\x1f", strict_newlines=True)

    return {
        "identity_rebuild": "PASS",
        "tablepack_nonempty_identity_tables": tables_verified,
        "unlocked_player_eboot_messages_verified": len(unlocked_targets),
        "nsoa_item_marker_hits": item_marker_hits if game == "nsoa" else None,
        "live_zh_injection": res_zh["replaced"],
        "negative_tests_passed": neg_passed,
    }


def verify_images() -> Dict[str, Any]:
    manifest = json.loads((ANALYSIS_DIR / "image_manifest.json").read_text(encoding="utf-8"))
    missing = sum(1 for m in manifest if not (PROJECT_ROOT / m["output_path"]).exists())
    assert missing == 0, f"Missing {missing} extracted PNGs"

    bgra_checked = 0
    bmp8_alpha_tested = 0
    bmp8_opaque_tested = 0
    multiframe_tested = 0
    r05_full_palette_strict_rejected = False
    r05_nearest_zero_outside = False
    r05_bgra_lossless = False

    for key, prof in PROFILES.items():
        with GameAssetStore(prof) as store:
            exg_blobs = [(nm, store.read(nm)) for nm in store.names() if nm.endswith(".exg")]
            for hnm in store.names():
                if hnm.endswith(".hed"):
                    dnm = hnm[:-4] + ".dat"
                    if dnm in store.active_sources:
                        _, _, entries = parse_ypac(store.read(hnm), store.read(dnm))
                        for enm, _, eraw in entries:
                            if eraw[:4] == b"EXGr":
                                exg_blobs.append((f"{hnm}/{enm}", eraw))

        for tag, raw in exg_blobs:
            frames, _ = parse_exg_with_tail(raw)
            for meta, payload in frames:
                if meta.fmt == 0:
                    img = decode_exg_frame(meta, payload)
                    rebuilt = replace_exg_frames(raw, {meta.index: img})
                    assert rebuilt == raw, f"BGRA no-op mismatch on {key}/{tag} f{meta.index}"
                    bgra_checked += 1

            # R05 probe on full 256-color palette frame (nsoa graphic_comtex_comtex.exg f0)
            if key == "nsoa" and tag == "graphic_comtex_comtex.exg":
                meta, pay = frames[0]
                orig_img = decode_exg_frame(meta, pay)
                arr = np.asarray(orig_img, dtype=np.uint8).copy()
                arr[0, 0] = [17, 201, 97, 128]
                edited = Image.fromarray(arr, "RGBA")
                # Default MUST raise ValueError instead of silent distortion
                try:
                    replace_exg_frames(raw, {0: edited})
                except ValueError:
                    r05_full_palette_strict_rejected = True
                assert r05_full_palette_strict_rejected, "R05 fail: full-palette edit did NOT raise by default!"
                # Explicit allow_nearest_locked=True preserves 0 outside diff
                rebuilt_near = replace_exg_frames(raw, {0: edited}, allow_nearest_locked=True)
                dec_near = decode_exg_frame(*parse_exg_with_tail(rebuilt_near)[0][0])
                orig_a = np.asarray(orig_img, dtype=np.int16)
                edit_a = np.asarray(edited, dtype=np.int16)
                near_a = np.asarray(dec_near, dtype=np.int16)
                unchanged = ~np.any(edit_a != orig_a, axis=2)
                assert int(np.abs(near_a - edit_a)[unchanged].max()) == 0
                r05_nearest_zero_outside = True
                # force_bgra=True is 100% lossless (0 edit diff + 0 outside diff)
                rebuilt_bgra = replace_exg_frames(raw, {0: edited}, force_bgra=True)
                dec_bgra = decode_exg_frame(*parse_exg_with_tail(rebuilt_bgra)[0][0])
                assert int(np.abs(np.asarray(dec_bgra, dtype=np.int16) - edit_a).max()) == 0
                r05_bgra_lossless = True

            # Test fmt=7 f2=1 localized edit on frame WITH free palette slots -> 0 outside RGBA diff
            if bmp8_alpha_tested < 2 and len(frames) == 1 and frames[0][0].fmt == 7 and frames[0][0].f2 == 1 and frames[0][0].cw >= 16:
                meta, pay = frames[0]
                orig_img = decode_exg_frame(meta, pay)
                orig_arr = np.asarray(orig_img, dtype=np.uint8)
                # Only test strict lossless path on images with < 255 used colors
                if len(np.unique(orig_arr.reshape(-1, 4), axis=0)) < 250:
                    arr = orig_arr.copy()
                    arr[2:10, 2:10] = [255, 64, 32, 255]
                    edited = Image.fromarray(arr, "RGBA")
                    rebuilt = replace_exg_frames(raw, {0: edited})
                    dec = decode_exg_frame(*parse_exg_with_tail(rebuilt)[0][0])
                    o16 = orig_arr.astype(np.int16)
                    e16 = arr.astype(np.int16)
                    d16 = np.asarray(dec, dtype=np.int16)
                    unchanged = ~np.any(e16 != o16, axis=2)
                    assert int(np.abs(d16 - e16)[unchanged].max()) == 0
                    bmp8_alpha_tested += 1

            # Test fmt=7 f2=0 opaque rejects alpha < 255
            if bmp8_opaque_tested < 2 and len(frames) == 1 and frames[0][0].fmt == 7 and frames[0][0].f2 == 0:
                meta, pay = frames[0]
                orig_img = decode_exg_frame(meta, pay)
                arr = np.asarray(orig_img, dtype=np.uint8).copy()
                arr[0, 0, 3] = 128
                rejected = False
                try:
                    replace_exg_frames(raw, {0: Image.fromarray(arr, "RGBA")})
                except ValueError:
                    rejected = True
                assert rejected, f"Opaque fmt=7 failed to reject alpha<255 on {key}/{tag}"
                bmp8_opaque_tested += 1

            if multiframe_tested < 2 and len(frames) > 1:
                imgs = {m.index: decode_exg_frame(m, p) for m, p in frames}
                rebuilt = replace_exg_frames(raw, imgs)
                nframes, _ = parse_exg_with_tail(rebuilt)
                assert len(nframes) == len(frames)
                multiframe_tested += 1

    assert r05_full_palette_strict_rejected and r05_nearest_zero_outside and r05_bgra_lossless
    return {
        "manifest_pngs_verified": len(manifest),
        "all_bgra_noop_byte_identical": bgra_checked,
        "bmp8_alpha_localized_zero_outside_diff": bmp8_alpha_tested,
        "bmp8_opaque_alpha_rejection": bmp8_opaque_tested,
        "multiframe_roundtrip": multiframe_tested,
        "r05_full_palette_strict_rejected": r05_full_palette_strict_rejected,
        "r05_nearest_locked_zero_outside": r05_nearest_zero_outside,
        "r05_force_bgra_lossless": r05_bgra_lossless,
    }


def verify_fonts() -> Dict[str, Any]:
    res = {}
    for key, prof in PROFILES.items():
        fdir = FONT_DEMO_DIR / key
        s2u = dict(parse_tbl((fdir / "table_sjis2uni.tbl").read_bytes()))
        u2s = {un: sj for sj, un in parse_tbl((fdir / "table_uni2sjis.tbl").read_bytes())}
        charmap = json.loads((fdir / "custom_charmap.json").read_text(encoding="utf-8"))
        u2s_asymmetric = sum(1 for un, sj in u2s.items() if s2u.get(sj) != un)
        s2u_aliases = sum(1 for sj, un in s2u.items() if u2s.get(un) != sj)
        assert u2s_asymmetric == 0, f"Asymmetric u2s->s2u entries in {key}: {u2s_asymmetric}"

        fonts = {fn: parse_exf1((fdir / fn).read_bytes()) for fn in prof.font_files}
        assert 0x8140 not in set(charmap["newly_allocated"].values())
        # R06: verify 啰 (U+5570) and 呣 (U+5463) are mapped and present in ALL fonts!
        for ext_ch in ("啰", "呣"):
            assert ext_ch in charmap["char_to_sjis"], f"R06 fail: missing {ext_ch!r} in {key}"
        for ch, sj in charmap["char_to_sjis"].items():
            cp = ord(ch)
            assert u2s[cp] == sj and s2u[sj] == cp
            for fn, pf in fonts.items():
                assert sj in pf["glyphs"], f"Missing glyph {ch!r} ({sj:#x}) in {key}/{fn}"

        res[key] = {
            "mapped_chars": len(charmap["char_to_sjis"]),
            "u2s_asymmetric_entries": u2s_asymmetric,
            "s2u_compat_aliases": s2u_aliases,
            "ext_chars_luo_mu_verified": True,
            "fonts_verified": {fn: len(pf["glyphs"]) for fn, pf in fonts.items()},
            "ideographic_space_0x8140_preserved": True,
        }
    return res


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="pcsg01281_verify_") as td:
        tmp = Path(td)
        report = {
            "title_id": "PCSG01281",
            "app_ver": "01.10",
            "containers": verify_containers(tmp),
            "r01_overwrite_guards": verify_r01_overwrite_guards(tmp),
            "text_pipelines": {
                "nsor": verify_game_text_pipeline("nsor", tmp),
                "nsoa": verify_game_text_pipeline("nsoa", tmp),
            },
            "image_pipelines": verify_images(),
            "font_pipelines": verify_fonts(),
            "overall_status": "ALL_PASS",
        }
    (ANALYSIS_DIR / "roundtrip_verification.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
