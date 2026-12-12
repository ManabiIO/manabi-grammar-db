import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { ManabiGrammarDbClient } from '../dist/index.js';

const directory = dirname(fileURLToPath(import.meta.url));
const databasePath = join(directory, '..', '..', 'dist', 'manabi-grammar.sqlite');

describe('directed JGram relationship graph', () => {
    let client;

    beforeAll(async () => {
        client = await ManabiGrammarDbClient.fromFile(databasePath);
    });

    afterAll(() => client?.close());

    it('returns distinct targets with original positions and pinned source attribution', () => {
        const graph = client.getRelatedEntries('grammar.ja.source.takoboto.1309');
        expect(graph.origin).toEqual({
            referenceID: 'takoboto:1309', ruleID: 'grammar.ja.source.takoboto.1309', ruleVersion: 17,
        });
        expect(graph.targets).toHaveLength(9);
        expect(graph.targets.map((target) => target.referenceID)).toEqual([
            'takoboto:260', 'takoboto:543', 'takoboto:1303', 'takoboto:816', 'takoboto:1526',
            'takoboto:985', 'takoboto:413', 'takoboto:1371', 'takoboto:1617',
        ]);
        expect(graph.targets.map((target) => target.positions)).toEqual([
            [0], [1], [2], [3], [4], [5], [6], [7], [8],
        ]);
        expect(graph.targets[0]).toMatchObject({
            ruleID: 'grammar.ja.source.takoboto.260', ruleVersion: 4,
            sourceURL: 'https://takoboto.jp/bunpo/260/',
        });
        expect(graph.source).toMatchObject({
            id: 'takoboto', name: 'JGram via Takoboto',
            licenseID: 'CC-BY-SA-2.0',
            licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/',
            attributionURL: 'https://github.com/aehlke/takoboto-grammar-db/releases/download/v0.2.0/ATTRIBUTION.md',
            archive: {
                tag: 'v0.2.0', commit: '6b501ecbd270bd7a13835d4b2cbf622cbdea0389',
                sha256: '658ea0f8d47e835d2772fd11e454bd386bf3974ea363beede8dbf0d597d12342',
                url: 'https://github.com/aehlke/takoboto-grammar-db/releases/download/v0.2.0/grammar.sqlite',
            },
        });
        expect(graph.source.attribution).toContain('JGram');
    });

    it('keeps incoming historical references distinct from current graph edges', () => {
        const ruleID = 'grammar.ja.source.takoboto.1309';
        const graph = client.getRelatedEntries(ruleID);
        const binding = { ...graph.origin, entryID: 1309 };
        const source = {
            ...graph.source, id: 'jgram-wayback', modifications: 'Fixture projection',
            release: { assets: { 'grammar.sqlite': graph.source.archive.sha256 } },
        };
        const capture = {
            captureKey: 'a'.repeat(64), archiveTimestamp: '20200101123456',
            sourceURL: 'http://jgram.org/pages/viewOne.php?tagE=group',
            archiveURL: 'https://web.archive.org/web/20200101123456id_/http://jgram.org/pages/viewOne.php?tagE=group',
            currentBinding: null, notes: [{ text: 'A', credits: 'B' }],
            relationships: [{ targetBinding: binding, position: 1 }, { targetBinding: null, position: 2 }],
            noteLinks: [0, 1].map(position => ({ notePosition: 3, position, targetBinding: binding })),
        };
        const catalog = { schemaVersion: 1, source, captures: [capture] };
        const [hit] = client.getJGramHistory(ruleID, catalog);
        expect(hit.direct).toBe(false);
        expect(hit.relationships).toEqual([capture.relationships[0]]);
        expect(hit.noteLinks).toHaveLength(2);
        expect(hit.source).toEqual(source);
        expect(client.getJGramHistory('missing', catalog)).toEqual([]);
        capture.currentBinding = binding;
        capture.sourceEntryID = 1309;
        expect(client.getJGramHistory(ruleID, catalog)[0].direct).toBe(true);
        expect(() => client.getJGramHistory(ruleID, { ...catalog, captures: [capture, capture] })).toThrow(/duplicate/);
        binding.ruleVersion++;
        expect(() => client.getJGramHistory(ruleID, catalog)).toThrow(/Stale/);
        source.release.assets['grammar.sqlite'] = '0'.repeat(64);
        expect(() => client.getJGramHistory(ruleID, catalog)).toThrow(/archive mismatch/);
    });

    it('returns no targets for missing rules and rejects nonstring identities', () => {
        expect(client.getRelatedEntries('grammar.ja.missing')).toEqual([]);
        expect(() => client.getRelatedEntries(null)).toThrow('ruleID must be a string');
    });
});
