"""EXF1 font codec, unified GB2312 Chinese glyph injector, and collision-free SJIS/Unicode table builder
for PCSG01281 (both `nsor` and `nsoa`).

Audit-hardened guarantees:
1. Original EXF1 glyphs follow Windows CP932, whereas original table_uni2sjis.tbl / table_sjis2uni.tbl
   followed Shift_JIS-2004 (229 wrong-glyph collisions in 0xED40..0xFBFC plus stale duplicate aliases).
2. Preserves ALL original game-used characters across BOTH CP932 AND UTF-8 corpora for each game,
   aborting immediately if the extracted text JSON baseline is missing.
3. Rebuilds table_sjis2uni.tbl and table_uni2sjis.tbl so every Unicode -> SJIS -> Unicode round-trip
   is collision-free (`u2s_asymmetric_entries == 0`), while explicitly reporting preserved original CP932
   multi-to-one compatibility aliases in `table_sjis2uni.tbl` (`s2u_compat_aliases`).
4. Includes all 6,763 GB2312 Hanzi + 27 Chinese punctuation marks + verified GBK spoken extensions
   ("啰" U+5570, "呣" U+5463) = 6,792 target characters across ALL fonts of each game.
"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Dict, List, Sequence, Set, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from chevalier_core import PROFILES, PROJECT_ROOT, GameAssetStore, GameProfile

FONT_DEMO_DIR = PROJECT_ROOT / "outputs" / "font_demo"
TEXT_JSON_DIR = PROJECT_ROOT / "outputs" / "text_json"
ANALYSIS_DIR = PROJECT_ROOT / "analysis"

DEFAULT_TTF_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
]


def pick_chinese_ttf() -> str:
    for p in DEFAULT_TTF_CANDIDATES:
        if Path(p).exists():
            return p
    raise FileNotFoundError("No Chinese TrueType font found under C:\\Windows\\Fonts")


def parse_exf1(data: bytes) -> Dict:
    if data[:4] != b"EXF1":
        raise ValueError("Invalid EXF1 magic")
    cell_w, cell_h, half_w, pad, min_c, max_c, resv = struct.unpack_from("<BBBBHHI", data, 4)
    tbl_cnt = max_c + 1
    offs = list(struct.unpack_from(f"<{tbl_cnt}I", data, 16))
    data_base = 16 + tbl_cnt * 4

    pos = data_base
    off_to_glyph: Dict[int, Tuple[int, int, int, int, bytes]] = {}
    while pos < len(data):
        rel = pos - data_base
        psz, bw, bh, xo, yo = struct.unpack_from("<HBBBB", data, pos)
        if psz != bw * bh:
            raise ValueError(f"EXF1 glyph size mismatch at {pos:#x}: {psz} != {bw}*{bh}")
        pix = data[pos + 6:pos + 6 + psz]
        off_to_glyph[rel] = (bw, bh, xo, yo, pix)
        pos += 6 + psz
    if pos != len(data):
        raise ValueError(f"EXF1 trailing bytes: {pos} != {len(data)}")

    glyphs: Dict[int, Tuple[int, int, int, int, bytes]] = {}
    for code, o in enumerate(offs):
        if code == 0x21 or o != 0:
            glyphs[code] = off_to_glyph[o]

    return {
        "cell_w": cell_w,
        "cell_h": cell_h,
        "half_w": half_w,
        "pad": pad,
        "min_code": min_c,
        "max_code": max_c,
        "reserved": resv,
        "glyphs": glyphs,
    }


def build_exf1(font: Dict) -> bytes:
    max_c = font["max_code"]
    glyphs: Dict[int, Tuple[int, int, int, int, bytes]] = font["glyphs"]
    offs = [0] * (max_c + 1)
    blob = bytearray()

    ordered_codes = sorted(glyphs.keys())
    if 0x21 in glyphs:
        ordered_codes.remove(0x21)
        ordered_codes.insert(0, 0x21)

    for code in ordered_codes:
        bw, bh, xo, yo, pix = glyphs[code]
        if len(pix) != bw * bh:
            raise ValueError(f"Glyph {code:#x} pixel size mismatch: {len(pix)} != {bw}*{bh}")
        offs[code] = len(blob)
        blob.extend(struct.pack("<HBBBB", len(pix), bw, bh, xo, yo))
        blob.extend(pix)

    header = struct.pack(
        "<4sBBBBHHI",
        b"EXF1",
        font["cell_w"],
        font["cell_h"],
        font["half_w"],
        font["pad"],
        font["min_code"],
        max_c,
        font["reserved"],
    )
    table = struct.pack(f"<{max_c + 1}I", *offs)
    return header + table + bytes(blob)


def render_exf1_glyph_rgba(
    glyph: Tuple[int, int, int, int, bytes],
    cell_w: int,
    cell_h: int,
    fg_rgb=(255, 255, 255),
    outline_rgb=(12, 16, 26),
) -> Image.Image:
    bw, bh, xo, yo, pix = glyph
    canvas = np.zeros((cell_h, cell_w, 4), dtype=np.uint8)
    arr = np.frombuffer(pix, dtype=np.uint8).reshape(bh, bw)
    for r in range(bh):
        yy = yo + r
        if yy >= cell_h:
            break
        for c in range(bw):
            xx = xo + c
            if xx >= cell_w:
                break
            v = int(arr[r, c])
            if v == 0:
                continue
            alpha = min(255, round((v & 0x7F) * 255 / 100))
            if v & 0x80:
                canvas[yy, xx] = (fg_rgb[0], fg_rgb[1], fg_rgb[2], alpha)
            else:
                canvas[yy, xx] = (outline_rgb[0], outline_rgb[1], outline_rgb[2], alpha)
    return Image.fromarray(canvas, "RGBA")


def rasterize_exf1_glyph(
    char: str,
    cell_w: int,
    cell_h: int,
    ttf_font: ImageFont.FreeTypeFont,
    ref_box: Tuple[int, int, int, int],
) -> Tuple[int, int, int, int, bytes]:
    img = Image.new("L", (cell_w, cell_h), 0)
    draw = ImageDraw.Draw(img)
    ref_h = ref_box[3] - ref_box[1]
    base_y = (cell_h - ref_h) // 2 - ref_box[1]
    box = ttf_font.getbbox(char)
    if box is None:
        return (1, 1, 0, 0, b"\x00")
    gw = box[2] - box[0]
    x = (cell_w - gw) // 2 - box[0]
    y = base_y
    if y + box[1] < 1:
        y = 1 - box[1]
    if y + box[3] > cell_h - 1:
        y = (cell_h - 1) - box[3]
    draw.text((x, y), char, font=ttf_font, fill=255)

    fg = np.asarray(img, dtype=np.uint8)
    fg_100 = np.clip(
        np.round(np.round((fg.astype(np.float32) / 255.0) * 15.0) * (100.0 / 15.0)),
        0,
        100,
    ).astype(np.uint8)

    pad_fg = np.pad(fg_100, 1, mode="constant", constant_values=0)
    dilated = np.zeros_like(fg_100)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            shifted = pad_fg[1 + dy:1 + dy + cell_h, 1 + dx:1 + dx + cell_w]
            weight = 0.70 if (dx != 0 and dy != 0) else 0.90
            dilated = np.maximum(dilated, np.round(shifted * weight).astype(np.uint8))

    encoded = np.zeros((cell_h, cell_w), dtype=np.uint8)
    fg_mask = fg_100 > 0
    outline_mask = (~fg_mask) & (dilated > 0)
    encoded[fg_mask] = 0x80 | fg_100[fg_mask]
    encoded[outline_mask] = np.clip(dilated[outline_mask], 0, 100)

    ys, xs = np.nonzero(encoded)
    if len(xs) == 0:
        return (1, 1, 0, 0, b"\x00")
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    crop = np.ascontiguousarray(encoded[y0:y1, x0:x1])
    return (x1 - x0, y1 - y0, x0, y0, crop.tobytes())


def parse_tbl(data: bytes) -> List[Tuple[int, int]]:
    cnt = struct.unpack_from("<I", data, 0)[0]
    if len(data) != 4 + cnt * 4:
        raise ValueError(f"Invalid tbl size: {len(data)} vs {4 + cnt * 4}")
    return [struct.unpack_from("<HH", data, 4 + i * 4) for i in range(cnt)]


def build_tbl(pairs: Sequence[Tuple[int, int]]) -> bytes:
    out = bytearray(struct.pack("<I", len(pairs)))
    for sj, un in pairs:
        out.extend(struct.pack("<HH", sj, un))
    return bytes(out)


def collect_gb2312_chars() -> List[str]:
    chars: List[str] = []
    for b1 in range(0xB0, 0xF8):
        for b2 in range(0xA1, 0xFF):
            try:
                ch = bytes([b1, b2]).decode("gb2312")
                if "\u4e00" <= ch <= "\u9fff":
                    chars.append(ch)
            except UnicodeDecodeError:
                pass
    extras = "—…·“”‘’《》【】（）！？：；，。、～￥「」『』〇啰呣"
    for ch in extras:
        if ch not in chars:
            chars.append(ch)
    return chars


def collect_game_corpus_chars(game: str) -> Tuple[Set[int], Set[str], Set[str]]:
    json_path = TEXT_JSON_DIR / f"{game}_all_text_zh_jp.json"
    if not json_path.exists():
        raise FileNotFoundError(f"Missing required text baseline {json_path}; run extract_all_text.py first.")
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    cp932_codes: Set[int] = set()
    utf8_chars: Set[str] = set()
    all_chars: Set[str] = set()
    for rec in raw.get("entries", []):
        enc = rec.get("encoding", "")
        jp = rec.get("jp", "")
        for ch in jp:
            all_chars.add(ch)
            if enc == "utf-8":
                utf8_chars.add(ch)
            try:
                b = ch.encode("cp932")
                code = b[0] if len(b) == 1 else (b[0] << 8) | b[1]
                cp932_codes.add(code)
            except UnicodeEncodeError:
                pass
    return cp932_codes, utf8_chars, all_chars


def render_text_banner(
    text: str,
    font_dict: Dict,
    char_to_sjis: Dict[str, int],
    bg_rgb=(20, 30, 48),
    scale: int = 2,
) -> Image.Image:
    cw, ch, hw = font_dict["cell_w"], font_dict["cell_h"], font_dict["half_w"]
    glyphs = font_dict["glyphs"]
    pad = 12
    lines = text.splitlines()
    max_w = max(sum(hw if ord(c) < 0x80 else cw for c in ln) for ln in lines)
    canvas = Image.new("RGBA", (max_w + pad * 2, len(lines) * (ch + 6) + pad * 2), bg_rgb + (255,))
    y = pad
    for ln in lines:
        x = pad
        for c in ln:
            if c == " ":
                x += hw
                continue
            if c == "\u3000":
                x += cw
                continue
            code = ord(c) if ord(c) < 0x80 else char_to_sjis.get(c)
            if code is None:
                try:
                    b = c.encode("cp932")
                    code = b[0] if len(b) == 1 else (b[0] << 8) | b[1]
                except Exception:
                    code = None
            if code is not None and code in glyphs:
                gimg = render_exf1_glyph_rgba(glyphs[code], cw, ch)
                canvas.alpha_composite(gimg, (x, y))
            x += hw if ord(c) < 0x80 else cw
        y += ch + 6
    if scale > 1:
        canvas = canvas.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.NEAREST)
    return canvas


def build_game_fonts(prof: GameProfile, ttf_path: str) -> Dict:
    out_dir = FONT_DEMO_DIR / prof.key
    out_dir.mkdir(parents=True, exist_ok=True)

    with GameAssetStore(prof) as store:
        orig_fonts = {fn: store.read(fn) for fn in prof.font_files}
        orig_s2u = store.read("table_sjis2uni.tbl")
        orig_u2s = store.read("table_uni2sjis.tbl")

    # 1. Verify exact byte-for-byte identity round-trip
    parsed_fonts: Dict[str, Dict] = {}
    for fn, raw in orig_fonts.items():
        pf = parse_exf1(raw)
        if build_exf1(pf) != raw:
            raise RuntimeError(f"EXF1 identity mismatch on {prof.key}/{fn}")
        parsed_fonts[fn] = pf
    s2u_pairs = parse_tbl(orig_s2u)
    u2s_pairs = parse_tbl(orig_u2s)
    if build_tbl(s2u_pairs) != orig_s2u or build_tbl(u2s_pairs) != orig_u2s:
        raise RuntimeError(f"TBL identity mismatch on {prof.key}")

    orig_jp_sample = (
        f"{prof.title_jp} — EXF1 原版字库样本\n"
        "騎士団・迷宮探索・スペル・スキル・トラップ"
    )
    render_text_banner(orig_jp_sample, parsed_fonts[prof.font_files[0]], {}, scale=2).save(
        out_dir / "preview_original_glyphs.png"
    )

    # 2. Compute common/union glyph sets across all fonts of this game
    max_c = parsed_fonts[prof.font_files[0]]["max_code"]
    orig_common_sjis = set.intersection(*(set(pf["glyphs"].keys()) for pf in parsed_fonts.values()))
    orig_union_sjis = set.union(*(set(pf["glyphs"].keys()) for pf in parsed_fonts.values()))
    game_used_sjis, utf8_corpus_chars, _ = collect_game_corpus_chars(prof.key)

    canon_s2u: Dict[int, int] = {}
    canon_u2s: Dict[int, int] = {}
    for code in sorted(orig_union_sjis | {0x20, 0x8140} | set(range(0x00, 0x20))):
        raw_b = bytes([code]) if code < 0x100 else code.to_bytes(2, "big")
        try:
            ch = raw_b.decode("cp932")
            if len(ch) == 1:
                cp = ord(ch)
                canon_s2u[code] = cp
                if cp not in canon_u2s:
                    canon_u2s[cp] = code
        except UnicodeDecodeError:
            pass

    extra_utf8_needed: List[str] = []
    for ch in sorted(utf8_corpus_chars):
        cp = ord(ch)
        if cp < 0x20 or ch in (" ", "\u3000"):
            continue
        if cp in canon_u2s and canon_u2s[cp] in orig_common_sjis:
            continue
        orig_candidates = [sj for sj, un in u2s_pairs if un == cp and sj in orig_common_sjis]
        if orig_candidates:
            best_sj = orig_candidates[0]
            canon_u2s[cp] = best_sj
            canon_s2u[best_sj] = cp
            game_used_sjis.add(best_sj)
        else:
            extra_utf8_needed.append(ch)

    # 3. Allocate GB2312 + Chinese punctuation + extra UTF-8 corpus chars without colliding with game-used SJIS
    reserved_slots = {0x8140} | game_used_sjis | {
        canon_u2s[ord(c)] for c in utf8_corpus_chars if ord(c) in canon_u2s
    }
    valid_2b = [
        (lead << 8) | trail
        for lead in list(range(0x81, 0xA0)) + list(range(0xE0, 0xFC))
        for trail in list(range(0x40, 0x7F)) + list(range(0x80, 0xFD))
        if ((lead << 8) | trail) <= max_c
    ]
    free_slots = [c for c in valid_2b if c not in orig_union_sjis and c not in reserved_slots]
    reclaimable_ibm_slots = [
        c for c in valid_2b
        if 0xFA40 <= c <= max_c and c in orig_union_sjis and c not in reserved_slots
    ]
    slot_pool = free_slots + reclaimable_ibm_slots

    target_chars = collect_gb2312_chars()
    for ch in extra_utf8_needed:
        if ch not in target_chars:
            target_chars.append(ch)

    char_to_sjis: Dict[str, int] = {}
    cp932_reused_slots: Dict[str, int] = {}
    newly_allocated: Dict[str, int] = {}
    reclaimed_count = 0
    pool_idx = 0
    missing_chars: List[str] = []

    for ch in target_chars:
        cp = ord(ch)
        std_sj = canon_u2s.get(cp)
        if std_sj is not None and std_sj in orig_common_sjis and std_sj not in char_to_sjis.values():
            char_to_sjis[ch] = std_sj
            cp932_reused_slots[ch] = std_sj
        else:
            missing_chars.append(ch)

    used_allocated = set(char_to_sjis.values())
    for ch in missing_chars:
        while slot_pool[pool_idx] in used_allocated:
            pool_idx += 1
        code = slot_pool[pool_idx]
        pool_idx += 1
        if code in orig_union_sjis:
            reclaimed_count += 1
        char_to_sjis[ch] = code
        newly_allocated[ch] = code
        used_allocated.add(code)

    if len(set(char_to_sjis.values())) != len(target_chars):
        raise RuntimeError(f"Duplicate SJIS assignment detected in {prof.key}")
    if reserved_slots & set(newly_allocated.values()):
        raise RuntimeError(f"Newly allocated slot collided with reserved SJIS in {prof.key}")

    # 4. Render all target CJK Hanzi + newly allocated chars uniformly into EVERY font of this game
    unify_chars = {
        ch: sj for ch, sj in char_to_sjis.items()
        if ("\u4e00" <= ch <= "\u9fff") or (ch in newly_allocated)
    }
    font_reports = {}
    for fn, pf in parsed_fonts.items():
        cw, ch_h = pf["cell_w"], pf["cell_h"]
        ttf_size = max(11, ch_h - 3)
        ttf = ImageFont.truetype(ttf_path, ttf_size)
        ref_box = ttf.getbbox("汉")
        orig_g_cnt = len(pf["glyphs"])
        for char, sjis_code in unify_chars.items():
            pf["glyphs"][sjis_code] = rasterize_exf1_glyph(char, cw, ch_h, ttf, ref_box)
        # Also guarantee every canonical UTF-8 corpus glyph exists in this font
        for ch in sorted(utf8_corpus_chars):
            cp = ord(ch)
            if cp < 0x20 or ch in (" ", "\u3000"):
                continue
            sj = char_to_sjis.get(ch, canon_u2s.get(cp))
            if sj is not None and sj not in pf["glyphs"]:
                pf["glyphs"][sj] = rasterize_exf1_glyph(ch, cw, ch_h, ttf, ref_box)

        rebuilt_bytes = build_exf1(pf)
        reparsed = parse_exf1(rebuilt_bytes)
        if not all(code in reparsed["glyphs"] for code in char_to_sjis.values()):
            raise RuntimeError(f"Missing target glyph after rebuild in {prof.key}/{fn}")
        out_font = out_dir / fn
        out_font.write_bytes(rebuilt_bytes)
        font_reports[fn] = {
            "cell": [cw, ch_h],
            "half_w": pf["half_w"],
            "orig_bytes": len(orig_fonts[fn]),
            "rebuilt_bytes": len(rebuilt_bytes),
            "orig_glyphs": orig_g_cnt,
            "rebuilt_glyphs": len(reparsed["glyphs"]),
            "unified_cjk_glyphs": len(unify_chars),
            "output_path": str(out_font),
        }

    # 5. Build STRICTLY BIJECTIVE table_sjis2uni.tbl & table_uni2sjis.tbl (0 asymmetric entries)
    final_s2u: Dict[int, int] = dict(canon_s2u)
    final_u2s: Dict[int, int] = dict(canon_u2s)

    reassigned_sj = set(newly_allocated.values())
    for old_un, old_sj in list(final_u2s.items()):
        if old_sj in reassigned_sj:
            del final_u2s[old_un]
    for old_sj in reassigned_sj:
        final_s2u.pop(old_sj, None)

    for ch, sj in char_to_sjis.items():
        cp = ord(ch)
        prev_sj = final_u2s.get(cp)
        if prev_sj is not None and prev_sj != sj and final_s2u.get(prev_sj) == cp:
            del final_s2u[prev_sj]
        final_s2u[sj] = cp
        final_u2s[cp] = sj

    asymmetric = [un for un, sj in final_u2s.items() if final_s2u.get(sj) != un]
    if asymmetric:
        raise RuntimeError(f"Found {len(asymmetric)} asymmetric u2s->s2u entries in {prof.key}")

    s2u_compat_aliases = [
        (sj, un, final_u2s.get(un))
        for sj, un in final_s2u.items()
        if final_u2s.get(un) != sj
    ]

    new_s2u_pairs = sorted(final_s2u.items(), key=lambda kv: kv[0])
    new_u2s_pairs = sorted([(sj, un) for un, sj in final_u2s.items()], key=lambda x: (x[1], x[0]))

    if not all(new_s2u_pairs[i][0] < new_s2u_pairs[i + 1][0] for i in range(len(new_s2u_pairs) - 1)):
        raise RuntimeError("table_sjis2uni.tbl not strictly sorted")
    if not all(new_u2s_pairs[i][1] < new_u2s_pairs[i + 1][1] for i in range(len(new_u2s_pairs) - 1)):
        raise RuntimeError("table_uni2sjis.tbl has duplicate or unsorted keys")

    # Verify target chars & UTF-8 corpus chars across ALL fonts of this game
    for ch in target_chars:
        cp = ord(ch)
        sj = final_u2s[cp]
        if final_s2u[sj] != cp or any(sj not in pf["glyphs"] for pf in parsed_fonts.values()):
            raise RuntimeError(f"Target char failed verification in {prof.key}: {ch!r}")

    utf8_verified = 0
    for ch in sorted(utf8_corpus_chars):
        cp = ord(ch)
        if cp < 0x20 or ch in (" ", "\u3000"):
            continue
        if cp not in final_u2s:
            raise RuntimeError(f"UTF-8 corpus char missing in {prof.key}: {ch!r} (U+{cp:04X})")
        sj = final_u2s[cp]
        if final_s2u[sj] != cp or any(sj not in pf["glyphs"] for pf in parsed_fonts.values()):
            raise RuntimeError(f"UTF-8 corpus char failed verification in {prof.key}: {ch!r} -> {sj:#x}")
        utf8_verified += 1

    (out_dir / "table_sjis2uni.tbl").write_bytes(build_tbl(new_s2u_pairs))
    (out_dir / "table_uni2sjis.tbl").write_bytes(build_tbl(new_u2s_pairs))

    charmap_payload = {
        "game": prof.key,
        "ttf_source": ttf_path,
        "max_code": f"0x{max_c:04X}",
        "total_mapped_chars": len(char_to_sjis),
        "cp932_verified_slots": len(cp932_reused_slots),
        "newly_allocated_slots": len(newly_allocated),
        "reclaimed_unused_ibm_slots": reclaimed_count,
        "u2s_asymmetric_entries": 0,
        "s2u_compat_aliases": len(s2u_compat_aliases),
        "verified_utf8_corpus_chars": utf8_verified,
        "char_to_sjis": char_to_sjis,
        "newly_allocated": newly_allocated,
    }
    (out_dir / "custom_charmap.json").write_text(
        json.dumps(charmap_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 6. Render unified Chinese preview banners
    zh_sample = (
        f"PCSG01281 [{prof.key}] {prof.title_jp} — 简体中文字库闭环实测\n"
        "苍翼的骑士、圆桌骑士团、新释·剑之街的异邦人、迷宫探索与任务！\n"
        "冲突与补字校验：凍－阳阴证节跑碰糙蹭踌靛陡糕胳菇郝腊磷萌篇 啰呣 — 零错字！\n"
        "常用简体：爱帮备办长车产从达电东发风关国过汉华会机几见进经开来乐里龙门面灭难气千亲让认杀声师时实书术说体头图为问无习系现响写谢兴学压严阳样业义艺议阴应优与语远运杂战张这真证只织职执质专转装总"
    )
    previews = [str(out_dir / "preview_original_glyphs.png")]
    for fn in prof.font_files:
        stem = Path(fn).stem.replace("fontdata_", "")
        p_out = out_dir / f"preview_chinese_glyphs_{stem}.png"
        render_text_banner(zh_sample, parsed_fonts[fn], char_to_sjis, scale=2).save(p_out)
        previews.append(str(p_out))

    print(
        f"[{prof.key}] EXF1+TBL PASS: target={len(target_chars)} "
        f"(cp932={len(cp932_reused_slots)}, new={len(newly_allocated)}, ibm_reclaimed={reclaimed_count}), "
        f"utf8_corpus={utf8_verified}, u2s_asymmetric=0, s2u_compat_aliases={len(s2u_compat_aliases)}"
    )
    return {
        "game": prof.key,
        "title_jp": prof.title_jp,
        "exf1_identity_roundtrip": "PASS",
        "tbl_identity_roundtrip": "PASS",
        "ttf_source": ttf_path,
        "gb2312_and_punct_target": len(target_chars),
        "cp932_verified_slots": len(cp932_reused_slots),
        "newly_allocated_slots": len(newly_allocated),
        "reclaimed_unused_ibm_slots": reclaimed_count,
        "u2s_asymmetric_entries": 0,
        "s2u_compat_aliases": len(s2u_compat_aliases),
        "verified_utf8_corpus_chars": utf8_verified,
        "coverage_percent": 100.0,
        "fonts": font_reports,
        "tables": {
            "table_sjis2uni.tbl": {
                "orig_pairs": len(s2u_pairs),
                "rebuilt_pairs": len(new_s2u_pairs),
                "path": str(out_dir / "table_sjis2uni.tbl"),
            },
            "table_uni2sjis.tbl": {
                "orig_pairs": len(u2s_pairs),
                "rebuilt_pairs": len(new_u2s_pairs),
                "path": str(out_dir / "table_uni2sjis.tbl"),
            },
        },
        "charmap_path": str(out_dir / "custom_charmap.json"),
        "previews": previews,
    }


def main() -> None:
    FONT_DEMO_DIR.mkdir(parents=True, exist_ok=True)
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    ttf_path = pick_chinese_ttf()
    print(f"Using Chinese TTF: {ttf_path}")

    report = {
        "title_id": "PCSG01281",
        "app_ver": "01.10",
        "ttf_source": ttf_path,
        "games": {
            "nsor": build_game_fonts(PROFILES["nsor"], ttf_path),
            "nsoa": build_game_fonts(PROFILES["nsoa"], ttf_path),
        },
    }
    (ANALYSIS_DIR / "font_analysis_and_roundtrip.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("ALL PCSG01281 (nsor + nsoa) FONT & TBL PIPELINES COMPLETED!")


if __name__ == "__main__":
    main()
