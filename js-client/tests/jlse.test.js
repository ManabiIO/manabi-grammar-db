import { expect, it } from 'vitest';
import { fileURLToPath } from 'node:url';
import { ManabiGrammarDbClient, lookupLessonSources } from '../dist/index.js';

it('keeps Stack Exchange attribution and revision links with the answer', async () => {
    const client = await ManabiGrammarDbClient.fromFile(fileURLToPath(new URL('../../dist/manabi-grammar.sqlite', import.meta.url)));
    try {
        const ruleID = 'grammar.ja.tomirareru.assessment';
        const source = {
            id: 'jlse', licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
            attribution: 'fixture', modifications: 'fixture',
        };
        const entry = {
            sourceID: 'jlse', revisionGUID: '12345678-ABCD-ABCD-ABCD-123456789ABC', reviewedAt: '2026-12-25',
            ruleID, ruleVersion: client.getByRuleID(ruleID).data.ruleVersion, referenceID: 'jlse:103714.2',
            answerID: 103714, revisionNumber: 2, authorID: 5010, author: 'naruto',
            excerpt: 'fixture', bodySHA256: 'a'.repeat(64), selector: 'firstParagraph',
            targetLanguage: 'ja', contentLanguage: 'en', sourceURL: 'https://japanese.stackexchange.com/a/103714',
            authorURL: 'https://japanese.stackexchange.com/users/5010',
            revisionURL: 'https://japanese.stackexchange.com/revisions/103714/2',
        };
        const lookup = changes => client.getStackExchangeAnswers(ruleID, { schemaVersion: 1, source, entries: [entry], ...changes });
        expect(lookup({})).toEqual([{ source, entry }]);
        const selector = { skip: ['h3', 'p'], take: ['p', 'ol'] };
        const excerpt = { ...entry, selector };
        expect(lookup({ entries: [excerpt] })[0].entry.selector).toEqual(selector);
        const row = client.getByRuleID(ruleID);
        const binding = { ruleVersion: entry.ruleVersion, readerLanguage: 'en', references: [entry.referenceID] };
        const lesson = { ...row, data: { ...row.data, referenceBindings: [binding] } };
        const portable = e => lookupLessonSources({
            schemaVersion: 1, registrySHA256: 'a'.repeat(64), sources: { jlse: source },
            lessons: { [ruleID]: binding }, entries: { [entry.referenceID]: e },
        }, lesson, 'a'.repeat(64));
        const pattern = { ...excerpt, selector: { skip: [], take: ['p', 'pattern'] } };
        expect(portable(pattern)[0].entry).toEqual(pattern);
        expect(portable(excerpt)).toEqual([{ source, entry: excerpt }]);
        const passage = { path: { skip: ['p', 'quote'], take: ['p'] }, excerptSHA256: 'b'.repeat(64) };
        for (const selector of ['firstSentence', passage, { ...passage, path: { skip: [], take: ['secondItem'] } }, { skip: [], take: ['p', 'linkedList'] },
            { skip: ['p'], take: ['p', 'ul', 'p', 'ul'] }]) {
            const selected = { ...excerpt, selector };
            expect(lookup({ entries: [selected] })[0].entry).toEqual(selected);
            expect(portable(selected)[0].entry).toEqual(selected);
        }
        for (const invalid of [null, 'secondParagraph', { skip: [], take: [] }, { skip: ['ul'], take: ['p'] },
            { skip: ['linkedList'], take: ['p'] }, { skip: [], take: ['p', 'ul', 'p', 'ol'] },
            { skip: [], take: ['firstSentence'] }, { ...passage, extra: 1 }, { path: passage.path },
            { ...passage, excerptSHA256: 'f'.repeat(63) }, { ...passage, excerptSHA256: [passage.excerptSHA256] },
            { ...passage, path: { ...passage.path, extra: 1 } }, { ...passage, path: { skip: [], take: ['quote'] } },
            { ...passage, path: { skip: [], take: ['illustration'] } }, { ...passage, path: null },
            { ...passage, path: { skip: ['p', 'quote'], take: [null] } },
            { ...selector, take: ['blockquote'] }, { ...selector, take: ['p', 'p', 'p', 'p'] },
            { ...selector, extra: 'p' }]) {
            const bad = { ...excerpt, selector: invalid };
            expect(() => lookup({ entries: [bad] })).toThrow(/Stack Exchange/);
            expect(() => portable(bad)).toThrow(/Incomplete lesson/);
        }
        expect(() => portable({ ...excerpt, authorURL: 'https://example.org' })).toThrow(/Incomplete lesson/);
        for (const change of [{ sourceID: 'other' }, { revisionGUID: undefined }, { revisionGUID: 'bad' },
            { reviewedAt: '2026-02-30' }, { reviewedAt: null }, { bodySHA256: [entry.bodySHA256] }]) {
            const bad = { ...excerpt, ...change };
            expect(() => lookup({ entries: [bad] })).toThrow(/Stack Exchange/);
            expect(() => portable(bad)).toThrow();
        }
        for (const change of [{ entries: [] }, { entries: [entry, entry] }, { source: { ...source, licenseID: '' } },
            ...[{ revisionNumber: 3 }, { author: '' }, { authorURL: '' }, { ruleVersion: 0 }, { sourceURL: 'x' }]
                .map(fields => ({ entries: [{ ...entry, ...fields }] }))]) {
            expect(() => lookup(change)).toThrow(/Stack Exchange/);
        }
    } finally { client.close(); }
});
