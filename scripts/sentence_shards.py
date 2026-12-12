"""Read catalog-pinned Manabi Sentence DB files inside one build."""
import hashlib

def verified_bytes(build, member, expected_sha256):
    path = (build / member).resolve(strict=True)
    if not path.is_relative_to(build) or not path.is_file():
        raise ValueError(f"{member}: expected a regular file inside the Sentence DB build")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"{member}: Sentence DB SHA-256 mismatch")
    return data



def document_lines(build, shard, spec):
    data = verified_bytes(build, shard, spec["sha256"])
    lines = data.removesuffix(b"\n").split(b"\n")
    if len(lines) != spec["documents"]:
        raise ValueError(f"{shard}: document count disagrees with the pinned catalog")
    return lines
