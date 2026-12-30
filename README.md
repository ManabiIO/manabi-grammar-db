# Manabi Grammar DB

All 660 Japanese grammar lessons have a focused external guide in English or Japanese and a versioned source binding. The catalog preserves JGram headwords and variants alongside the additional core lessons. English and Japanese explanations come from credited publications. The public build rejects inline Meaning sections, resource descriptions, unverified example changes and locally assigned levels. A missing example means no sentence was selected for that sense.

The [AI Text Archive](https://github.com/ManabiIO/manabi-grammar-db/tree/AI-Text-Archive) preserves the previous mixed-origin snapshot for historical review. Do not use it as a content source.

Executable matching rules, compiler tooling, matching schemas and regression corpora live in the private Manabi Grammar implementation repository. They are not included in this repository or its SQLite/releases. `ruleID` and `ruleVersion` remain public identifiers for associating a private match with its explanation page; neither contains detection logic.

## Yomitan

Run `python scripts/export_yomitan.py --output /path/to/grammar.zip` to create a local dictionary. Pass `--lesson-sources /path/to/lesson-sources.json` to include the [verified supplemental examples](#supplemental-examples). This option imports only the checked examples and their credits. It leaves the explanation catalogs out of the ZIP.

The dictionary includes all 660 lessons. Search for 〜つ〜つ, も〜ば and も〜ば〜も by the full pattern. These lookup keys do not match arbitrary intervening words in running text. Expand an example’s source to see its contributor notices, links, license and modifications. Additional examples and guides after the first three appear in expandable lists.

## External guides

The 660 lessons have 1,918 guide links. Each lesson has English and Japanese resources across at least two hosts. These include focused articles, dictionary senses and linked examples. For 今から思えば, the Japanese link highlights [an occurrence in 岡本綺堂’s 半七捕物帳](https://www.aozora.gr.jp/cards/000082/files/985_15040.html#:~:text=%E4%BB%8A%E3%81%8B%E3%82%89%E6%80%9D%E3%81%88%E3%81%B0%E9%9D%A2%E7%99%BD%E3%81%84%E4%B8%96%E3%81%AE%E4%B8%AD%E3%81%A7%E3%81%97%E3%81%9F%E3%80%82). Some links cover one part of a longer construction. For example, the これ以上〜ば lesson links to a dictionary entry for これ以上 and a separate guide to the conditional 〜ば.

Use the SQLite `grammar_guides` view to retrieve the links for one rule. The zero-based `guideIndex` preserves the order within each companion. `contentLocale` identifies the companion language. English companions can also link to Japanese publications. Keep section anchors and text fragments intact when opening URLs.

```sql
SELECT contentLocale, name, url, recommended, exampleLink
FROM grammar_guides
WHERE ruleID = ?
ORDER BY contentLocale, guideIndex;
```

In the JS client, call `client.getGuides(ruleID, 'en')` for the English companion, including the `exampleLink` flag. Check the variant when linking by headword. A publisher can cover different senses on different pages or in different sections of the same article.

When `exampleLink` is true, the guide opens at an example of this lesson’s sense. Offer a link to the publisher and keep the fragment intact. The public SQLite build uses example links for 〜まじき and と伝えていただけませんか. The [lesson source build](#supplemental-examples) can supply their full credited Japanese text and English translations. The coverage audit’s `--missing examples` lists lessons without a Sentence DB selection. Use `--missing exampleAccess` to find lessons that also lack a reviewed example link. Only embedded sentences count toward `examplePlacements`.

### Checking guide destinations

Run `python scripts/audit_guide_fragments.py --fetch-missing /path/to/new-snapshots` to download the pages with anchors or text directives. The optional network check uses curl and waits one second between requests. Use a fresh directory outside the repository and keep the HTML private. To repeat offline, run `python scripts/audit_guide_fragments.py /path/to/new-snapshots`. You can supply several directories and add `--fetch-missing` with another new directory to fetch only missing pages.

The audit groups links by page and stores each HTML snapshot under the SHA-256 of its UTF-8 URL without the fragment. It reports affected rule IDs and fails for missing pages, missing or repeated anchors, malformed escapes, unsupported directives and exact snippets with zero or multiple matches. Each snippet must be unique across the static page, even when the URL includes a fallback anchor. Exact snippets must fit within one HTML block. The check also rejects matches inside ASCII words. It approximates the static layout and leaves Japanese word boundaries to the browser. Choose a longer passage or a focused heading ID for repeated text. Review the destination in a browser when a site relies on scripts or a lesson changes.

Use `--word-guides` to verify Jisho, Bunpro vocabulary and OpenJLPT links against the lesson’s JMdict ID, including entries without a JLPT rating. Add `--all-guides` instead to include all links without fragments. This mode also checks for an HTML title, document text, common error pages and Kanshudo searches that replace a grammar entry. Bunpro grammar pages must identify the linked entry in their canonical URL. This distinguishes the two N5 pages titled から for [cause](https://bunpro.jp/grammar_points/%E3%81%8B%E3%82%89-because) and [origin](https://bunpro.jp/grammar_points/%E3%81%8B%E3%82%89). It checks bare Japanese Language Stack Exchange answer links in batches using the official API. Use `--answer-guides` to run just the direct answer checks. Both modes compare the accepted status, license, author ID and displayed name of imported answers with their credited records. Review changes to the live account or answer separately from the pinned revision. The cache key for each JSON response is the SHA-256 of the full API request URL. A changed batch needs a new snapshot. Offline success describes the saved responses. Review the lesson sense separately and refresh the snapshots to check for changes on the live site.

Run `python scripts/audit_guide_fragments.py --supplement --fetch-missing /path/to/new-snapshots` for all supplemental lessons. This checks whole pages, section links and highlighted snippets. Direct dictionary links must match the JMdict entry selected for the lesson. Pass the snapshot directory without `--fetch-missing` for an offline replay.

日本語NET uses numbered anchors that can move to another sense when a page is edited. The [heading pins](references/guide-headings.json) identify each linked heading and its parents. Highlighted text must fall within that section or a subsection. For text-only links, the audit checks the heading path of each snippet. After reviewing a changed target, use `Page(raw).heading_digest(fragment)` from `scripts/audit_guide_fragments.py` with the page bytes and URL fragment without the leading `#`. The key is the URL through the anchor, or the full URL for text-only links. Run `python scripts/audit_citations.py` to catch missing or unused pins.

Some lessons link directly to research papers in the National Institute for Japanese Language and Linguistics workshop archive. For example, [趙 海城 compares を通じて and を通して](https://www2.ninjal.ac.jp/past-events/2009_2021/event/specialists/project-meeting/files/JCLWorkshop_no5_papers/JCLWorkshop_No5_37.pdf). These links are marked PDF. Keep the papers out of the distribution. The `--all-guides` audit compares each complete PDF with its reviewed SHA-256 in `references/guide-pdfs.json`. A page-specific PDF link pins the full URL including its one-based `#page=N` target to the digest of the entire file. For instance, [page 8 of 一歩上を目指す学習者のために](https://www.bunka.go.jp/seisaku/kokugo_nihongo/kyoiku/seikatsusha/h24_nihongo_program_a/pdf/a_43.pdf#page=8) contains two examples of と伝えていただけませんか. Check the physical page in a PDF viewer before adding a pin. If a file changes, review the target again. A digest confirms the reviewed bytes and cannot determine the appropriate page by itself.

## Building licensed explanations

### All current lessons in one build

Use this optional export for a reader that needs all five sources in one file. It works independently of the legacy web exporter. Keep the generated file outside the repository and the public SQLite distribution.

```sh
mise exec -- python scripts/build_lesson_sources.py \
  --takoboto /path/to/grammar.sqlite \
  --ninjal /path/to/nihongo_bunkei_database20260126.zip \
  --wiki-cache .cache/wiktionary --answer-cache .cache/jlse \
  --example-cache .cache/wikisource \
  --output /path/to/lesson-sources.json
```

The command runs the pinned builders described below. The first run can download the reviewed Wiktionary, Stack Exchange, Wikisource and Aozora Bunko texts. Add `--offline` to require the requested caches. Omit `--example-cache` for the five explanation sources alone. It verifies all 660 lesson versions and 1,799 placements, stores 1,659 distinct references and prints the output SHA-256. Verify that file digest against your trusted build before parsing it. Compare `registrySHA256` with the SHA-256 of the unmodified `reference-registry.json` from the same SQLite release.

For a private SQLite build, `--lesson-sources` checks the registry digest and the exact order of each lesson’s references. A partial import through `--source-catalog` or the legacy `--reference-catalog` must also match current rule versions and approved references. Keep the web exporter’s `reference-details.json` paired with its original catalog identity. If the builder reports a stale version, regenerate both files from the matching release. An imported graph checks each bound capture against its current Takoboto entry.

Read `lessons[ruleID].references` in order. Each ID selects an `entries` record and its `sourceID` selects the matching `sources` header. Keep both records together, including the author, contributor history, source and revision links, license and modification notice where applicable. The English reader binding can lead to a Japanese source. JGram’s English gloss and Japanese notes retain their separate fields. NINJAL includes display segments for formations. Use the separate graph for comparisons and the historical catalog for archived observations.

```js
import { lookupLessonSources } from 'manabi-grammar-db-client';

const row = client.getByRuleID('grammar.ja.ha.topic');
const sources = lookupLessonSources(bundle, row, registrySHA256);
```

The lookup checks the supplied registry digest, rule version, citation order, source language and attribution. It expects an integrity-checked export. Render the text as plain text and follow the source-specific instructions below.

### Supplemental Japanese references

Build a separate Reader index with the reviewed selections in [supplement.json](references/supplement.json).
The IDs stay independent of the compiled lesson inventory. A `relatedRule` connects a reference
to an existing lesson without issuing a second rule or a dictionary learning link.

```sh
mise run build-supplement -- /path/to/nihongo_bunkei_database20260126.zip \
  --jmdict /path/to/JMdict_e-2026-12-25.gz --cache .cache/wiktionary --answer-cache .cache/jlse \
  --talpco-snapshot /path/to/talpco-eb474624-20261031 \
  --output /path/to/ReaderGrammarSupplement.json
```

Use a fresh output path. The first run can fetch the selected Wiktionary and Japanese Language Stack Exchange revisions.
Add `--offline` to require cached revisions. The builder checks the NINJAL archive,
[Wiktionary revision hashes and section selectors](references/supplement-wiktionary.json),
and the exact JMdict English XML gzip (SHA-256 `65f686bf82c1345c2f39a13100a861e44f4a843648437e6035bc2b6b73134ce4`).
JMdict sense numbers start at one. A later dump can have different sense order.

Keep each excerpt with its `summaryAttribution`, source identifiers and guides.
[NINJAL](https://doi.org/10.15084/0002000610) usage text and selected usage notes remain CC BY 4.0.
[Credited Stack Exchange passages](references/supplement-jlse.json), Wiktionary contributors’ definitions and [JMdict, Electronic Dictionary Research and Development Group](https://www.edrdg.org/edrdg/licence.html)
glosses remain CC BY-SA 4.0. External guides are links only. The optional [TALPCo snapshot](docs/talpco.md)
adds original Japanese and human-translated English pairs with per-language citations and
UTF-8 highlights. Without it the build omits examples. These records supply no levels or equivalences. They do not replace the compiled lesson build or its QA gates.

### Lessons sharing a passage

Use `grammar_shared_references` to find pairs of lessons bound to the same exact reference ID in the same target language and reader locale. The view includes both directions and excludes self-matches. For instance, [this discussion of に対して and に関して](https://japanese.stackexchange.com/a/59847) appears under both lessons. A shared citation records Manabi’s selection for each lesson. Only the relationship graph records which comparisons the publishers explicitly declared.

```sql
SELECT referenceID, otherRuleID, otherRuleVersion
FROM grammar_shared_references
WHERE ruleID = 'grammar.ja.source.takoboto.522' AND explanationLocale = 'en'
ORDER BY referenceID, otherRuleID;
```

```js
import { indexSharedLessonSources } from 'manabi-grammar-db-client';

const shared = indexSharedLessonSources(bundle, client.all(), registrySHA256);
const passages = shared('grammar.ja.source.takoboto.522');
```

Build the index once per verified bundle and complete set of rows. Each result keeps `source` and `entry` together with `others`, an array of rule IDs and versions. Results follow the lesson’s reference order. The same two lessons can share several distinct passages.

### Supplemental examples

The command above includes `--example-cache` to extract eight credited examples at build time. Two fill lessons without a Sentence DB match. Six show the headword where the corpus illustrates a variant. The combined build covers 660 lessons with 1,318 placements. The 1,310 corpus placements stay in the base rows. The supplemental texts live in `sourceExamples[ruleID]` alongside the lesson sources. Their [review record](references/source-examples.json) pins the rule version and SHA-256 of the complete example, including its credits and translation.

- **〜まじき** uses the utterance in 紫式部『源氏物語』「夕顔」, 國文大觀, printed p. 78, [scan leaf 81](https://commons.wikimedia.org/wiki/File:Kokubun_taikan_01.pdf#page=81). The Japanese text reproduces the public-domain print edition. The selector checks the [Wikisource transcription](https://ja.wikisource.org/w/index.php?oldid=152341) against its pinned revision and the quotation against a scan-reviewed text hash. Display the edition and transcription credits. The public domain mark covers the printed text. Keep `translationOrigin: ai` and the visible English prefix `AI translation: ` with Manabi’s translation.
- **と伝えていただけませんか** uses [JGram example 6159 by julz](https://takoboto.jp/bunpo/1598/#editable_Phrase_6159) from the pinned Takoboto archive. The same archive supplies the four examples below. Retain each contributor’s credit, attribution link, source URL, [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/) terms and modification notice. The archive supplies the English wording. Its translation method is unspecified, so `translationOrigin` is `source-unknown`.

| Headword | Corpus variant | JGram example and contributors |
|---|---|---|
| 今ごろになって ~も | 今頃〜ても | [3003 · dc, bamboo4](https://takoboto.jp/bunpo/1167/#editable_Phrase_3003) |
| いかんによらず | いかんにかかわらず | [5472 · ogtob](https://takoboto.jp/bunpo/1226/#editable_Phrase_5472) |
| ようではないか | ようじゃないか | [897 · Amatuka](https://takoboto.jp/bunpo/1267/#editable_Phrase_897) |
| と言ったらない | ったらありゃしない | [8734 · masakitenchi](https://takoboto.jp/bunpo/1792/#editable_Phrase_8734) |

Two further Japanese selections use Manabi translations marked `translationOrigin: ai` with the visible `AI translation: ` prefix.

- **〜に越したことは無いが** uses the kana spelling にこしたことはないが in [NINJAL’s 日本語文型データベース](https://doi.org/10.15084/0002000610). The selector reads the already bound sense `ninjal:f59d15f9eec04173.1` in `〜に越したことはない.xml`, connection 3, example set 4, counting from one. It removes the reading annotations and focus brackets. Preserve the editors, [contributor credits](https://repository.ninjal.ac.jp/record/2000610/files/readme.txt), ZIP and member identifiers, and CC BY 4.0 terms.
- **かけると** uses にかけると in 夏目漱石「長谷川君と余」, [first published in 1909](https://www.aozora.gr.jp/cards/000148/card762.html). The selector checks the [Aozora Bunko edition](https://www.aozora.gr.jp/cards/000148/files/762_14960.html) and strips only ruby readings and markup from the selected sentence. Keep the edition, transcription and proofreading credits. The public domain mark applies to Sōseki’s Japanese work.

The remaining variant-only lesson is かどうかのうちに. Its corpus example illustrates か〜ないかのうちに and carries that label.

After checking the bundle digest, call `lookupLessonExamples(bundle, row, registrySHA256)` to retrieve the lesson’s examples with provenance. The private SQLite import stores the complete records in `lesson_source_examples`. Query `grammar_lesson_examples` ordered by `ruleID, exampleIndex` for both sources, distinguished by `sourceKind` (`sentence-db` or `publisher`). Publisher examples follow corpus examples so existing variant indexes stay stable. The combined SQLite preview shows the headword example. `grammar_examples` and the Sentence DB selection lock continue to cover corpus records only. Without the supplemental build, retain the example links as fallbacks.

Run `python scripts/audit_coverage.py --lesson-sources /path/to/lesson-sources.json --missing examples` to check combined coverage. The audit verifies each supplemental digest and lesson binding against a focused guide or the exact NINJAL sense. It accepts only complete sets of two, six or eight. Omit `--lesson-sources` to measure Sentence DB coverage alone.

### JGram via Takoboto

Install the tool versions in `mise.toml` and the Python dependencies from `requirements.txt`. Use the [v0.6.0 archive](https://github.com/aehlke/takoboto-grammar-db/releases/download/v0.6.0/grammar.sqlite) with the SHA-256 pinned in `references/registry.json`. Choose a new output path outside the checkout.

```sh
mise exec -- python scripts/build_source_catalog.py /path/to/grammar.sqlite --output /path/to/grammar-sources.json
```

The optional offline step exports 643 English glosses, 150 Japanese notes, 360 formation records and 585 source level labels. Treat `sourceJLPTLevel` as the archive's own classification. Keep this JSON separate from the public SQLite bundle. The source header identifies JGram contributors, Takoboto, the archive release, modifications, attribution and [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/). Preserve the entry credits and source URL alongside the text. The client can resolve `getSourceEntry(ruleID, catalog)` using a parsed catalog from a trusted build.

`references/jgram-relationships.json` records only directed source IDs and positions. The build checks the pinned digest and resolves 788 positions to 784 distinct ordered pairs from 382 entries in `grammar_relationships`. `getRelatedEntries(ruleID)` groups repeated targets and preserves positions and attribution. Related links make no claim of synonymy, contrast, prerequisites or reverse links.

### Cited JLPT levels

The public build has a credited search level for 653 of 660 lessons. JGram via Takoboto supplies 585 ratings. Linked publications supply 924 reviewed ratings for 520 lessons. Of these lessons, 452 also have an archive rating and 68 rely on the guides alone. Across 1,509 citations, 234 lessons have different ratings across sources or forms. These are publishers’ estimates. For example, 日本語NET assigns なければならない to N5 and Bunpro assigns it to N4. The filter follows the archive first, then the first citation in the [guide review](references/guide-levels.json). All ratings remain visible. Display the linked `guideName` when the source covers a particular form or sense. For れる・られる, the source distinguishes N4 passive and potential uses from N3 spontaneous and honorific uses. Neither URL text nor a private editorial override sets the search level.

A page counts once per lesson, even if several links highlight different passages. Bunpro grammar ratings must match the linked canonical URL, the main grammar record’s slug and its level. For 日本語NET, the title and all explicit lesson level fields must agree. The [から guide](https://nihongokyoshi-net.com/2020/06/10/jlptn5-grammar-kara/) remains useful for the causal sense, but its reviewed title said N5 and its level field said N4. The database omits that rating.

Use `client.getJLPTLevels(ruleID)` for the ordered list, or `client.getJLPTLevel(ruleID)` for the first rating or `null`. In SQLite, query `grammar_jlpt_levels` by `ruleID` and order by `citationIndex`. Keep the source header in `sourceData`, `sourceURL` and contributor `credits` with the value. Archive classifications retain JGram’s CC BY-SA 2.0 terms. The external guide review stores factual ratings, URLs and hashes. Word ratings require the same JMdict entry as the lesson. The verifier checks Jisho’s single word badge, Bunpro’s vocabulary record and OpenJLPT’s canonical JMdict ID and level field. Meshclass supplies its own vocabulary tags. Its course recommendations are excluded. For 今では, Meshclass lists N3 and OpenJLPT lists N4. For 下さいませんか, Mazii distinguishes N4 for Vてくださいませんか from N5 for Nをくださいませんか. Enuncia lists the verb request at N5.

For [どちらかといえば](https://bunpro.jp/grammar_points/%E3%81%8B%E3%81%A8%E3%81%84%E3%81%86%E3%81%A82), Bunpro rates ～かというと ② at N3. Its exercise 8288 accepts かといえば after どちら. The verifier checks the prompt, accepted form and parent lesson ID. For のではないか, [ゆたか](https://yutakanihongo.com/n3-nodewanaidarouka_nodehanaidarouka) classifies のではないかと思う and のではないだろうか as N3. [Bunpro](https://bunpro.jp/grammar_points/%E3%81%AE%E3%81%A7%E3%81%AF%E3%81%AA%E3%81%84%E3%81%A0%E3%82%8D%E3%81%86%E3%81%8B) rates のではないだろうか at N2.

[Japanesetest4you](https://japanesetest4you.com/flashcard/learn-jlpt-n2-grammar-%e3%81%9a%e3%81%ab%e3%81%99%e3%82%80-zu-ni-sumu/) places three examples of なくてもすむ in its N2 lesson on ずに済む and なくて済む. The verifier checks the examples and the highlighted variant because the title alone omits も.

To reproduce [the archive metadata](references/jgram-levels.json), append `--levels-only` to the JGram build command and compare the new file byte for byte. To review the linked sources, run `python scripts/jlpt_levels.py --fetch-missing /path/to/private-cache`. Pass existing cache directories as positional arguments to repeat the check offline. The verifier checks each normalized HTML title and explicit rating. For sites with separate level fields it checks the publisher’s entry metadata. The 絵里子塾 video citation requires the reviewed video and channel IDs. Review any changed pages for sense and level before updating the pins. Use `python scripts/audit_coverage.py --missing jlptLevel` to list the unclassified lessons.

#### Official JLPT practice workbooks

Start with `python scripts/audit_coverage.py --jlpt-review` to compare credited ratings with the latest official workbook evidence for each lesson. Add `--missing jlptLevel` to restrict the comparison to unrated lessons. The [JEES test papers FAQ, Q12](https://info.jees-jlpt.jp/faq/test_papers.html) lists the 2018 and 2012 editions. The [organizers’ disclosure notice](https://www.jlpt.jp/e/topics/202401191708325175.html) explains why newer posted papers cannot be authenticated against official answer keys.

In `jlptReview`, `questions` lists the reviewed matches newest first with links to the question, passage where relevant and official key. `latestEdition` is the newest **workbook edition** containing a match for that lesson. It is null when there is no reviewed match. `latestLevels` contains every level with a match in that edition. `sharedLevels` shows which of those levels also occur among the linked publisher ratings. A match can involve grammar learned at an earlier level. For example, [2018 N1 question 45](https://www.jlpt.jp/samples/sample2018/pdf/N1G.pdf#page=6) uses させられる in the [correct answer](https://www.jlpt.jp/samples/sample2018/pdf/N1answer.pdf#page=1), while [Bunpro](https://bunpro.jp/grammar_points/causative-passive) and [毎日のんびり日本語教師](https://mainichi-nonbiri.com/grammar/n4-saserareru/) teach it at N4.

#### Reports from posted exams

The same report lists `reportedExams` separately, newest first. The [review ledger](references/jlpt-reported.json) records 19 reported grammar answers from December 2024 and two reading occurrences from July 2023 and July 2021. These are selected observations. They never set a search rating, add a learner guide, or enter the official workbook counts. The sites may share upstream transcriptions.

For each `reportedAnswer`, JLPT Practice Test supplies the reported option number. Compare the date, level, question, ordered choices and sense with the linked TryNihongo item. A site’s HTML anchor may differ from the printed question number. For sentence ordering, check the starred slot. For `readingPassage`, the construction occurs in the passage and there is no option claim. For example, [July 2023 N1 reading](https://www.jlptpracticetest.com/n1/202307/grammar) includes なき in the [passage for question 47](https://trynihongo.com/ja/ri-ben-yu-neng-li-shi-yan-jlptyu-hui-wen-fa-du-jie-tesuto-n1-2023nian-7yue-q1334#question-55). The review retains only metadata. Recheck both sources before updating the ledger and its digest in `scripts/jlpt_levels.py`.

#### Official workbook citations

The [workbook citations](references/jlpt-workbooks.json) document 169 correct-answer appearances across 103 lessons in the 2012 and 2018 editions, covering N1 through N5. They cover 165 of the 232 grammar questions, counting each edition, level and question number once. One answer can illustrate multiple constructions or match two JGram entries for the same form. The index is selective. An absent entry means we have no reviewed match for that lesson. Both [2012 N1 question 29](https://www.jlpt.jp/samples/sample2012/pdf/N1G.pdf#page=1) and [2012 N2 question 35](https://www.jlpt.jp/samples/sample2012/pdf/N2G.pdf#page=1) use the same question involving させられる. An appearance records a form in the correct answer, including the construction completed by a starred fragment. The workbook does not specify which part of that answer sets the difficulty or assign a syllabus level to the form.

Use `client.getJLPTWorkbookAppearances(ruleID)` or read `grammar_jlpt_workbooks.data` as JSON. Each citation includes the rule version, edition, level, section, problem group, question, answer option, page numbers and SHA-256 pins for both official PDFs. The level verifier checks the hashes of all 20 documents before using their contents. It extracts the complete grammar table from the first page of each answer key with `pypdf` and checks every recorded option. It checks the section, the PDF page containing the choices for the question, and the printed page number against the layout of that edition. Review the cited question and answer key together to check the interpretation.

To look up a question, call `client.getJLPTWorkbookMatches(2018, 'N3', 17)`. The [starred answer](https://www.jlpt.jp/samples/sample2018/pdf/N3G.pdf#page=7) links to both 〜んです and ている. Omit the question number to list the reviewed matches for a booklet in question order. Each match contains the lesson ID and both source links.

Use `client.getJLPTWorkbookQuestions(2018, 'N3')` to browse all grammar questions in a booklet, or pass a third argument to select a question. The public build indexes all 232 questions in `grammar_jlpt_questions`. Read `data` as JSON. A question with no reviewed match has an empty `ruleIDs` array. An unavailable booklet or an older database without the index returns an empty result. Partial builds include the booklets represented by their lesson citations.

The `questionType` field distinguishes selecting a form (`formSelection`), ordering a sentence (`sentenceComposition`) and filling a passage blank (`textGrammar`). For ordering, `correctOption` on the match identifies the starred fragment. Read it with the other pieces in their completed order. For text grammar, `passagePDF` opens the numbered blanks and `questionPDF` opens the choices. The database omits question and answer text.

Run `python scripts/audit_coverage.py --missing jlptWorkbook` to find lessons without a reviewed appearance. The summary counts lessons, distinct questions and appearances separately. With `--quality`, each item in `unlinkedWorkbookQuestions` links directly to the choices and answer key. For example, [2018 N4 question 6](https://www.jlpt.jp/samples/sample2018/pdf/N4G.pdf#page=3) and its [answer key](https://www.jlpt.jp/samples/sample2018/pdf/N4answer.pdf#page=1) support an occurrence of question-word でも. [Bunpro’s rating](https://bunpro.jp/grammar_points/%E3%81%A7%E3%82%82) supplies the search level.

### Historical JGram lessons and comparisons

```sh
mise exec -- python scripts/build_jgram_history.py /path/to/grammar.sqlite --output /path/to/jgram-history.json
```

Use the same pinned [v0.6.0 SQLite release](https://github.com/aehlke/takoboto-grammar-db/releases/tag/v0.6.0) for both catalogs. The builders check the release identity, licenses and embedded attribution notices. Retain the [CC BY-SA 2.0](https://creativecommons.org/licenses/by-sa/2.0/) notice, original and replay URLs, contributor credits and modification statement with all excerpts.

The optional historical catalog preserves 1,661 entry observations. A capture timestamp dates the archived copy. Different collections can contain the same wording or disagree about an entry.

| `collection` | Entry observations | Source |
| --- | ---: | --- |
| `latest-indexed` | 893 | 890 recovered JGram pages |
| `archivebot-2015-02` | 767 | 766 pages from the ArchiveTeam backup |
| `earlier-indexed-revision` | 1 | Earlier capture of `sou-2` for reported information |

The builder includes 152 selected whole notes, 1,936 declared relationship positions and 607 readable internal note destinations. It preserves source positions even when the note body is omitted. A damaged annotation has `annotation: null` and `annotationOmitted: true` (70 positions). The 290 unreadable note destinations are counted in `omittedNoteLinkCount`. The 147 observations marked `sourceSectionsComplete: false` exclude separately copyrighted Tutorial sections. Check `damagedTitle` and `damagedLabel` before displaying archived identifiers.

Use `getJGramHistory(ruleID, catalog)` for direct observations and incoming references. The builder links 1,314 captures to 641 current JGram entries. It checks label and numeric ID together, with a special case for the earlier revision of entry 663. JGram reused some IDs. For [56 other reviewed label changes](references/jgram-renames.json) across 50 entries, the builder also checks the exact capture key and either identical title and meaning (14) or the same numbered example with identical Japanese after whitespace removal (42). The history and graph expose the check in `bindingEvidence`. No example text is exported by this check.

For 13 declarations in the 2015 backup, the destination label changed in a later capture. The builder checks that both captures cover the same lesson and have the same ordered list of contributors and destinations apart from that one label. It also verifies a current JGram link to the same entry and matches the old label to the destination title or reading. For example, the older ばかりに page points to ばかり, which the later page identifies as `bakari-2`. The original label remains intact, `targetCaptureKey` stays null and `targetBindingEvidence` records the later page, the reviewed label and both link positions. The historical graph keeps this evidence on the declaration.

Two other abbreviated labels occur in both collections. For が早いか → や否や, the Japanese glosses of [1366](https://takoboto.jp/bunpo/1366/) and [1303](https://takoboto.jp/bunpo/1303/) identify each other. For 通じて → を通して, the [386](https://takoboto.jp/bunpo/386/) meaning example names the reading and [1679](https://takoboto.jp/bunpo/1679/) matches the use. The archived declaration describes the latter entry as unmade at the time. Both mappings point only to current lessons. The original labels `inaya` and `通して` remain intact. For these four positions, `targetBindingEvidence.via` is `current-gloss`. The evidence gives the precise archive fields, SHA-256 hashes, credits and URLs used for review. No new example text is copied into the catalog.

Pass `--include-comment-links` to the history builder to expose credited discussion links separately. With that option, `getJGramHistory` also finds captures that mention the requested lesson only in comments. Each hit’s `commentLinks` contains incoming mentions. Its `capture.commentLinks` contains all cross-page mentions from the original capture, including unresolved ones. Keep the comment and link positions together. No comment bodies are exported.

Each `targetCaptureKey` resolves within its collection only. Multiple entries on the same page retain their `pageEntryPosition` and ambiguous destinations remain unresolved. Keep `relationships` separate from links in notes. Neither implies synonymy or a reverse link. Render source strings as plain text and keep historical material separate from verified Sentence DB selections.

### English and Japanese Wiktionary definitions

```sh
mise exec -- python scripts/build_wiktionary_catalog.py --cache .cache/wiktionary --output /path/to/wiktionary.json
mise exec -- python scripts/build_wiktionary_catalog.py --edition ja --cache .cache/wiktionary --output /path/to/jawiktionary.json
```

The English [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) catalog contains 252 English definitions from 196 Japanese entries on English Wiktionary. Its 276 placements cover 236 grammar variants. The Japanese edition contributes 121 Japanese definitions from 64 pages, with 147 placements across 130 variants. The Japanese edition uses revisions from 2021 or earlier. For instance, the [まい entry](https://ja.wiktionary.org/w/index.php?title=まい&oldid=1540985) gives separate senses for negative intention and negative prediction. The two たまらない definitions also have separate bindings for the lessons illustrated by 行きたくてたまらない and 痛くてたまらない.

Call `getWiktionaryDefinitions(ruleID, catalog)` once per edition to retrieve the cited senses in order. Show the edition, headword and section path with the definition, including the 古典日本語 heading for historical forms. The Japanese adapter normalizes recognized heading templates, displays simple links and emphasis as plain text, and keeps phonetic readings in parentheses. It keeps the original Japanese punctuation. Preserve the usage labels, since the same spelling can serve different grammatical roles. The builder downloads only the pinned revisions, checks page identities and SHA-256 hashes, and extracts the reviewed section and sense. The selector accepts plain definitions and a limited set of inline templates. It preserves usage labels, qualifiers and dates and rejects unsupported markup. Add `--offline` to require an existing cache. Each excerpt includes the revision URL and contributor history. Keep both links with the source attribution, license and modification notice. The English edition also includes 44 reviewed usage notes across 38 lessons under `entry.usageNotes`. Each `{line, text}` pair matches one entry in `selector.usageLines`, counting from line 1 of the pinned revision. The builder checks the Usage notes heading under the selected definition section. Display the notes in order beside that definition with the same attribution. The notes can contain short illustrations, including [に and で for location](https://en.wiktionary.org/w/index.php?title=に&oldid=92507921#Japanese). Standalone quotations stay outside this catalog.

The English catalog also includes 91 bilingual illustrations across 72 senses and 72 lessons. Three of these senses appear under two lessons each, bringing the total to 94 placements. For example, [なきゃ](https://en.wiktionary.org/w/index.php?title=なきゃ&oldid=89779707#Japanese) has separate examples for the obligation and conditional senses. [ところ](https://en.wiktionary.org/w/index.php?title=所&oldid=96316104#Japanese) keeps the examples for an imminent action separate from those for a just-completed action.

For each item in `entry.usageExamples`, keep `sentence`, `translations.en`, the one-based source `line` and the parent entry’s revision, history, attribution, CC BY-SA 4.0 license and modification notice together. The [usage example template](https://en.wiktionary.org/wiki/Template:ja-usex/documentation) supplies the English. The edit history does not establish a translation method, so all pairs carry `translationOrigin: source-unknown`. These illustrations stay separate from the lesson example totals and the human English filter.

The builder reads only `selector.exampleLines` in the uninterrupted run of usage examples below the exact definition, at the same nesting depth. A single synonym list can precede the examples. The relationship parser checks that list separately. It resolves displayed words, removes bold markup and Japanese segmentation markers, and omits the reading field. It rejects quotation markers, named arguments such as `ref=`, and unsupported markup. A definition can follow its number marker without a space, as in [ってば](https://en.wiktionary.org/w/index.php?title=ってば&oldid=75120680#Japanese), where the sentence-final use is the second sense.

### NINJAL Japanese usage and comparisons

Download the [26 January 2026 XML release](https://repository.ninjal.ac.jp/record/2000610/files/nihongo_bunkei_database20260126.zip) from the [Nihongo Bunkei Database](https://doi.org/10.15084/0002000610). Prashant Pardeshi and Yuriko Sunakawa edited this work, published by the NINJAL Research Department under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Retain the source header, DOI, [credits](https://repository.ninjal.ac.jp/record/2000610/files/readme.txt), license and modifications with the excerpts.

```sh
mise exec -- python scripts/build_ninjal_catalog.py /path/to/nihongo_bunkei_database20260126.zip --output /path/to/ninjal.json
```

The offline builder checks the archive hash before reading XML. It exports 958 senses across 800 headwords and 1,988 formation records. It strips inline reading annotations and omits example sets. The original difficulty field is `sourceLevel`. Its scale is specific to NINJAL. Each reviewed selector identifies an exact filename, member hash and one-based sense number. The English reader binding can lead to Japanese text with `contentLanguage: ja`.

For 80 NINJAL sense selections, `getSourceEntry` also exposes `entry.senseEvidence` on the corresponding JGram entry. Each record links a NINJAL `senseReferenceID` to an example in the pinned JGram archive. The JGram builder checks the entry, publisher example ID, zero-based position and SHA-256 of the original Japanese. The selection is Manabi’s editorial judgment. For instance, examples 3147 and 3148 under JGram 1130 support the beneficiary senses of ため and ために. These pointers contain no example text. Keep them separate from the Sentence DB selections.

For display, use `entry.formationSegments` from a freshly built catalog. Each position corresponds to the same index in `entry.formations`. Render each segment’s `text` as plain text, applying strikethrough when `strikethrough` is true. Skip empty lists (23 blank source fields) and `null` (the ようもない entry gives a ようがない formation). The original formation strings retain the publisher’s inline notation, including two irregular closing tags. Never insert them as HTML.

Use `getNinjalSenses(ruleID, catalog)` for the 647 reviewed placements across 362 current variants. Each result contains the source, entry and versioned binding. Unbound entries remain available in the separate catalog for lookup by `referenceID`. The 1,559 similar and 135 contrasting expression positions preserve the original order, including self-references. The builder treats the two wave dash characters as equivalent for lookup.

Use `getNinjalComparisons(ruleID, catalog)` with a freshly built catalog. Each result includes the original sense and binding, source credit, comparison link and matching candidates. Follow the entries in `targets`, which is empty for an unresolved label. The singular `target` is set only when one destination is confirmed. For a group, `link.targetReferenceIDs` records all confirmed IDs in publisher order. The 1,694 comparison positions include 1,583 resolved positions with 1,597 destinations, counting repeats.

| Resolution | Positions | Evidence |
| --- | ---: | --- |
| `unique-label` | 1,224 | One sense matches the title or XML filename. |
| `reciprocal-category` | 205 | Both senses list each other under the same relationship kind. Each label selects exactly one sense within the shared NINJAL category. |
| `reviewed-sense` | 117 | Review of the source usage and category identified one of the listed candidates. |
| `reviewed-form` | 27 | A reviewed spelling, formation, reading, polite counterpart, listed alternative or filename identifies a single sense. |
| `reviewed-group` | 10 | Seven positions list multiple expressions. Three more point to multiple senses of one headword. |
| `ambiguous` | 5 | Multiple senses match. The catalog keeps all matching IDs in `candidateReferenceIDs`. |
| `unmatched` | 106 | No verified destination for this source label. |

The pinned `references/ninjal-comparisons.json` records each reviewed choice by origin sense ID, relationship kind and zero-based position within that kind. The `targets` map selects existing exact-label candidates. The `forms` map additionally pins the verbatim label, evidence field (`reviewedVia`) and ordered target IDs. A listed alternative must also have a separate comparison to the expanded form. For the abbreviated potential suffix, the full filename and reciprocal comparison must agree. A `formation` review requires the exact title and formation. A `reciprocalTitle` review also checks a shared category and a unique reverse link of the same kind, plus any pinned formation. For example, the comparison from ～かのようだ to ～みたい selects the figurative sense of ～みたいだ. The short label ～ならともかく under ～ならいざしらず leads to 〜ならともかくとして. Its usage note names the shorter form, and its comparison list points back to ～ならいざしらず. The builder and client check each group against the complete set of titles. Only reviewed positions can be split because a middle dot can also separate conjugations of a single headword. Earlier catalogs may still show these links as unresolved.

Three `politeForm` lookups lead to a different register. Show the original comparison label alongside the destination title. NINJAL explicitly identifies the plain form in the destination’s usage text. The review pins both categories to distinguish the invitation and offer senses of ～ましょうか. The third lookup leads from 〜かろう’s comparison with 〜だろう to the inference sense of 〜でしょう. No new comparison is inferred for other positions.

For a single label with several senses, `reciprocalSenses` requires every target sense to point uniquely back to the origin under the same relationship kind. This covers the three senses each of ～ておく and ～とく. The `usageSenses` check for 〜たって uses the source’s usage note and both conditional categories for ～ても. The purpose ～ため → ～に review follows the parallel ～ために comparison and its reciprocal link. The original candidate lists remain available.

Resolution is a Manabi lookup decision. Only the labels, categories and relationship kinds come from the publication.

### Combined relationship graph

Build a separate JSON index for lesson navigation with the same pinned NINJAL ZIP. JGram links come from the verified relationship snapshot. The default graph omits example sentences and explanation text.

```sh
mise exec -- python scripts/build_relationship_graph.py /path/to/nihongo_bunkei_database20260126.zip --output /path/to/graph.json
```

Look up `rules[ruleID].outgoing` or `rules[ruleID].incoming` and read each key in `positions`. Each key identifies a source reference, kind and position. The 2,482 positions retain the original direction and repetitions. JGram supplies 788 `related` positions. NINJAL supplies 1,559 `similar` and 135 `contrasting` positions. Keep the corresponding `sources[sourceID]` attribution, license and modification notices with each result.

For an outgoing position, follow each `targetReferenceIDs` item to `references[id].bindings`. For incoming positions use `originReferenceID`. A binding identifies a lesson and rule version. Multiple senses can lead to the same lesson, including the starting lesson. A sense without a current lesson has empty bindings. An unresolved comparison has no targets even when it has candidates. The incoming index records each position once per lesson and never adds a reverse assertion.

For a private SQLite build with `--graph`, join `relationship_edges.originReferenceID` and `targetReferenceID` to `relationship_references.referenceID`. Its `data` JSON keeps each source record, including archive URLs and references with no current lesson. Multiple rows can share a `positionKey` when a publisher lists several targets or a sense maps to several lessons. Count distinct keys to count source positions. Read the graph’s credits and modification notices from `relationship_sources.data` by `sourceID`. A publisher’s `lesson_sources` notice can cover different material. Keep these optional inputs and the enriched database out of the public distribution.

Look up one lesson in the built graph. Omit `--kind` to include all relationship kinds in that file.

```sh
mise exec -- python scripts/query_relationship_graph.py /path/to/graph.json grammar.ja.souda.appearance --kind contrasting
```

In JavaScript, import `lookupRelationshipGraph` from `manabi-grammar-db-client`. Pass a trusted JSON graph, the rule ID and optionally a kind such as `similar` or `note-link`. The returned fields match the Python lookup. Verify the graph before loading it and compare `lesson.ruleVersion` with the current lesson before presenting results.

```js
import { lookupRelationshipGraph } from 'manabi-grammar-db-client';

const view = lookupRelationshipGraph(graph, 'grammar.ja.souda.appearance', 'contrasting');
for (const neighbor of Object.values(view.outgoing.neighbors)) {
    console.log(neighbor.headword, neighbor.positions.map(key => view.positions[key].label));
}
```

To browse NINJAL’s own sense categories, run `python scripts/query_relationship_graph.py /path/to/graph.json --categories grammar.ja.aidani.while` or call `indexNinjalCategories(graph)(ruleID)`. Each group preserves the full `category` label, including the distinction between 時｜期間 and 時｜直後. Its `referenceIDs` include unbound senses. The `ruleIDs` list includes each current lesson once, including the requested lesson. Read the source header and display NINJAL’s credit, license, DOI and modification notice with the labels.

The SQLite view `ninjal_sense_categories` exposes the same categories when importing a graph. It retains unbound senses with a null `ruleID`. There are 109 categories with multiple current lessons, covering 294 lessons. Sharing a category adds no relationship to the graph.

To explore an individual source sense or archive capture, use its exact reference ID. This also reaches 382 NINJAL senses and 347 historical JGram captures without current lesson bindings in the full graph.

```sh
mise exec -- python scripts/query_relationship_graph.py /path/to/graph.json --reference ninjal:3dc308caa55c4c2e.2 --kind similar
```

In JavaScript, import `indexReferenceGraph` and call `const query = indexReferenceGraph(graph)` once for each immutable graph. Then call `query('ninjal:3dc308caa55c4c2e.2', 'similar')`. Both tools return ordered arrays of position keys under `outgoing` and `incoming`, plus the corresponding `positions`, `references` and `sources`. Even an isolated reference retains its source credit. Only confirmed targets have incoming positions. A self-link appears in both directions.

To find lessons cited together, use `--groups` with a lesson ID. For example, the second note in JGram’s [そのとき list](https://web.archive.org/web/20200215021230id_/http://jgram.org:80/pages/viewOne.php?tagE=at-the-time-group) cites 〜が早いか, そばから and や否や. The list has no lesson of its own.

```sh
mise exec -- python scripts/query_relationship_graph.py /path/to/with-history.json --groups grammar.ja.source.takoboto.1366 --kind note-link
```

In JavaScript, call `const groupsFor = indexCitationGroups(graph)` once and then `groupsFor(ruleID, kind)`. Each group preserves one origin and relationship kind. Individual notes, comments, captures and dictionary lines stay separate. The ordered `positions` include unresolved labels for context. The `targets` map contains only confirmed, lesson-bound references other than the origin, each with its supporting position keys. Follow their bindings into `lessons`. A list needs at least two distinct targets and two distinct lessons.

Present these results as citations with their source credits and original context. A list can cover different senses, and a comment can question a comparison. For example, JGram’s evaluation list mentions まじき without identifying the sense. Group membership adds no direct relationship between the cited lessons and leaves the summary counts unchanged.

Use `python scripts/query_relationship_graph.py /path/to/graph.json --summary` to count distinct directed lesson pairs and list lessons with no incoming or outgoing neighbor. Add `--kind` to limit all counts to one relationship kind. The `unresolvedPositions` count covers source labels with no confirmed destination. A resolved position can still lack a lesson neighbor when either endpoint has no binding or both refer to the same lesson. A group can reach multiple lessons from one position.

Each direction groups other lessons under `neighbors` by stable ID. For example, three NINJAL forms of negative prediction lead from appearance そうだ to the same lesson. Its three position keys preserve the distinct source labels. Follow the keys into `positions` and retain the corresponding `references` and `sources` with any displayed results. The `withoutNeighbor` list keeps positions that have no other bound lesson, including unresolved comparisons and links back to the same lesson. Candidate references alone never create a neighbor.

#### English Wiktionary comparisons

Pass `--wiktionary-cache` to include 48 synonym and two antonym positions from 30 Japanese senses. Use the existing English Wiktionary catalog cache. The graph builder reads it offline and checks the source revision, definition path, immediately following list and full set of rendered terms against the [review record](references/wiktionary-relationships.json).

```sh
mise exec -- python scripts/build_relationship_graph.py /path/to/nihongo_bunkei_database20260126.zip \
  --wiktionary-cache /path/to/wiki-cache --output /path/to/with-wiktionary.json
mise exec -- python scripts/query_relationship_graph.py /path/to/with-wiktionary.json \
  --reference wiktionary:ja-dake-limit --kind synonym
```

Each `sourceLine` counts from one in the cited revision. The zero-based `position` follows the order in that line. Retain `label` and any `qualifier`, `register`, `reading`, `romanization` or `gloss`. Display the Wiktionary attribution, CC BY-SA 4.0 license, modification statement, revision link and contributor history with each result. Use the publisher’s relationship kind only for the cited sense. For example, だけ has separate lists for limitation and amount. Use the exact reference ID to tell them apart.

Manabi matched 22 positions to specific dictionary senses. The remaining 28 keep their published labels with empty target lists. A spelling alone cannot select a sense. For instance, the agent use of によって mentions に, but the bound に definitions cover other uses. The comparison from は to も also remains unbound. The reciprocal declaration on [も](https://en.wiktionary.org/w/index.php?title=も&oldid=92457513#Japanese) belongs to the broader topic marker heading, one level above the “also” sense. The graph adds no reverse links. This option combines with the JGram archive options below.

#### English Wiktionary See also lists

Use `--wiktionary-cache /path/to/wiki-cache --include-wiktionary-see-also` to add six complete [reviewed lists](references/wiktionary-see-also.json). The lists contain 13 positions. Six link the reciprocal pairs かい and だい, なら and たら, and さえ and すら. Seven preserve the original label without a confirmed destination. For example, to see both items listed for the interrogative かい, use `--reference wiktionary:ja-kai-question --kind see-also` in the graph query.

Each position records the one-based `headingLine` and `sourceLine` in the pinned revision. Keep the section's order, source credits, revision and history links, license and modification notice. The section can cover several senses. Manabi selected the lesson bindings after reviewing both lists. A See also link does not establish synonymy.

#### Mentions in English Wiktionary usage notes

Add `--include-wiktionary-usage` alongside `--wiktionary-cache` to include 18 selected mentions in 17 complete usage notes. The [review file](references/wiktionary-usage-links.json) pins both senses and the location of each mention. The builder checks the revision, section, line, rendered text digest and exact target spelling. For example, the note for きり points to the limitation sense of だけ.

```sh
mise exec -- python scripts/build_relationship_graph.py /path/to/nihongo_bunkei_database20260126.zip \
  --wiktionary-cache /path/to/wiki-cache --include-wiktionary-usage --output /path/to/notes.json
mise exec -- python scripts/query_relationship_graph.py /path/to/notes.json \
  --reference wiktionary:ja-kiri-only --kind usage-mention
```

Use `usageNote.text` on the origin reference for the source’s explanation. Each position’s `mentionStart` is a zero-based Unicode code point offset within that text. The one-based `sourceLine` identifies the line of wikitext. Show the complete note as plain text with the revision and history links, attribution, CC BY-SA 4.0 license and modification notice. Manabi selected the target senses. A mention may indicate contrast or co-occurrence and implies no synonymy. Two senses can belong to the same lesson, in which case the reference lookup preserves the link without adding a lesson neighbor.

#### NINJAL alternative forms

Add `--include-alternative-forms` and filter queries with `--kind alternative-form`. The graph preserves all 230 labels in 188 NINJAL `AlternativeForm` fields. Read the original field on the origin reference. Positions follow the publisher’s order, starting at zero. A Japanese comma separates forms. A middle dot can belong to one title.

Of these positions, 145 have one exact title in the same category and 47 have a reciprocal declaration that identifies a single sense in that category in both directions. The lookup treats the two wave dashes as equivalent. The other 38 labels have no confirmed target. Keep `candidateReferenceIDs` separate from `targetReferenceIDs`. An alternative form does not imply identical register or unrestricted substitution. Retain the NINJAL credit, DOI, CC BY 4.0 license and modification notice.

#### NINJAL usage citations

Build with `--include-usage-links` to include 102 [reviewed quotations](references/ninjal-usage-links.json) from Japanese usage passages under CC BY 4.0. They contain 173 quoted forms. Of those, 128 have a confirmed NINJAL sense and 45 retain just the source label. The remaining labels can have several possible readings or lack an exact destination. A resolved sense can also lack a current lesson.

```sh
mise exec -- python scripts/build_relationship_graph.py /path/to/nihongo_bunkei_database20260126.zip --include-usage-links --output /path/to/usage.json
mise exec -- python scripts/query_relationship_graph.py /path/to/usage.json grammar.ja.souda.hearsay --kind usage-link
```

The three senses of によるN each cite によって and により. The graph links each pair to the corresponding category for variation, cause or means. The information-source entries によると and によれば cite hearsay そうだ. The source’s usage field for that sense of そうだ names both forms in turn. The appearance sense stays separate. The builder checks the selected field’s digest, extracts the cited list at the zero-based `quotePosition` and preserves the terms in order. Each `usage-link` points from a passage to a form it mentions. Read the complete `usageCitation.text` on the origin reference for the stated conditions. Show it as plain text with the NINJAL credit, license, DOI and modification notice. Keep these citations separate from the publisher’s formal similarity and contrast lists.

#### Japanese meaning notes from JGram

Use `--include-gloss-mentions` with `--jgram-archive` to include 58 mentions in 46 credited meaning notes. Manabi selected the spans and linked them to JGram entries or NINJAL senses. A mention alone does not imply equivalence or a relationship declared by the publisher. The [review file](references/jgram-gloss-mentions.json) records offsets and hashes. The builder retrieves the text and entry credits from the pinned release.

```sh
mise exec -- python scripts/build_relationship_graph.py /path/to/nihongo_bunkei_database20260126.zip --jgram-archive /path/to/grammar.sqlite --include-gloss-mentions --output /path/to/mentions.json
mise exec -- python scripts/query_relationship_graph.py /path/to/mentions.json grammar.ja.source.takoboto.1274 --kind gloss-mention
```

Read `glossCitation` on the origin reference. Display the complete note as plain text with `entryCredits`, the entry’s `sourceURL`, JGram via Takoboto attribution, CC BY-SA 2.0 license and modification notice. Each position’s `mentionStart` counts Unicode code points from zero in the original note. Its `label` preserves the exact span. Keep the separate NINJAL credit and CC BY 4.0 license for NINJAL destinations.

#### Historical JGram comparisons

To include the archived JGram material, supply the same pinned SQLite archive as the historical catalog. For example, this lookup shows the links from contributor notes on なら to 条件形, 〜と and たら.

```sh
mise exec -- python scripts/build_relationship_graph.py /path/to/nihongo_bunkei_database20260126.zip --jgram-archive /path/to/grammar.sqlite --output /path/to/with-history.json
mise exec -- python scripts/query_relationship_graph.py /path/to/with-history.json grammar.ja.source.takoboto.780 --kind note-link
```

The expanded graph has 5,025 positions. It keeps 1,936 historical relationship declarations under `archived-related` and 607 internal links from contributor notes under `note-link`. A note link identifies a mention. It makes no claim of equivalence, contrast or recommendation. The link’s `position` is local to its `notePosition`. Separate captures can repeat the same observation. By default the graph omits note bodies and annotations.

Add `--include-annotations` alongside `--jgram-archive` for 110 distinct contributor annotations across 196 historical positions and 94 lessons. For example, query `grammar.ja.souda.appearance --kind archived-related` to see the contributor’s comparison of two uses of そう. This option attaches `annotation` and `annotationReviewedAt` to [selected positions](references/jgram-annotations.json) without changing the graph’s links. The two numbers for each capture and position are the originating and destination entry IDs. Repeated captures can have identical annotations. Display the whole string as plain text with its credit, source and replay links, license and modification notice. These are historical JGram contributor observations. The selection does not assign a relationship type beyond the original declaration.

For discussion links, add `--include-comment-links` alongside `--jgram-archive`. This opt-in graph includes 306 cross-page mentions from archived JGram comments, separately queryable with `--kind comment-link`. A mention may be a question, a correction or an administrative suggestion. Display it as a discussion reference. The graph keeps the contributor credit, `commentPosition`, zero-based link position within the comment and original `targetPageURL`. Use the origin capture’s `archiveURL` to read the discussion. Comment text stays out of the graph. The per-capture counts `samePageCommentLinkCount` and `omittedCommentLinkCount` cover 1,743 same-page jumps and 266 unreadable destinations. These positions are skipped without renumbering later links.

Keep the collection, original and replay URLs, entry and link credits, and source notices with historical results. A link may identify a current lesson even when no destination was captured in that collection. In this case `targetCaptureKey` is null and the lookup includes both the archive and current JGram credits. A label with neither a confirmed lesson nor a unique capture has an empty target list.

### Japanese Language Stack Exchange

```sh
mise exec -- python scripts/build_jlse_catalog.py --cache .cache/jlse --output /path/to/jlse.json
```

The builder uses the Stack Exchange API and supports `--offline` after the first download. The catalog includes 67 accepted answers from 21 contributors, with 86 placements across 71 lessons. The build credits [naruto’s comparison of てはいけない, てはならない and わけにはいかない](https://japanese.stackexchange.com/a/89027) under all three lessons. Other answers compare [に対して and に関して](https://japanese.stackexchange.com/a/59847), [に際して and にあたって](https://japanese.stackexchange.com/a/74439) and [contrastive and topical は](https://japanese.stackexchange.com/a/94326), as well as [だけあって and だけに](https://japanese.stackexchange.com/a/59589). A shared answer retains the same revision and credit under each lesson.

For からして, [naruto compares the two noun-based uses](https://japanese.stackexchange.com/a/106267). A [second answer by naruto](https://japanese.stackexchange.com/a/59592) compares expressions including からすると. The build shares that opening paragraph between the two inference lessons. It omits the dictionary quotation and keeps the separate clausal からして lesson independent.

The builder checks the answer, author, revision, license and complete HTML digest before extracting the passage. The `firstParagraph` selector keeps the opening paragraph. A structured selector lists the exact sequence of top-level tags to `skip` and then `take`, starting at the beginning of the answer. For instance, [あげく](https://japanese.stackexchange.com/a/72301) takes the opening paragraph and numbered list together. The following quotations stay outside the export. The `pattern` selector preserves the two lines of [chocolate’s bilingual template for というのは](https://japanese.stackexchange.com/a/93284). Both lines must carry the same A, B and C slots in order. [Broccoli forest’s answer on というのは and は](https://japanese.stackexchange.com/a/77438) contributes the third paragraph. The dictionary link in the skipped introduction stays outside the excerpt. The ordinary `take` selector rejects other block quotes and unsupported markup.

The `firstSentence` selector takes the opening statement of [aguijonazo’s answer about のみならず](https://japanese.stackexchange.com/a/90996) up to the reviewed full stop. It leaves out the discussion of the question’s example. For [naruto’s comparison of two readings of VてVそうだ](https://japanese.stackexchange.com/a/74159), the four-block sequence `p, ul, p, ul` preserves both headings and their lists. The `linkedList` selector keeps each sense of [かどうか](https://japanese.stackexchange.com/a/70720) together with its question links. It allows one nested list of Japanese Language Stack Exchange question URLs per item, with each URL displayed in full. Ordinary lists must remain flat.

A reviewed `path` uses an explicit sequence from the [registry schema](schemas/reference-registry.schema.json). The builder checks the complete revision first and then checks `excerptSHA256` against the rendered UTF-8 text. [naruto’s comparison of げ, がち, 気味 and っぽい](https://japanese.stackexchange.com/a/68813) keeps the Jisho link, both lists and the final exception. [The たい passage](https://japanese.stackexchange.com/a/58764) skips the quoted question. [である](https://japanese.stackexchange.com/a/66274) uses the second list item. [て以来](https://japanese.stackexchange.com/a/65145) and [がち](https://japanese.stackexchange.com/a/70531) stop at the first line break. The [ながら](https://japanese.stackexchange.com/a/72776) and [て初めて](https://japanese.stackexchange.com/a/80601) excerpts end at a reviewed sentence boundary.

Only two paths take illustrations from block quotes. [Goldbrick’s まだしも comparison](https://japanese.stackexchange.com/a/76517) keeps the author’s two examples and their discussion, ending before the later literary quotation. [Aguijonazo’s explanation of で and に](https://japanese.stackexchange.com/a/94022) skips both opening quotes and keeps the author’s English analogy. Each illustration must contain a single plain paragraph.

Use `getStackExchangeAnswers(ruleID, catalog)` and render the excerpt as plain text with line breaks. Keep question, answer and dictionary URLs in the text. Display the author with profile, answer and revision links, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) and the source modification notice. Published examples inside an excerpt belong to that answer and are separate from the Sentence DB examples.

### Cross-checking the client and source catalogs

After building the JS client, SQLite database and six external catalogs from the same checkout, run the following command from the repository root.

```sh
node js-client/scripts/verify-catalogs.mjs /path/to/grammar-sources.json /path/to/jgram-history.json /path/to/wiktionary.json /path/to/ninjal.json /path/to/jlse.json /path/to/jawiktionary.json
```

Append `--lessons /path/to/lesson-sources.json` at the end to compare each portable entry and source header with the individual catalogs through the packaged client.

Append a relationship graph JSON path as a seventh argument to check the packaged graph lookup for every lesson. The verifier reconstructs the incoming and outgoing indexes and checks NINJAL comparison targets and candidate lists against the catalog. For a graph with history it compares the archive credits, capture URLs, rename evidence, declared destinations and individual note and discussion links. Use the same `--include-comment-links` setting for both builders. The check also verifies every incoming reference returned by the history client, including repeated mentions. If annotations are present it checks the selection, dates and exact wording against the historical catalog. For gloss mentions it verifies every note, entry credit, hash, span and destination against the current catalog and review file.

This offline check resolves every versioned binding through the client and compares the results with the packaged registry. It compares credits, licenses, modification notices and revision metadata, checks each variant for a guide outside Takoboto and rejects dangling NINJAL comparison targets. The report counts direct historical captures and shows distinct rules, cited references and placements per source. `multiSourceRules` counts variants with at least two distinct catalog sources. Multiple definitions from one publisher count as one source. It does not test live HTTP availability.

## Examples and translations

The base rows use Japanese examples from Manabi Sentence DB and the pinned NICT Kyoto snapshot. Eight [supplemental examples](#supplemental-examples) are available with the optional source build. Check each sentence and its English translation against the intended sense. Give priority to examples with documented human English when choosing the first pair for the lesson preview.

Use `client.getLessonExamples(ruleID)` to retrieve complete examples and credits from SQLite, including any publisher supplement in that build. Pass `{ humanEnglishOnly: true }` as the second argument to keep human translations, human-reviewed translations and documented English source texts. The same filter is available as the fourth argument to `lookupLessonExamples` for portable bundles. Keep the original `translationOrigin` and `provenance` with each pair.

Of the 660 lessons, 533 open with documented human English. This includes 497 lessons with a human translation or a human-reviewed translation and 70 with an English source text. These groups overlap. Of the remaining 127 lessons, 125 have AI translations or published English whose translation method is unknown. Two rely on the [supplemental examples](#supplemental-examples).

Run `python scripts/audit_coverage.py --missing humanEnglish --quality` to find lessons that lack all three kinds of documented English. The summary counts a lesson once even if it has both translated and original English. Use `humanTranslations` and `humanOriginals` for the separate counts. The `humanEnglishNotFirst` list flags lessons where a documented pair is available but the preview uses another example. Its `exampleIndex` is zero-based in the unfiltered lesson.

- [TALPCo](docs/talpco.md) pairs Japanese teaching examples with original British English under CC BY 4.0. `translationOrigin: human` is backed by the authors’ published description of the translation process. The cited Japanese row preserves annotation spaces that the display text removes. Preserve the authors, both source links, license and modification notice.
- [NICT Kyoto](docs/kyoto.md) pairs Japanese Wikipedia text with NICT’s final checked English translations under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Retain the article title, contributor notice, history link, translator ID, NICT notice, license and modification statement. Sentence numbers are local to each XML member. The [publisher’s translation process](https://alaginrc.nict.go.jp/WikiCorpus/src/readme.pdf) supports `translationOrigin: human` for published English. For `original-only` selections the translator ID identifies the corpus article. Manabi supplies the visibly labeled AI English under CC BY-SA 3.0. Credit the Japanese contributors and keep the modification notice. The original authorship language of the Japanese article is unknown.
- [AMI Meeting Parallel Corpus](https://github.com/tsuruoka-lab/AMI-Meeting-Parallel-Corpus/tree/3f72877bf50b8ca83df79eb8d729e2dd5d79bea5) supplies English speech transcripts and professional Japanese translations. The Japanese display text is `provenance.translation`. The English in `translations.en` is `provenance.original`, marked `translationOrigin: human-original`. Count these separately with `humanOriginals` in the coverage report. Keep the split, meeting ID, turn number, full credit, modification notice and [CC BY 4.0 license](https://github.com/tsuruoka-lab/AMI-Meeting-Parallel-Corpus/blob/3f72877bf50b8ca83df79eb8d729e2dd5d79bea5/LICENSE.md). The README link label says ShareAlike, but the linked terms and the license file both specify CC BY 4.0. See the [corpus paper](https://aclanthology.org/2020.wmt-1.74/) and the [original transcript license](https://groups.inf.ed.ac.uk/ami/corpus/license.shtml).
- [Storybooks Japan](docs/storybooks.md) supplies eleven paired passages from nine stories under CC BY 3.0 or 4.0. Keep the writer, Japanese translator, original work, license, modification notice and links to both editions. The English source edition is marked `human-original`.
- [Tatoeba](https://tatoeba.org/) contributors supply Japanese originals and directly linked pairs under [CC BY 2.0 France](https://creativecommons.org/licenses/by/2.0/fr/). Display both linked sentence IDs, the license, any changes and each supplied current owner. For Japanese records without a current owner, display the supplied contributor attribution, Tanaka Corpus name, ID and link. Current owners can differ from original contributors. `translationOrigin: source-unknown` means the translation method is unspecified.
- Japanese Wikipedia examples come from Sentence DB’s [Japanese Wikipedia expansion](https://github.com/ManabiIO/manabi-sentence-db/releases/tag/corpus-wikipedia-expanded-2026-11-04) and [Further Japanese Wikipedia](https://github.com/ManabiIO/manabi-sentence-db/releases/tag/corpus-wikipedia-further-2026-11-04) releases and one [four-occurrence Sentence DB subset](references/wikipedia-selection.json). Each sentence also appears verbatim in a linked revision from before 2022. Sentence DB records individual authorship and original language as unknown. Keep the article title, contributor history, both revisions, extraction notice and [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) license with each example. Manabi added the visibly labeled AI English translations under the same license.
- [Yahoo VFD](docs/vfd.md) provides crowdwritten Japanese dialogue under CC BY 4.0. Only complete verbal responses pass through this selector. Manabi adds visibly labeled English AI translations.
- [RealPersonaChat](docs/realpersonachat.md) provides original human Japanese dialogue under CC BY-SA 4.0. Manabi adds English translations with `translationOrigin: ai` and a visible `AI translation: ` prefix for readers that display only the text. Keep the label when displaying the translation. The publisher credit covers Japanese only.

Some examples illustrate a documented variant. When `example.illustratedVariant` is present, display its `form` beside the sentence and link its `guideURLs`. Each form must be listed in the rule’s `alternativeForms` and occur literally in the sentence, except that one internal `〜` can stand for a nonempty run of Japanese characters. This checks the spelling of a reviewed selection. It cannot establish grammatical equivalence. For example, JGram entry 816 discusses the alternate construction filed separately under 985. Its example is marked `か〜ないかのうちに` and does not attest the literal headword `かどうかのうちに`. Each evidence URL must occur in the same rule’s guides. The SQLite `grammar_example_variants` view exposes these annotations by `ruleID` and zero-based `exampleIndex`. The coverage audit reports `variantExamplePlacements` and lists `variantOnlyRules` separately. An absent annotation makes no claim about exact substring matching.

For one complete example and its credits, query `grammar_lesson_previews` or use `client.getLessonExamplePreview(ruleID)`. A publisher supplement takes precedence over a corpus variant. The returned `sourceKind` and `exampleIndex` locate the exact example in the unfiltered lesson. The JavaScript and portable `lookupLessonExamplePreview` methods support `{ humanEnglishOnly: true }` and return `null` when no example qualifies. The companion table preserves both texts in full. Clip them only for display.

The SQLite `grammar_examples` view includes every sentence, including untranslated records. The `grammar_example_translations` view exposes `translationOrigin`, `translationEvidence`, `sourceUrl`, `provider`, `licenseID`, `licenseURL` and the full `provenance` JSON. Use the full record for contributor and modification notices.

```sh
mise exec -- python scripts/verify_sentence_db.py ../manabi-sentence-db/data/builds/tatoeba-20261023-current \
  --kyoto-snapshot /path/to/kyoto-snapshot --vfd-snapshot /path/to/vfd-snapshot --ami-build /path/to/ami-build \
  --storybooks-root /path/to/storybooks
mise exec -- python scripts/talpco_examples.py ../manabi-sentence-db/data/snapshots/talpco-eb474624-20261031 1592
```

The AMI build uses [reviewed meeting and turn IDs](references/ami-selection.json) with the Sentence DB adapter at `ebad518537ce79c6f5df6ce5162db5921a8e0a79`. The builder stages that committed source in a temporary directory, applies the selection there and verifies the normalized shard. The Sentence DB checkout stays unchanged. Use an environment with that revision’s Python dependencies installed. Run the snapshot command in Sentence DB if you need a new copy, then run the last two commands from Grammar DB.

```sh
sentence-db snapshot --source ami-meeting-ja --mode full --output /path/to/ami-snapshot
python scripts/build_ami_shard.py --sentence-db ../manabi-sentence-db --snapshot /path/to/ami-snapshot/manifest.json --output /path/to/ami-build
python scripts/ami_examples.py /path/to/ami-build ES2008a:195
```

The verifier checks the complete shard digest, credits and language direction before matching each meeting and turn. Sentence DB stores the Japanese occurrence as the primary record and assigns a translation ID to the English companion. The published direction runs from English to Japanese. The upstream review state remains `unreviewed`.

For Wikipedia, place each release’s `additions.json` and cited ZIPs in its own directory under `../manabi-sentence-db/data/releases/`. The two releases share a snapshot and reuse archive names. Each release selection records the GitHub tag in `sentenceDB.release`.

| Directory | Override | SHA-256 of `additions.json` |
| --- | --- | --- |
| `wikipedia-further-20261104` | `--wikipedia-release DIR` | `9cf9f8d5bf8741341db5f24516eb0a55a6c5a5a38f463470766f48cd880307b7` |
| `wikipedia-expanded-20261104` | `--wikipedia-expanded-release DIR` | `8f3be7926ed04966e0ebc66490d0512ed4805b7dbd552fe8ce6b5bb515b6b9da` |

Four more occurrences come from the same full 1 October 2026 Japanese Wikipedia dump. They retain the original occurrence IDs, wording, article credits and unreviewed status. The [selection](references/wikipedia-selection.json) pins each page, revision, source ordinal and sentence digest. These examples use `sentenceDB.buildID` in place of a release tag.

To reproduce the subset, use a clean Sentence DB checkout at `3daf97703c8e666dc10a6a638ecdc07ddb8dcf28`, its locked dependencies including jsonschema-rs 0.59.0, Python 3.13.5 and SQLite 3.47.1. The original snapshot manifest has SHA-256 `13259939fb4a872e10ad420d438d88b6accfafc59af3da7373544239eb4b6741`. Set `WIKIPEDIA_MANIFEST` to that manifest beside the dump files, `GRAMMAR` to the grammar checkout and `RESEARCH` to a directory with space for a new `wiki-exact` build.

```sh
sentence-db build --snapshot "$WIKIPEDIA_MANIFEST" \
  --document-selection "$GRAMMAR/references/wikipedia-selection.json" \
  --output "$RESEARCH/wiki-exact/build" --format jsonl --shard-compression zstd --progress
sentence-db verify-build --build "$RESEARCH/wiki-exact/build"
sentence-db export-normalized-buckets --build "$RESEARCH/wiki-exact/build" \
  --output "$RESEARCH/wiki-exact/archives" --works-per-archive 8000
```

Pass `--wikipedia-research "$RESEARCH"` to the grammar verifier. It expects build `build_00a0675d0928acf77d6dd2eb31d5de78` and checks the byte count and SHA-256 of `corpus-0000.normalized.zip` against `normalized-buckets.json`. A new build time changes the embedded catalog and ZIP digest. A separate pin in `scripts/wikipedia_examples.py` covers the index, catalog and every member, excluding only that timestamp and the ZIP transport size and checksum. It also compares the embedded selection with the committed selection.

To check the original Japanese independently of local Sentence DB archives, run `mise exec -- python scripts/audit_wikipedia_revisions.py`. This optional online audit reads the locked selections and compares each sentence with both the credited Japanese Wikipedia revision and the earlier pre-2022 revision. It checks page and revision IDs, dates and the current title against the article credit. Review any page move before editing attribution. The audit cannot establish Sentence DB archive membership or regenerate the selection lock.

The verifier checks the pinned index and ZIP digests, joins the exact occurrence to its article and sentence, and checks the Japanese wording and attribution. Use `--check-wikipedia-history` to also fetch each earlier revision from Japanese Wikipedia and verify its page ID, date and verbatim wording. The history check reads simple article links as their displayed text and ignores self-closing named citation markers. It preserves whitespace and punctuation. Run this check before adding a reviewed occurrence to the selection lock. Normal builds are offline.

For a directly linked Tatoeba pair, pass the shard path, one-based document line, Japanese sentence ID and English sentence ID from the pinned build. The selector prints YAML after validating the direct link and both credits. Check that the usage and translation fit the intended grammar point before adding it.

```sh
mise exec -- python scripts/select_tatoeba.py ../manabi-sentence-db/data/builds/tatoeba-20261023-current \
  jsonl/ja/tatoeba-ja/000303.jsonl:454:869788:430020
```

The selector emits `human-reviewed` for Tatoeba pair 1184135 and 9980285. The Japanese is by mookeee. The English is by tsp_2 with a revision by AlanF_US on November 1, 2022. The verifier pins both IDs, both owners, the wording hashes, the credit and the review comment. [Japanese sentence](https://tatoeba.org/en/sentences/show/1184135) · [English sentence and review](https://tatoeba.org/en/sentences/show/9980285#comment-1386734)

For four [Tanaka Corpus](https://www.edrdg.org/wiki/Tanaka_Corpus.html) pairs, the [Tatoeba export](https://tatoeba.org/en/downloads) supplies a corpus tag and contributor credit without a Japanese owner. The selector admits only reviewed IDs with that exact credit, a direct English link with a named owner, and both texts matching the October 2008 archive. The IDs and paired text hashes are pinned in `scripts/tanaka.py`. Keep the Tatoeba license and `source-unknown` translation label. To independently recheck the text hashes before changing the selection, pass `--tanaka-archive /path/to/examples_pd.gz` to the verifier with the [EDRDG archive](https://www.edrdg.org/pub/Nihongo/examples_pd.gz). The archive is used for verification only.

For a Tatoeba original with no translations in the pinned occurrence, use `scripts/select_tatoeba.py BUILD SHARD:LINE:JA_ID --ai-english TEXT`. Supply only the translation text. The selector adds the visible AI label and `translationOrigin: ai`. Its `original-only` relation credits only the Japanese record. The verifier rejects English source IDs. It also rejects nonempty translation lists except for the reviewed exclusion in `scripts/verify_sentence_db.py`. Both English links on [sentence 9679009](https://tatoeba.org/en/sentences/show/9679009) omit the inference expressed by のことだから. The verifier pins the Japanese hash and the complete set of excluded English IDs and hashes. Any changed or additional link requires fresh review. Do not use this path to bypass incomplete credits for a published pair.

Use the human conversation build for RealPersonaChat. The selector exports Japanese only. Pass `--chat-build DIR` to the verifier if the build is outside the default sibling location. Use `--print-chat-credits` to regenerate `docs/realpersonachat.md`. The source check compares the Japanese text and credits with the conversation record. The selection digest also covers any local English wording and its label.

```sh
mise exec -- python scripts/realpersonachat.py ../manabi-sentence-db/data/builds/qualified-expanded-20261023 \
  jsonl/ja/realpersonachat-ja/000010.jsonl:70:sent_d42a633a3636f92f444254ade27013e4
```

For VFD, run `sentence-db snapshot --source yahoo-vfd-ja --mode full --output /path/to/vfd-snapshot` in the Sentence DB checkout. Select one-based publisher row numbers with its Python environment. The importer checks the pinned archive and Sentence DB admission. The verifier checks the snapshot identity, publisher ZIP digest, column, line, response wording, occurrence ID and credits. Keep the visible AI label and `translationOrigin: ai` with local English.

```sh
../manabi-sentence-db/.venv/bin/python scripts/vfd_examples.py /path/to/vfd-snapshot 151290 73772 226570
```

Create the Kyoto input from the Sentence DB checkout with `sentence-db snapshot --source wikipedia-kyoto-ja --mode full --output /path/to/kyoto-snapshot`. The verifier checks the snapshot identity and archive SHA-256, then reads only the selected XML files and the publisher index. It checks the entire attribution and the English `check` version 1 row. Primary and intermediate translations are excluded. One publisher file, `GNM/GNM00155.xml`, contains an unescaped ampersand in a contributor name. As in Sentence DB, the parser escapes it only for the pinned file digest and exact contributor string. The parsed credit retains the literal ampersand and the citation hashes the original bytes.

To select another Kyoto example by its exact article and sentence ID, run the importer with the sibling Sentence DB environment. It checks the publisher records and applies Sentence DB’s admission filters to normalized selections.

```sh
../manabi-sentence-db/.venv/bin/python scripts/select_kyoto.py /path/to/kyoto-snapshot CLT/CLT01308.xml:7
```

After reviewing the sense and both texts, add the YAML to the corresponding rule. Use `--print-kyoto-credits` with the verifier to regenerate `docs/kyoto.md` and confirm the resulting changes before updating the selection digest.

For お茶を濁す, Manabi pins `CLT/CLT00953.xml` sentence 98 directly in the publisher archive. The brackets enclose the idiom and NICT’s final English explains the wordplay. Sentence DB omits bracketed text from its normalized corpus. The `publisherXML` locator captures the snapshot and final translation version. The citation also pins the article member and digest, sentence ID and both text hashes. [Article and translator credits](docs/kyoto.md#clt00953)

[Local Kyoto exclusions](references/kyoto-exclusions.json) record the XML member, sentence number, normalized Japanese and English SHA-256 hashes and review reason for each rejected English rendering. They apply even when Sentence DB still offers that translation. The selector and build reject these published pairs. A Japanese original in this list may carry a new translation with `translationOrigin: ai` and the `AI translation: ` prefix. Omit the English citation, evidence URL and translation ID. Both the XML verifier and the normalized release audit check the rejected English hash without publishing that text. Update the exclusion file digest in `scripts/kyoto_examples.py` when reviewing new decisions.

For an independent review of the selected examples, check the [Sentence DB review list](https://github.com/ManabiIO/manabi-sentence-db/blob/c11552ecbce4b295d7ed43ac368d4679f9d49642/tools/review-holds-20261212.tsv). The optional `--kyoto-release` argument checks the [normalized Kyoto rebuild](https://github.com/ManabiIO/manabi-sentence-db/blob/c11552ecbce4b295d7ed43ac368d4679f9d49642/docs/release-coverage.md) that withheld 44 editor acknowledgements.

```sh
mise exec -- python scripts/audit_sentence_reviews.py ../manabi-sentence-db/tools/review-holds-20261212.tsv \
  --kyoto-release /path/to/checked-kyoto/kyoto.zip
```

Both the audit and the selection lock verifier check the [1,202 withheld Kyoto translations](https://github.com/ManabiIO/manabi-sentence-db/blob/d105ca3460278e8edd38e19c06408ccdc901d429/src/manabi_sentence_db/kyoto_reviewed_links.json) recorded after the normalized rebuild. They look for `src/manabi_sentence_db/kyoto_reviewed_links.json` under the Sentence DB checkout containing the TSV or Tatoeba build. Use `--kyoto-reviews PATH` to supply this file separately. Each decision identifies an XML member, sentence number and both normalized text hashes. A matching withheld translation prevents generation of a new selection lock. A disagreement in the hashes requires investigation. The original Japanese remains eligible for separate review.

All three review inputs have pinned SHA-256 digests. The command exits with status 1 for a review match and reports the rule, zero-based example index, review packet and scope. Japanese holds match a provider and sentence. Pair holds also require the exact English rendering. Local AI translations are excluded from the published pair check. Review matches in context. The upstream list covers a sample, so a clean result does not establish editorial approval. The normalized Kyoto release check follows each occurrence to its work, Japanese sentence and final human translation and verifies the credits and license alongside the wording. The audit reports `kyotoPublisherXMLPlacements` separately. The full verifier checks those selections against the publisher XML and applies the same Kyoto exclusions and review decisions.

The verifier checks the Tatoeba catalog, manifest and used shards by SHA-256, then the occurrence, translation, wording, license, flags, reviewed tags and owners. It locates the sibling TALPCo snapshot automatically or accepts `--talpco-snapshot DIR`. It verifies the pinned manifest, both publisher files, aligned IDs and complete selected records. The TALPCo command emits one verified YAML example for a publisher ID. To update `references/sentence-db.sha256`, run `verify_sentence_db.py` with the same inputs and `--print-lock` and copy the resulting digest after successful verification. Review sense assignments and pin changes together. Offline lint and build compare the digest of each selection, including its rule version and attribution, without needing Sentence DB.

To audit every structured English example, run
`mise exec python -- python scripts/audit_example_translations.py [REVISION]`.
The report reads committed YAML (default `HEAD`), including reference-only
pages, and ignores local edits. Each row identifies the target language and
English locale. `projectPublication` points to the sentence and translation
lines at the resolved commit. `exampleSourceUrl` preserves any example-level
source link. `externalProvenance` reports a stored direct or alternative pair
only for its credited locale, after checking the recorded wording and digest
against the committed YAML. For locally translated sentences, `originalProvenance` identifies the Japanese source and `externalProvenance` is null. The report runs offline. Use the external records
to verify attribution and the publication links to trace the project's wording.

### Checking example overlap

To compare the working tree with the Takoboto release pinned in the registry, supply a local copy of that release’s SQLite database.

```sh
mise exec python -- python -B scripts/audit_example_overlap.py /path/to/grammar.sqlite
```

The offline audit verifies the SHA-256 before opening the archive read-only. It reports entry and example IDs, a one-based position in the local entry, and whether the local example carries a source URL or provenance record. An exact match has identical wording. A normalized match ignores punctuation and whitespace after Unicode NFKC normalization. The report contains no archive text.

Review matches in context. Short everyday sentences can coincide independently. A match cannot establish origin or permission, and the recorded source may be a different provider. The command succeeds when it finds matches so that credited examples remain visible for review. It does not compare translations, Markdown, or paraphrases.

## Measuring coverage

Run `mise exec -- python scripts/audit_coverage.py` for an offline summary. Use `--missing examples` to list the remaining points by headword, variant and stable ID. Use `--missing secondGuideHost` to find lessons with fewer than two distinct guide hosts. The `guideHosts` list excludes links marked as examples and groups each host with its `www.` alias. Different fragments on one host count once. Two hosts can draw on the same publication. Other filters include `references`, `guides`, `humanTranslations` and `outgoingTargets`. The report counts AI translations and untranslated originals separately from published pairs. A repeated pair counts once per placement and once overall as a distinct source pair. An absent outgoing link means the source declares no such link.

## Authoring content

```sh
mise exec python -- python scripts/create_stub_entry.py \
  --headword が --target-lang ja --reader-lang en \
  --rule-id grammar.ja.ga.subject
```

Required YAML fields are `ruleID`, `ruleVersion`, and `examples` (which may be empty). Headword, target language and variant are inferred from filenames and checked if explicitly supplied. Variant 1 uses `<headword>.yaml` plus `<headword>.<reader>.md`; other variants use `.v2`, `.v3`, etc. Content/schema validation rejects unknown matching fields. The content stub creates no matcher scaffold.

Start each companion with a single `# <headword>`. Include at least one English or Japanese guide for the specific sense under `## Guides`. Put one `- [Source title](https://...)` per line. A Takoboto grammar guide must match the bound entry ID. Use `## Q&A` for additional discussion links. Prefix a recommended title with `⭐ `. Mark a reviewed publisher example with the Markdown link title `"Example"`, as in `- [Publisher](https://example.org/lesson#example-1 "Example")`. Use this marker only under Guides and only for a direct link to the relevant usage. Under `## Related`, group links by `### <headword>`. Prefer permanent section anchors or verified text fragments for lessons covering multiple points. Keep prose and matcher notes out of the Markdown. See [Contributing](CONTRIBUTING.md).

Lint and build use the same strict loader (`scripts/content.py`). It rejects duplicate YAML keys, non-string mapping keys, aliases/merges, unknown fields, blank example text or translations, and duplicate example objects within an entry. Only `true`/`false` spellings resolve implicitly as booleans; unquoted language key `no` remains a string. Other PyYAML safe-loader scalar semantics remain in effect: this is not a full YAML 1.2 parser. Use canonical camelCase keys; legacy snake_case aliases are rejected. Translation/reader language keys use 2–3 lowercase letters. Numeric identity/version fields fit the shared 32-bit WASM contract.

`grammar-yaml.schema.json` owns shared definitions. `scripts/schema_contract.py --write` derives a **self-contained** row schema from it; lint/tests reject a stale generated schema. No external schema resolution is needed by release consumers.

## Canonical external citations

`references/registry.json` is the only maintained source registry and binding collection. It contains metadata, foreign entry/page IDs, pinned release/revision IDs, hashes, selectors, source attribution and original labels; it contains **no fetched explanations, snippets or wiki markup**. Its strict `reference-registry.schema.json` rejects unknown fields, duplicate identities, unresolved keys and invalid metadata. Bindings explicitly carry stable `ruleID`, reviewed `ruleVersion`, reader language and source IDs. Changed matching semantics increment the rule version and require citation review; citation edits alone do not change matcher versions.

The build projects those bindings into each SQLite row's `referenceBindings`, which typed native Swift and WASM consumers retain. The registry ships with the DB release. Build the credited source bodies separately with the lesson export or the individual catalog builders. Hosts must support each source’s license and citation fields before displaying it. Alias/title discovery never selects a rule sense or creates a grammar match.

The adapters support Japanese entries with English or Japanese explanations.
Takoboto/JGram uses CC-BY-SA-2.0, both Wiktionary editions and the selected Stack Exchange answers use CC-BY-SA-4.0 and NINJAL uses CC-BY-4.0.
The registry rejects contradictory language and license metadata. Wiktionary
selectors must start in the Japanese or classical Japanese section of the correct edition. Takoboto titles and aliases are
checked against the pinned release, so metadata changes cannot silently disappear
during projection. Adding another source language requires an adapter update.
Reader-language bindings can differ from the source explanation language.

Releases include the DB, three self-contained schemas, `reference-registry.json`, the self-contained client ZIP, and SHA-256 `checksums.txt`. ZIP packaging excludes earlier archives. Consumers must install one coherent release and support the versioned content schema; matching definitions are not distributed by this repository.

Database generation rejects duplicate rule IDs and payload identities that disagree with the grammar directory/filename. It commits and checks a staged DELETE-journal database before atomically replacing the current snapshot. Failed builds preserve the prior usable database; replaced and failed snapshots are preserved in Trash. `mise run build-db` includes publication/identity and authoring/citation regressions; run them alone with `mise exec python -- python -m unittest discover -s scripts -p 'test_*.py'`.

Manabi licenses the dataset under Creative Commons Attribution-ShareAlike 4.0. Credited works retain their source licenses. See [Terms of Use](TERMS_OF_USE.md).


## Build boundary

`mise run build-db` validates only public content, builds the official SQLite WASM client, and tests the public SQLite snapshot. It requires no private checkout or credentials. Downstream private builds join content and private rules by stable identities, verify versions, and write their enriched artifacts into a separate private output directory. Never upload those enriched artifacts as public content releases.
