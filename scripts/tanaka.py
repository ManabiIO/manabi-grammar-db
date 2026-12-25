"""Corroborate selected Tatoeba pairs with EDRDG's October 2008 Tanaka Corpus."""
import gzip
import hashlib
import io

ARCHIVE_SHA256 = "b98033e3d740dae6a2c572795e6c0c768502ab0c2b0a268020e34ebdbb2b05e2"
CORPUS_URL = "https://www.edrdg.org/wiki/Tanaka_Corpus.html"
# Japanese Tatoeba ID -> English Tatoeba ID, Tanaka ID, SHA-256 of UTF-8 JA + TAB + EN
PAIRS = {
    "109989": ("293699", "119335", "c333708cdea3d0215691a0ce68627e469b63ae36f7c94dd1e7bb92e82286467c"),
    "110428": ("293259", "118868", "ba0003eec12c659e50422abec74a6eb817603d39bcde4d8709ce4ea746dd6796"),
    "118624": ("285039", "110164", "24e3a8c558f2e78ce036672271dcddd611cc985f5665b3cd4d174f71ba4013a9"),
    "121507": ("282498", "107526", "a2e3052feccc26c323e8d1abb45e5b7f222a585d31e4b8841399cdcc5db426e7"),
}


def credit(sentence_id):
    return {
        "attribution": f"Tatoeba contributors, sentence {sentence_id} (no current owner in export)",
        "corpus": "Tanaka Corpus", "corpusID": PAIRS[sentence_id][1], "corpusURL": CORPUS_URL,
    }


def validate_pair(provenance):
    ja, en = provenance["original"], provenance["translation"]
    sentence_id = ja["sentenceID"]
    if sentence_id not in PAIRS:
        raise ValueError("Unreviewed Tanaka Corpus sentence")
    english_id, _, digest = PAIRS[sentence_id]
    text = ja["publishedText"] + "\t" + en["publishedText"]
    if (ja["language"] != "ja" or en["language"] != "en" or en["sentenceID"] != english_id
            or "currentOwner" in ja or not en.get("currentOwner")
            or provenance["translationRelation"] != "direct"
            or any(ja.get(k) != v for k, v in credit(sentence_id).items())
            or hashlib.sha256(text.encode()).hexdigest() != digest):
        raise ValueError("Tanaka Corpus pair or attribution mismatch")


def verify_archive(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != ARCHIVE_SHA256:
        raise ValueError("Tanaka Corpus archive digest mismatch")
    expected = {key: digest for _, key, digest in PAIRS.values()}
    found = set()
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        for line in stream:
            if not line.startswith(b"A: "):
                continue
            pair, _, key = line[3:].rstrip(b"\r\n").rpartition(b"#ID=")
            key = key.decode("ascii")
            if key in expected:
                digest = hashlib.sha256(pair.decode("euc-jp").encode()).hexdigest()
                if key in found or digest != expected[key]:
                    raise ValueError(f"Duplicate or changed Tanaka Corpus pair {key}")
                found.add(key)
    if found != expected.keys():
        raise ValueError("Missing Tanaka Corpus pair")
