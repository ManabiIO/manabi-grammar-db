import { describe, expect, it } from 'vitest';
import { execFileSync } from 'node:child_process';
import { indexSharedLessonSources, lookupLessonExamplePreview, lookupLessonExamples, lookupLessonSources, ManabiGrammarDbClient } from '../dist/index.js';

const sha = 'a'.repeat(64);
const binding = { readerLanguage: 'en', ruleVersion: 3, references: ['jawiktionary:1.1'] };
const row = { targetLanguage: 'ja', data: { ruleID: 'r', ruleVersion: 3, referenceBindings: [binding] } };
const source = { id: 'jawiktionary', attribution: 'Contributors', modifications: 'Excerpt',
    licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/' };
const entry = { referenceID: binding.references[0], contentLanguage: 'ja', targetLanguage: 'ja',
    sourceID: source.id, sourceURL: 'https://ja.wiktionary.org/', historyURL: 'https://ja.wiktionary.org/',
    excerpt: 'x', selector: { sectionPath: ['日本語'] } };
const bundle = { schemaVersion: 1, registrySHA256: sha, sources: { [source.id]: source },
    lessons: { r: binding }, entries: { [entry.referenceID]: entry } };

describe('portable lesson sources', () => {
    it('keeps the Japanese excerpt with its credit under an English reader binding', () => {
        expect(lookupLessonSources(bundle, row, sha)).toEqual([{ source, entry }]);
    });

    it('rejects unselected usage text on Japanese definitions', () => {
        const b = structuredClone(bundle);
        b.entries[entry.referenceID].usageNotes = [{ line: 1, text: 'A' }];
        expect(() => lookupLessonSources(b, row, sha)).toThrow('Incomplete');
    });

    it('indexes complete versioned rows by exact citation and preserves credits', () => {
        const b = structuredClone(bundle);
        const makeRow = (ruleID, ruleVersion, references) => {
            const other = { ...binding, ruleVersion, references };
            b.lessons[ruleID] = other;
            return { targetLanguage: 'ja', data: { ruleID, ruleVersion, referenceBindings: [other] } };
        };
        const second = makeRow('z', 4, [entry.referenceID]);
        const third = makeRow('a', 5, [entry.referenceID]);
        b.entries['jawiktionary:1.2'] = { ...entry, referenceID: 'jawiktionary:1.2' };
        const isolated = makeRow('i', 6, ['jawiktionary:1.2']);
        const rows = [row, second, third, isolated];
        const shared = indexSharedLessonSources(b, rows, sha);
        expect(shared('r')).toEqual([{ source, entry, others: [
            { ruleID: 'a', ruleVersion: 5 }, { ruleID: 'z', ruleVersion: 4 },
        ] }]);
        expect(shared('i')).toEqual([]);
        expect(() => shared('missing')).toThrow(/Unknown lesson/);
        expect(() => indexSharedLessonSources(b, rows.slice(1), sha)).toThrow(/complete/);
        expect(() => indexSharedLessonSources(b, [...rows, row], sha)).toThrow(/Duplicate/);
        expect(() => indexSharedLessonSources(b, rows, 'b'.repeat(64))).toThrow(/registry/);
        second.data.ruleVersion++;
        expect(() => indexSharedLessonSources(b, rows, sha)).toThrow(/stale/);
    });

    it('fails closed on stale, incomplete or uncredited inputs', () => {
        expect(() => lookupLessonSources(bundle, row, 'f'.repeat(64))).toThrow(/registry/);
        for (const mutate of [
            b => b.lessons.r.ruleVersion++,
            b => b.lessons.r.references.push('extra'),
            b => b.entries = {},
            b => b.sources.jawiktionary.licenseID = 'CC-BY-4.0',
            b => b.sources.jawiktionary.modifications = '',
            b => b.entries[entry.referenceID].historyURL = '',
            b => b.entries[entry.referenceID].contentLanguage = 'en',
        ]) {
            const copy = structuredClone(bundle);
            mutate(copy);
            expect(() => lookupLessonSources(copy, row, sha)).toThrow();
        }
    });
});

describe('portable publisher examples', () => {
    const genji = 'grammar.ja.source.takoboto.1345';
    const jgram = 'grammar.ja.source.takoboto.1598';
    const genjiUrl = 'https://ja.wikisource.org/w/index.php?title=Page%3AKokubun+taikan+01.pdf%2F81&oldid=152341#:~:text=example';
    const jgramUrl = 'https://takoboto.jp/bunpo/1598/#editable_Phrase_6159';
    const jgramLicense = { id: 'CC-BY-SA-2.0', url: 'https://creativecommons.org/licenses/by-sa/2.0/' };
    const variantGuide = 'https://example.org/variant';

    function fixture(extended = false) {
        const copy = structuredClone(bundle);
        copy.sourceExamples = {};
        function add(id, ruleVersion, sourceUrl, provider, license, translationOrigin, archive, credits) {
            const localBinding = { ...binding, ruleVersion };
            copy.lessons[id] = localBinding;
            const sentence = '文';
            const english = translationOrigin === 'ai' ? 'AI translation: A sentence.' : 'A sentence.';
            const sentenceID = archive ? String(archive.exampleID) : 'wikisource:152341:233-255';
            const example = { sentence, sourceUrl, translationOrigin, translations: { en: english },
                provenance: { provider, license, attribution: 'Contributor', modifications: 'Verbatim excerpt',
                    original: { language: 'ja', publishedText: sentence, publishedTextSHA256: sha,
                        sentenceID, url: sourceUrl } } };
            if (id === genji) {
                const revisionURL = genjiUrl.split('#')[0];
                example.provenance.transcription = { revisionID: 152341, revisionURL,
                    historyURL: revisionURL.replace('oldid=152341', 'action=history') };
                example.provenance.scan = { leaf: 81, printedPage: 78, recordURL: 'https://example.org/scan' };
            } else {
                Object.assign(example.provenance, { credits, attributionURL: 'https://example.org/credits', archive,
                    translation: { language: 'en', sentenceID, url: sourceUrl,
                        publishedText: english, publishedTextSHA256: sha } });
            }
            copy.sourceExamples[id] = { ruleVersion, example };
            const guide = archive?.entryID === 1167 ? { url: sourceUrl } : { url: sourceUrl, exampleLink: true };
            return { ...row, data: { ...row.data, ruleID: id, ruleVersion, referenceBindings: [localBinding],
                info: { en: { Guides: [guide] } } } };
        }
        const rare = add(genji, 3, genjiUrl, 'Japanese Wikisource',
            { id: 'PDM-1.0', url: 'https://creativecommons.org/publicdomain/mark/1.0/' }, 'ai');
        const phrase = add(jgram, 10, jgramUrl, 'JGram via Takoboto', jgramLicense, 'source-unknown',
            { entryID: 1598, exampleID: 6159 }, 'julz');
        const appended = extended ? [
            [1167, 3, 3003, 3, 'dc, bamboo4'],
            [1226, 3, 5472, 0, 'ogtob'],
            [1267, 5, 897, 1, 'Amatuka'],
            [1792, 3, 8734, 0, 'masakitenchi'],
        ].map(([entryID, ruleVersion, exampleID, examplePosition, credits]) => {
            const lesson = add('grammar.ja.source.takoboto.' + entryID, ruleVersion,
                `https://takoboto.jp/bunpo/${entryID}/#editable_Phrase_${exampleID}`, 'JGram via Takoboto',
                jgramLicense, 'source-unknown', { entryID, exampleID, examplePosition, translationPosition: 0,
                    release: 'v1.0.0', repository: 'https://example.org/archive', commit: 'b'.repeat(40), sha256: sha },
                credits);
            lesson.data.info.en.Guides.push({ url: variantGuide });
            lesson.data.exampleSentences = [{
                sentence: '元の文', translations: { en: 'Corpus text.' }, translationOrigin: 'human',
                translationEvidence: 'https://example.org/evidence',
                provenance: { provider: 'Tatoeba', translationRelation: 'direct',
                    original: { language: 'ja', sentenceID: '1', url: 'https://example.org/1', publishedText: '元の文' },
                    translation: { language: 'en', sentenceID: '2', url: 'https://example.org/2',
                        publishedText: 'Corpus text.' } },
                illustratedVariant: { form: '元の', guideURLs: [variantGuide] },
            }];
            return lesson;
        }) : [];
        return { copy, rare, phrase, appended };
    }

    function database(lessons, placements) {
        return ManabiGrammarDbClient.fromUint8Array(execFileSync('python3', ['-c', `
import json, sqlite3, sys
rows, placements = json.load(sys.stdin)
db = sqlite3.connect(':memory:')
db.execute('CREATE TABLE grammar(targetLanguage, headword, variant, data)')
for row in rows:
    db.execute("INSERT INTO grammar VALUES ('ja', ?, 1, ?)", (row['ruleID'], json.dumps(row)))
if placements is not None:
    db.execute('CREATE TABLE lesson_source_examples(ruleID, ruleVersion, data)')
    for key, entry in placements.items():
        db.execute('INSERT INTO lesson_source_examples VALUES (?, ?, ?)',
                   (key, entry['ruleVersion'], json.dumps(entry['example'])))
sys.stdout.buffer.write(db.serialize())
`], { input: JSON.stringify([lessons.map(lesson => lesson.data), placements]) }));
    }

    it('uses the same publisher checks in SQLite, even when filtering out the example', async () => {
        const { copy, rare, phrase } = fixture();
        const options = { humanEnglishOnly: true };
        const lessons = [rare, phrase, { ...row, data: { ...row.data, exampleSentences: [{ sentence: '文' }] } }];
        const client = await database(lessons, copy.sourceExamples);
        try {
            for (const lesson of [rare, phrase]) {
                const id = lesson.data.ruleID;
                expect(client.getLessonExamples(id)).toEqual(lookupLessonExamples(copy, lesson, sha));
                expect(client.getLessonExamples(id, options)).toEqual([]);
                expect(lookupLessonExamples(copy, lesson, sha, options)).toEqual([]);
            }
        } finally { client.close(); }
        const legacy = await database(lessons, null);
        try {
            expect(legacy.getLessonExamples('r')).toEqual([{ sentence: '文' }]);
            expect(legacy.getLessonExamples(genji)).toEqual([]);
            expect(legacy.getLessonExamplePreview(genji)).toBeNull();
            expect(legacy.getLessonExamplePreview('r')).toEqual({
                sourceKind: 'sentence-db', exampleIndex: 0, example: { sentence: '文' },
            });
        } finally { legacy.close(); }
        copy.sourceExamples[genji].ruleVersion++;
        const stale = await database(lessons, copy.sourceExamples);
        try {
            expect(() => stale.getLessonExamples(genji, options)).toThrow(/stale publisher example/);
            expect(() => stale.getLessonExamplePreview(genji, options)).toThrow(/stale publisher example/);
            expect(() => lookupLessonExamplePreview(copy, rare, sha, options)).toThrow(/publisher example/);
        } finally { stale.close(); }
    });

    it('appends the full set without moving corpus positions in SQLite or portable bundles', async () => {
        const { copy, rare, phrase, appended } = fixture(true);
        const lessons = [rare, phrase, ...appended];
        const client = await database(lessons, copy.sourceExamples);
        const options = { humanEnglishOnly: true };
        try {
            for (const lesson of lessons) {
                const { ruleID, exampleSentences = [] } = lesson.data;
                const expected = [...exampleSentences, copy.sourceExamples[ruleID].example];
                expect(lookupLessonExamples(copy, lesson, sha)).toEqual(expected);
                expect(client.getLessonExamples(ruleID)).toEqual(expected);
                expect(lookupLessonExamples(copy, lesson, sha, options)).toEqual(exampleSentences);
                expect(client.getLessonExamples(ruleID, options)).toEqual(exampleSentences);
                const preview = { sourceKind: 'publisher', exampleIndex: exampleSentences.length,
                    example: copy.sourceExamples[ruleID].example };
                expect(client.getLessonExamplePreview(ruleID)).toEqual(preview);
                expect(lookupLessonExamplePreview(copy, lesson, sha)).toEqual(preview);
                const filtered = exampleSentences.length
                    ? { sourceKind: 'sentence-db', exampleIndex: 0, example: exampleSentences[0] } : null;
                expect(client.getLessonExamplePreview(ruleID, options)).toEqual(filtered);
                expect(lookupLessonExamplePreview(copy, lesson, sha, options)).toEqual(filtered);
            }
        } finally { client.close(); }
        const legacy = fixture().copy;
        for (const lesson of appended) {
            legacy.lessons[lesson.data.ruleID] = copy.lessons[lesson.data.ruleID];
            expect(lookupLessonExamples(legacy, lesson, sha)).toEqual(lesson.data.exampleSentences);
        }
    });

    it('rejects partial, mixed or invalid extended publisher placements', () => {
        for (const change of [
            ({ copy, appended }) => { delete copy.sourceExamples[appended[3].data.ruleID]; },
            ({ copy }) => { delete copy.sourceExamples[jgram]; },
            ({ copy, appended }) => {
                copy.sourceExamples.extra = copy.sourceExamples[appended[3].data.ruleID];
                delete copy.sourceExamples[appended[3].data.ruleID];
            },
            ({ copy, appended }) => { copy.sourceExamples[appended[3].data.ruleID].ruleVersion++; },
            ({ copy, appended }) => { copy.sourceExamples[appended[3].data.ruleID].example.provenance.credits = 'Other'; },
            ({ copy, appended }) => { copy.sourceExamples[appended[3].data.ruleID].example.provenance.archive.examplePosition++; },
            ({ copy, appended }) => { delete copy.sourceExamples[appended[3].data.ruleID].example.provenance.archive.sha256; },
            ({ copy, appended }) => { copy.sourceExamples[appended[3].data.ruleID].example.sourceUrl = jgramUrl; },
        ]) {
            const input = fixture(true);
            change(input);
            expect(() => lookupLessonExamples(input.copy, input.rare, sha)).toThrow(/publisher example/);
        }
    });

    it('requires annotated corpus examples and the exact guide before appending', async () => {
        for (const change of [
            lesson => { delete lesson.data.exampleSentences; },
            lesson => { delete lesson.data.exampleSentences[0].illustratedVariant; },
            lesson => { lesson.data.exampleSentences[0].illustratedVariant.guideURLs = []; },
            (lesson, supplement) => { lesson.data.exampleSentences[0].sentence = supplement.sentence; },
            lesson => { lesson.data.info.en.Guides[0].url = jgramUrl; },
            lesson => { delete lesson.data.info.en.Guides[0].exampleLink; },
        ]) {
            const { copy, appended } = fixture(true);
            const lesson = appended[2];
            const { ruleID } = lesson.data;
            change(lesson, copy.sourceExamples[ruleID].example);
            expect(() => lookupLessonExamples(copy, lesson, sha, { humanEnglishOnly: true })).toThrow(/publisher example/);
        }
        const { copy, appended } = fixture(true);
        const lesson = appended[2];
        delete lesson.data.exampleSentences[0].illustratedVariant;
        const client = await database([lesson], copy.sourceExamples);
        try {
            expect(() => client.getLessonExamples(lesson.data.ruleID, { humanEnglishOnly: true }))
                .toThrow(/publisher example/);
        } finally { client.close(); }
    });

    it('requires evidence and English text for human-only results, including on older bundles', () => {
        const base = { sentence: '文', translations: { en: 'Text' }, translationEvidence: 'https://example.org/credit',
            provenance: { provider: 'Tatoeba', translationRelation: 'direct',
                original: { language: 'ja', sentenceID: '1', url: 'https://example.org/1', publishedText: '文' },
                translation: { language: 'en', sentenceID: '2', url: 'https://example.org/2', publishedText: 'Text' } } };
        const reviewed = { ...base, translationOrigin: 'human-reviewed' };
        const host = { ...reviewed, translationEvidence: 'https://example.org' };
        const exampleSentences = [reviewed, host, { ...reviewed, translationEvidence: undefined },
            { ...reviewed, translations: {} }, { ...reviewed, provenance: undefined },
            { ...reviewed, sentence: '別' },
            { ...reviewed, provenance: { ...base.provenance, translationRelation: 'alternative' } },
            { ...reviewed, provenance: { ...base.provenance, translationRelation: 'original-only' } },
            { ...reviewed, provenance: { ...base.provenance, original: { language: 'ja' } } },
            { ...reviewed, translations: { en: 'Edited' } }, { ...reviewed, translationOrigin: 'human-original' },
            { ...reviewed, translationEvidence: 'https://' },
            { ...reviewed, translationEvidence: 'https://example.org:bogus/credit' },
            { ...reviewed, translationEvidence: 'https://a@b.org/credit' },
            { ...reviewed, translationEvidence: 'https://example.org/has whitespace' },
            { ...reviewed, translations: { en: 'AI translation: Text' } }, { ...base, translationOrigin: 'source-unknown' }];
        const corpus = { ...row, data: { ...row.data, exampleSentences } };
        expect(lookupLessonExamples(bundle, corpus, sha, { humanEnglishOnly: true })).toEqual([reviewed, host]);
        expect(lookupLessonExamples(bundle, corpus, sha)).toEqual(exampleSentences);
        const reordered = { ...row, data: { ...row.data, exampleSentences: [exampleSentences.at(-1), host] } };
        expect(lookupLessonExamplePreview(bundle, reordered, sha, { humanEnglishOnly: true })).toEqual({
            sourceKind: 'sentence-db', exampleIndex: 1, example: host,
        });
        expect(() => lookupLessonExamplePreview(bundle, reordered, 'b'.repeat(64))).toThrow(/registry/);
    });

    it('preserves publisher provenance and the corpus fallback for older bundles', () => {
        const { copy, rare, phrase } = fixture();
        expect(lookupLessonExamples(copy, rare, sha)).toEqual([copy.sourceExamples[genji].example]);
        expect(lookupLessonExamples(copy, phrase, sha)).toEqual([copy.sourceExamples[jgram].example]);
        const corpusRow = { ...row, data: { ...row.data, exampleSentences: [{ sentence: '文' }] } };
        expect(lookupLessonExamples(copy, corpusRow, sha)).toEqual(corpusRow.data.exampleSentences);
        delete copy.sourceExamples;
        expect(lookupLessonExamples(copy, corpusRow, sha)).toEqual(corpusRow.data.exampleSentences);
        expect(lookupLessonExamples(copy, rare, sha)).toEqual([]);
        expect(lookupLessonExamples(copy, phrase, sha)).toEqual([]);
        expect(() => lookupLessonExamples(copy, rare, 'b'.repeat(64))).toThrow(/registry/);
        rare.data.ruleVersion++;
        expect(() => lookupLessonExamples(copy, rare, sha)).toThrow(/stale/);
    });

    it('rejects incomplete, stale, mislabeled or unlinked publisher placements', () => {
        for (const change of [
            ({ copy }) => { delete copy.sourceExamples[jgram]; },
            ({ copy }) => { copy.sourceExamples.extra = copy.sourceExamples[genji]; },
            ({ copy }) => { copy.sourceExamples[jgram].ruleVersion++; },
            ({ copy }) => { copy.sourceExamples[genji].example.translations.en = 'A sentence.'; },
            ({ copy }) => { copy.sourceExamples[genji].example.translations.en = 'AI translation: '; },
            ({ copy }) => { copy.sourceExamples[genji].example.provenance.license.id = 'CC0'; },
            ({ copy }) => { copy.sourceExamples[genji].example.provenance.original.publishedText += '。'; },
            ({ copy }) => { copy.sourceExamples[genji].example.provenance.attribution = ''; },
            ({ copy }) => { delete copy.sourceExamples[genji].example.provenance.scan; },
            ({ copy }) => { delete copy.sourceExamples[genji].example.provenance.transcription; },
            ({ copy }) => { delete copy.sourceExamples[jgram].example.provenance.credits; },
            ({ copy }) => { copy.sourceExamples[jgram].example.translations.en += '!'; },
            ({ copy }) => { copy.sourceExamples[jgram].example.provenance.provider = 'Unknown'; },
            ({ rare }) => { rare.data.exampleSentences = [{ sentence: '既存の文' }]; },
            ({ rare }) => { rare.data.info.en.Guides[0].exampleLink = false; },
            ({ rare }) => { rare.data.info.en.Guides[0].url = jgramUrl; },
        ]) {
            const input = fixture();
            change(input);
            expect(() => lookupLessonExamples(input.copy, input.rare, sha)).toThrow(/publisher example/);
        }
    });
});
