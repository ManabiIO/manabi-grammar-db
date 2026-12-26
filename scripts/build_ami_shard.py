"""Reproduce the Grammar DB AMI selection with the pinned Sentence DB adapter."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from ami_examples import read_pairs


ADAPTER_REVISION = "ebad518537ce79c6f5df6ce5162db5921a8e0a79"
SELECTION = Path(__file__).resolve().parents[1] / "references/ami-selection.json"
SELECTION_SHA256 = "25c695ff5ca21fa9d9e92fe215b81d2a193ae719fa8ee320af3f85239a09efd7"
ADAPTER_SELECTION = "src/manabi_sentence_db/ami_selection.json"


def stage_adapter(repo, stage):
    """Copy only committed source, substituting the reviewed IDs in a fresh directory."""
    selection = SELECTION.read_bytes()
    if hashlib.sha256(selection).hexdigest() != SELECTION_SHA256:
        raise ValueError("Unexpected AMI meeting and turn selection")
    archive = subprocess.check_output([
        "git", "--no-replace-objects", "-C", str(repo), "archive", "--format=tar", ADAPTER_REVISION, "src",
    ])
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        members = tar.getmembers()
        if (not any(m.name == ADAPTER_SELECTION and m.isfile() for m in members)
                or any(not (m.isdir() or m.isfile()) or not Path(m.name).is_relative_to("src")
                       or ".." in Path(m.name).parts for m in members)):
            raise ValueError("Unexpected Sentence DB source archive")
        tar.extractall(stage, members=[m for m in members if m.name != ADAPTER_SELECTION], filter="data")
    with (stage / ADAPTER_SELECTION).open("xb") as output:
        output.write(selection)


def build(repo, snapshot, output):
    repo = repo.resolve(strict=True)
    snapshot = snapshot.resolve(strict=True)
    output = output.absolute()
    if output.resolve() != output or output.exists() or output.is_symlink():
        raise ValueError("Expected a new AMI build directory without symlinks")
    with tempfile.TemporaryDirectory(prefix="grammar-ami-") as scratch:
        stage = Path(scratch).resolve(strict=True)
        stage_adapter(repo, stage)
        env = {**os.environ, "PYTHONPATH": str(stage / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
        subprocess.run([
            sys.executable, "-m", "manabi_sentence_db", "build", "--snapshot", str(snapshot),
            "--format", "jsonl", "--shard-compression", "none", "--output", str(output),
        ], check=True, cwd=stage, env=env)
    return read_pairs(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sentence-db", type=Path, required=True, help="local Sentence DB Git checkout")
    parser.add_argument("--snapshot", type=Path, required=True, help="AMI snapshot manifest.json")
    parser.add_argument("--output", type=Path, required=True, help="new normalized build directory")
    args = parser.parse_args()
    try:
        pairs = build(args.sentence_db, args.snapshot, args.output)
    except (ValueError, OSError, subprocess.CalledProcessError, tarfile.TarError) as error:
        parser.error(str(error))
    print(f"Verified {len(pairs)} AMI turns.")
