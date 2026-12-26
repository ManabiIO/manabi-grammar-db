#!/usr/bin/env python3
"""Create a self-contained release ZIP from the public distribution files."""
from pathlib import Path
import os
import shutil
import uuid
import zipfile

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = {"index.js", "index.d.ts", "package.json", "sqlite3.mjs", "sqlite3-node.mjs", "sqlite3.wasm", "README.md", "LICENSE"}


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
    # Keep staging on the destination filesystem and preserve the regular
    # 0666-minus-umask readability of the former ZipFile-created archive.
    while True:
        archive = output.parent / (".manabi-client-" + str(uuid.uuid4()) + ".zip")
        try:
            descriptor = os.open(archive, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    try:
        with os.fdopen(descriptor, "wb") as staged:
            with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                for path in files:
                    if path.resolve() != path:
                        raise ValueError("Unexpected distribution symlink")
                    info = zipfile.ZipInfo(path.name, date_time=(2020, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o100644 << 16
                    bundle.writestr(info, path.read_bytes())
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
