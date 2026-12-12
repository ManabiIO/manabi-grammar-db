import { expect, it } from 'vitest';
import { fileURLToPath } from 'node:url';
import { ManabiGrammarDbClient } from '../dist/index.js';

it('keeps Stack Exchange attribution and revision links with the answer', async () => {
    const client = await ManabiGrammarDbClient.fromFile(fileURLToPath(new URL('../../dist/manabi-grammar.sqlite', import.meta.url)));
    try {
        const ruleID = 'grammar.ja.tomirareru.assessment';
        const source = {
            id: 'jlse', licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
            attribution: 'fixture', modifications: 'fixture',
        };
        const entry = {
            ruleID, ruleVersion: client.getByRuleID(ruleID).data.ruleVersion, referenceID: 'jlse:103714.2',
            answerID: 103714, revisionNumber: 2, authorID: 5010, author: 'naruto',
            excerpt: 'fixture', bodySHA256: 'a'.repeat(64), selector: 'firstParagraph',
            targetLanguage: 'ja', contentLanguage: 'en', sourceURL: 'https://japanese.stackexchange.com/a/103714',
            authorURL: 'https://japanese.stackexchange.com/users/5010',
            revisionURL: 'https://japanese.stackexchange.com/revisions/103714/2',
        };
        const lookup = changes => client.getStackExchangeAnswers(ruleID, { schemaVersion: 1, source, entries: [entry], ...changes });
        expect(lookup({})).toEqual([{ source, entry }]);
        for (const change of [{ entries: [] }, { entries: [entry, entry] }, { source: { ...source, licenseID: '' } },
            ...[{ revisionNumber: 3 }, { author: '' }, { authorURL: '' }, { ruleVersion: 0 }, { sourceURL: 'x' }]
                .map(fields => ({ entries: [{ ...entry, ...fields }] }))]) {
            expect(() => lookup(change)).toThrow(/Stack Exchange/);
        }
    } finally { client.close(); }
});
