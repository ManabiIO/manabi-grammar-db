import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { lookupLessonSources, ManabiGrammarDbClient } from '../dist/index.js';

const directory = dirname(fileURLToPath(import.meta.url));
const distDir = join(directory, '..', 'dist');
const databasePath = join(directory, '..', '..', 'dist', 'manabi-grammar.sqlite');

describe('ManabiGrammarDbClient input validation, RFC 3986 URL checks, and types', () => {
    let client;

    beforeAll(async () => {
        client = await ManabiGrammarDbClient.fromFile(databasePath);
    });

    afterAll(() => client?.close());

    it('validates get() parameter types and variant bounds', () => {
        expect(() => client.get(null, 'が')).toThrow(TypeError);
        expect(() => client.get('ja', 123)).toThrow(TypeError);
        expect(() => client.get('ja', 'が', 0)).toThrow(RangeError);
        expect(() => client.get('ja', 'が', -1)).toThrow(RangeError);
        expect(() => client.get('ja', 'が', 1.5)).toThrow(RangeError);
        expect(() => client.get('ja', 'が', Number.NaN)).toThrow(RangeError);
    });

    it('resolves grammar entries by canonical jmdictId via the indexed lookup and validates bounds', () => {
        const gaRows = client.getByJmdictID(2028930);
        expect(gaRows.map(row => row.headword)).toEqual(['〜が', 'が']);
        expect(gaRows.every(row => row.data.jmdictId === 2028930)).toBe(true);
        expect(client.getByJmdictID(1587290).map(row => row.data.ruleID).sort()).toEqual([
            'grammar.ja.source.takoboto.1141', 'grammar.ja.source.takoboto.1207',
        ]);
        expect(client.getByJmdictID(1410800)).toEqual([]);
        expect(client.getByJmdictID(99999999)).toEqual([]);
        for (const bad of [0, -1, 1.5, Number.NaN, 2147483648, '2028930', null]) {
            expect(() => client.getByJmdictID(bad)).toThrow(RangeError);
        }
    });

    it('resolves multi-form and multi-entry JMdict combos via grammar_jmdict_mappings', () => {
        const comboRows = client.getByJmdictCombo([2028990, 1404750]);
        expect(comboRows.map(row => row.data.ruleID)).toContain('grammar.ja.source.takoboto.1332');
        const altRows = client.getByAnyJmdictID(2100740, { includeCombos: false });
        expect(altRows.map(row => row.headword)).toContain('としたら、とすれば、とすると');
        const mappings = client.getJmdictMappings('grammar.ja.source.takoboto.1332');
        expect(mappings).toEqual([
            { mappingIndex: 0, ids: [2028990, 1404750], comboKey: '2028990+1404750', form: 'に + 足る' },
            { mappingIndex: 1, ids: [2028990, 1404740], comboKey: '2028990+1404740', form: 'に + 足りる' },
        ]);
        expect(() => client.getByJmdictCombo([])).toThrow(RangeError);
        expect(() => client.getByJmdictCombo([1, 2, 3, 4, 5, 6, 7])).toThrow(RangeError);
    });

    it('reads explicitly reviewed learning equivalents from the public rows', () => {
        const reviewed = client.all().filter(({ data }) => data.learningEquivalentJmdictId !== undefined);
        expect(reviewed.length).toBeGreaterThan(0);
        for (const { data } of reviewed) {
            expect(client.getByJmdictID(data.learningEquivalentJmdictId).map(row => row.data.ruleID))
                .toEqual([data.ruleID]);
            expect(client.getByRuleID(data.ruleID).data.learningEquivalentJmdictId).toBe(data.jmdictId);
        }
        expect(client.getByJmdictID(2028930).every(({ data }) => data.learningEquivalentJmdictId === undefined))
            .toBe(true);
    });

    it('rejects whitespace-only attribution and tolerates null entries in source catalogs', () => {
        const ruleID = 'grammar.ja.ga.subject';
        const row = client.getByRuleID(ruleID);
        const source = {
            id: 'takoboto',
            attribution: '   ',
            licenseID: 'CC-BY-SA-2.0',
            licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/',
            release: { assets: { 'grammar.sqlite': 'a'.repeat(64) } },
        };
        const entry = {
            ruleID,
            ruleVersion: row.data.ruleVersion,
            entryID: 754,
            referenceID: 'takoboto:754',
            sourceURL: 'https://takoboto.jp/bunpo/754/',
        };
        expect(() => client.getSourceEntry(ruleID, { schemaVersion: 1, source, entries: [entry] }))
            .toThrow('unattributed');
        expect(client.getSourceEntry(ruleID, {
            schemaVersion: 1,
            source: { ...source, attribution: 'JGram contributors' },
            entries: [null, entry],
        })).toEqual({ source: { ...source, attribution: 'JGram contributors' }, entry });
    });

    it('matches Python RFC 3986 percent-encoding for Wiktionary page titles with punctuation', () => {
        const ruleID = 'grammar.ja.rerurareru.suffix';
        const { data } = client.getByRuleID(ruleID);
        const ids = data.referenceBindings[0].references.filter(id => id.startsWith('wiktionary:'));
        const source = {
            id: 'wiktionary',
            attribution: 'English Wiktionary contributors',
            modifications: 'Markup removed',
            licenseID: 'CC-BY-SA-4.0',
            licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
        };
        const pageTitle = "れる(test)'!*";
        const encoded = encodeURIComponent(pageTitle).replace(/[!'()*]/g, ch => '%' + ch.charCodeAt(0).toString(16).toUpperCase());
        const base = 'https://en.wiktionary.org/w/index.php?title=' + encoded;
        const entries = ids.map(referenceID => ({
            ruleID,
            ruleVersion: data.ruleVersion,
            referenceID,
            excerpt: referenceID,
            targetLanguage: 'ja',
            contentLanguage: 'en',
            pageTitle,
            revision: 123,
            sourceURL: base + '&oldid=123#Japanese',
            historyURL: base + '&action=history',
            wikitextSHA256: 'a'.repeat(64),
        }));
        const result = client.getWiktionaryDefinitions(ruleID, { schemaVersion: 1, source, entries });
        expect(result).toHaveLength(ids.length);
        expect(result[0].entry.sourceURL).toContain('%28test%29%27%21%2A');
    });

    it('matches every illustration to a cited sense without inferring translation authorship', () => {
        const ruleID = 'grammar.ja.rerurareru.suffix';
        const row = client.getByRuleID(ruleID);
        const ruleVersion = row.data.ruleVersion;
        const references = row.data.referenceBindings[0].references.filter(id => id.startsWith('wiktionary:'));
        expect(references.length).toBeGreaterThan(0);
        const source = {
            id: 'wiktionary', attribution: 'Contributors', modifications: 'Plain text',
            licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
        };
        const base = 'https://en.wiktionary.org/w/index.php?title=test';
        const pair = { line: 4, sentence: '甲', translations: { en: 'A' }, translationOrigin: 'source-unknown' };
        const selector = { sectionPath: ['Japanese', 'Suffix'], definitionPath: [1], exampleLines: [4] };
        const entries = references.map(referenceID => ({
            ruleID, ruleVersion, referenceID, sourceID: source.id, pageTitle: 'test', targetLanguage: 'ja',
            contentLanguage: 'en', revision: 1, wikitextSHA256: 'a'.repeat(64), excerpt: 'A',
            sourceURL: base + '&oldid=1#Japanese', historyURL: base + '&action=history',
            selector, usageExamples: [pair],
        }));
        const binding = { ruleVersion, readerLanguage: 'en', references };
        const selected = { ...row, data: { ...row.data, referenceBindings: [binding] } };
        const run = (list, portable) => portable
            ? lookupLessonSources({
                schemaVersion: 1, registrySHA256: 'a'.repeat(64), sources: { wiktionary: source },
                lessons: { [ruleID]: binding }, entries: Object.fromEntries(list.map(e => [e.referenceID, e])),
            }, selected, 'a'.repeat(64))
            : client.getWiktionaryDefinitions(ruleID, { schemaVersion: 1, source, entries: list });
        for (const portable of [false, true]) {
            expect(run(entries, portable)[0].entry.usageExamples).toEqual([pair]);
            for (const change of [
                { usageExamples: [] }, { usageExamples: undefined }, { selector: { ...selector, exampleLines: [5] } },
                { selector: { ...selector, exampleLines: [4, 4] }, usageExamples: [pair, pair] },
                { selector: { ...selector, exampleLines: [4, 3] }, usageExamples: [pair, { ...pair, line: 3 }] },
                ...[{ translationOrigin: 'human' }, { sentence: '' }, { translations: {} }, { line: 3 },
                    { translations: { en: 'AI translation: A' } }, { translations: { en: '<a>A</a>' } },
                    { translations: { en: 'A', fr: 'B' } }].map(diff => ({ usageExamples: [{ ...pair, ...diff }] })),
            ]) {
                expect(() => run([{ ...entries[0], ...change }, ...entries.slice(1)], portable)).toThrow();
            }
        }
    });

    it('ships TypeScript declarations in dist and exposes them in dist/package.json', () => {
        const dtsPath = join(distDir, 'index.d.ts');
        expect(existsSync(dtsPath)).toBe(true);
        const dts = readFileSync(dtsPath, 'utf8');
        expect(dts).toContain('export class ManabiGrammarDbClient');
        expect(dts).toContain('getIncomingRelatedEntries(ruleID: string)');
        expect(dts).toContain('getGuides(ruleID: string, contentLocale?: string)');
        expect(dts).toContain('getJLPTLevel(ruleID: string): GrammarJLPTLevel | null');
        expect(dts).toContain('getJLPTWorkbookMatches(edition: number,');
        expect(dts).toContain('getJLPTWorkbookQuestions(edition: number,');
        expect(dts).toContain('getByReferenceID(referenceID: string)');
        expect(dts).toContain('getByJmdictID(jmdictId: number)');
        expect(dts).toContain('getByJmdictCombo(jmdictIds: number[])');
        expect(dts).toContain('getByAnyJmdictID(jmdictId: number, options?: { includeCombos?: boolean })');
        expect(dts).toContain('getJmdictMappings(ruleID: string)');
        expect(dts).toContain('getExampleVariants(ruleID: string)');
        expect(dts).toContain('getLessonExamples(ruleID: string, options?: LessonExampleOptions)');
        expect(dts).toContain('getNinjalSenses(ruleID: string, catalog: Readonly<NinjalCatalog>)');
        expect(dts).toContain('getNinjalComparisons(ruleID: string, catalog: Readonly<NinjalCatalog>)');
        expect(dts).toContain('getStackExchangeAnswers(ruleID: string, catalog: Readonly<StackExchangeCatalog>)');
        expect(dts).toContain('export default ManabiGrammarDbClient;');
        for (const name of ['lookupRelationshipGraph', 'indexReferenceGraph', 'indexCitationGroups',
            'lookupLessonSources', 'indexSharedLessonSources']) {
            expect(dts).toContain('export function ' + name + '(');
        }
        expect(dts).toContain('export function indexNinjalComparisons(');
        const distPkg = JSON.parse(readFileSync(join(distDir, 'package.json'), 'utf8'));
        expect(distPkg.types).toBe('./index.d.ts');
        expect(distPkg.exports['.']).toEqual({ types: './index.d.ts', default: './index.js' });
    });

    it('returns complete lesson examples and preserves source order, provenance and translation direction', () => {
        const options = { humanEnglishOnly: true };
        for (const ruleID of ['grammar.ja.source.takoboto.846', 'grammar.ja.kamoshirenai.possibility',
            'grammar.ja.source.takoboto.1796', 'grammar.ja.source.takoboto.1677']) {
            const examples = client.getByRuleID(ruleID).data.exampleSentences;
            expect(client.getLessonExamples(ruleID)).toEqual(examples);
            expect(client.getLessonExamples(ruleID, options)).toEqual(examples.filter(item =>
                ['human', 'human-reviewed', 'human-original'].includes(item.translationOrigin)));
        }
        const id = 'grammar.ja.source.takoboto.846';
        const [first] = client.getLessonExamples(id, options);
        first.provenance.original.sentenceID = 'changed';
        expect(client.getLessonExamples(id)[0].provenance.original.sentenceID).not.toBe('changed');
        expect(client.getLessonExamples('grammar.ja.missing')).toEqual([]);
        expect(client.getLessonExamplePreview('grammar.ja.missing')).toBeNull();
        const story = client.getLessonExamplePreview('grammar.ja.source.takoboto.1589', options);
        expect(story.example.translations.en.length).toBeGreaterThan(160);
        expect(story.example.translations.en).toBe(story.example.provenance.original.publishedText);
        expect(story.example.provenance.provider).toBe('Storybooks Japan');
        expect(() => client.getLessonExamples(null)).toThrow(TypeError);
        for (const bad of [false, null, [], { humanEnglishOnly: 'false' }]) {
            expect(() => client.getLessonExamples(id, bad)).toThrow(TypeError);
            expect(() => client.getLessonExamplePreview(id, bad)).toThrow(TypeError);
            expect(() => client.getLessonExamples('grammar.ja.missing', bad)).toThrow(TypeError);
        }
    });

    it('returns documented example variants and rejects malformed catalog entries cleanly', () => {
        const variants = client.getExampleVariants('grammar.ja.source.takoboto.1796');
        expect(variants).toHaveLength(1);
        expect(variants[0]).toMatchObject({ exampleIndex: 0, form: expect.any(String) });
        expect(variants[0].guideURLs.length).toBeGreaterThan(0);
        expect(client.getExampleVariants('grammar.ja.ga.subject')).toEqual([]);
        expect(client.getExampleVariants('grammar.ja.missing')).toEqual([]);
        expect(() => client.getExampleVariants(null)).toThrow(TypeError);

        const ninjalSource = {
            id: 'ninjal',
            licenseID: 'CC-BY-4.0',
            licenseURL: 'https://creativecommons.org/licenses/by/4.0/',
            sourceURL: 'https://doi.org/10.15084/0002000610',
            archiveSHA256: '21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9',
            attribution: 'NINJAL',
            modifications: 'Fixture',
            attributionURL: 'https://example.org/readme.txt',
        };
        expect(() => client.getNinjalSenses('grammar.ja.dakedenaku.nominal-addition', {
            schemaVersion: 1,
            source: ninjalSource,
            entries: [null],
        })).toThrow('Invalid or stale NINJAL binding');

        const jlseSource = {
            id: 'jlse',
            licenseID: 'CC-BY-SA-4.0',
            licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
            attribution: 'JLSE contributors',
            modifications: 'Fixture',
        };
        expect(() => client.getStackExchangeAnswers('grammar.ja.ga.subject', {
            schemaVersion: 1,
            source: jlseSource,
            entries: [null],
        })).not.toThrow(TypeError);
    });

    it('deep-freezes and indexes catalogs via prepareCatalog without allowing post-prepare mutation', () => {
        const ruleID = 'grammar.ja.ga.subject';
        const row = client.getByRuleID(ruleID);
        const rawSourceCatalog = {
            schemaVersion: 1,
            source: {
                id: 'takoboto',
                attribution: 'JGram contributors',
                licenseID: 'CC-BY-SA-2.0',
                licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/',
                release: { assets: { 'grammar.sqlite': 'a'.repeat(64) } },
            },
            entries: [{
                ruleID,
                ruleVersion: row.data.ruleVersion,
                entryID: 754,
                referenceID: 'takoboto:754',
                sourceURL: 'https://takoboto.jp/bunpo/754/',
            }],
        };
        const prepared = ManabiGrammarDbClient.prepareCatalog(rawSourceCatalog);
        expect(Object.isFrozen(prepared)).toBe(true);
        expect(Object.isFrozen(prepared.entries[0])).toBe(true);
        expect(ManabiGrammarDbClient.prepareCatalog(prepared)).toBe(prepared);
        // Mutating the original caller object must not corrupt the prepared snapshot.
        rawSourceCatalog.entries[0].ruleVersion = 999999;
        expect(client.getSourceEntry(ruleID, prepared)?.entry.ruleVersion).toBe(row.data.ruleVersion);
        expect(client.getSourceEntry('grammar.ja.ha.topic', prepared)).toBeNull();
        expect(() => ManabiGrammarDbClient.prepareCatalog({ schemaVersion: 1, source: { id: 'unknown' } })).toThrow(/Unsupported/);
        const cyclic = { schemaVersion: 1, source: { id: 'takoboto' }, entries: [] };
        cyclic.entries.push(cyclic);
        expect(() => ManabiGrammarDbClient.prepareCatalog(cyclic)).toThrow(TypeError);

        const sugiruPrefix = 'e65f64ae519d8230';
        const nasugiruPrefix = 'a07fabaf6332ce90';
        const nasasugiruPrefix = '433d914f888a002e';
        const sugiruRef = `ninjal:${sugiruPrefix}.1`;
        const sugiruRow = client.getByReferenceID(sugiruRef)[0];
        expect(sugiruRow).toBeTruthy();
        const groupIds = [`ninjal:${nasugiruPrefix}.1`, `ninjal:${nasasugiruPrefix}.1`];
        const rawNinjalCatalog = {
            schemaVersion: 1,
            source: {
                id: 'ninjal',
                attribution: 'NINJAL',
                attributionURL: 'https://doi.org/10.15084/0002000610',
                sourceURL: 'https://doi.org/10.15084/0002000610',
                archiveSHA256: '21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9',
                modifications: 'Fixture projection',
                licenseID: 'CC-BY-4.0',
                licenseURL: 'https://creativecommons.org/licenses/by/4.0/',
            },
            entries: [
                {
                    title: '～すぎる',
                    member: '～すぎる.xml',
                    memberSHA256: sugiruPrefix.padEnd(64, '0'),
                    sense: 1,
                    referenceID: sugiruRef,
                    contentLanguage: 'ja',
                    usage: 'fixture',
                    bindings: [{ ruleID: sugiruRow.data.ruleID, ruleVersion: sugiruRow.data.ruleVersion, reviewedAt: '2026-12-12' }],
                    relationships: [{
                        kind: 'contrasting',
                        position: 0,
                        label: '〜なすぎる・〜なさすぎる',
                        candidateReferenceIDs: groupIds,
                        targetReferenceID: null,
                        targetReferenceIDs: groupIds,
                        resolution: 'reviewed-group',
                        reviewedAt: '2026-12-12',
                        reviewedVia: 'group',
                    }],
                },
                {
                    title: '～なすぎる',
                    member: '～なすぎる.xml',
                    memberSHA256: nasugiruPrefix.padEnd(64, '0'),
                    sense: 1,
                    referenceID: groupIds[0],
                    contentLanguage: 'ja',
                    usage: 'fixture',
                    bindings: [],
                    relationships: [],
                },
                {
                    title: '～なさすぎる',
                    member: '～なさすぎる.xml',
                    memberSHA256: nasasugiruPrefix.padEnd(64, '0'),
                    sense: 1,
                    referenceID: groupIds[1],
                    contentLanguage: 'ja',
                    usage: 'fixture',
                    bindings: [],
                    relationships: [],
                },
            ],
        };
        const preparedNinjal = ManabiGrammarDbClient.prepareCatalog(rawNinjalCatalog);
        const hits = client.getNinjalComparisons(sugiruRow.data.ruleID, preparedNinjal);
        expect(hits).toHaveLength(1);
        expect(hits[0].target).toBeNull();
        expect(hits[0].targets.map(e => e.referenceID)).toEqual(groupIds);
    });

    it('keeps repeated official workbook appearances independent of a publisher rating', () => {
        const rule = 'grammar.ja.saserareru.causative-passive';
        const items = client.getJLPTWorkbookAppearances(rule);
        expect(items.map(x => [x.edition, x.level, x.questionID, x.questionType])).toEqual([
            [2012, 'N1', 29, 'formSelection'], [2012, 'N2', 35, 'formSelection'], [2018, 'N1', 45, 'textGrammar'],
        ]);
        expect(client.getJLPTWorkbookAppearances('grammar.ja.source.takoboto.1692')).toContainEqual(
            expect.objectContaining({ edition: 2012, level: 'N1', questionID: 40,
                questionType: 'sentenceComposition', correctOption: 3 }));
        expect(items[0].questionPDF.url).toBe('https://www.jlpt.jp/samples/sample2012/pdf/N1G.pdf#page=1');
        expect(items[0].answerKeyPDF.url).toBe('https://www.jlpt.jp/samples/sample2012/pdf/N1answer.pdf#page=1');
        expect(client.getJLPTLevel(rule).sourceJLPTLevel).toBe(4);
        expect(client.getJLPTWorkbookAppearances('missing')).toEqual([]);
        expect(() => client.getJLPTWorkbookAppearances(null)).toThrow(TypeError);
    });

    it('finds every lesson for a workbook question without mixing levels or editions', () => {
        const hits = client.getJLPTWorkbookMatches(2018, 'N3', 17);
        expect(hits.map(hit => hit.ruleID)).toEqual([
            'grammar.ja.source.takoboto.397', 'grammar.ja.teiru.aspect',
        ]);
        for (const hit of hits) {
            expect(client.getJLPTWorkbookAppearances(hit.ruleID)).toContainEqual(hit);
            expect(hit.questionPDF.url).toBe('https://www.jlpt.jp/samples/sample2018/pdf/N3G.pdf#page=7');
        }
        const section = client.getJLPTWorkbookMatches(2018, 'N3');
        expect(section.filter(hit => hit.questionID === 17)).toEqual(hits);
        expect(section.every(hit => hit.edition === 2018 && hit.level === 'N3')).toBe(true);
        hits[0].questionPDF.pdfPage = 99;
        expect(client.getJLPTWorkbookMatches(2018, 'N3', 17)[0].questionPDF.pdfPage).toBe(7);
        expect(client.getJLPTWorkbookMatches(2018, 'N5', 17).map(hit => hit.ruleID))
            .toEqual(['grammar.ja.source.takoboto.766']);
        expect(client.getJLPTWorkbookMatches(2012, 'N5', 17).map(hit => hit.ruleID))
            .toEqual(['grammar.ja.source.takoboto.626']);
        expect(client.getJLPTWorkbookMatches(2012, 'N1', 17)).toEqual([]);
        expect(client.getJLPTWorkbookMatches(2099, 'N3')).toEqual([]);
        for (const args of [['2018', 'N3'], [2018, 'N6'], [2018, 'N1 OR 1=1'], [2012, 'N2', 0],
            [2018, ['N3']], [2018, 'N3', null], [2018, 'N3', 1.5], [2018, 'N4', '1']]) {
            expect(() => client.getJLPTWorkbookMatches(...args)).toThrow(RangeError);
            expect(() => client.getJLPTWorkbookQuestions(...args)).toThrow(RangeError);
        }
    });

    it('keeps reviewed matches usable in snapshots predating the question index', async () => {
        const matches = client.getJLPTWorkbookMatches(2018, 'N3', 17);
        const bytes = execFileSync('python3', ['-c', `
import json, sqlite3, sys
db = sqlite3.connect(':memory:')
db.executescript('''
CREATE TABLE grammar(targetLanguage, headword, variant, data);
CREATE TABLE grammar_jlpt_workbooks(edition, level, questionID, ruleID, data);
''')
for row in json.load(sys.stdin):
    db.execute('INSERT INTO grammar_jlpt_workbooks VALUES (?, ?, ?, ?, ?)',
               (row['edition'], row['level'], row['questionID'], row['ruleID'], json.dumps(row)))
sys.stdout.buffer.write(db.serialize())
`], { input: JSON.stringify(matches) });
        const legacy = await ManabiGrammarDbClient.fromUint8Array(bytes);
        try {
            expect(legacy.getJLPTWorkbookQuestions(2018, 'N3')).toEqual([]);
            expect(legacy.getJLPTWorkbookMatches(2018, 'N3', 17)).toEqual(matches);
        } finally {
            legacy.close();
        }
    });

    it('indexes every workbook question once and keeps unlinked locations distinct from matches', () => {
        const all = [];
        for (const edition of [2012, 2018]) {
            for (const level of ['N1', 'N2', 'N3', 'N4', 'N5']) {
                const questions = client.getJLPTWorkbookQuestions(edition, level);
                const matches = client.getJLPTWorkbookMatches(edition, level);
                for (const [i, q] of questions.entries()) {
                    expect(q.questionID).toBe(questions[0].questionID + i);
                    const hits = matches.filter(hit => hit.questionID === q.questionID);
                    expect(q.ruleIDs).toEqual(hits.map(hit => hit.ruleID));
                    expect(q).not.toHaveProperty('correctOption');
                    for (const hit of hits) {
                        expect(q.questionPDF).toEqual(hit.questionPDF);
                        expect(q.answerKeyPDF).toEqual(hit.answerKeyPDF);
                        expect(q.questionType).toBe(hit.questionType);
                        expect(q.mondai).toBe(hit.mondai);
                    }
                    if (q.questionType === 'textGrammar') {
                        expect(q.passagePDF.pdfPage).toBe(q.questionPDF.pdfPage - 1);
                        expect(q.passagePDF.sha256).toBe(q.questionPDF.sha256);
                    } else expect(q.passagePDF).toBeUndefined();
                }
                all.push(...questions);
            }
        }
        expect(all).toHaveLength(232);
        expect(all.filter(q => q.questionType === 'textGrammar')).toHaveLength(50);
        expect(all.some(q => q.ruleIDs.length === 0)).toBe(true);
        const [passage] = client.getJLPTWorkbookQuestions(2018, 'N4', 23);
        expect(passage.passagePDF.url).toBe('https://www.jlpt.jp/samples/sample2018/pdf/N4G.pdf#page=8');
        expect(passage.ruleIDs).toContain('grammar.ja.source.takoboto.846');
        const [shared] = client.getJLPTWorkbookQuestions(2018, 'N3', 17);
        expect(shared.ruleIDs).toHaveLength(2);
        shared.ruleIDs.length = 0;
        expect(client.getJLPTWorkbookQuestions(2018, 'N3', 17)[0].ruleIDs).toHaveLength(2);
        expect(client.getJLPTWorkbookQuestions(2012, 'N1', 17)).toEqual([]);
        expect(client.getJLPTWorkbookQuestions(2099, 'N3')).toEqual([]);
    });

    it('keeps a useful guide without treating conflicting publisher labels as a rating', () => {
        const cause = 'grammar.ja.source.takoboto.1216';
        const host = 'nihongokyoshi-net.com';
        expect(client.getGuides(cause).some(g => new URL(g.url).hostname === host)).toBe(true);
        const levels = client.getJLPTLevels(cause);
        expect(levels.some(x => x.source.id === host)).toBe(false);
        expect(levels.find(x => x.source.id === 'bunpro.jp').sourceURL).toMatch(/-because$/);
        expect(client.getJLPTLevel(cause)).toMatchObject({ kind: 'archive', sourceJLPTLevel: 5 });
    });

    it('preserves the cited sense for two ratings on the same publisher’s site', () => {
        const key = 'grammar.ja.source.takoboto.413';
        const levels = client.getJLPTLevels(key);
        expect(levels.filter(x => x.source.id === 'www.edewakaru.com')
            .map(x => [x.guideName, x.sourceJLPTLevel])).toEqual([
            ['絵でわかる日本語「〜ところだ（た形＋ところだ）」', 4],
            ['絵でわかる日本語「〜たところ〜た」', 3],
        ]);
        expect(client.getJLPTLevel(key)).toMatchObject({ kind: 'archive', sourceJLPTLevel: 2 });
    });

    it('distinguishes archive ratings, reviewed guide ratings and unclassified lessons', () => {
        const id = 'grammar.ja.source.takoboto.1538';
        const archive = client.getJLPTLevel(id);
        expect(archive).toMatchObject({ kind: 'archive', ruleID: id, referenceID: 'takoboto:1538',
            ruleVersion: client.getByRuleID(id).data.ruleVersion, sourceJLPTLevel: 5, credits: 'Parul',
            sourceURL: 'https://takoboto.jp/bunpo/1538/', source: { id: 'takoboto', licenseID: 'CC-BY-SA-2.0' } });
        archive.source.attribution = 'Changed';
        expect(client.getJLPTLevel(id).source.attribution).not.toBe('Changed');
        const key = 'grammar.ja.nakerebanaranai.obligation';
        const levels = client.getJLPTLevels(key);
        expect(levels.map(x => [x.kind, x.source.id, x.sourceJLPTLevel])).toEqual([
            ['guide', 'nihongokyoshi-net.com', 5], ['guide', 'bunpro.jp', 4],
        ]);
        expect(levels.every(x => client.getGuides(key).some(g => g.url === x.sourceURL))).toBe(true);
        expect(client.getJLPTLevel(key)).toEqual(levels[0]);
        const suffix = client.getJLPTLevels('grammar.ja.rerurareru.suffix');
        expect(suffix.map(x => x.sourceJLPTLevel)).toEqual([4, 4, 3, 3]);
        expect(suffix[0].guideName).toContain('受身');
        expect(suffix[2].guideName).toContain('自発');
        expect(client.getJLPTLevel('grammar.ja.source.takoboto.1677')).toBeNull();
        expect(client.getJLPTLevels("grammar.ja.sample' OR 1=1 --")).toEqual([]);
        expect(() => client.getJLPTLevel(42)).toThrow(TypeError);
    });

    it('keeps the archive rating first when a linked guide disagrees', () => {
        const key = 'grammar.ja.source.takoboto.1790';
        const ratings = client.getJLPTLevels(key);
        expect(ratings.map(x => [x.kind, x.source.id, x.sourceJLPTLevel])).toEqual([
            ['archive', 'takoboto', 1], ['guide', 'www.edewakaru.com', 1], ['guide', 'mainichi-nonbiri.com', 2],
        ]);
        expect(client.getJLPTLevel(key)).toEqual(ratings[0]);
    });

    it('retains each publisher’s rating, entry ID and request form', () => {
        const now = 'grammar.ja.source.takoboto.1585';
        const ratings = client.getJLPTLevels(now);
        expect(ratings.map(x => [x.source.id, x.sourceJLPTLevel, x.jmdictId])).toEqual([
            ['meshclass.com', 3, undefined], ['openjlpt.com', 4, 1288910],
        ]);
        expect(client.getJLPTLevel(now)).toEqual(ratings[0]);
        const requests = client.getJLPTLevels('grammar.ja.source.takoboto.1720');
        expect(requests.map(x => [x.guideName, x.sourceJLPTLevel])).toEqual([
            ['Mazii「Vて＋くださいませんか」', 4],
            ['Enuncia「〜てくださいませんか」', 5],
            ['Mazii「Nをくださいませんか」', 5],
        ]);
    });

    it('returns ordered guide rows and resolves entries by external reference ID', () => {
        for (const id of ['grammar.ja.source.takoboto.1345', 'grammar.ja.source.takoboto.1598']) {
            const guides = client.getGuides(id);
            expect(guides.some(g => g.exampleLink)).toBe(true);
            expect(guides).toEqual(client.getGuides(id, 'en'));
            expect(guides.map(g => g.exampleLink)).toEqual(
                client.getByRuleID(id).data.info.en.Guides.map(g => Boolean(g.exampleLink)));
        }
        const gaGuides = client.getGuides('grammar.ja.ga.subject', 'en');
        expect(gaGuides.length).toBeGreaterThan(0);
        expect(gaGuides[0]).toMatchObject({
            contentLocale: 'en',
            guideIndex: 0,
            recommended: true,
        });
        expect(gaGuides.map(g => g.guideIndex)).toEqual(gaGuides.map((_, i) => i));
        expect(client.getGuides('grammar.ja.ga.subject')).toEqual(gaGuides);
        expect(client.getGuides('grammar.ja.ga.subject', 'ja')).toEqual([]);
        expect(client.getGuides('grammar.ja.missing')).toEqual([]);
        expect(() => client.getGuides(null)).toThrow(TypeError);
        expect(() => client.getGuides('grammar.ja.ga.subject', 42)).toThrow(TypeError);

        const byTakoboto = client.getByReferenceID('takoboto:754');
        expect(byTakoboto.map(row => row.data.ruleID)).toEqual(['grammar.ja.ga.subject']);
        const byWiktionary = client.getByReferenceID('wiktionary:ja-reru-passive');
        expect(byWiktionary.map(row => row.data.ruleID)).toEqual(['grammar.ja.rerurareru.suffix']);
        expect(client.getByReferenceID('takoboto:99999999')).toEqual([]);
        expect(() => client.getByReferenceID(123)).toThrow(TypeError);
    });
});
