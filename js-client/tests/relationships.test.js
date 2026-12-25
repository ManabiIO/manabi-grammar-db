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
            attributionURL: 'https://github.com/aehlke/takoboto-grammar-db/releases/download/v0.6.0/ATTRIBUTION.md',
            archive: {
                tag: 'v0.6.0', commit: 'b0e874fc6a8fb0e662d158da39ad639de684f215',
                sha256: '9a99c418147a88d42f2e45b2ae2a6a2677f66476d26e8babd3597934e8be1190',
                url: 'https://github.com/aehlke/takoboto-grammar-db/releases/download/v0.6.0/grammar.sqlite',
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
        expect(hit).not.toHaveProperty('commentLinks');
        const mention = {
            commentPosition: 3, position: 2, targetBinding: binding, targetLabel: 'two words',
            targetPageURL: 'http://jgram.org/pages/viewOne.php?tagE=two+words', credits: 'contributor',
        };
        const discussion = { ...capture, label: 'group', relationships: [], noteLinks: [],
            commentLinks: [mention, { ...mention, position: 3, targetBinding: null }] };
        const read = () => client.getJGramHistory(ruleID, { ...catalog, captures: [discussion] });
        expect(read()).toEqual([{ source, capture: discussion, direct: false,
            relationships: [], noteLinks: [], commentLinks: [mention] }]);
        const prepare = () => ManabiGrammarDbClient.prepareCatalog({ ...catalog, captures: [discussion] });
        expect(client.getJGramHistory(ruleID, prepare())).toEqual(read());
        for (const value of [null, {}, [{ ...mention, credits: '' }], [{ ...mention, targetLabel: 'other' }],
            [{ ...mention, commentPosition: -1 }], [{ ...mention, targetPageURL: 'https://example.org' }]]) {
            discussion.commentLinks = value;
            expect(prepare).toThrow(/discussion reference/);
            expect(read).toThrow(/discussion reference/);
        }
        discussion.commentLinks = [{ ...mention, targetBinding: { ...binding, ruleVersion: 0 } }];
        expect(() => client.getJGramHistory(ruleID, prepare())).toThrow(/Stale/);
        expect(read).toThrow(/Stale/);
        expect(hit.source).toEqual(source);
        expect(client.getJGramHistory('missing', catalog)).toEqual([]);
        const dated = {
            ...capture, sourceURL: capture.sourceURL + '&date=2015-2-24',
            archiveURL: capture.archiveURL + '&date=2015-2-24',
        };
        expect(client.getJGramHistory(ruleID, { ...catalog, captures: [dated] })).toHaveLength(1);
        dated.sourceURL += '&other=1';
        dated.archiveURL += '&other=1';
        expect(() => client.getJGramHistory(ruleID, { ...catalog, captures: [dated] })).toThrow(/Invalid/);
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

    it('returns incoming directed origins using the target index', () => {
        const outgoing = client.getRelatedEntries('grammar.ja.source.takoboto.1309');
        const targetRuleID = outgoing.targets[0].ruleID;
        const incoming = client.getIncomingRelatedEntries(targetRuleID);
        expect(incoming.target).toMatchObject({
            referenceID: outgoing.targets[0].referenceID,
            ruleID: targetRuleID,
            ruleVersion: outgoing.targets[0].ruleVersion,
            sourceURL: outgoing.targets[0].sourceURL,
        });
        expect(incoming.source).toEqual(outgoing.source);
        const matchingOrigin = incoming.origins.find((origin) => origin.ruleID === 'grammar.ja.source.takoboto.1309');
        expect(matchingOrigin).toEqual({
            referenceID: 'takoboto:1309',
            ruleID: 'grammar.ja.source.takoboto.1309',
            ruleVersion: outgoing.origin.ruleVersion,
            positions: outgoing.targets[0].positions,
        });
        expect(client.getIncomingRelatedEntries('grammar.ja.missing')).toEqual([]);
        expect(() => client.getIncomingRelatedEntries(null)).toThrow('ruleID must be a string');
    });
});
