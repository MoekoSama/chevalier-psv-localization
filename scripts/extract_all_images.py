"""Full image extraction for PCSG01281 (APP_VER 01.10) across `nsor`, `nsoa`, `sce_sys`, and `TROPHY.TRP`.

Honors 01.10 loose-file overrides (`nsor/graphic_ed_ep_111.exg`, `graphic_pc_portrait.hed/.dat`),
decodes every EXGr frame (fmt=0 BGRA32 & fmt=7 BMP8+Alpha), copies native PNGs, extracts all
trophy icons, validates path safety & case-collision uniqueness, and writes `analysis/image_manifest.json`
and `analysis/image_summary.json`.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
from PIL import Image

from chevalier_core import (
    PCSG_DIR,
    PROFILES,
    PROJECT_ROOT,
    GameAssetStore,
    parse_trophy_trp,
    parse_ypac,
)
from exg_codec import decode_exg_frame, parse_exg_with_tail

OUT_IMG_DIR = PROJECT_ROOT / "outputs" / "images"
ANALYSIS_DIR = PROJECT_ROOT / "analysis"


def _safe_rel_path(root: Path, *parts: str) -> Path:
    out = root
    for p in parts:
        cleaned = p.replace("\\", "/").lstrip("/")
        if ".." in Path(cleaned).parts:
            raise ValueError(f"Path traversal rejected: {p!r}")
        out = out / cleaned
    resolved = out.resolve()
    if root.resolve() not in resolved.parents and resolved != root.resolve():
        raise ValueError(f"Output path escaped root: {resolved}")
    return out


def _save_exg_frames(
    game: str,
    source_type: str,
    container: str,
    entry_name: str,
    raw: bytes,
    out_dir: Path,
    stem: str,
    manifest: List[Dict[str, Any]],
    seen_paths_ci: set,
) -> int:
    frames, tail = parse_exg_with_tail(raw)
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    multi = len(frames) > 1
    for meta, payload in frames:
        img = decode_exg_frame(meta, payload)
        fname = f"{stem}_f{meta.index:03d}.png" if multi else f"{stem}.png"
        out_path = _safe_rel_path(OUT_IMG_DIR, str(out_dir.relative_to(OUT_IMG_DIR)), fname)
        ci_key = str(out_path).lower()
        if ci_key in seen_paths_ci:
            raise RuntimeError(f"Case-insensitive output path collision: {out_path}")
        seen_paths_ci.add(ci_key)
        img.save(out_path)

        alpha = np.asarray(img, dtype=np.uint8)[:, :, 3]
        supports_alpha = (meta.fmt == 0) or (meta.fmt == 7 and meta.f2 == 1)
        has_trans = bool(np.any(alpha < 255))
        manifest.append({
            "game": game,
            "source_type": source_type,
            "container": container,
            "entry": entry_name,
            "frame": meta.index,
            "frame_count": len(frames),
            "fmt": meta.fmt,
            "f1": meta.f1,
            "f2": meta.f2,
            "w": meta.w,
            "h": meta.h,
            "cx": meta.cx,
            "cy": meta.cy,
            "cw": meta.cw,
            "ch": meta.ch,
            "container_tail_bytes": len(tail),
            "supports_alpha": supports_alpha,
            "has_transparent_pixels": has_trans,
            "output_path": str(out_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        })
        saved += 1
    return saved


def _register_native_png(
    game: str,
    source_type: str,
    container: str,
    entry_name: str,
    raw: bytes,
    out_path: Path,
    manifest: List[Dict[str, Any]],
    seen_paths_ci: set,
) -> None:
    ci_key = str(out_path).lower()
    if ci_key in seen_paths_ci:
        raise RuntimeError(f"Case-insensitive output path collision: {out_path}")
    seen_paths_ci.add(ci_key)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    with Image.open(out_path) as im:
        w, h = im.size
        rgba = im.convert("RGBA")
        has_trans = bool(np.any(np.asarray(rgba, dtype=np.uint8)[:, :, 3] < 255))
        supports_alpha = im.mode in ("RGBA", "LA", "PA") or ("transparency" in im.info)
    manifest.append({
        "game": game,
        "source_type": source_type,
        "container": container,
        "entry": entry_name,
        "frame": 0,
        "frame_count": 1,
        "fmt": "png",
        "w": w,
        "h": h,
        "supports_alpha": supports_alpha,
        "has_transparent_pixels": has_trans,
        "output_path": str(out_path.relative_to(PROJECT_ROOT)).replace("\\", "/"),
    })


def _guard_existing_images(out_dir: Path, force: bool) -> None:
    """Refuse to overwrite an existing non-empty image export directory unless --force is passed."""
    if force or not out_dir.exists():
        return
    existing = next(out_dir.rglob("*.png"), None)
    if existing is not None:
        raise RuntimeError(
            f"Refusing to overwrite existing PNG files under {out_dir} (e.g. {existing}); "
            "keep edited PNGs in a separate directory or pass --force to overwrite."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract all PCSG01281 PNG images with overwrite protection.")
    parser.add_argument("--force", action="store_true", help="Allow overwriting existing PNG files under outputs/images")
    args = parser.parse_args()

    _guard_existing_images(OUT_IMG_DIR, args.force)
    OUT_IMG_DIR.mkdir(parents=True, exist_ok=True)
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)

    manifest: List[Dict[str, Any]] = []
    seen_paths_ci: set = set()
    summary: Dict[str, Any] = {
        "title_id": "PCSG01281",
        "app_ver": "01.10",
        "games": {},
    }

    for key in ("nsor", "nsoa"):
        prof = PROFILES[key]
        g_stats: Dict[str, int] = {
            "loose_exg_files": 0,
            "loose_exg_pngs": 0,
            "ypac_containers_with_exg": 0,
            "ypac_exg_files": 0,
            "ypac_exg_pngs": 0,
            "loose_native_pngs": 0,
            "trophy_pngs": 0,
        }
        with GameAssetStore(prof) as store:
            # 1. Active loose/PAC .exg files
            for nm in store.names():
                if not nm.endswith(".exg"):
                    continue
                g_stats["loose_exg_files"] += 1
                src_kind = store.source_kind(nm)
                container_label = f"{key}/loose_override" if src_kind == "loose" else f"{key}/image.pac"
                g_stats["loose_exg_pngs"] += _save_exg_frames(
                    game=key,
                    source_type="loose_exg",
                    container=container_label,
                    entry_name=nm,
                    raw=store.read(nm),
                    out_dir=OUT_IMG_DIR / key / "loose_exg",
                    stem=Path(nm).stem,
                    manifest=manifest,
                    seen_paths_ci=seen_paths_ci,
                )

            # 2. YPAC-packed .exg files
            for hnm in store.names():
                if not hnm.endswith(".hed"):
                    continue
                dnm = hnm[:-4] + ".dat"
                if dnm not in store.active_sources:
                    continue
                _, _, entries = parse_ypac(store.read(hnm), store.read(dnm))
                ypac_stem = Path(hnm).stem
                src_kind = store.source_kind(dnm)
                container_label = (
                    f"{key}/loose_override/{dnm}" if src_kind == "loose" else f"{key}/image.pac/{dnm}"
                )
                found_in_ypac = 0
                for enm, _, eraw in entries:
                    if eraw[:4] != b"EXGr":
                        continue
                    found_in_ypac += 1
                    g_stats["ypac_exg_files"] += 1
                    g_stats["ypac_exg_pngs"] += _save_exg_frames(
                        game=key,
                        source_type="ypac_exg",
                        container=container_label,
                        entry_name=enm,
                        raw=eraw,
                        out_dir=OUT_IMG_DIR / key / "ypac_exg" / ypac_stem,
                        stem=Path(enm).stem,
                        manifest=manifest,
                        seen_paths_ci=seen_paths_ci,
                    )
                if found_in_ypac:
                    g_stats["ypac_containers_with_exg"] += 1

        # 3. Native loose PNGs (save00/save01/overlay_ss)
        for lp in prof.loose_pngs:
            if not lp.exists():
                continue
            out_p = _safe_rel_path(OUT_IMG_DIR, key, "loose_png", lp.name)
            _register_native_png(
                game=key,
                source_type="loose_png",
                container=str(lp.parent.relative_to(PCSG_DIR)).replace("\\", "/") or ".",
                entry_name=lp.name,
                raw=lp.read_bytes(),
                out_path=out_p,
                manifest=manifest,
                seen_paths_ci=seen_paths_ci,
            )
            g_stats["loose_native_pngs"] += 1

        # 4. TROPHY.TRP PNGs
        trp_dir_name = prof.trophy_trp_path.parent.name
        for enm, eraw in parse_trophy_trp(prof.trophy_trp_path):
            if not enm.upper().endswith(".PNG"):
                continue
            out_p = _safe_rel_path(OUT_IMG_DIR, key, "trophy", enm)
            _register_native_png(
                game=key,
                source_type="trophy_png",
                container=f"sce_sys/trophy/{trp_dir_name}/TROPHY.TRP",
                entry_name=enm,
                raw=eraw,
                out_path=out_p,
                manifest=manifest,
                seen_paths_ci=seen_paths_ci,
            )
            g_stats["trophy_pngs"] += 1

        g_stats["total_pngs"] = (
            g_stats["loose_exg_pngs"]
            + g_stats["ypac_exg_pngs"]
            + g_stats["loose_native_pngs"]
            + g_stats["trophy_pngs"]
        )
        summary["games"][key] = g_stats
        print(
            f"[{key}] extracted {g_stats['total_pngs']:,} PNGs "
            f"(loose_exg={g_stats['loose_exg_pngs']}, ypac_exg={g_stats['ypac_exg_pngs']}, "
            f"loose_png={g_stats['loose_native_pngs']}, trophy={g_stats['trophy_pngs']})"
        )

    # 5. Shared sce_sys native PNGs (icon0, pic0, livearea, manual/001..053)
    sce_sys_dir = PCSG_DIR / "sce_sys"
    sce_count = 0
    for png_p in sorted(sce_sys_dir.rglob("*.png")):
        rel = png_p.relative_to(sce_sys_dir)
        out_p = _safe_rel_path(OUT_IMG_DIR, "sce_sys", str(rel))
        _register_native_png(
            game="shared",
            source_type="sce_sys_png",
            container="sce_sys",
            entry_name=str(rel).replace("\\", "/"),
            raw=png_p.read_bytes(),
            out_path=out_p,
            manifest=manifest,
            seen_paths_ci=seen_paths_ci,
        )
        sce_count += 1
    summary["shared_sce_sys_pngs"] = sce_count
    summary["total_pngs"] = len(manifest)

    # Final verification: every manifest file exists & is non-empty
    missing = [m["output_path"] for m in manifest if not (PROJECT_ROOT / m["output_path"]).exists()]
    empty = [m["output_path"] for m in manifest if (PROJECT_ROOT / m["output_path"]).stat().st_size == 0]
    if missing or empty:
        raise RuntimeError(f"Image verification failed: missing={len(missing)}, empty={len(empty)}")

    (ANALYSIS_DIR / "image_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (ANALYSIS_DIR / "image_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[TOTAL] {len(manifest):,} PNGs extracted & verified (sce_sys={sce_count}) -> {OUT_IMG_DIR}")


if __name__ == "__main__":
    main()
