# Contributing

Thanks for helping improve **Manabi Grammar DB**!

## Allowed Content
- Only link to lawful resources. **No piracy/copyright-infringing sites**.
- **No adults-only content** or resources primarily intended for mature audiences.
- Prefer official docs, reputable blogs, reference dictionaries, and Q&A sites.

## Structure & Naming
- Grammar directories: `grammar-xx` where `xx` is a lowercase 2–3 letter language code (BCP-47 primary subtag), e.g. `grammar-ja` for Japanese.
- Variant 1 uses `<HEADWORD>.yaml` and `<HEADWORD>.<yy>.md`. Additional variants use `<HEADWORD>.v2.yaml` and `<HEADWORD>.v2.<yy>.md`, etc. The terminal `.vN` suffix is reserved. Markdown never automatically carries across variants.
- Markdown requires exactly one matching H1; H2 sections are Meaning, Guides, Q&A and Related. Duplicate sections/groups fail. Meaning supports H3–H6 and fenced code; resources use structured HTTP(S) dash links. See README for the complete subset.
- YAML uses strict camelCase fields. Duplicate keys, aliases, merges, non-string map keys and unknown fields fail. Only true/false resolve as implicit booleans.
- Content-source identity, revision pins, selectors and attribution metadata belong in `references/registry.json`; do not store external explanation bodies there. Bind references explicitly to a content identity/version and reader language. Meaning may also cite independent research directly beside the claim it supports. Mark those as supporting sources rather than grammar-reference bindings, and do not claim that an adjacent bound reference proves every nuance on a page.
- `Meaning` explains Japanese usage, meaning, and contrasts for a learner. Matcher coverage, parser/token details, component contracts and confidence-policy notes belong in the private implementation repository's `GrammarRules/authoring-notes/`. Known authoring headings and boilerplate fail validation here.
- A reference-backed page may use only its `# <headword>` title. Add `Meaning` when you have a real explanation; do not publish TODOs or fill the section with implementation notes. The scaffold deliberately creates a title-only companion.
- For an English `Meaning`, maintain a claim-scoped source note and review status in `docs/meaning-evidence.json`. Lint checks that each note links a source, identifies its limited scope, and matches the exact Meaning text hash. Record sentence provenance separately; when origin is unknown, do not describe an example as original or quoted.

## Checks
- Run `mise run lint` locally before sending PRs. Run `mise run build-db` for full local content, schema, database and client checks. Pushes and pull requests do not run hosted qualification.
- Give examples enough context to make the intended reading clear. Keep test fragments out of learner content. Lint rejects blank sentences, blank translations and identical example rows within an entry.
- For a wording review, run the [offline example overlap audit](README.md#checking-example-overlap) against the pinned local archive. Keep source credits and license notices with reused wording. A grammar citation alone does not establish the origin of a sentence.

## License
- The Manabi grammar dataset is licensed under **Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0)**. See `LICENSE` and [Terms of Use](TERMS_OF_USE.md). Respect the separate licenses and attribution requirements on external references and credited examples.

Matching definitions and regression fixtures belong in the private implementation repository. Public changes must not add executable matching fields or generated rule catalogs.
