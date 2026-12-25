"""Bidirectional 500-entry translation chunk splitter, review-status tagger, validator, status reporter,
and lossless merger for PCSG01281 (`nsor` + `nsoa` + `shared`).

Usage:
  python scripts/sync_translations.py split --game nsor --master <nsor_all_text_zh_jp.json> [--audit-dir <dir>]
  python scripts/sync_translations.py split --game nsoa --master <nsoa_all_text_zh_jp.json> [--audit-dir <dir>]
  python scripts/sync_translations.py validate [--game all|nsor|nsoa]
  python scripts/sync_translations.py status   [--game all|nsor|nsoa]
  python scripts/sync_translations.py merge    --game nsor --out <nsor_all_text_zh_jp.json> [--by-source-dir <dir>]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
TRANS_DIR = REPO_ROOT / "translations"

NEWLY_UNLOCKED_EBOOT_IDS: Set[str] = {
    "nsor/eboot/0378_202778",
    "nsor/eboot/0514_203124",
    "nsoa/eboot/0959_1d8a08",
    "nsoa/eboot/1073_1d9cbc",
}

VALID_TRANSLATION_STATUS = {"pending_translation", "translated", "locked"}
VALID_REVIEW_STATUS = {"pending_translation", "needs_review", "approved", "not_applicable"}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def game_chunks_dir(game: str) -> Path:
    return TRANS_DIR / game / "chunks"


def _load_audit_review_flags(audit_dir: Optional[Path]) -> Dict[str, List[str]]:
    """Extract ONLY PSV record IDs and review flag labels (no third-party candidate text) from audit TSVs."""
    flags_by_id: Dict[str, Set[str]] = {}
    if audit_dir is None or not audit_dir.exists():
        return {}

    exc_path = audit_dir / "exceptions.tsv"
    if exc_path.exists():
        with exc_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                rid = row.get("id", "").strip()
                if not rid:
                    continue
                fset = flags_by_id.setdefault(rid, set())
                method = (row.get("method") or "").strip()
                if method == "no_match":
                    fset.add("audit_no_reference_match")
                elif method == "ambiguous":
                    fset.add("audit_ambiguous_match")
                try:
                    if int(row.get("distinct_zh") or 0) > 1:
                        fset.add("audit_multi_translation_variants")
                except ValueError:
                    pass
                raw_flags = (row.get("flags") or "").strip()
                for tok in raw_flags.replace(",", ";").split(";"):
                    tok = tok.strip()
                    if tok:
                        fset.add(f"audit_{tok}")
                if not fset:
                    fset.add("audit_flagged_review")

    kana_path = audit_dir / "kana.tsv"
    if kana_path.exists():
        with kana_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                rid = row.get("id", "").strip()
                if rid:
                    flags_by_id.setdefault(rid, set()).add("audit_kana_review")

    pend_path = audit_dir / "pending.tsv"
    if pend_path.exists():
        with pend_path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter="\t")
            for row in reader:
                rid = row.get("id", "").strip()
                if rid:
                    flags_by_id.setdefault(rid, set()).add("audit_manual_translation_required")

    return {k: sorted(v) for k, v in flags_by_id.items()}


def annotate_record_status(rec: Dict[str, Any], audit_flags: Dict[str, List[str]]) -> Dict[str, Any]:
    """Attach explicit `translation_status`, `review_status`, and `review_flags` without altering core fields."""
    out = dict(rec)
    rid = out["id"]
    is_locked = bool(out.get("locked"))
    has_zh = bool(out.get("zh"))
    flags: List[str] = list(audit_flags.get(rid, []))

    if not out.get("rebuild_supported", True) and "extract_only" not in flags:
        flags.append("extract_only")
    if rid in NEWLY_UNLOCKED_EBOOT_IDS and "newly_unlocked_eboot_ui" not in flags:
        flags.append("newly_unlocked_eboot_ui")
    if "@i\x1f" in (out.get("controls") or []) and "item_marker_40_69_1f" not in flags:
        flags.append("item_marker_40_69_1f")

    if is_locked:
        out["translation_status"] = "locked"
        out["review_status"] = "not_applicable"
        out["review_flags"] = sorted(set(flags))
    else:
        out["translation_status"] = "translated" if has_zh else "pending_translation"
        if flags:
            out["review_status"] = "needs_review"
        else:
            out["review_status"] = "needs_review" if has_zh else "pending_translation"
        out["review_flags"] = sorted(set(flags))
    return out


def cmd_split(args: argparse.Namespace) -> None:
    game: str = args.game
    master = json.loads(args.master.read_text(encoding="utf-8"))
    raw_entries: List[Dict[str, Any]] = master["entries"]
    chunk_size: int = args.chunk_size
    audit_flags = _load_audit_review_flags(args.audit_dir)

    entries = [annotate_record_status(r, audit_flags) for r in raw_entries]

    cdir = game_chunks_dir(game)
    cdir.mkdir(parents=True, exist_ok=True)
    for old in cdir.glob("chunk_*.json"):
        old.unlink()

    chunk_index = []
    for i in range(0, len(entries), chunk_size):
        num = i // chunk_size + 1
        part = entries[i:i + chunk_size]
        fname = f"chunk_{num:03d}.json"
        fpath = cdir / fname
        raw = json.dumps(part, ensure_ascii=False, indent=2).encode("utf-8")
        fpath.write_bytes(raw)
        c_pending = sum(1 for r in part if r["translation_status"] == "pending_translation")
        c_translated = sum(1 for r in part if r["translation_status"] == "translated")
        c_locked = sum(1 for r in part if r["translation_status"] == "locked")
        c_review = sum(1 for r in part if r["review_status"] == "needs_review")
        c_approved = sum(1 for r in part if r["review_status"] == "approved")
        chunk_index.append({
            "file": fname,
            "start_index": i,
            "end_index": i + len(part) - 1,
            "count": len(part),
            "pending_translation": c_pending,
            "translated": c_translated,
            "locked": c_locked,
            "needs_review": c_review,
            "approved": c_approved,
            "first_id": part[0]["id"],
            "last_id": part[-1]["id"],
            "sha256": sha256_bytes(raw),
            "bytes": len(raw),
        })

    corpus_meta = {
        "schema_version": master.get("schema_version", "1.1"),
        "title_id": master.get("title_id", "PCSG01281"),
        "app_ver": master.get("app_ver", "01.10"),
        "game": game,
        "game_title_jp": master.get("game_title_jp", ""),
        "game_title_en": master.get("game_title_en", ""),
        "total_records": len(entries),
        "unique_jp": master.get("unique_jp"),
        "total_jp_chars": master.get("total_jp_chars"),
        "locked_records": master.get("locked_records"),
        "sources": master.get("sources", {}),
    }
    (cdir / "corpus_meta.json").write_text(json.dumps(corpus_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    manifest = {
        "schema_version": corpus_meta["schema_version"],
        "title_id": corpus_meta["title_id"],
        "app_ver": corpus_meta["app_ver"],
        "game": game,
        "chunk_size": chunk_size,
        "total_chunks": len(chunk_index),
        "total_records": len(entries),
        "summary": {
            "pending_translation": sum(c["pending_translation"] for c in chunk_index),
            "translated": sum(c["translated"] for c in chunk_index),
            "locked": sum(c["locked"] for c in chunk_index),
            "needs_review": sum(c["needs_review"] for c in chunk_index),
            "approved": sum(c["approved"] for c in chunk_index),
        },
        "chunks": chunk_index,
    }
    (cdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    max_kb = max(c["bytes"] for c in chunk_index) / 1024.0
    print(
        f"[{game}] Split {len(entries):,} records -> {len(chunk_index)} chunks under {cdir} "
        f"(max {max_kb:.1f} KB | pending={manifest['summary']['pending_translation']:,}, "
        f"needs_review={manifest['summary']['needs_review']:,}, locked={manifest['summary']['locked']})"
    )


def load_game_chunks(game: str) -> List[Dict[str, Any]]:
    cdir = game_chunks_dir(game)
    manifest = json.loads((cdir / "manifest.json").read_text(encoding="utf-8"))
    all_entries: List[Dict[str, Any]] = []
    seen = set()
    for ch in manifest["chunks"]:
        fpath = cdir / ch["file"]
        part = json.loads(fpath.read_text(encoding="utf-8"))
        if len(part) != ch["count"]:
            raise ValueError(f"{game}/{ch['file']}: count {len(part)} != manifest {ch['count']}")
        for rec in part:
            rid = rec["id"]
            if rid in seen:
                raise ValueError(f"Duplicate ID across {game} chunks: {rid}")
            seen.add(rid)
            if "\x00" in rec.get("zh", ""):
                raise ValueError(f"Embedded NUL in zh for {rid}")
            if rec.get("jp_sha256") != hashlib.sha256(rec["jp"].encode("utf-8")).hexdigest()[:16]:
                raise ValueError(f"jp_sha256 drift in {game}/{ch['file']} for {rid}")
            if rec.get("locked") and rec.get("zh"):
                raise ValueError(f"Locked record edited in {game}/{ch['file']}: {rid}")
            if rec.get("translation_status") not in VALID_TRANSLATION_STATUS:
                raise ValueError(f"Invalid translation_status on {rid}: {rec.get('translation_status')!r}")
            if rec.get("review_status") not in VALID_REVIEW_STATUS:
                raise ValueError(f"Invalid review_status on {rid}: {rec.get('review_status')!r}")
            all_entries.append(rec)
    if len(all_entries) != manifest["total_records"]:
        raise ValueError(f"{game}: total records {len(all_entries)} != manifest {manifest['total_records']}")
    return all_entries


def _resolve_games(game_arg: str) -> List[str]:
    return ["nsor", "nsoa"] if game_arg == "all" else [game_arg]


def cmd_validate(args: argparse.Namespace) -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from extract_all_text import extract_non_newline_controls

    total = 0
    bad_ctrl = 0
    for game in _resolve_games(args.game):
        entries = load_game_chunks(game)
        total += len(entries)
        for rec in entries:
            zh = rec.get("zh", "")
            if not zh:
                continue
            if extract_non_newline_controls(rec["jp"]) != extract_non_newline_controls(zh):
                print(f"ERROR control mismatch: {rec['id']}", file=sys.stderr)
                bad_ctrl += 1
    if bad_ctrl:
        raise SystemExit(f"Validation failed: {bad_ctrl} control mismatches")
    print(f"VALIDATE PASS: {total:,} records across {_resolve_games(args.game)} (0 duplicate IDs, 0 jp drift, 0 NUL, 0 control errors)")


def cmd_status(args: argparse.Namespace) -> None:
    for game in _resolve_games(args.game):
        entries = load_game_chunks(game)
        tot = len(entries)
        locked = sum(1 for r in entries if r["translation_status"] == "locked")
        trans = sum(1 for r in entries if r["translation_status"] == "translated")
        pend = sum(1 for r in entries if r["translation_status"] == "pending_translation")
        rev = sum(1 for r in entries if r["review_status"] == "needs_review")
        appr = sum(1 for r in entries if r["review_status"] == "approved")
        editable = tot - locked
        pct = (trans / editable * 100.0) if editable else 0.0
        print(
            f"[{game}] Total={tot:,} | Pending={pend:,} | Translated={trans:,} ({pct:.2f}%) | "
            f"NeedsReview={rev:,} | Approved={appr:,} | Locked={locked}"
        )


def cmd_merge(args: argparse.Namespace) -> None:
    game: str = args.game
    entries = load_game_chunks(game)
    cdir = game_chunks_dir(game)
    meta = json.loads((cdir / "corpus_meta.json").read_text(encoding="utf-8"))

    # Strip workflow-only fields when emitting standard rebuild-compatible master JSON if requested
    out_entries = entries
    if args.strip_workflow_fields:
        out_entries = [
            {k: v for k, v in r.items() if k not in ("translation_status", "review_status", "review_flags")}
            for r in entries
        ]

    merged = {
        "schema_version": meta["schema_version"],
        "title_id": meta["title_id"],
        "app_ver": meta["app_ver"],
        "game": game,
        "game_title_jp": meta["game_title_jp"],
        "game_title_en": meta["game_title_en"],
        "total_records": len(out_entries),
        "unique_jp": len({r["jp"] for r in out_entries}),
        "total_jp_chars": sum(len(r["jp"]) for r in out_entries),
        "locked_records": sum(1 for r in out_entries if r.get("locked")),
        "sources": meta["sources"],
        "entries": out_entries,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{game}] Merged {len(out_entries):,} records -> {args.out}")


def main() -> None:
    parser = argparse.ArgumentParser(description="PCSG01281 (`nsor` + `nsoa`) translation chunk manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_split = sub.add_parser("split")
    p_split.add_argument("--game", choices=("nsor", "nsoa"), required=True)
    p_split.add_argument("--master", type=Path, required=True)
    p_split.add_argument("--chunk-size", type=int, default=500)
    p_split.add_argument("--audit-dir", type=Path, default=None)
    p_split.set_defaults(func=cmd_split)

    p_val = sub.add_parser("validate")
    p_val.add_argument("--game", choices=("all", "nsor", "nsoa"), default="all")
    p_val.set_defaults(func=cmd_validate)

    p_st = sub.add_parser("status")
    p_st.add_argument("--game", choices=("all", "nsor", "nsoa"), default="all")
    p_st.set_defaults(func=cmd_status)

    p_m = sub.add_parser("merge")
    p_m.add_argument("--game", choices=("nsor", "nsoa"), required=True)
    p_m.add_argument("--out", type=Path, required=True)
    p_m.add_argument("--strip-workflow-fields", action="store_true")
    p_m.set_defaults(func=cmd_merge)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
