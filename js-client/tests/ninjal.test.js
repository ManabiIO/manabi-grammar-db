import { expect, it } from 'vitest';
import { fileURLToPath } from 'node:url';
import { indexNinjalComparisons } from '../src/ninjal.js';
import { ManabiGrammarDbClient } from '../dist/index.js';

it('resolves both nominal だけでなく and だけではなく senses in registry order with attribution and rejects stale or duplicate records', async () => {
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
        const expanded = {
            ...entry, referenceID: 'ninjal:5664897549bdaae1.1', member: '〜だけではなく.xml',
            memberSHA256: '5664897549bdaae16f4e9204af5f399c938171ba0edf006cacb4ffd749dbae2c',
        };
        const lookup = changes => client.getNinjalSenses(ruleID, {
            schemaVersion: 1, source, entries: [expanded, entry], ...changes,
        });
        expect(lookup({})).toEqual([entry, expanded].map(e => ({ source, entry: e, binding: e.bindings[0] })));
        expect(() => lookup({ entries: [entry] })).toThrow(/Incomplete NINJAL/);
        for (const changes of [{ source: { ...source, attribution: '' } }, { entries: [] }, { entries: [entry, expanded, entry] },
            { entries: [expanded, { ...entry, sense: 2 }] },
            { entries: [expanded, { ...entry, bindings: [{ ruleID, ruleVersion: 0 }] }] }]) {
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
                { ...entry, title: '～甲', category: 'x', relationships: [{ ...link, ...overrides }] },
                { ...expanded, title: '～だけではなく', relationships: [] }, target, c,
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

const sense = (title, prefix) => ({
    title, member: title + '.xml', memberSHA256: prefix.padEnd(64, '0'), sense: 1,
    referenceID: 'ninjal:' + prefix + '.1', contentLanguage: 'ja', usage: 'fixture', relationships: [],
});

it('keeps every destination of a reviewed NINJAL group and verifies label, order and membership', () => {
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

it('requires all three independent reverse links for the reviewed ておく senses', () => {
    const origin = sense('～ないでおく', 'f0ac15340e9004ef');
    const back = { kind: 'contrasting', label: origin.title, resolution: 'unique-label',
        targetReferenceID: origin.referenceID };
    const targets = [1, 2, 3].map(n => ({ ...sense('～ておく', 'bf9a62a489e2f8dc'),
        sense: n, referenceID: 'ninjal:bf9a62a489e2f8dc.' + n, relationships: [{ ...back }] }));
    const ids = targets.map(t => t.referenceID);
    const link = { label: '～ておく', kind: 'contrasting', position: 0, targetReferenceID: null,
        candidateReferenceIDs: ids, targetReferenceIDs: ids, resolution: 'reviewed-group',
        reviewedAt: '2026-12-12', reviewedVia: 'reciprocalSenses' };
    const resolve = indexNinjalComparisons([origin, ...targets]);
    expect(resolve(origin, link).targets).toEqual(targets);
    expect(() => resolve(origin, { ...link, targetReferenceIDs: ids.toReversed() })).toThrow(/NINJAL/);
    targets[2].relationships[0].kind = 'similar';
    expect(() => resolve(origin, link)).toThrow(/NINJAL/);
    const older = { ...link, resolution: 'ambiguous' };
    for (const key of ['reviewedVia', 'reviewedAt', 'targetReferenceIDs']) delete older[key];
    expect(resolve(origin, older).targets).toEqual([]);
});

it('requires the usage note and both conditional categories for the たって comparison', () => {
    const origin = { ...sense('〜たって', '7b5dc5d39209b51b'), usageNotes: '事実でも仮定のことでも' };
    const first = { ...sense('～ても', 'ddfdad4e5e676d2b'), category: '条件｜逆接仮定' };
    const second = { ...first, sense: 2, referenceID: 'ninjal:ddfdad4e5e676d2b.2', category: '条件｜逆接確定' };
    const ids = [first.referenceID, second.referenceID];
    const link = { label: '〜ても', kind: 'similar', position: 0, targetReferenceID: null,
        candidateReferenceIDs: ids, targetReferenceIDs: ids, resolution: 'reviewed-group',
        reviewedAt: '2026-12-12', reviewedVia: 'usageSenses' };
    const resolve = indexNinjalComparisons([origin, first, second]);
    expect(resolve(origin, link).targets).toEqual([first, second]);
    expect(() => resolve({ ...origin, usageNotes: '' }, link)).toThrow(/NINJAL/);
    second.category = first.category;
    expect(() => resolve(origin, link)).toThrow(/NINJAL/);
});

it('checks the cited plain form and the category before following a polite counterpart', () => {
    const category = '根拠に基づく判断｜推量';
    const origin = { ...sense('〜かろう', '60a5f8c799991645'), category };
    const target = { ...sense('〜でしょう', '74223848083b06e6'), category, usage: '「～だろう」の丁寧な言い方です。' };
    const link = { label: '〜だろう', kind: 'similar', position: 0, targetReferenceID: target.referenceID,
        candidateReferenceIDs: [target.referenceID], resolution: 'reviewed-form',
        reviewedAt: '2026-12-12', reviewedVia: 'politeForm' };
    const resolve = indexNinjalComparisons([origin, target]);
    expect(resolve(origin, link).target).toBe(target);
    expect(() => resolve({ ...origin, category: 'other' }, link)).toThrow(/NINJAL/);
    target.usage = '「〜だろう」';
    expect(() => resolve(origin, link)).toThrow(/NINJAL/);
});

it('preserves the individual review date for the shorter ならともかく comparison', () => {
    const a = { ...sense('～ならいざしらず', '0f57d94dd181a259'), category: '関連｜保留・除外' };
    const back = { label: '〜ならいざしらず', kind: 'similar', targetReferenceID: a.referenceID, resolution: 'unique-label' };
    const b = { ...sense('〜ならともかくとして', 'df55c8913e3b7d3e'), category: a.category, relationships: [back] };
    const link = { label: '～ならともかく', kind: 'similar', position: 1, targetReferenceID: b.referenceID,
        candidateReferenceIDs: [b.referenceID], resolution: 'reviewed-form',
        reviewedAt: '2026-12-25', reviewedVia: 'reciprocalTitle' };
    const resolve = indexNinjalComparisons([a, b]);
    expect(resolve(a, link).target).toBe(b);
    expect(() => resolve(a, { ...link, reviewedAt: '2026-12-12' })).toThrow(/NINJAL/);
});

it('requires the figurative みたいだ sense and an independent reverse link to かのようだ', () => {
    const a = { ...sense('～かのようだ', 'e4813dd2db05904b'), category: 'たとえ｜比喩' };
    const back = { label: '〜かのようだ', kind: 'similar', targetReferenceID: a.referenceID, resolution: 'unique-label' };
    const b = { ...sense('～みたいだ', 'b878899f484acd22'), category: a.category, relationships: [back] };
    const c = { ...sense('～みたいだ', '92f8b6fb22a1f3a6'), category: '根拠に基づく判断｜推量' };
    const link = { label: '～みたい', kind: 'similar', position: 0, targetReferenceID: b.referenceID,
        candidateReferenceIDs: [b.referenceID], resolution: 'reviewed-form',
        reviewedAt: '2026-12-12', reviewedVia: 'reciprocalTitle' };
    const resolve = indexNinjalComparisons([a, b, c]);
    expect(resolve(a, link).target).toBe(b);
    expect(() => resolve(a, { ...link, targetReferenceID: c.referenceID })).toThrow(/NINJAL/);
    for (const changes of [{ category: c.category }, { relationships: [] }, { title: '～みたいです' },
        ...[{ kind: 'contrasting' }, { label: '～丁' }, { targetReferenceID: c.referenceID },
            { resolution: 'reviewed-form' }].map(fields => ({ relationships: [{ ...back, ...fields }] }))]) {
        expect(() => indexNinjalComparisons([a, { ...b, ...changes }, c])(a, link)).toThrow(/NINJAL/);
    }
    expect(resolve(a, { label: link.label, kind: link.kind, position: 0, targetReferenceID: null,
        candidateReferenceIDs: [], resolution: 'unmatched' }).targets).toEqual([]);
});

it('requires the published formation for a comparison missing an internal placeholder', () => {
    const a = sense('〜か〜ないかだ', '474a3ac26fce290a');
    const b = { ...sense('～か～ないかのうちに', '60d74d71e8170593'),
        formations: ['VるかVないかのうちに・VたかVないかのうちに'] };
    const link = { label: '～かないかのうちに', kind: 'similar', position: 0, targetReferenceID: b.referenceID,
        candidateReferenceIDs: [b.referenceID], resolution: 'reviewed-form',
        reviewedAt: '2026-12-12', reviewedVia: 'formation' };
    expect(indexNinjalComparisons([a, b])(a, link).target).toBe(b);
    for (const formations of [[], undefined, ['VるかVないかのうちに'], b.formations[0]]) {
        expect(() => indexNinjalComparisons([a, { ...b, formations }])(a, link)).toThrow(/NINJAL/);
    }
});
