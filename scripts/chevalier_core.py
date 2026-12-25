"""Core binary codecs and container readers/writers for PCSG01281 (APP_VER 01.10).

PCSG01281 ("Savior of Sapphire Wings" / 蒼き翼のシュバリエ) is an official 2-in-1 Experience Inc.
PS Vita release containing two games sharing the exact same engine & codecs:
- `nsor`: Savior of Sapphire Wings (蒼き翼のシュバリエ) — `eboot.bin` + `nsor/` + `NPWR18000_00`
- `nsoa`: Stranger of Sword City Revisited (新釈・剣の街の異邦人) — `nsoa.self` + root `/` + `NPWR10902_00`

Covers:
- PSARC v1.4 (zlib, flags=1, uppercase MD5 path digests) reader & writer
- Active-asset loader honoring 01.10 loose-file overrides over `image.pac`
- YPAC v1 (0x410 header) and v2 (0x10 header) reader & writer
- Experience 16-bit token LZSS + 256-byte substitution table + 0xFFFFFFFF raw-header codec
- GPD / LOD table reader & writer
- Tutorial page-table container reader & writer
- `param.sfo` and `TROPHY.TRP` readers
"""
from __future__ import annotations

import hashlib
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

def _load_dotenv(repo_root: Path) -> None:
    env_file = repo_root / ".env"
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


PROJECT_ROOT = Path(__file__).resolve().parent.parent
_load_dotenv(PROJECT_ROOT)
GAME_ROOT = Path(os.environ.get("CHEVALIER_GAME_ROOT", r"e:\PSV游戏\苍翼的骑士"))
PCSG_DIR = GAME_ROOT / "PCSG01281"
DECRYPTED_DIR = GAME_ROOT / "解密eboot" / "PCSG01281"

PARAM_SFO_PATH = PCSG_DIR / "sce_sys" / "param.sfo"


@dataclass(frozen=True)
class GameProfile:
    key: str
    title_jp: str
    title_en: str
    pac_path: Path
    sound_pac_path: Path
    eboot_path: Path
    enc_table_offset: int
    dec_table_offset: int
    trophy_trp_path: Path
    loose_overrides: Dict[str, Path]
    loose_pngs: Tuple[Path, ...]
    font_files: Tuple[str, ...]
    tutorial_name: str


PROFILES: Dict[str, GameProfile] = {
    "nsor": GameProfile(
        key="nsor",
        title_jp="蒼き翼のシュバリエ",
        title_en="Savior of Sapphire Wings",
        pac_path=PCSG_DIR / "nsor" / "image.pac",
        sound_pac_path=PCSG_DIR / "nsor" / "sound.pac",
        eboot_path=DECRYPTED_DIR / "eboot.bin",
        enc_table_offset=0x20AB4C,
        dec_table_offset=0x20AC4C,
        trophy_trp_path=PCSG_DIR / "sce_sys" / "trophy" / "NPWR18000_00" / "TROPHY.TRP",
        loose_overrides={
            "event_script.dat": PCSG_DIR / "nsor" / "event_script.dat",
            "table_tablepack.hed": PCSG_DIR / "nsor" / "table_tablepack.hed",
            "table_tablepack.dat": PCSG_DIR / "nsor" / "table_tablepack.dat",
            "tutorial.dat": PCSG_DIR / "nsor" / "tutorial.dat",
            "graphic_ed_ep_111.exg": PCSG_DIR / "nsor" / "graphic_ed_ep_111.exg",
        },
        loose_pngs=(
            PCSG_DIR / "nsor" / "overlay_ss.png",
            PCSG_DIR / "nsor" / "save00.png",
            PCSG_DIR / "nsor" / "save01.png",
        ),
        font_files=("fontdata_fontdata01.exp", "fontdata_fontdata02.exp"),
        tutorial_name="tutorial.dat",
    ),
    "nsoa": GameProfile(
        key="nsoa",
        title_jp="新釈・剣の街の異邦人",
        title_en="Stranger of Sword City Revisited",
        pac_path=PCSG_DIR / "image.pac",
        sound_pac_path=PCSG_DIR / "sound.pac",
        eboot_path=DECRYPTED_DIR / "nsoa.self",
        enc_table_offset=0x1DE584,
        dec_table_offset=0x1DE684,
        trophy_trp_path=PCSG_DIR / "sce_sys" / "trophy" / "NPWR10902_00" / "TROPHY.TRP",
        loose_overrides={
            "event_script.dat": PCSG_DIR / "event_script.dat",
            "table_tablepack.hed": PCSG_DIR / "table_tablepack.hed",
            "table_tablepack.dat": PCSG_DIR / "table_tablepack.dat",
            "graphic_pc_portrait.hed": PCSG_DIR / "graphic_pc_portrait.hed",
            "graphic_pc_portrait.dat": PCSG_DIR / "graphic_pc_portrait.dat",
        },
        loose_pngs=(
            PCSG_DIR / "overlay_ss.png",
            PCSG_DIR / "save00.png",
            PCSG_DIR / "save01.png",
            PCSG_DIR / "save01tri.png",
        ),
        font_files=("fontdata_fontdata01.exp", "fontdata_fontdata02.exp"),
        tutorial_name="help_tutorial.dat",
    ),
}

