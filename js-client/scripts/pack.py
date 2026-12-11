#!/usr/bin/env python3
"""Create a self-contained release ZIP from the public distribution files."""
from pathlib import Path
import shutil
import tempfile
import uuid
import zipfile

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = {"index.js", "package.json", "sqlite3.mjs", "sqlite3-node.mjs", "sqlite3.wasm", "README.md", "LICENSE"}


def package_distribution(dist):
    output = dist / "js-client/manabi-grammar-db-client.zip"
    if dist.resolve() != dist or output.parent.resolve() != output.parent:
        raise ValueError("Unexpected client packaging target")
    if output.resolve() != output:
        raise ValueError("Unexpected ZIP target")
    output.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in dist.iterdir() if path.is_file())
    if not REQUIRED_FILES.issubset({path.name for path in files}):
        raise ValueError("Incomplete SQLite client distribution")
    # Keep staging on the destination filesystem so publication is one atomic
    # replacement, even when TMPDIR or the backup directory is on another disk.
    with tempfile.NamedTemporaryFile(prefix=".manabi-client-", suffix=".zip", dir=output.parent, delete=False) as work:
        archive = Path(work.name)
    try:
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in files:
                if path.resolve() != path:
                    raise ValueError("Unexpected distribution symlink")
                bundle.write(path, path.name)
        if output.resolve() != output:
            raise ValueError("Unexpected ZIP target")
        if output.exists():
            trash = Path.home() / ".Trash"
            if trash.resolve() != trash:
                raise ValueError("Unexpected Trash target")
            trash.mkdir(exist_ok=True)
            backup = trash / ("manabi-client-" + str(uuid.uuid4()) + ".zip")
            try:
                shutil.copy2(output, backup)
            except BaseException:
                backup.unlink(missing_ok=True)
                raise
        archive.replace(output)
    finally:
        archive.unlink(missing_ok=True)
    return output


if __name__ == "__main__":
    print(f"Packaged {package_distribution(ROOT / 'dist')}")
