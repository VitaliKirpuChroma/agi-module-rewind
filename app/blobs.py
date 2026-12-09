"""Blobs: each distinct file content stored once, zlib-compressed, under its
sha256 (blobs/ab/abcdef….z), written to a temp file and renamed so a crash
never leaves half a blob behind."""

import hashlib
import os
import tempfile
import zlib
from pathlib import Path
from typing import Iterator, Optional, Tuple

CHUNK = 1 << 20
SMALL = 4 << 20


class BlobStore:
    def __init__(self, root: Path, level: int = 6):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.level = level

    def path(self, digest: str) -> Path:
        return self.root / digest[:2] / (digest + ".z")

    def has(self, digest: str) -> bool:
        return self.path(digest).is_file()

    def put_bytes(self, data: bytes) -> Tuple[str, int]:
        digest = hashlib.sha256(data).hexdigest()
        target = self.path(digest)
        if target.is_file():
            return digest, 0
        packed = zlib.compress(data, self.level)
        self._write(target, [packed])
        return digest, len(packed)

    def put_file(self, source: Path, check=None) -> Tuple[str, int, int]:
        size = os.path.getsize(source)
        if size <= SMALL:
            data = Path(source).read_bytes()
            digest, stored = self.put_bytes(data)
            return digest, stored, len(data)
        target_dir = self.root / "tmp"
        target_dir.mkdir(parents=True, exist_ok=True)
        hasher = hashlib.sha256()
        packer = zlib.compressobj(self.level)
        fd, tmp = tempfile.mkstemp(dir=target_dir, suffix=".part")
        stored = read = 0
        try:
            with os.fdopen(fd, "wb") as out, open(source, "rb") as src:
                while True:
                    if check is not None:
                        check()
                    chunk = src.read(CHUNK)
                    if not chunk:
                        break
                    read += len(chunk)
                    hasher.update(chunk)
                    packed = packer.compress(chunk)
                    out.write(packed)
                    stored += len(packed)
                tail = packer.flush()
                out.write(tail)
                stored += len(tail)
            digest = hasher.hexdigest()
            target = self.path(digest)
            if target.is_file():
                os.remove(tmp)
                return digest, 0, read
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp, target)
            return digest, stored, read
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    def _write(self, target: Path, parts) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".part")
        try:
            with os.fdopen(fd, "wb") as out:
                for part in parts:
                    out.write(part)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    def read(self, digest: str) -> bytes:
        return b"".join(self.chunks(digest))

    def head(self, digest: str, limit: int) -> bytes:
        out = b""
        for chunk in self.chunks(digest):
            out += chunk
            if len(out) >= limit:
                break
        return out[:limit]

    def chunks(self, digest: str) -> Iterator[bytes]:
        source = self.path(digest)
        if not source.is_file():
            raise FileNotFoundError(f"the stored copy {digest[:12]} is missing from Rewind's data")
        unpack = zlib.decompressobj()
        with open(source, "rb") as f:
            while True:
                packed = f.read(CHUNK)
                if not packed:
                    break
                data = unpack.decompress(packed)
                if data:
                    yield data
        tail = unpack.flush()
        if tail:
            yield tail

    def write_to(self, digest: str, target: Path) -> None:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix="." + target.name[:40] + ".", suffix=".rewind")
        try:
            with os.fdopen(fd, "wb") as out:
                for chunk in self.chunks(digest):
                    out.write(chunk)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise

    def stored_size(self, digest: str) -> Optional[int]:
        try:
            return self.path(digest).stat().st_size
        except OSError:
            return None

    def delete(self, digest: str) -> int:
        path = self.path(digest)
        try:
            size = path.stat().st_size
            path.unlink()
            return size
        except OSError:
            return 0
