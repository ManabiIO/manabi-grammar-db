# manabi-grammar-db-client

Read-only client for the Manabi Grammar SQLite bundle using the [official SQLite WASM engine](https://github.com/sqlite/sqlite-wasm), pinned to `@sqlite.org/sqlite-wasm@3.53.4-build2` (SQLite 3.53.4).

## Install

```bash
npm install manabi-grammar-db-client
# or
bun add manabi-grammar-db-client
```

## Relationship graph

The named export `lookupRelationshipGraph(graph, ruleID, kind)` queries the separate JSON output of `scripts/build_relationship_graph.py` without opening SQLite. Supply a trusted build and verify its integrity first. Omit `kind` for all recorded links. Use `incoming.neighbors` and `outgoing.neighbors` to navigate. Each neighbor lists the keys of its supporting `positions`. Keep the corresponding `references` and `sources` with their attribution and license notices. Show optional `comment-link` records as discussion mentions. Unknown lessons, stale bindings and uncredited sources throw.

Build `const categoriesFor = indexNinjalCategories(graph)` once per immutable graph. The result of `categoriesFor(ruleID)` includes every source sense in the lesson’s exact NINJAL categories, including unbound references. Display the original category, attribution, license, DOI and modification notice from the graph. Category membership alone does not imply synonymy.

Use `const groupsFor = indexCitationGroups(graph)` once per immutable graph, then `groupsFor(ruleID, kind)` to find source lists citing the lesson alongside others. Omit `kind` to include all kinds. Each group keeps its `originReferenceID`, ordered `positions` and confirmed `targets` keyed by reference ID. Follow each target’s bindings to `lessons`. Show citations with their source, contributor and license, keeping distinct captures, notes and comments separate. Co-citation alone gives no evidence of synonymy or contrast.

For graphs built with `--jgram-archive` and `--include-gloss-mentions`, filter by `gloss-mention`. These are Manabi selections from JGram meaning notes. Read `view.references[position.originReferenceID].glossCitation` and display its complete `text` as plain text with `entryCredits`, the reference’s `sourceURL`, attribution, modification notice and CC BY-SA 2.0 license. Highlight `position.label` at `position.mentionStart` in `Array.from(citation.text)` to count Unicode code points. Preserve separate NINJAL attribution and CC BY 4.0 for NINJAL targets. A mention does not establish equivalence.

For graphs built with `--include-alternative-forms`, pass `'alternative-form'` to `lookupRelationshipGraph` or the reference index. Read the publisher’s `alternativeForm` field on the origin reference and the position’s original `label`. Follow only confirmed `targetReferenceIDs`. Keep NINJAL attribution and CC BY 4.0 with these results.

For NINJAL graphs built with `--include-usage-links`, filter by `usage-link`. Read `view.references[position.originReferenceID].usageCitation` for the full Japanese field, SHA-256 and quotation index. Use the original context, NINJAL attribution and CC BY 4.0 notice for display. An empty target list preserves a quoted form whose sense has yet to be identified.

With `--wiktionary-cache` and `--include-wiktionary-see-also`, use `indexReferenceGraph(graph)('wiktionary:ja-kai-question', 'see-also')`. Keep the full list in position order, including labels with no confirmed target. The one-based `headingLine` locates the section and `sourceLine` locates a term. Display the Wiktionary attribution, revision, history, CC BY-SA 4.0 license and modification notice. The list alone makes no claim of equivalence.

When the builder also receives `--include-wiktionary-usage` with `--wiktionary-cache`, query `indexReferenceGraph(graph)('wiktionary:ja-kiri-only', 'usage-mention')`. Read `view.references[position.originReferenceID].usageNote.text` for the full note. The position’s `mentionStart` counts Unicode code points from zero. Keep the revision and contributor history links, CC BY-SA 4.0 license, attribution and modification notice with the note. These links identify terms mentioned in context and carry no automatic synonym or antonym label.

With a graph built using `--wiktionary-cache`, filter by `synonym` or `antonym`. Use `indexReferenceGraph(graph)('wiktionary:ja-dake-limit', 'synonym')` for a single sense. Preserve the term’s label, qualifiers and register, including on positions without a confirmed target. Display both the revision and contributor history URLs with the Wiktionary attribution, license and modification notice.

## Shared sources

Use `indexSharedLessonSources(bundle, client.all(), registrySHA256)` with a verified export from `scripts/build_lesson_sources.py` and the digest of its reference registry. Call the returned function with a rule ID. Each result contains the credited `source`, the exact `entry` and the other lessons that cite it under `others`. A shared reference can reflect two uses discussed in one passage. Keep it separate from the publisher’s relationship declarations.

Use `lookupLessonExamples(bundle, row, registrySHA256)` after verifying the lesson bundle digest. It returns the row’s corpus examples in their original order and appends a credited publisher example when supplied. Portable bundles support the original two publisher examples, the six-example expansion and the complete eight-example set. Bundles without publisher examples return the corpus examples or an empty array. Keep the supplied provenance and translation labels when displaying publisher examples.

## Usage

```js
import { ManabiGrammarDbClient } from 'manabi-grammar-db-client';

const client = await ManabiGrammarDbClient.fromFile('manabi-grammar.sqlite');
const allRows = client.all();
const ga = client.get('ja', 'が');

const guides = ga.data.info.en.Guides;
console.log(guides[0].name);

client.close();
```

If you already have the SQLite file loaded as a `Uint8Array`, call `ManabiGrammarDbClient.fromUint8Array(bytes)` instead of `fromFile`.

## API

- `static async fromFile(path: string)` – load from a SQLite file on disk in Node 22+ or Bun.
- `static async fromUint8Array(bytes: Uint8Array | ArrayBuffer)` – load from bytes in memory.
- `static prepareCatalog(catalog)` – deep-freeze and pre-index any trusted external catalog (`takoboto`, `wiktionary`, `ninjal`, `jlse`, or `jgram-wayback`) once so repeated per-rule lookups (`getSourceEntry`, `getWiktionaryDefinitions`, `getNinjalSenses`, `getNinjalComparisons`, `getStackExchangeAnswers`, `getJGramHistory`) run in O(1) without mutation hazards.
- `all(): Array<Row>` – return every grammar row. `Row` includes `targetLanguage`, `headword`, `variant`, and parsed JSON `data`.
- `get(targetLanguage: string, headword: string, variant = 1): Row | null` – fetch a single row.
- `getByRuleID(ruleID: string): Row | null` – resolve a grammar match's explanation by stable identity. Uses a bound indexed query; rejects ambiguous IDs in older catalogs. Use the same catalog snapshot as the matcher and verify `data.ruleVersion`.
- `row.data.learningEquivalentJmdictId`, when present, identifies the reviewed JMdict word that shares learning progress with the rule. Use the explicit field to link progress. Older snapshots and unreviewed rules omit it.
- `getLessonExamplePreview(ruleID, options?)` returns `{ sourceKind, exampleIndex, example }` or `null`. The complete example includes its own credits and any variant annotation. The preview prefers an eligible publisher supplement, then the first eligible corpus sentence. Use `lookupLessonExamplePreview(bundle, row, registrySHA256, options?)` for portable bundles. Both accept `{ humanEnglishOnly: true }` and preserve the index in the unfiltered lesson.
- `getLessonExamples(ruleID)` returns full examples and credits in lesson order. A linked publisher example appears after any corpus examples, so corpus example indices stay stable. Older snapshots without the supplement table return the corpus examples. An unknown lesson returns `[]`.
- `getLessonExamples(ruleID, { humanEnglishOnly: true })` keeps documented human translations, human-reviewed translations and English source texts such as transcripts and story passages. It excludes AI translations, unknown methods and missing evidence. Use the same option as the fourth argument to `lookupLessonExamples` for a portable bundle. The filtered records retain their provenance and any `illustratedVariant` annotation.
- `getExampleVariants(ruleID: string): Array<GrammarExampleVariantRow>` returns documented variant-form examples (`exampleIndex`, `form`, `guideURLs`) via the `grammar_example_variants` view. The indexes refer to the unfiltered list.
- `getGuides(ruleID: string, contentLocale?: string): Array<GrammarGuideRow>` – return ordered external guide links for a rule (optionally filtered to one companion locale) via the `grammar_guides` view, preserving `guideIndex`, fragments, and boolean `recommended`.
- `getJLPTWorkbookAppearances(ruleID: string)` returns the official practice workbook edition, level, question and both page-specific PDF links for each reviewed answer occurrence. The optional `questionType` distinguishes `formSelection`, `sentenceComposition` and `textGrammar`. For sentence composition, `correctOption` is the starred fragment. Older snapshots can omit the type. Workbook appearances are separate from publisher ratings.
- `getJLPTWorkbookMatches(2018, 'N3', 17)` finds every lesson linked to a question. Omit the question number to list a booklet’s reviewed matches. Results are ordered by question number and then rule ID. An empty array means no reviewed match is available in this snapshot.
- `getJLPTWorkbookQuestions(2018, 'N3')` lists all grammar questions in a booklet in order. Pass a third argument to select a single question. Each record links to the choices, the answer key and, for text grammar, the passage. An empty `ruleIDs` array means the question has no reviewed lesson match in this snapshot. An empty result means the question or booklet is unavailable, including in older databases without the index.
- `getJLPTLevel(ruleID: string): GrammarJLPTLevel | null` returns the first credited classification used for public search. Unclassified lessons and older snapshots without this view return `null`.
- `getJLPTLevels(ruleID: string): GrammarJLPTLevel[]` returns all reviewed ratings in priority order. For `kind: 'archive'`, keep the contributor credit, source header and license with the entry link. For `kind: 'guide'`, display the publisher and link the returned `guideName` to `sourceURL` so the scope of the rating stays visible. Publishers can disagree.
- `getByReferenceID(referenceID: string): Array<Row>` – resolve an external foreign reference key (such as `'takoboto:754'` or `'wiktionary:ja-reru-passive'`) to its bound grammar row(s) without scanning the entire catalog in JavaScript.
- `getSourceEntry(ruleID, catalog)` returns `{source, entry}` for a separately built JGram JSON catalog or `null` if absent. It rejects ambiguous or stale rule bindings and missing source credit. Supply a trusted build and verify file integrity before parsing it. Keep the source attribution, license, entry link, contributor credits and modification notice with any displayed text.
- `getWiktionaryDefinitions(ruleID, catalog)` returns an array of `{source, entry}` in citation order from the separate JSON file built by `scripts/build_wiktionary_catalog.py`. Call once for each trusted edition catalog (`wiktionary` for English and `jawiktionary` for Japanese). Show the headword and `entry.selector.sectionPath` so historical senses retain the 古典日本語 label. Display `entry.excerpt` and any English `entry.usageNotes` in order with their revision and history URLs, contributor attribution, license and modification notice. Each usage note has plain `text` and a one-based source `line`. Display `entry.usageExamples` beside that sense with the same credits. Each pair has a one-based source `line`, `sentence`, `translations.en` and `translationOrigin`. The method behind the published English is `source-unknown`. These illustrations stay separate from `getLessonExamples` and its human-English filter. Missing rules and uncited rules return an empty list. Incomplete, duplicate or stale citations throw.
- `getNinjalSenses(ruleID, catalog)` / `getNinjalComparisons(ruleID, catalog)` resolve bound NINJAL Nihongo Bunkei Database senses and verified similar/contrasting comparisons from `scripts/build_ninjal_catalog.py`, enforcing CC BY 4.0 attribution and pinned archive identity.
- `getStackExchangeAnswers(ruleID, catalog)` resolves pinned Japanese Language Stack Exchange opening-paragraph excerpts from `scripts/build_jlse_catalog.py` with author, revision, and CC BY-SA 4.0 verification.
- `getJGramHistory(ruleID, catalog)` looks up the separately built `scripts/build_jgram_history.py` catalog. Each hit retains the full `source` and `capture`. The `direct` flag identifies the historical page for this rule. The filtered `relationships` and `noteLinks` arrays are incoming references to this rule and retain repeats and positions. With `--include-comment-links`, the additional `commentLinks` array holds incoming discussion mentions. Its unfiltered counterpart, `capture.commentLinks`, preserves the credited links from the original capture. Treat discussion links as mentions only. Render the notes and annotations as plain text with contributor credits, replay links and the historical source license. Supply trusted build output and verify its integrity before use.
- `getRelatedEntries(ruleID: string): RelationshipGraph | []` – get the directed JGram targets for a rule. Targets are deduplicated by source reference ID and retain their original relationship positions. The result carries source attribution, license, entry link, archive tag, commit, and pinned archive SHA-256. Snapshots that predate the relationship table or have no targets return an empty array.
- `getIncomingRelatedEntries(ruleID: string): IncomingRelationshipGraph | []` – get the directed JGram origins pointing to a rule via the indexed `targetRuleID` lookup. Origins are deduplicated by source reference ID and retain their original relationship positions. Snapshots that predate the relationship table or have no incoming links return an empty array.
- `search(predicate: (row) => boolean): Array<Row>` – filter rows using a callback.
- `close(): void` – dispose of the connection and its WASM database buffer; repeated calls are safe. Queries after close throw.

TypeScript declarations ship alongside the ESM bundle as `index.d.ts`.

## Runtime and distribution

`ManabiJmdictLexiconClient` opens the prepared, definition-free JMdict SQLite
index using the same official read-only snapshot backend. Its separate schema
contains expression/reading pairs, positive canonical JMdict IDs and alias flags.
Use `getCandidates(expression, reading?)` for all alternatives, `metadata()` for
source provenance, and `close()` to release it. Queries bind inputs and fail if
more than 512 candidates would be returned. Search aliases with no reading are
eligible for a reading-filtered lookup and retain their empty reading plus
`isSearchAlias`. This class does not import Yomitan ZIPs or manage downloads.

Schema 2 additionally declares `categoryCoverage` in its metadata and returns
`applicableCategories` on each candidate. Categories belong to the exact spelling,
reading and entry ID; aliases always return an empty category array. An empty
array means this projection contains no applicable category for that candidate.
Schema 1 remains readable and omits this field, indicating unavailable category
evidence. Consumers that require categories must check declared coverage before
interpreting an empty lookup. Category membership does not select a contextual sense.

The self-contained `dist/` bundle selects `sqlite3-node.mjs` in Node/Bun and `sqlite3.mjs` in browsers. Keep those modules and `sqlite3.wasm` beside `index.js`; serve `.wasm` as `application/wasm`. The upstream runtime modules are copied unchanged, including their license notices. Browser module workers can fetch the database and pass its bytes to `fromUint8Array` without COOP/COEP headers:

```js
const response = await fetch('/manabi-grammar.sqlite');
if (!response.ok) throw new Error(`Database request failed: ${response.status}`);
const client = await ManabiGrammarDbClient.fromUint8Array(await response.arrayBuffer());
try {
    console.log(client.get('ja', 'が', 1));
} finally {
    client.close();
}
```

Connections use SQLite OO1 and `sqlite3_deserialize` with `SQLITE_DESERIALIZE_READONLY`, plus `PRAGMA query_only=ON`. Input bytes are copied without modifying the source. The generated database uses DELETE journal mode. WAL-mode files are rejected: deserialize does not support WAL snapshots, and changing a header could discard transactions.

No persistent VFS is installed. For future editable/offline dictionary storage, evaluate the official [OPFS SAH Pool VFS](https://sqlite.org/wasm/doc/trunk/persistence.md#sahpool), which avoids cross-origin isolation headers but requires coordination for exclusive access across tabs.

Build the client before testing: `mise run build-db` from the database repository builds the distribution, generates the snapshot, and runs client tests. `mise run client-build` only rebuilds the client.

Public grammar SQLite snapshots contain explanation content and reference bindings only. Matching definitions are a separate private build input. The generic read-only client does not install or execute them.

The default public database also exposes the directed JGram relationship graph in
`grammar_relationships`. It stores reference and rule identities, all 788 source
positions, and archive attribution metadata; it does not copy source prose into
the relationship table. `getRelatedEntries(ruleID)` returns an `origin`, a
`source` record with the CC BY-SA 2.0 license and pinned release details, and a
`targets` array. Each target includes its reference ID, current rule ID and
version, Takoboto entry URL, and the positions where it appeared in the archive.
