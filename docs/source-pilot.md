# Reviewed external explanation pilot

Reviewed on 2026-12-10. This pilot binds selected source fields to 28 existing
Manabi rule identities and versions. It does not create grammar rules or change
matching behavior. The registry remains the authoritative list of bindings.

The public repository stores selectors, identities, licenses, attribution, and
snapshot hashes. Downloaded source bodies and resolved excerpts belong only in
ignored build/cache output. The adapter tests use synthetic content. This review
document records editorial decisions rather than reproducing source lessons.

## English source choice

The English pilot uses
[OpenJLPT at `0d1d3410bec90bd4098a7c72de820543cb4f707c`](https://github.com/evanclan/OpenJLPT/tree/0d1d3410bec90bd4098a7c72de820543cb4f707c).
Its [grammar-specific declaration](https://github.com/evanclan/OpenJLPT/blob/0d1d3410bec90bd4098a7c72de820543cb4f707c/sources/grammar/README.md)
identifies the grammar explanations and examples as original project writing
under CC BY-SA 4.0. Its
[NOTICE](https://github.com/evanclan/OpenJLPT/blob/0d1d3410bec90bd4098a7c72de820543cb4f707c/NOTICE.md)
distinguishes these grammar fields from the separately sourced vocabulary and
kanji fields. The pinned
[LICENSE](https://github.com/evanclan/OpenJLPT/blob/0d1d3410bec90bd4098a7c72de820543cb4f707c/LICENSE),
NOTICE, and grammar declaration are verified assets alongside the five grammar
JSON files. Selected explanation content retains its source credit and license;
selection and formatting changes are recorded in source metadata.

The comparison used
[Hanabira at `1462bb37f0eb229fea58a18eb4855428bdbffa25`](https://github.com/tristcoil/hanabira.org-japanese-content/tree/1462bb37f0eb229fea58a18eb4855428bdbffa25).
Its pinned [LICENSE](https://github.com/tristcoil/hanabira.org-japanese-content/blob/1462bb37f0eb229fea58a18eb4855428bdbffa25/LICENSE)
grants CC BY 4.0 and its README requests attribution linking to hanabira.org.
Its grammar JSON was assessed on the same constructions. It is not imported in
this pilot because the sampled formation errors would require additional
editorial corrections before the affected content could be shown.

These observations are specific to the pinned revisions. They do not certify
the full correctness of either dataset or establish a count of new Manabi senses.

| Construction | OpenJLPT review | Hanabira review |
| --- | --- | --- |
| たり | Correct past-form plus り; final-する inflection is explained. Single-item use remains unverified here. | The N5 formation adds たり to an already past-tense verb, duplicating た. The N4 entry does not resolve single-item use. |
| ている / てある | Distinguishes an intentional transitive result from an intransitive state. | General explanations are useful but give less explicit contrast. |
| ながら | Separate simultaneous and concessive entries; simultaneous notes specify the shared actor and main activity. | Repeated simultaneous entries provide less constraint detail. |
| つつ | Meaning and formation are usable; the notes are omitted because bare つつ can also be concessive. | Main explanation allows both simultaneous and concessive senses. |
| さえ / さえ〜ば | Separate entry IDs preserve the distinction. The ordinary さえ notes are omitted. | The N3 entry combines both senses and permits unsuitable bare verb/adjective attachment. |
| だけでなく | A dedicated entry gives noun, verb, and adjective formations. | No direct matching title was found in the pinned JSON inventory. |
| がてら | Stem/noun attachment and the contrast with かたがた and かたわら are useful. | The verb entry incorrectly permits dictionary-form attachment. |
| ざるを得ない | Negative-stem attachment and the する exception are specified. | The N2 entry is usable; the N1 duplicate incorrectly prescribes dictionary-form attachment. |
| わけではない | Gives useful partial-denial and わけがない contrasts. | Both N2 and N3 records put だ before わけ after nouns and な-adjectives. |
| に決まっている | Gives noun/な-adjective attachment without だ. | The N2 formation incorrectly inserts だ. |
| ておく | Includes preparation, leaving a state, and conversational contractions. | The sampled entry mainly explains preparation. |

The files assessed are OpenJLPT's `data/json/grammar/n1.json` through `n5.json`
and Hanabira's `grammar_json/grammar_ja_N1_full_alphabetical_0001.json` through
`grammar_ja_N5_full_alphabetical_0001.json`. Both are linked through their pinned
repositories above. The Hanabira sentence collections and other content were
not candidates for this import.

## Selected English fields

`meaning`, `formation`, and optional `notes` are the only selectable fields.
The resolver preserves selected wording, trims surrounding whitespace, and
adds plain-text field labels. It does not import structured example arrays,
readings, tags, or level assignments. Inline forms already present in selected
explanatory notes retain the same source attribution.

Each row below maps to the exact rule/version in `references/registry.json`.
The table's assessments describe why an excerpt is useful. They are not claims
that every distinction is absent from every existing external explanation.

| Existing Manabi page | OpenJLPT entry ID | Fields | Review purpose |
| --- | --- | --- | --- |
| ている | `te-iru` | meaning, formation, notes | Control: Manabi's authored explanation is already broader. |
| て形+ある | `te-aru` | meaning, formation, notes | Intentional result, transitivity, and typical case marking. |
| ながら | `nagara` | meaning, formation, notes | Simultaneous sense only; shared actor and main activity ordering. |
| ながらも | `nagara-mo` | meaning, formation, notes | Concessive sense, distinct from simultaneous actions. |
| つつ | `tsutsu-tsutsu-mo` | meaning, formation | Combined meanings and stem attachment; misleading notes omitted. |
| つつある | `tsutsu-aru` | meaning, formation, notes | Written expression for change underway toward a result. |
| さえ | `sae` | meaning, formation | Emphatic sense and nominal attachment; ambiguous subject-marking notes omitted. |
| 〜さえ〜ば | `sae-ba` | meaning, formation, notes | Sufficient condition with nominal, stem, and て-form patterns. |
| だけでなく～も | `dake-de-naku` | meaning, formation, notes | Additive reading and formation; current English page includes actions/descriptions. |
| たり する form | `tari-tari-suru` | meaning, formation, notes | Final-する tense/politeness support; other evidence gaps remain. |
| ことにする | `koto-ni-suru` | meaning, formation, notes | Decision, negative nonpast, and contrast with related forms. |
| ことになる | `koto-ni-naru` | meaning, formation, notes | Arrangements and presenting decisions less assertively. |
| そうだ, appearance | `sou-da-appearance` | meaning, formation | Control: existing authored explanation is broader. |
| そうだ, hearsay | `sou-da-hearsay` | meaning, formation | Control: preserves the distinct identity and attachment forms. |
| ようにする | `you-ni-suru` | meaning, formation, notes | Sustained practice, negative forms, and contrast with ようになる. |
| て形+みる | `te-miru` | meaning, formation, notes | Trying an action to see the outcome. |
| おく | `te-oku` | meaning, formation, notes | Preparation, leaving a state, and とく/どく contractions. |
| かねない | `kanenai` | meaning, formation | Possibility of an undesirable result; categorical notes omitted. |
| 兼ねる | `kaneru` | meaning, formation, notes | Formal reluctance/difficulty and polite refusal. |
| ざるをえない | `zaru-o-enai` | meaning, formation, notes | Negative stem, exceptional する formation, and compulsion. |
| 訳ではない | `wake-de-wa-nai` | meaning, formation, notes | Partial denial contrasted with わけがない. |
| 〜（で）すら | `sura` | meaning, formation, notes | Literary emphasis distinguished from conditional さえ〜ば. |
| がてら | `gatera` | meaning, formation, notes | Two purposes in one outing; related-construction contrast. |
| かたがた | `katagata` | meaning, formation, notes | Formal visits/greetings and nominal attachment. |
| かたわら | `katawara` | meaning, formation, notes | Parallel activities over time and noun-plus-の attachment. |
| たりとも | `tari-tomo` | meaning, formation, notes | Quantity and negative/prohibition constraints. |
| に違いない | `ni-chigai-nai` | meaning, formation, notes | Conviction compared with conversational に決まっている. |
| にきまっている | `ni-kimatte-iru` | meaning, formation, notes | Formation and conversational register. |

Five note fields are deliberately omitted:

- `sae`: the subject-marking wording can imply that plain さえ cannot mark a subject.
- `tsutsu-tsutsu-mo`: the wording implies that bare つつ lacks the concessive use.
- `sou-da-hearsay`: the absolute tense/negation restriction needs qualification.
- `sou-da-appearance`: the categorical visible-adjective restriction is oversimplified.
- `kanenai`: the absolute undesirable-outcome restriction is stronger than this pilot needs.

The OpenJLPT たり excerpt does **not** settle single-item use or adjective/nominal
listings. The separately reviewed NINJAL sense below supports those claims.
Additional source examples, cited as evidence without importing their arrays,
attest voiced だり and negative verbal/nominal forms:

| Pinned source | Original locator | Evidence scope |
| --- | --- | --- |
| OpenJLPT `n5.json`, entry `tari-tari-suru` | Second example, `examples[1].ja` | Attests 読んだり in a longer sentence with a different ending. |
| NINJAL `〜たり〜たり.xml` | `/Entry/Sense[1]/Connection[1]/ExampleSet[4–6]/Example` | Attests voiced だり with 遊ぶ, 飲む, and 飛ぶ. |
| NINJAL `〜たり〜たり.xml` | `/Entry/Sense[2]/Connection[1]/ExampleSet[3]/Example` | Attests a negative verbal form in contrasting alternatives. |
| NINJAL `〜たり〜たり.xml` | `/Entry/Sense[2]/Connection[4]/ExampleSet[3]/Example` | Attests a negative nominal form in contrasting alternatives. |

The XML ordinals are 1-based within the archive whose hash is recorded below;
`4–6` denotes three consecutive ExampleSet elements. Negative-form evidence
comes from unimported sense 2, not the representative-listing sense 1. The
Meaning evidence inventory preserves that distinction and the lack of provenance
for the exact authored Japanese sentence and English translation. Adding a
binding never certifies an entire authored Meaning section.

## Japanese source and original license

The Japanese pilot uses the publisher's original
[Nihongo Bunkei Database 2026.01](https://doi.org/10.15084/0002000610), edited by
Prashant Pardeshi and Yuriko Sunakawa and published by the NINJAL Research
Department. The dataset's original
[readme.txt](https://repository.ninjal.ac.jp/record/2000610/files/readme.txt)
explicitly grants CC BY 4.0 and identifies the version as **2026.01.26**. The
complete notice also supplies the production credits and XML format description;
it contains no separate restriction on the selected explanation or connection
fields. This verification uses the original archive notice, independent of the
Bunkei Bank website interface or downstream conversions.

The publisher's [repository record](https://repository.ninjal.ac.jp/records/2000610)
calls the release 2026.01 and records repository availability on 2026-01-30.
The source snapshot uses the dataset's 2026.01.26 version. Both downloaded assets
are pinned and verified, including during offline builds:

| Asset | Publisher URL | SHA-256 |
| --- | --- | --- |
| Archive | [nihongo_bunkei_database20260126.zip](https://repository.ninjal.ac.jp/record/2000610/files/nihongo_bunkei_database20260126.zip) | `21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9` |
| License and credits | [readme.txt](https://repository.ninjal.ac.jp/record/2000610/files/readme.txt) | `cea8fa4dcdd92240c4a74fc3eb8be4630b36c638828ac6862be3cb7d1699049f` |

The standalone snapshot retains the original notice, the editors' attribution,
the CC BY 4.0 license link, the source DOI, and a description of the formatting
changes. The archive has 800 entries, but this pilot resolves only **21 selected
senses across 18 existing rules**. All 18 belong to the same 28-rule pilot above.
No new rule identity or rule version is introduced.

Each reference selects an exact XML member, a 1-based Sense ordinal, named
explanation fields, and 1-based Connection ordinals. The archive supplies no
intrinsic sense IDs, so these ordinals are meaningful only within the pinned
archive. Every selected sense includes Usage; all except てある, だけでなく,
ことにする, and にきまっている also include UsageNotes. Style is selected for つつ sense 1,
つつある, に違いない, and にきまっている. The registry records the exact selections.

| Existing Manabi page | Archive member | Sense → connections | Review purpose |
| --- | --- | --- | --- |
| たり する form | `〜たり〜たり.xml` | 1 → 1–4 | Representative listing, colloquial single-item use, adjective and nominal forms. Contrast and alternation senses are excluded. |
| ている | `〜ている.xml` | 1 → 1; 5 → 1 | Progress and continuing result states as controls against the broader authored English explanation. |
| て形+ある | `〜てある.xml` | 1 → 1 | Continuing result of an intentional action; overbroad agent-omission restriction excluded. |
| ながら | `〜ながら.xml` | 1 → 1 | Simultaneous actions, shared subject, and main action last. |
| つつ | `〜つつ.xml` | 1 → 1; 2 → 1 | Separate simultaneous and concessive senses; shared subject and continuation restrictions. |
| つつある | `〜つつある.xml` | 1 → 1 | Change-of-state verbs and formal register. |
| 〜さえ〜ば | `〜さえ〜ば.xml` | 1 → 1–4 | Conditional construction, with verb/adjective/nominal formations. |
| だけでなく～も | `〜だけでなく.xml` | 1 → 1–4 | General addition with verb, い-adjective, な-adjective, and nominal formations; same-evaluation restriction omitted. |
| ことにする | `〜ことにする.xml` | 1 → 1 | Decision sense and positive/negative nonpast formation as a control; overbroad person restriction omitted. |
| ようにする | `〜ようにする.xml` | 1 → 1 | Habitual effort, volitional actions, and ようにしている. |
| て形+みる | `〜てみる.xml` | 1 → 1 | Trying an action to discover its outcome; volitional-action requirement. |
| おく | `〜ておく.xml` | 1 → 1; 2 → 1 | Preparation and deliberate continuation of an existing state. Source sense 3 is deferred. |
| 兼ねる | `〜かねる.xml` | 1 → 1 | Situational constraints and tactful refusal, with stem attachment and verb inflection. |
| がてら | `〜がてら.xml` | 1 → 1–2 | Movement-related opportunities and two purposes; nominal attachment uses する nouns. |
| かたがた | `〜かたがた.xml` | 1 → 1 | Ceremonial contexts, restricted nouns, and movement predicates. |
| かたわら | `〜かたわら.xml` | 1 → 1–2 | Main and secondary activities, with explicit verb and nominal formations. |
| に違いない | `〜に違いない.xml` | 1 → 1–4 | Strong conviction based on grounds, preferred polite form, and written register. |
| にきまっている | `〜にきまっている.xml` | 1 → 1–4 | Subjective categorical inference, nominal attachment, and softer register. |

The archive has no standalone scalar さえ entry. Its conditional さえ records
are not attached to the scalar さえ rule. Concessive ながら is also excluded:
that source sense gives a same-subject restriction, while the existing English
page cites a Japan Foundation concessive example with different subjects. The
simultaneous sense selected here agrees with that page's shared-subject scope.

Three nonempty UsageNotes fields are omitted after cross-checking their restrictions:

- **てある**: the notes prohibit an overt agent while also covering the を
  construction. [Yamamori (2010), “「てある」・「ておく」構文について,”
  §§2.3–2.4, pp. 111–114](https://doi.org/10.24546/81001861) distinguishes the
  constructions and analyzes overt agents as topics or with で／から in the を
  type. The whole field is omitted, including its otherwise useful case-marking
  explanation; the intentional-result Usage and connection remain.
- **だけでなく**: the notes require matching positive or negative evaluations.
  [The Japan Foundation's BMA00003, explanation A and structure chart](https://www.kyozai.jpf.go.jp/kyozai/material/BMA00003/ja/render.do)
  supports general addition and all four selected formation types. Primary usage
  also includes opposite evaluations: [GLOBIS University's own “コンフリクト”
  entry](https://mba.globis.ac.jp/about_mba/glossary/detail-11812.html) uses
  “マイナス面だけでなく、プラス面もある.” That attestation is sufficient reason
  to withhold an unqualified same-evaluation requirement from this pilot; it does
  not establish that the construction has no discourse constraints. Usage and
  connections 1–4 remain, consistent with the page's existing broad additive
  meaning. The historical rule identity name does not restrict this selection
  to noun attachment.
- **ことにする**: the third-person restriction does not distinguish the nonpast
  decision declaration from past decisions. [Abe (2013), “「ことにする」について
  —人称・時制の観点から—,” §3, pp. 27–28](https://doi.org/10.32150/00010667)
  explicitly contrasts those forms and analyzes a third-person ことにした decision
  without a hearsay or conjectural ending. The retained Usage describes the
  speaker's decision as a use, while the connection gives positive and negative
  nonpast attachment.

These restrictions are not silently rewritten as source text.

The resolver removes reading annotations, normalizes title wave dashes, and
adds Japanese paragraph labels. A struck-out suffix remains an explicit deletion
instruction: the synthetic formation `V<s>ます</s>＋試験` renders as
`V（「ます」を除く）＋試験`. Simply removing the HTML tags would give an incorrect
attachment form. Unknown or malformed markup fails resolution. Two malformed
strikeout closures in the unselected `〜ようがない.xml` and malformed ruby in
the unselected `〜と言っても過言ではない.xml` are not normalized implicitly.

No ExampleSet arrays, example notes, translations, or website-interface text enter
the imported summaries. Existing English explanations and example sentences are
retained; source notes identify additional evidence only where a Meaning already
exists. The たり and ことにする English evidence records cite the selected
Japanese sources as additional registry references without adding them to the
English bindings. The たり record separately cites nonimported archive examples;
this is evidence from the same source, not another independent authority.
The ことにする record recognizes the invitation forms in selected Usage while
retaining the gap for a complete inflection paradigm, focus-particle behavior,
the detailed contrast with ことになる, and exact example provenance.

## Reproducibility and failure behavior

The registry pins the English upstream commit, the Japanese dataset version,
and the SHA-256 of every data and license asset. The English adapter resolves
stable native IDs within the declared files and checks exact titles and pinned
source URLs. It rejects duplicate JSON keys,
duplicate IDs within or across levels, wrong hashes, unknown entries, incorrect
asset identities, empty selected fields, and unreviewed field names.

The Japanese adapter checks exact titles, sense and connection ordinals, and
explicit selected fields. It rejects duplicate ZIP members, unsafe member paths,
unexpected XML structure, DTD declarations, oversized input, empty selections,
and unknown formatting instead of widening a selection or silently changing it.

Every generated summary retains the native ID, selected fields, source file,
hash, revision, review date, and source credit. Structured examples are empty.
Publication requires the exact selected-summary fields and all registered
selections, and rejects extra prose, mismatched pins, or mixed generations before
replacing the manifest.
Refreshing a source requires a new pinned snapshot and explicit review of the
affected selectors and rule versions; it cannot expand the pilot by matching
titles automatically.

Run the synthetic adapter regressions with:

```sh
python -m unittest discover -s scripts -p 'test_reference_openjlpt.py'
python -m unittest discover -s scripts -p 'test_reference_ninjal.py'
python -m unittest discover -s scripts -p 'test_reference_sources.py'
```

Before review, also resolve the registry against the verified pinned assets and
confirm that all 49 selected references resolve: 28 English references and 21
Japanese sense references, each with no structured examples. Build with
`mise run references-build`; once its cache is populated,
`python scripts/reference_sources.py --offline` repeats resolution while checking
the same asset hashes. Downloaded input and generated output remain outside
tracked source files.
