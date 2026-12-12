"""Read exactly the local Takoboto SQLite bytes pinned by the reference registry."""

from contextlib import closing, contextmanager
import hashlib
from pathlib import Path
import sqlite3
import tempfile


def takoboto_source(registry):
    for source in registry["sources"]:
        if source["id"] == "takoboto":
            return source
    raise ValueError("The reference registry has no Takoboto grammar.sqlite SHA-256 pin")


@contextmanager
def open_pinned_takoboto(path, expected_sha256):
    path = path.resolve()
    if not path.is_file():
        raise ValueError(f"{path}: expected a local copy of the pinned Takoboto grammar.sqlite")

    # Hash the private snapshot that SQLite will open. The input can change paths
    # or contents after the copy without changing the database we inspect.
    with tempfile.TemporaryDirectory(prefix="manabi-takoboto-") as directory:
        snapshot = Path(directory).resolve(strict=True) / "grammar.sqlite"
        digest = hashlib.sha256()
        with path.open("rb") as archive, snapshot.open("xb") as copy:
            for chunk in iter(lambda: archive.read(1024 * 1024), b""):
                digest.update(chunk)
                copy.write(chunk)
        if digest.hexdigest() != expected_sha256:
            raise ValueError(f"{path}: SHA-256 mismatch for the pinned Takoboto grammar.sqlite")

        uri = f"{snapshot.as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as archive:
            yield archive
