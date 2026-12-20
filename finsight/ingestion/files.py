from os import replace
from pathlib import Path
from tempfile import NamedTemporaryFile


def write_file_atomically(path: Path, content: bytes) -> None:
    """Keep partial downloads and uploads out of the raw-file cache."""
    temporary_file = NamedTemporaryFile(dir=path.parent, delete=False)
    temporary_path = Path(temporary_file.name)
    try:
        with temporary_file:
            temporary_file.write(content)
        replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
