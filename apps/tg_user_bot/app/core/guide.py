"""An operator-configured PDF, excluding the known training asset even if renamed."""
import hashlib
from functools import lru_cache
from pathlib import Path

TRAINING_SHA256 = 'c9e5e8d331a80933ac8063580133ee663a8f189740e679dcadd7a97bd4bbdb91'


@lru_cache(maxsize=8)
def _check(path: Path, inode: int, mtime_ns: int, size: int) -> bool:
    with path.open('rb') as f:
        if f.read(5) != b'%PDF-':
            return False
        f.seek(0)
        return hashlib.file_digest(f, 'sha256').hexdigest() != TRAINING_SHA256


def approved_guide(path: Path | None) -> bool:
    try:
        if not path or path.suffix.lower() != '.pdf' or not path.is_file():
            return False
        path = path.resolve()
        stat = path.stat()
        return path.name.lower() != 'sila_tvorozhka.pdf' and _check(path, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    except OSError:
        return False
