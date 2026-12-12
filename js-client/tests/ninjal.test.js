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
        const other = (id, category) => ({
            ...entry, title: '～乙', member: '〜乙.xml', category, bindings: [],
            referenceID: 'ninjal:' + id.repeat(16) + '.1', memberSHA256: id.repeat(64),
            relationships: [{ label: '～甲', kind: 'similar', position: 0 }],
        });
        const b = other('b', 'x'), c = other('c', 'y');
        const link = { kind: 'similar', position: 0, label: '〜乙', targetReferenceID: b.referenceID,
            candidateReferenceIDs: [b.referenceID, c.referenceID], resolution: 'reciprocal-category' };
        const compare = (overrides, target = b) => client.getNinjalComparisons(ruleID, {
            schemaVersion: 1, source, entries: [
                { ...entry, title: '～甲', category: 'x', relationships: [{ ...link, ...overrides }] }, target, c,
            ],
        });
        const [result] = compare({});
        expect(result.target).toBe(b);
        expect(result.source).toBe(source);
        expect(result.candidates).toEqual([b, c]);
        expect(() => compare({ targetReferenceID: c.referenceID })).toThrow(/NINJAL/);
        expect(() => compare({ candidateReferenceIDs: [b.referenceID] })).toThrow(/NINJAL/);
        const oneWay = { ...b, relationships: [] };
        expect(() => compare({}, oneWay)).toThrow(/NINJAL/);
        expect(compare({ resolution: 'ambiguous', targetReferenceID: null }, oneWay)[0].target).toBeNull();
        expect(compare({ label: '〜丁', resolution: 'unmatched', targetReferenceID: null,
            candidateReferenceIDs: [] })[0].candidates).toEqual([]);
    } finally { client.close(); }
});

it('validates the reviewed がたい comparison against its exact source position and sense', async () => {
    const client = await ManabiGrammarDbClient.fromFile(fileURLToPath(new URL('../../dist/manabi-grammar.sqlite', import.meta.url)));
    try {
        const ruleID = 'grammar.ja.source.takoboto.668';
        const { ruleVersion } = client.getByRuleID(ruleID).data;
        const source = {
            id: 'ninjal', licenseID: 'CC-BY-4.0', licenseURL: 'https://creativecommons.org/licenses/by/4.0/',
            sourceURL: 'https://doi.org/10.15084/0002000610', attribution: 'test', modifications: 'test',
            attributionURL: 'https://repository.ninjal.ac.jp/record/2000610/files/readme.txt',
            archiveSHA256: '21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9',
        };
        const sense = (title, memberSHA256, n) => ({
            title, memberSHA256, sense: n, member: title + '.xml', usage: 'fixture', contentLanguage: 'ja',
            referenceID: 'ninjal:' + memberSHA256.slice(0, 16) + '.' + n, relationships: [], bindings: [],
        });
        const a = sense('〜がたい', '182b857fe706d868588e0361fd8120c680b12a7f149d21c74e6dea40cf135683', 1);
        a.bindings.push({ ruleID, ruleVersion });
        const [b, c] = [1, 2].map(n =>
            sense('〜にくい', '997557b1dea2d7e653ee6a7880ca20a3460bec2b289b80a6a5b4c224bfd4fcbc', n));
        const compare = overrides => {
            a.relationships = [{ kind: 'similar', position: 0, label: '～にくい',
                candidateReferenceIDs: [b.referenceID, c.referenceID], targetReferenceID: b.referenceID,
                resolution: 'reviewed-sense', reviewedAt: '2026-12-12', ...overrides }];
            return client.getNinjalComparisons(ruleID, { schemaVersion: 1, source, entries: [a, b, c] });
        };
        expect(compare({})[0].target).toBe(b);
        for (const changes of [{ targetReferenceID: c.referenceID }, { position: 1 }, { kind: 'contrasting' },
            { reviewedAt: '2026-12-11' }, { candidateReferenceIDs: [b.referenceID] }]) {
            expect(() => compare(changes)).toThrow(/NINJAL/);
        }
        expect(compare({ resolution: 'ambiguous', targetReferenceID: null, reviewedAt: undefined })[0].target).toBeNull();
    } finally { client.close(); }
});

it('keeps every destination of a reviewed NINJAL group and verifies label, order and membership', async () => {
    const { indexNinjalComparisons } = await import('../src/ninjal.js');
    const sense = (title, prefix) => ({
        title, member: title + '.xml', memberSHA256: prefix.padEnd(64, '0'), sense: 1,
        referenceID: 'ninjal:' + prefix + '.1', contentLanguage: 'ja', usage: 'fixture', relationships: [],
    });
    const a = sense('～すぎる', 'e65f64ae519d8230');
    const b = sense('～なすぎる', 'a07fabaf6332ce90'), c = sense('～なさすぎる', '433d914f888a002e');
    const ids = [b.referenceID, c.referenceID];
    const link = { label: '〜なすぎる・〜なさすぎる', kind: 'contrasting', position: 0, targetReferenceID: null,
        candidateReferenceIDs: ids, targetReferenceIDs: ids, resolution: 'reviewed-group',
        reviewedAt: '2026-12-12', reviewedVia: 'group' };
    const resolve = indexNinjalComparisons([a, c, b]);
    expect(resolve(a, link).targets).toEqual([b, c]);
    expect(resolve(a, link).target).toBeNull();
    for (const fields of [{ label: '〜なすぎる' }, { targetReferenceID: c.referenceID }, { position: 1 },
        { targetReferenceIDs: ids.toReversed() }, { targetReferenceIDs: [b.referenceID] },
        { reviewedVia: 'title' }, { reviewedAt: '2026-12-11' }]) {
        expect(() => resolve(a, { ...link, ...fields })).toThrow(/NINJAL/);
    }
    expect(() => indexNinjalComparisons([a, b])(a, link)).toThrow(/NINJAL/);
    const legacy = { kind: link.kind, position: 0, label: link.label, resolution: 'unmatched',
        targetReferenceID: null, candidateReferenceIDs: [] };
    expect(resolve(a, legacy).targets).toEqual([]);
    expect(() => resolve(a, { ...legacy, targetReferenceIDs: ids })).toThrow(/NINJAL/);
});
