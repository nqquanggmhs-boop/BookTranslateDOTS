"""Local draft snapshots: no translator, asset copies, rule text or approvals."""
from __future__ import annotations

from itertools import groupby
import os
from pathlib import Path
import secrets
import stat

from .pipeline import (WIRE_VERSION, Source, _translations, load_project, load_rules,
                       review_marker)
from .storage import digest, encode, fingerprint, no_links, publish, read, require, write_files


def _summary(source: Source, raw: bytes) -> dict:
    values = _translations(raw, source, allow_pending=True)
    chapters = []
    for cid, rows in groupby(source.records, key=lambda r: r["chapter"]):
        ids = [row["id"] for row in rows]
        missing = [uid for uid in ids if not values[uid]]
        chapters.append(dict(id=cid, total=len(ids), filled=len(ids) - len(missing),
                             pending=len(missing), next_uid=missing[0] if missing else None))
    pending = sum(ch["pending"] for ch in chapters)
    return dict(total=len(values), filled=len(values) - pending, pending=pending,
                next_uid=next((ch["next_uid"] for ch in chapters if ch["pending"]), None),
                chapters=chapters, requires=["check", "review"])


def progress(path: Path) -> dict:
    source = load_project(path)
    info = _summary(source, read(path.parent / source.project["translations"]))
    return dict(info, status="in_progress" if info["pending"] else "needs_check")


def _receipt(path: Path, source: Source, raw: bytes) -> bytes:
    _, rules_sha = load_rules(path.parent, source.project)
    return encode(dict(schema=1, kind="medloom-draft", pipeline=WIRE_VERSION,
                       project=fingerprint(source.project), source=source.fingerprint,
                       rules=rules_sha, draft=digest(raw)))


def checkpoint(path: Path, out: Path) -> dict:
    source = load_project(path)
    raw = read(path.parent / source.project["translations"])
    info = _summary(source, raw)
    receipt = _receipt(path, source, raw)
    with publish(out) as temp:
        write_files(temp, {"checkpoint.json": receipt, "draft.json": raw})
        require(read(temp / "draft.json") == raw and read(temp / "checkpoint.json") == receipt,
                "incomplete checkpoint")
    return dict(info, status="saved", checkpoint_sha256=digest(receipt))


def _stage(target: Path, review_round: str, raw: bytes) -> Path:
    # Derive the private staging name, never read a path from a checkpoint.
    key = fingerprint([review_round, digest(raw)])
    return target.parent / (".medloom-" + key[:32])


def _finish_link(target: Path, raw: bytes, review_round: str | None) -> None:
    """Only finish our own interrupted link+unlink pair. Never relax read()."""
    info = target.lstat()
    if review_round is None or info.st_nlink != 2:
        return
    temp = _stage(target, review_round, raw)
    alias = temp / "draft.json"
    no_links(alias)
    require(stat.S_ISREG(info.st_mode) and temp.is_dir() and list(temp.iterdir()) == [alias]
            and os.path.samestat(info, alias.lstat()), "unrecognized hard link")
    with alias.open("rb") as fh:
        require(os.path.samestat(info, os.fstat(fh.fileno())) and fh.read(len(raw) + 1) == raw,
                "interrupted draft changed; preserve it and resolve manually")
    alias.unlink()
    temp.rmdir()


def _restore(target: Path, raw: bytes) -> str:
    no_links(target)
    marker, current_round = review_marker(target)
    if target.exists():
        _finish_link(target, raw, current_round)
        require(read(target) == raw, "different draft exists; preserve it and resolve manually")
        return "unchanged"
    token = b"medloom-review-v1:" + secrets.token_hex(32).encode("ascii")
    temp = _stage(target, digest(token), raw)
    temp.mkdir(mode=0o700)
    try:
        write_files(temp, {"draft.json": raw, "round": token})
        require(read(temp / "draft.json") == raw, "incomplete draft")
        # Rotate only the reserved review token BEFORE exposing the packet. If
        # interrupted here the draft is still missing and a retry is safe.
        require(not target.exists() and not target.is_symlink()
                and review_marker(target) == (marker, current_round), "project changed during restore")
        (temp / "round").replace(marker)
        # Unlike replace/rename on POSIX, link fails if the destination appears.
        # Refuse filesystems without hard links; never fall back to a blind copy.
        os.link(temp / "draft.json", target)
    finally:
        (temp / "draft.json").unlink(missing_ok=True)
        (temp / "round").unlink(missing_ok=True)
        temp.rmdir()
    return "restored"


def resume(path: Path, snapshot: Path, expected: str) -> dict:
    no_links(snapshot)
    require(snapshot.is_dir() and {p.name for p in snapshot.iterdir()} ==
            {"checkpoint.json", "draft.json"}, "unexpected checkpoint inventory")
    receipt = read(snapshot / "checkpoint.json", 4096)
    require(digest(receipt) == expected, "wrong checkpoint SHA")
    raw = read(snapshot / "draft.json")
    source = load_project(path)
    # Compare the entire canonical receipt: no paths or settings from the backup.
    require(receipt == _receipt(path, source, raw),
            "draft, project, source, rules or pipeline changed; check original inputs")
    info = _summary(source, raw)
    target = path.parent / source.project["translations"]
    return dict(info, status=_restore(target, raw))
