# Contributing

Thanks for helping improve **Manabi Grammar DB**!

## Allowed Content
- Only link to lawful resources. **No piracy/copyright-infringing sites**.
- **No adults-only content** or resources primarily intended for mature audiences.
- Prefer official docs, reputable blogs, reference dictionaries, and Q&A sites.

## Structure & Naming
- Grammar directories: `grammar-xx` where `xx` is a lowercase 2–3 letter language code (BCP-47 primary subtag), e.g. `grammar-ja` for Japanese.
- Variant 1 uses `<HEADWORD>.yaml` and `<HEADWORD>.<yy>.md`. Additional variants use `<HEADWORD>.v2.yaml` and `<HEADWORD>.v2.<yy>.md`, etc. The terminal `.vN` suffix is reserved. Markdown never automatically carries across variants.
- Use a single matching H1. Add a focused English or Japanese guide for each variant, including entries with a pinned binding. Check the actual sense, use a stable anchor or verified text fragment for pages covering multiple points, and keep Takoboto guide IDs aligned with the variant’s binding.
- Do not write or generate inline explanations, paraphrases, example sentences, or link descriptions. Link to the original page when reuse rights are unclear. For redistributable explanations, document the license, pin the source bytes, and add an explicit source adapter with attribution. Do not commit third-party explanation bodies.
- Place source identity, revision, selector and attribution metadata in `references/registry.json`. Bind by rule ID, version and reader language after reviewing the specific sense. Preserve source variants even if their titles coincide. Changes to matching semantics require a version increment and another citation review.
- Keep `examples: []`. For `exampleSentences`, select a sentence from [Manabi Sentence DB](README.md#examples-and-translations) and preserve the original wording, all available contributor records, license, IDs, content hashes and snapshot locator. Check sense, alignment and suitability. Record the translation method only with supporting evidence. Place documented human translations first. For AMI, use the [meeting and turn selector](README.md#examples-and-translations) and preserve the English transcript as `human-original` alongside the professional Japanese translation. Use the TALPCo importer for its publisher IDs and retain Tatoeba’s unspecified method for direct links. For Kyoto, use the Sentence DB record’s XML member and native sentence ID. Verify the final English translation and keep the full article and translator credits. Regenerate `docs/kyoto.md` with `scripts/verify_sentence_db.py` and the `--print-kyoto-credits` option. For Japanese originals without linked translations, use the [Tatoeba, RealPersonaChat, Japanese Wikipedia or Yahoo VFD selector](README.md#examples-and-translations). For Wikipedia, register the occurrence, release tag and older revision in `scripts/wikipedia_examples.py`, use `select(release_directory, tag, archive_occurrence_pairs)`, and run the online history check. Preserve Japanese verbatim. Local English translations require both `translationOrigin: ai` and the visible `AI translation: ` prefix. Regenerate the RealPersonaChat credits using `--print-chat-credits`. Never credit generated wording to a source contributor.
- Keep [supplemental examples](README.md#supplemental-examples) separate from `exampleSentences`. Select only from credited source records at build time. Review the exact wording, sense, reuse rights and translation, then pin the complete example digest, rule version and corresponding Example guide. Update the source selector and client checks together.
- Use strict camelCase YAML. Duplicate keys, aliases, merges, non-string map keys and unknown fields fail. Only true/false resolve as implicit booleans.
- Keep matcher details in the private implementation repository. Do not infer relationships or JLPT levels. Supply verifiable source evidence for changes to the graph or source catalog.
- For [JLPT classifications](README.md#cited-jlpt-levels), check the exact sense and the publisher’s explicit level. Record the URL, current rule version, review date and normalized title digest. Retain differing ratings with the most directly applicable citation first. Keep guide prose out of the review file. A URL, a related construction or an answer distractor is insufficient. For official workbook evidence, check the exact sense against the keyed answer and pin both documents. Record the problem group and question type. For an ordering exercise, confirm how the starred fragment forms the construction. For a passage, link the page with the choices. Exclude forms confined to the prompt or distractors. Run `scripts/jlpt_levels.py` with the pinned PDFs to check the keyed options before committing. Never copy the question or its answer text.

## Checks
- Run `mise run lint` locally before sending PRs. Run `mise run build-db` for full local content, schema, database and client checks. Pushes and pull requests do not run hosted qualification.
- Give examples enough context to make the intended reading clear. Keep test fragments out of learner content. Lint rejects blank sentences, blank translations and identical example rows within an entry.
- For a wording review, run the [offline example overlap audit](README.md#checking-example-overlap) against the pinned local archive. Keep source credits and license notices with reused wording. A grammar citation alone does not establish the origin of a sentence.

## License
- The Manabi grammar dataset is licensed under **Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)**. See `LICENSE` and [Terms of Use](TERMS_OF_USE.md). Respect the separate licenses and attribution requirements on external references and credited examples.

Matching definitions and regression fixtures belong in the private implementation repository. Public changes must not add executable matching fields or generated rule catalogs.