_CACHED_TABLES: Dict[str, Tuple[bytes, bytes]] = {}


def get_substitution_tables(game: str = "nsor") -> Tuple[bytes, bytes]:
    """Return (enc_table, dec_table) read directly from the verified decrypted executable."""
    if game not in _CACHED_TABLES:
        prof = PROFILES[game]
        raw = prof.eboot_path.read_bytes()
        enc = raw[prof.enc_table_offset:prof.enc_table_offset + 256]
        dec = raw[prof.dec_table_offset:prof.dec_table_offset + 256]
        if len(set(enc)) != 256 or len(set(dec)) != 256:
            raise ValueError(f"Invalid substitution table in {prof.eboot_path}")
        if any(dec[enc[i]] != i for i in range(256)):
            raise ValueError(f"Substitution tables are not exact inverses in {prof.eboot_path}")
        _CACHED_TABLES[game] = (enc, dec)
    return _CACHED_TABLES[game]


# ---------------------------------------------------------------------------
# PSARC v1.4 (flags=1, uppercase MD5)
# ---------------------------------------------------------------------------

class PsarcArchive:
    """Strict reader for PSV PSARC v1.4 archives (zlib, flags=0 or flags=1)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._fp = self.path.open("rb")
        hdr = self._fp.read(32)
        (
            magic,
            maj,
            minv,
            comp,
            self.toc_len,
            self.entry_size,
            self.count,
            self.block_size,
            self.flags,
        ) = struct.unpack(">4sHH4s5I", hdr)
        if magic != b"PSAR" or (maj, minv) != (1, 4) or comp != b"zlib":
            raise ValueError(f"Unsupported PSARC header: {magic!r} v{maj}.{minv} {comp!r}")
        if self.entry_size != 30 or self.block_size != 65536:
            raise ValueError(f"Unsupported PSARC geometry: entry_size={self.entry_size} block={self.block_size}")
        recs = self._fp.read(self.count * 30)
        tbl_len = self.toc_len - 32 - len(recs)
        self.blocks = struct.unpack(f">{tbl_len // 2}H", self._fp.read(tbl_len))
        self.entries = []
        for i in range(self.count):
            r = recs[i * 30:(i + 1) * 30]
            self.entries.append({
                "index": i,
                "digest": r[:16],
                "block_index": int.from_bytes(r[16:20], "big"),
                "size": int.from_bytes(r[20:25], "big"),
                "offset": int.from_bytes(r[25:30], "big"),
            })
        self.names: List[str] = self.read_by_index(0).decode("utf-8").splitlines()
        if len(self.names) != self.count - 1:
            raise ValueError(f"Manifest line count mismatch: {len(self.names)} vs {self.count - 1}")
        self.name_to_index: Dict[str, int] = {nm: i + 1 for i, nm in enumerate(self.names)}

    def close(self) -> None:
        if self._fp:
            self._fp.close()
            self._fp = None

    def __enter__(self) -> "PsarcArchive":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def verify_digests(self) -> int:
        bad = 0
        for nm, entry in zip(self.names, self.entries[1:]):
            key = nm.upper().encode("utf-8") if self.flags & 1 else nm.encode("utf-8")
            if hashlib.md5(key).digest() != entry["digest"]:
                bad += 1
        return bad

    def read_by_index(self, idx: int) -> bytes:
        entry = self.entries[idx]
        sz = entry["size"]
        bi = entry["block_index"]
        self._fp.seek(entry["offset"])
        out = bytearray()
        nblk = (sz + self.block_size - 1) // self.block_size
        for k in range(nblk):
            exp = min(self.block_size, sz - len(out))
            stored = self.blocks[bi + k] or self.block_size
            raw = self._fp.read(stored)
            if len(raw) != stored:
                raise IOError(f"Short read in PSARC entry {idx} block {k}")
            if stored == exp:
                out.extend(raw)
            else:
                dec = zlib.decompress(raw)
                if len(dec) != exp:
                    raise ValueError(f"Block size mismatch in entry {idx} block {k}: {len(dec)} != {exp}")
                out.extend(dec)
        if len(out) != sz:
            raise ValueError(f"Entry {idx} size mismatch: {len(out)} != {sz}")
        return bytes(out)

    def read(self, name: str) -> bytes:
        return self.read_by_index(self.name_to_index[name])


class GameAssetStore:
    """Unified read-only asset view honoring 01.10 loose overrides over PSARC image.pac."""

    def __init__(self, profile: GameProfile):
        self.profile = profile
        self.arc = PsarcArchive(profile.pac_path)
        self.active_sources: Dict[str, str] = {nm: "pac" for nm in self.arc.names}
        for nm, lp in profile.loose_overrides.items():
            if lp.exists():
                self.active_sources[nm] = "loose"

    def close(self) -> None:
        self.arc.close()

    def __enter__(self) -> "GameAssetStore":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def names(self) -> List[str]:
        return sorted(self.active_sources.keys())

    def source_kind(self, name: str) -> str:
        return self.active_sources[name]

    def read(self, name: str) -> bytes:
        if self.active_sources.get(name) == "loose":
            return self.profile.loose_overrides[name].read_bytes()
        return self.arc.read(name)


def build_psarc(
    items: Sequence[Tuple[str, bytes]],
    out_path: Path,
    flags: int = 1,
    block_size: int = 65536,
    zlib_level: int = 6,
    compress_entries: bool = False,
    align_entries: int = 0,
) -> Dict[str, int]:
    """Pack (name, data) pairs into a standard PSARC v1.4 archive (zlib, flags=1 uppercase MD5)."""
    manifest = "\n".join(name for name, _ in items).encode("utf-8")
    all_blobs: List[Tuple[bytes, bytes, bool]] = [(bytes(16), manifest, True)]
    for name, data in items:
        key = name.upper().encode("utf-8") if flags & 1 else name.encode("utf-8")
        all_blobs.append((hashlib.md5(key).digest(), data, compress_entries))

    block_sizes: List[int] = []
    compressed_chunks: List[bytes] = []
    entry_meta: List[Tuple[bytes, int, int, int]] = []
    rel_offset = 0

    for digest, blob, do_compress in all_blobs:
        if align_entries and rel_offset % align_entries != 0:
            pad_len = align_entries - (rel_offset % align_entries)
            compressed_chunks.append(b"\x00" * pad_len)
            rel_offset += pad_len
        bi = len(block_sizes)
        entry_meta.append((digest, bi, len(blob), rel_offset))
        for pos in range(0, len(blob), block_size):
            chunk = blob[pos:pos + block_size]
            if do_compress:
                comp = zlib.compress(chunk, zlib_level)
                stored = comp if len(comp) < len(chunk) else chunk
            else:
                stored = chunk
            sz_field = 0 if len(stored) == block_size else len(stored)
            block_sizes.append(sz_field)
            compressed_chunks.append(stored)
            rel_offset += len(stored)

    count = len(all_blobs)
    toc_len = 32 + count * 30 + len(block_sizes) * 2
    header = struct.pack(">4sHH4s5I", b"PSAR", 1, 4, b"zlib", toc_len, 30, count, block_size, flags)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    with tmp_path.open("wb") as f:
        f.write(header)
        for digest, bi, ulen, roff in entry_meta:
            abs_off = toc_len + roff
            f.write(digest)
            f.write(bi.to_bytes(4, "big"))
            f.write(ulen.to_bytes(5, "big"))
            f.write(abs_off.to_bytes(5, "big"))
        if block_sizes:
            f.write(struct.pack(f">{len(block_sizes)}H", *block_sizes))
        for ch in compressed_chunks:
            f.write(ch)
    tmp_path.replace(out_path)
    return {"entries": len(items), "blocks": len(block_sizes), "toc_len": toc_len, "total_bytes": toc_len + rel_offset}


# ---------------------------------------------------------------------------
# YPAC (.hed + .dat) v1 & v2
# ---------------------------------------------------------------------------

def parse_ypac(hed: bytes, dat: bytes) -> Tuple[int, bytes, List[Tuple[str, bytes, bytes]]]:
    """Parse YPAC v1/v2 container -> (version, header_prefix, [(name, raw_name_64b, payload)])."""
    if len(hed) < 16 or hed[:4] != b"YPAC":
        raise ValueError("Invalid YPAC magic")
    ver, declared, stride = struct.unpack_from("<III", hed, 4)
    if stride != 72 or ver not in (1, 2):
        raise ValueError(f"Unsupported YPAC version={ver} stride={stride}")
    hdr_sz = 0x410 if ver == 1 else 0x10
    if (len(hed) - hdr_sz) % 72 != 0:
        raise ValueError("YPAC header size not aligned to 72-byte entries")
    count = (len(hed) - hdr_sz) // 72
    if declared != count:
        raise ValueError(f"YPAC count mismatch: declared={declared} actual={count}")
    entries: List[Tuple[str, bytes, bytes]] = []
    for i in range(count):
        row = hdr_sz + i * 72
        raw_name = hed[row:row + 64]
        name = raw_name.split(b"\0", 1)[0].decode("ascii")
        sz, off = struct.unpack_from("<II", hed, row + 64)
        if off + sz > len(dat):
            raise ValueError(f"YPAC entry {name!r} out of bounds: {off}+{sz} > {len(dat)}")
        entries.append((name, raw_name, dat[off:off + sz]))
    return ver, hed[:hdr_sz], entries


def rebuild_ypac(hed: bytes, dat: bytes, replacements: Dict[str, bytes]) -> Tuple[bytes, bytes]:
    ver, prefix, entries = parse_ypac(hed, dat)
    unknown = set(replacements) - {nm for nm, _, _ in entries}
    if unknown:
        raise ValueError(f"Unknown YPAC replacement entries: {sorted(unknown)}")
    new_hed = bytearray(prefix)
    new_dat = bytearray()
    for nm, raw_name, payload in entries:
        blob = replacements.get(nm, payload)
        off = len(new_dat)
        new_hed.extend(raw_name)
        new_hed.extend(struct.pack("<II", len(blob), off))
        new_dat.extend(blob)
    return bytes(new_hed), bytes(new_dat)


# ---------------------------------------------------------------------------
# Experience 16-bit token LZSS + 256-byte substitution table + 0xFFFFFFFF raw
# ---------------------------------------------------------------------------

def decode_token(raw: bytes, dec_table: Optional[bytes] = None) -> bytes:
    """Decode an Experience 16-bit token-LZSS stream (also handles 0xFFFFFFFF uncompressed flag)."""
    if dec_table is None:
        _, dec_table = get_substitution_tables("nsor")
    length, cnt = struct.unpack_from("<II", raw, 0)
    if cnt == 0xFFFFFFFF:
        if len(raw) < 8 + length:
            raise ValueError(f"Truncated raw-header stream: {len(raw)} < {8 + length}")
        return raw[8:8 + length]
    pos = 8
    out = bytearray()
    flags = 0
    for idx in range(cnt):
        if idx % 16 == 0:
            flags = struct.unpack_from("<H", raw, pos)[0]
            pos += 2
        word = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if (flags >> (idx % 16)) & 1:
            dist = word >> 7
            size = word & 0x7F
            if not dist or not size or dist * 2 > len(out):
                raise ValueError(f"Invalid LZSS match at token {idx}: dist={dist} size={size} out={len(out)}")
            for _ in range(size * 2):
                out.append(out[-dist * 2])
        else:
            out.append(dec_table[word & 0xFF])
            out.append(dec_table[word >> 8])
    if pos != len(raw) or not (length <= len(out) <= length + 1):
        raise ValueError(f"Token stream bounds mismatch: pos={pos}/{len(raw)} out={len(out)} len={length}")
    return bytes(out[:length])


def encode_token(data: bytes, enc_table: Optional[bytes] = None, compress: bool = True) -> bytes:
    """Encode bytes into Experience 16-bit token-LZSS + byte-substituted format."""
    if enc_table is None:
        enc_table, _ = get_substitution_tables("nsor")
    orig_len = len(data)
    padded = data + (b"\0" if orig_len % 2 else b"")
    nwords = len(padded) // 2
    words = [struct.unpack_from("<H", padded, i * 2)[0] for i in range(nwords)]

    tokens: List[Tuple[bool, int]] = []
    if not compress:
        for i in range(0, len(padded), 2):
            w = enc_table[padded[i]] | (enc_table[padded[i + 1]] << 8)
            tokens.append((False, w))
    else:
        buckets: Dict[Tuple[int, int], List[int]] = {}
        i = 0
        while i < nwords:
            best_len = 0
            best_dist = 0
            if i + 1 < nwords:
                key = (words[i], words[i + 1])
                cands = buckets.get(key)
                if cands:
                    min_pos = max(0, i - 511)
                    max_l = min(127, nwords - i)
                    for pos_c in reversed(cands[-32:]):
                        if pos_c < min_pos:
                            break
                        dist = i - pos_c
                        ml = 2
                        while ml < max_l and words[i + ml] == words[pos_c + (ml % dist)]:
                            ml += 1
                        if ml > best_len:
                            best_len = ml
                            best_dist = dist
                            if ml == max_l:
                                break
            if best_len >= 2:
                tokens.append((True, (best_dist << 7) | best_len))
                end_i = min(i + best_len, nwords - 1)
                for p in range(i, end_i):
                    k = (words[p], words[p + 1])
                    lst = buckets.setdefault(k, [])
                    lst.append(p)
                    if len(lst) > 64:
                        del lst[:-32]
                i += best_len
            else:
                b0 = padded[i * 2]
                b1 = padded[i * 2 + 1]
                tokens.append((False, enc_table[b0] | (enc_table[b1] << 8)))
                if i + 1 < nwords:
                    k = (words[i], words[i + 1])
                    lst = buckets.setdefault(k, [])
                    lst.append(i)
                    if len(lst) > 64:
                        del lst[:-32]
                i += 1

    out = bytearray(struct.pack("<II", orig_len, len(tokens)))
    for grp_start in range(0, len(tokens), 16):
        grp = tokens[grp_start:grp_start + 16]
        flags = 0
        for bit, (is_m, _) in enumerate(grp):
            if is_m:
                flags |= 1 << bit
        out.extend(struct.pack("<H", flags))
        for _, val in grp:
            out.extend(struct.pack("<H", val))
    return bytes(out)


# ---------------------------------------------------------------------------
# Page-table text containers (tutorial.dat / help_tutorial.dat)
# ---------------------------------------------------------------------------

def parse_page_container(
    data: bytes,
    decode_fn: Optional[Callable[[bytes], str]] = None,
) -> List[Tuple[int, int, List[str]]]:
    """Parse Experience page-table container -> list of (flag_u16, entry_count, lines)."""
    page_cnt = struct.unpack_from("<I", data, 0)[0]
    offs = list(struct.unpack_from(f"<{page_cnt}I", data, 4))
    pages: List[Tuple[int, int, List[str]]] = []
    for i in range(page_cnt):
        start = offs[i]
        end = offs[i + 1] if i + 1 < page_cnt else len(data)
        if end < start or end > len(data):
            raise ValueError(f"Invalid page bounds at page {i}: {start}..{end} / {len(data)}")
        chunk = data[start:end]
        flag, line_cnt = struct.unpack_from("<HH", chunk, 0)
        line_offs = list(struct.unpack_from(f"<{line_cnt}H", chunk, 4))
        lines: List[str] = []
        for lo in line_offs:
            if lo == 0:
                lines.append("")
                continue
            if lo >= len(chunk):
                raise ValueError(f"Line offset out of bounds at page {i}: {lo} >= {len(chunk)}")
            nul = chunk.find(b"\0", lo)
            raw_s = chunk[lo:] if nul == -1 else chunk[lo:nul]
            lines.append(decode_fn(raw_s) if decode_fn is not None else raw_s.decode("cp932"))
        pages.append((flag, line_cnt, lines))
    return pages


def build_page_container(
    pages: Sequence[Tuple[int, int, Sequence[str]]],
    encode_fn: Callable[[str], bytes],
) -> bytes:
    """Rebuild page-table container preserving original line counts, empty-slot markers, and 4B alignment."""
    page_blobs: List[bytes] = []
    for flag, line_cnt, lines in pages:
        if len(lines) != line_cnt:
            raise ValueError(f"Page line count mismatch: {len(lines)} != {line_cnt}")
        hdr_len = 4 + line_cnt * 2
        text_buf = bytearray()
        line_offs: List[int] = []
        for idx, s in enumerate(lines):
            if idx == 1 and s == "":
                line_offs.append(0)
                continue
            enc = encode_fn(s)
            line_offs.append(hdr_len + len(text_buf))
            text_buf.extend(enc + b"\0")
        blob = bytearray(struct.pack("<HH", flag, line_cnt))
        blob.extend(struct.pack(f"<{line_cnt}H", *line_offs))
        blob.extend(text_buf)
        while len(blob) % 4 != 0:
            blob.append(0)
        page_blobs.append(bytes(blob))

    base = 4 + len(page_blobs) * 4
    offs: List[int] = []
    cur = base
    for b in page_blobs:
        offs.append(cur)
        cur += len(b)
    out = bytearray(struct.pack("<I", len(page_blobs)))
    out.extend(struct.pack(f"<{len(offs)}I", *offs))
    for b in page_blobs:
        out.extend(b)
    return bytes(out)


# ---------------------------------------------------------------------------
# param.sfo & TROPHY.TRP readers
# ---------------------------------------------------------------------------

def parse_param_sfo(path: Path = PARAM_SFO_PATH) -> Dict[str, object]:
    raw = path.read_bytes()
    magic, ver, key_off, data_off, cnt = struct.unpack_from("<4sIIII", raw, 0)
    if magic != b"\x00PSF":
        raise ValueError(f"Invalid PSF magic: {magic!r}")
    out: Dict[str, object] = {}
    for i in range(cnt):
        k_off, fmt, d_len, d_max, d_off = struct.unpack_from("<HHIII", raw, 20 + i * 16)
        k_end = raw.index(b"\x00", key_off + k_off)
        key = raw[key_off + k_off:k_end].decode("utf-8")
        v_raw = raw[data_off + d_off:data_off + d_off + d_len]
        if fmt in (0x0204, 0x0004):
            out[key] = v_raw.rstrip(b"\x00").decode("utf-8")
        elif fmt == 0x0404 and len(v_raw) == 4:
            out[key] = struct.unpack("<I", v_raw)[0]
        else:
            out[key] = v_raw.hex()
    return out


def parse_trophy_trp(path: Path) -> List[Tuple[str, bytes]]:
    raw = path.read_bytes()
    magic, ver, fsz, cnt, esz, _dev = struct.unpack_from(">4sIQIII", raw, 0)
    if magic != b"\xdc\xa2M\x00":
        raise ValueError(f"Invalid TRP magic: {magic!r}")
    items: List[Tuple[str, bytes]] = []
    for i in range(cnt):
        off = 0x40 + i * esz
        nm = raw[off:off + 32].split(b"\x00", 1)[0].decode("ascii")
        foff, fsize = struct.unpack_from(">QQ", raw, off + 32)
        items.append((nm, raw[foff:foff + fsize]))
    return items
