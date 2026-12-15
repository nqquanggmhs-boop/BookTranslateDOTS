"""Strict, local-only wire formats. Nothing here executes content from a project."""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import tempfile
import unicodedata
from typing import Iterator

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
NAME = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,119}")
DEVICE = re.compile(r"(?i:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])")


def require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def fields(obj: object, required: str, optional: str = "") -> None:
    required_set = set(required.split())
    require(isinstance(obj, dict) and required_set <= obj.keys()
            and obj.keys() <= required_set | set(optional.split()),
            f"expected fields: {required} (optional: {optional or 'none'})")


def version(obj: dict) -> None:
    require(type(obj.get("schema")) is int and obj["schema"] == 1,
            "expected schema: 1")


def plain(value: object, label: str, limit: int = 200_000) -> str:
    require(isinstance(value, str) and 0 < len(value) <= limit and value.strip()
            and not re.search(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]", value)
            and all(unicodedata.category(c) != "Cf" for c in value),
            f"invalid or empty {label}")
    return value


def identifier(value: object) -> str:
    require(isinstance(value, str) and ID.fullmatch(value), "invalid ASCII identifier")
    return value


def _unique(pairs: list[tuple]) -> dict:
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def _nonfinite(value: str) -> None:
    raise ValueError("non-finite JSON number")


def decode(raw: bytes) -> object:
    obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                     parse_constant=_nonfinite)
    encode(obj)  # also reject float overflow and escaped lone surrogates
    return obj


def encode(obj: object) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True,
                       indent=2, allow_nan=False) + "\n").encode("utf-8")


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def fingerprint(obj: object) -> str:
    return digest(encode(obj))


def filename(name: str) -> str:
    require(isinstance(name, str) and NAME.fullmatch(name) and
            not name.endswith(".") and not DEVICE.fullmatch(name.split(".")[0]),
            "expected a portable local filename")
    return name


def safe_child(root: Path, relative: str) -> Path:
    """Only allow plain portable relative names, not absolute paths or aliases."""
    parts = relative.split("/")
    require(1 <= len(parts) <= 16, "unexpected path depth")
    return root.joinpath(*(filename(part) for part in parts))


def no_links(path: Path) -> None:
    # Path.resolve() would follow a link before it can be inspected.
    win = PureWindowsPath(path)
    require(not win.drive.startswith("\\\\") and not str(path).startswith("//")
            and all(":" not in part and not DEVICE.fullmatch(part.split(".")[0])
                    for part in win.parts if part not in (win.anchor, ".", "..")),
            "use local paths only; no device names, streams or UNC paths")
    current = path.absolute()
    for part in (*reversed(current.parents), current):
        if part.is_symlink():
            raise ValueError("symbolic links are not allowed")
        if part.exists():
            attr = getattr(part.lstat(), "st_file_attributes", 0)
            require(not attr & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                    "Windows reparse points are not allowed")


def read(path: Path, limit: int = 32 * 1024 * 1024) -> bytes:
    no_links(path)
    require(path.is_file(), f"expected regular input file: {path.name}")
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
            f"not a private regular file, hard-linked or too large: {path.name}")
    with path.open("rb") as fh:
        require(os.path.samestat(info, os.fstat(fh.fileno())), "input changed during open")
        value = fh.read(limit + 1)
        require(len(value) == info.st_size, "input changed during read")
    require(0 < len(value) <= limit, f"empty or oversized file: {path.name}")
    return value


@contextmanager
def publish(destination: Path) -> Iterator[Path]:
    """Build a complete snapshot before publishing. Never modify an existing run."""
    no_links(destination)
    require(not destination.exists() and destination.name not in ("", ".", ".."),
            "output exists; choose a fresh directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".booktranslate-", dir=destination.parent))
    try:
        yield staging
        require(not destination.exists() and not destination.is_symlink(),
                "output created concurrently")
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def write_files(root: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        target = safe_child(root, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(data)
