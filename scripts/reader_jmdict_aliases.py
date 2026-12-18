"""Build Reader's alias-only supplement from a trusted schema-v2 grammar lexicon."""

import argparse
import hashlib
from pathlib import Path
import re
import sqlite3
import struct
from contextlib import closing


def encode(connection):
    metadata = dict(connection.execute("SELECT key, value FROM lexicon_metadata"))
    source = metadata.get("sourceSHA256", "")
    if (metadata.get("schemaVersion") != "2" or metadata.get("coverage") != "full-skeleton"
            or not re.fullmatch("[0-9a-f]{64}", source)):
        raise ValueError("Expected a complete schema-v2 JMdict lexicon")
    data = bytearray(b"MBGRAMJ1" + bytes(4) + source.encode("ascii"))
    previous = None
    count = per_form = 0
    for expression, reading, entry in connection.execute("""
        SELECT expression, reading, jmdictID FROM jmdict_terms
        WHERE isSearchAlias = 1 ORDER BY CAST(expression AS BLOB), jmdictID
    """):
        key = expression.encode("utf-8")
        per_form = per_form + 1 if previous and key == previous[0] else 1
        if (reading != "" or not 0 < len(key) <= 32768 or b"\x00" in key
                or not isinstance(entry, int) or not 0 < entry <= 2147483647
                or previous == (key, entry) or per_form > 512):
            raise ValueError("Invalid alias record")
        data.extend(struct.pack("<H", len(key)))
        data.extend(key)
        data.extend(struct.pack("<I", entry))
        count += 1
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("Alias supplement exceeds Reader limit")
        previous = key, entry
    struct.pack_into("<I", data, 8, count)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lexicon", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    source = args.lexicon.resolve(strict=True)
    target = args.output.absolute()
    if target.resolve() != target or target.is_symlink():
        parser.error("Use a fresh output path without symlinks")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        payload = encode(conn)
    with target.open("xb") as out:
        out.write(payload)
    print(f"bytes={len(payload)} rows={struct.unpack_from('<I', payload, 8)[0]} "
          f"sha256={hashlib.sha256(payload).hexdigest()}")


if __name__ == "__main__":
    main()
