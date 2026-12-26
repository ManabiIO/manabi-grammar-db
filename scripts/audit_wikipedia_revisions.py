"""Check Japanese Wikipedia wording in both cited revisions without rebuilding the Sentence DB lock."""
import argparse
import time

from content import collect_public_rows
import wikipedia_examples as wiki


def audit(rows):
    pages = {}
    placements = 0

    def fetch(oldid):
        if oldid not in pages:
            if pages:
                time.sleep(0.5)
            pages[oldid] = wiki.fetch_history_page(oldid)
        return pages[oldid]

    for language, _, _, data in rows:
        for item in data.get("exampleSentences", ()):
            provenance = item["provenance"]
            if provenance["provider"] != wiki.PROVIDER:
                continue
            oid = provenance["sentenceDB"]["occurrenceID"]
            context = f"{data['ruleID']} {oid}"
            wiki.validate(item, language, context)
            credited = provenance["article"]["revisionID"]
            earlier = wiki.REVIEWED[oid][1]
            try:
                written = wiki.check_revision(item, fetch(credited), earlier=False)
                prior = wiki.check_revision(item, fetch(earlier), earlier=True)
                if prior >= written:
                    raise ValueError("Earlier Wikipedia revision must predate the credited revision")
            except (OSError, ValueError) as error:
                raise ValueError(f"{context}: {error}") from error
            placements += 1
    return placements, len(pages)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        count, revisions = audit(collect_public_rows())
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"Verified {count} Japanese Wikipedia placements against {revisions} source revisions. "
          "Sentence DB archives were not checked.")


if __name__ == "__main__":
    main()
