import { expect, it } from 'vitest';
import { fileURLToPath } from 'node:url';
import { ManabiGrammarDbClient } from '../dist/index.js';

it('resolves the nominal だけでなく sense with attribution and rejects stale or duplicate records', async () => {
    const client = await ManabiGrammarDbClient.fromFile(fileURLToPath(new URL('../../dist/manabi-grammar.sqlite', import.meta.url)));
    try {
        const ruleID = 'grammar.ja.dakedenaku.nominal-addition';
        const row = client.getByRuleID(ruleID);
        const source = {
            id: 'ninjal', licenseID: 'CC-BY-4.0', licenseURL: 'https://creativecommons.org/licenses/by/4.0/',
            sourceURL: 'https://doi.org/10.15084/0002000610', attribution: 'test', modifications: 'test',
            attributionURL: 'https://repository.ninjal.ac.jp/record/2000610/files/readme.txt',
            archiveSHA256: '21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9',
        };
        const entry = {
            referenceID: 'ninjal:4cadc77330e57f8e.1', member: '〜だけでなく.xml', sense: 1,
            memberSHA256: '4cadc77330e57f8e1e55beee652526685d0e801557e542871d300674e0d5ed5e',
            bindings: [{ ruleID, ruleVersion: row.data.ruleVersion }], usage: 'fixture', contentLanguage: 'ja',
        };
        const lookup = changes => client.getNinjalSenses(ruleID, { schemaVersion: 1, source, entries: [entry], ...changes });
        expect(lookup({})).toEqual([{ source, entry, binding: entry.bindings[0] }]);
        for (const changes of [{ source: { ...source, attribution: '' } }, { entries: [] }, { entries: [entry, entry] },
            { entries: [{ ...entry, sense: 2 }] }, { entries: [{ ...entry, bindings: [{ ruleID, ruleVersion: 0 }] }] }]) {
            expect(() => lookup(changes)).toThrow(/NINJAL/);
        }
    } finally { client.close(); }
});
