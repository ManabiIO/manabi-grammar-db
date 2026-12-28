"""Pin documented reviews of specific Tatoeba translations."""

REVIEWED_PAIRS = {
    ("1184135", "9980285"): {
        "records": (
            ("mookeee", "3a2755cb948cb9fc2850592ae849dd07818d8219a06f076138d2d464501d8f47"),
            ("tsp_2", "c88c501d2eaca34db9a66b4a189240efdab3ee163127885eef752e8165323ef1"),
        ),
        "evidence": "https://tatoeba.org/en/sentences/show/9980285#comment-1386734",
        "attribution": (
            "Japanese sentence 1184135 by mookeee. English translation 9980285 by tsp_2, "
            "reviewed and revised by AlanF_US on November 1, 2022."
        ),
    },
}


def review_metadata(provenance, context):
    records = provenance["original"], provenance["translation"]
    key = tuple(record["sentenceID"] for record in records)
    review = REVIEWED_PAIRS.get(key)
    if review and tuple((record.get("currentOwner"), record["publishedTextSHA256"])
                        for record in records) != review["records"]:
        raise ValueError(f"{context}: Tatoeba review requires the pinned owners and wording")
    return review


def validate_direct_translation(example, context):
    provenance = example["provenance"]
    origin = example.get("translationOrigin", "source-unknown")
    review = review_metadata(provenance, context)
    if review:
        if (origin != "human-reviewed" or example.get("translationEvidence") != review["evidence"]
                or provenance.get("attribution") != review["attribution"]):
            raise ValueError(f"{context}: Tatoeba review requires the pinned origin, evidence and credit")
    elif origin != "source-unknown" or "translationEvidence" in example or "attribution" in provenance:
        raise ValueError(f"{context}: unreviewed direct links require translationOrigin source-unknown")
