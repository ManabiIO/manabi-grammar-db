import { it, expect } from 'vitest';
import { indexCitationGroups, indexNinjalCategories, indexReferenceGraph, lookupRelationshipGraph } from '../dist/index.js';

import wikiUsage from '../../references/wiktionary-usage-links.json' with { type: 'json' };
import wikiSeeAlso from '../../references/wiktionary-see-also.json' with { type: 'json' };
import glossReview from '../../references/jgram-gloss-mentions.json' with { type: 'json' };

function fixture() {
    const source = {
        id: 'ninjal', licenseID: 'CC-BY-4.0', licenseURL: 'https://creativecommons.org/licenses/by/4.0/',
        attribution: 'test', modifications: 'test', attributionURL: 'https://example.com/credits',
    };
    function rule(id, outgoing, incoming) {
        return { ruleVersion: 1, variant: 1, targetLanguage: 'ja', headword: id, outgoing, incoming,
            referenceIDs: id === 'a' ? ['ninjal:1'] : ['ninjal:2', 'ninjal:3'] };
    }
    function ref(id) {
        return { sourceID: source.id, bindings: id ? [{ ruleID: id, ruleVersion: 1 }] : [] };
    }
    const link = { sourceID: source.id, kind: 'similar', originReferenceID: 'ninjal:1', position: 0,
        targetReferenceIDs: ['ninjal:3', 'ninjal:2'] };
    return {
        schemaVersion: 1, sources: { ninjal: source },
        rules: { a: rule('a', ['group', 'again', 'ambiguous', 'self', 'unbound'], ['self']),
            b: rule('b', [], ['group', 'again']) },
        references: { 'ninjal:1': ref('a'), 'ninjal:2': ref('b'), 'ninjal:3': ref('b'), 'ninjal:4': ref() },
        positions: {
            group: link, again: { ...link, position: 1, targetReferenceIDs: ['ninjal:2'] },
            ambiguous: { ...link, kind: 'contrasting', targetReferenceIDs: [], candidateReferenceIDs: ['ninjal:2'] },
            self: { ...link, position: 2, targetReferenceIDs: ['ninjal:1'] },
            unbound: { ...link, position: 3, targetReferenceIDs: ['ninjal:4'] },
        },
    };
}

it('keeps publisher order, repeated positions, credits and unresolved labels in both directions', () => {
    const graph = fixture();
    const view = lookupRelationshipGraph(graph, 'a');
    expect(view.sources).toEqual(graph.sources);
    expect(view.positions).toEqual(graph.positions);
    expect(view.outgoing.neighbors.b.positions).toEqual(['group', 'again']);
    expect(view.outgoing.withoutNeighbor).toEqual(['ambiguous', 'self', 'unbound']);
    expect(view.incoming).toEqual({ neighbors: {}, withoutNeighbor: ['self'] });
    const reverse = lookupRelationshipGraph(graph, 'b', 'similar');
    expect(reverse.incoming.neighbors.a.positions).toEqual(['group', 'again']);
    const uncertain = lookupRelationshipGraph(graph, 'a', 'contrasting');
    expect(uncertain.outgoing.neighbors).toEqual({});
    expect(uncertain.references['ninjal:2']).toEqual(graph.references['ninjal:2']);
    expect(Object.keys(uncertain.positions)).toEqual(['ambiguous']);
    expect(lookupRelationshipGraph(graph, 'b', 'comment-link').sources).toEqual({});
});

it('finds co-cited lessons in unbound lists without turning them into direct links', () => {
    const graph = fixture();
    const link = { ...graph.positions.group, originReferenceID: 'ninjal:4' };
    graph.positions = {
        group: link,
        repeat: { ...link, position: 1, targetReferenceIDs: ['ninjal:2'] },
        other: { ...link, position: 2, targetReferenceIDs: ['ninjal:1'] },
        unresolved: { ...link, position: 3, targetReferenceIDs: [], candidateReferenceIDs: ['ninjal:3'] },
        self: { ...link, position: 4, targetReferenceIDs: ['ninjal:4'] },
    };
    const query = indexCitationGroups(graph);
    const result = query('a');
    expect(result.groups).toEqual([{ kind: 'similar', originReferenceID: 'ninjal:4',
        positions: Object.keys(graph.positions), targets: {
            'ninjal:3': ['group'], 'ninjal:2': ['group', 'repeat'], 'ninjal:1': ['other'],
        } }]);
    expect(result.references).toEqual(graph.references);
    expect(result.sources).toEqual(graph.sources);
    expect(result.positions).toEqual(graph.positions);
    expect(result.lessons.b.ruleVersion).toBe(1);
    expect(query('b').groups).toEqual(result.groups);
    expect(query('a', 'contrasting').groups).toEqual([]);
    expect(() => query('missing')).toThrow(/Missing/);
    expect(() => query('a', 'unknown')).toThrow(/Unsupported/);
    graph.rules.b.ruleVersion++;
    expect(() => query('a')).toThrow(/Stale/);
});

it('keeps notes apart and requires two distinct lessons as well as two targets', () => {
    const graph = fixture();
    expect(indexCitationGroups(graph)('b').groups).toEqual([]);
    const link = { ...graph.positions.group, originReferenceID: 'ninjal:4', kind: 'note-link', notePosition: 1 };
    graph.positions = { first: link, second: { ...link, notePosition: 2, targetReferenceIDs: ['ninjal:1'] } };
    expect(indexCitationGroups(graph)('b').groups).toEqual([]);
    delete link.notePosition;
    expect(() => indexCitationGroups(graph)).toThrow(/scope/);
});

it('checks NINJAL alternative forms against their field, candidates, category and reverse declaration', () => {
    const graph = fixture();
    const key = 'ninjal:1/alternative-form/0';
    const [a, b, c] = Object.values(graph.references);
    Object.assign(a, { title: '〜甲', category: 'X', alternativeForm: '～乙・丙、～丁' });
    Object.assign(b, { title: '〜乙・丙', category: 'X', alternativeForm: '〜戊、～甲' });
    Object.assign(c, { title: '〜乙・丙', category: 'Y' });
    const link = { ...graph.positions.group, kind: 'alternative-form', label: '～乙・丙',
        candidateReferenceIDs: ['ninjal:2', 'ninjal:3'], targetReferenceIDs: ['ninjal:2'],
        resolution: 'reciprocal-category' };
    graph.positions[key] = link;
    graph.rules.a.outgoing.push(key);
    graph.rules.b.incoming.push(key);
    const lookup = () => lookupRelationshipGraph(graph, 'a', 'alternative-form');
    expect(lookup().outgoing.neighbors.b.positions).toEqual([key]);
    expect(indexReferenceGraph(graph)('ninjal:3', 'alternative-form').incoming).toEqual([]);
    for (const change of [{ label: '〜乙' }, { targetReferenceIDs: ['ninjal:3'] },
        { candidateReferenceIDs: ['ninjal:2'] }, { position: 1 }]) {
        graph.positions[key] = { ...link, ...change };
        expect(lookup).toThrow(/alternative form/);
    }
    graph.positions[key] = link;
    b.alternativeForm = '';
    expect(lookup).toThrow(/alternative form/);
    link.resolution = 'ambiguous';
    link.targetReferenceIDs = [];
    expect(lookup().outgoing.withoutNeighbor).toEqual([key]);
});

it('keeps reviewed JGram gloss mentions separate from formal links and rejects changed destinations', () => {
    const g = fixture();
    const origin = 'takoboto:1274';
    const pin = glossReview.notes[origin];
    const [{ start, target, length }] = pin.mentions;
    const key = origin + '/gloss-mention/0';
    const note = { language: 'ja', entryCredits: 'test', position: 0, sha256: pin.sha256,
        reviewedAt: glossReview.reviewedAt, text: '𠮷'.repeat(start) + '乙'.repeat(length) };
    g.sources.takoboto = { ...g.sources.ninjal, id: 'takoboto', licenseID: 'CC-BY-SA-2.0',
        licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/',
        release: { assets: { 'grammar.sqlite': glossReview.archiveSHA256 } } };
    g.references[origin] = { sourceID: 'takoboto', sourceURL: 'https://takoboto.jp/bunpo/1274/',
        bindings: [{ ruleID: 'a', ruleVersion: 1 }], glossCitation: note };
    g.references[target] = { sourceID: 'ninjal', bindings: [{ ruleID: 'b', ruleVersion: 1 }] };
    g.rules.a.referenceIDs.push(origin);
    g.rules.b.referenceIDs.push(target);
    g.rules.a.outgoing.push(key);
    g.rules.b.incoming.push(key);
    const link = { sourceID: 'takoboto', kind: 'gloss-mention', originReferenceID: origin, position: 0,
        mentionStart: start, label: '乙'.repeat(length), targetReferenceIDs: [target] };
    g.positions[key] = link;
    const lookup = () => lookupRelationshipGraph(g, 'b', 'gloss-mention');
    expect(lookup().incoming.neighbors.a.positions).toEqual([key]);
    expect(lookup().sources).toEqual(g.sources);
    for (const change of [{ mentionStart: start + 1 }, { label: '丙' }, { targetReferenceIDs: ['ninjal:2'] }]) {
        g.positions[key] = { ...link, ...change };
        expect(lookup).toThrow(/gloss mention/);
    }
    g.positions[key] = link;
    note.entryCredits = '';
    expect(lookup).toThrow(/gloss mention/);
});

it('indexes unbound references, repeated positions and self-links without promoting candidates', () => {
    const graph = fixture();
    const query = indexReferenceGraph(graph);
    const unbound = query('ninjal:4');
    expect(unbound.incoming).toEqual(['unbound']);
    expect(unbound.references['ninjal:4'].bindings).toEqual([]);
    expect(query('ninjal:2').incoming).toEqual(['group', 'again']);
    expect(query('ninjal:1').incoming).toEqual(['self']);
    const contrast = query('ninjal:1', 'contrasting');
    expect(contrast.outgoing).toEqual(['ambiguous']);
    expect(contrast.references['ninjal:2']).toEqual(graph.references['ninjal:2']);
    const empty = query('ninjal:4', 'contrasting');
    expect(empty.sources).toEqual(graph.sources);
    expect(empty.positions).toEqual({});
    expect(() => query('absent')).toThrow(/Missing/);
    expect(() => query('ninjal:1', 'unknown')).toThrow(/Unsupported/);
    graph.sources.ninjal.attribution = '';
    expect(() => indexReferenceGraph(graph)('ninjal:4')).toThrow(/Invalid/);
});

it('validates quoted usage terms against the exact field and resolved title', () => {
    const graph = fixture();
    const key = 'ninjal:1/usage-link/0';
    const citation = { field: 'usage', quotePosition: 1, text: '「甲」「～乙・丙」',
        sha256: 'a'.repeat(64), reviewedAt: '2026-12-12' };
    graph.references['ninjal:1'].usageCitation = citation;
    graph.references['ninjal:2'].title = '〜乙';
    const link = { ...graph.positions.group, kind: 'usage-link', targetReferenceIDs: ['ninjal:2'], label: '～乙' };
    graph.positions[key] = link;
    graph.rules.b.incoming.push(key);
    const view = () => lookupRelationshipGraph(graph, 'b', 'usage-link');
    expect(view().incoming.neighbors.a.positions).toEqual([key]);
    expect(view().references['ninjal:1'].usageCitation).toEqual(citation);
    for (const change of [{ quotePosition: 0 }, { field: 'notes' }, { text: '「甲」「乙」' }, { sha256: '' }]) {
        graph.references['ninjal:1'].usageCitation = { ...citation, ...change };
        expect(view).toThrow(/usage citation/);
    }
    graph.references['ninjal:1'].usageCitation = citation;
    graph.references['ninjal:2'].title = '丙';
    expect(view).toThrow(/usage citation/);
});

it('keeps the complete usage note, rejects a substituted sense and counts Unicode code points', () => {
    const g = fixture();
    const source = {
        id: 'wiktionary', licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
        attribution: 'contributors', modifications: 'selected usage notes', attributionURL: 'https://en.wiktionary.org/',
    };
    g.sources.wiktionary = source;
    const origin = 'wiktionary:ja-kiri-only';
    const pin = wikiUsage.notes[origin], [{ start, target }] = pin.mentions;
    const key = origin + '/usage-mention/0';
    const reviewedAt = wikiUsage.reviewedAt;
    for (const [id, ruleID, pageTitle] of [[origin, 'a', 'きり'], [target, 'b', 'だけ'],
        ['wiktionary:ja-dake-amount', 'b', 'だけ']]) {
        const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent(pageTitle);
        g.references[id] = { sourceID: source.id, bindings: [{ ruleID, ruleVersion: g.rules[ruleID].ruleVersion }],
            pageTitle, title: pageTitle, pageID: 1, revision: 42, wikitextSHA256: 'a'.repeat(64),
            selector: { sectionPath: ['Japanese', 'Particle'], definitionPath: [1] },
            sourceURL: base + '&oldid=42#Japanese', historyURL: base + '&action=history' };
        g.rules[ruleID].referenceIDs.push(id);
    }
    g.references[origin].selector.usageLines = [pin.line];
    const note = { text: '𠮷'.repeat(start) + 'だけ', sha256: pin.sha256, line: pin.line, reviewedAt };
    g.references[origin].usageNote = note;
    const link = { sourceID: source.id, originReferenceID: origin, kind: 'usage-mention', position: 0,
        sourceLine: pin.line, label: 'だけ', mentionStart: start, targetReferenceIDs: [target], reviewedAt };
    g.positions[key] = link;
    g.rules.a.outgoing.push(key);
    g.rules.b.incoming.push(key);
    const lookup = () => lookupRelationshipGraph(g, 'b', 'usage-mention');
    expect(lookup().incoming.neighbors.a.positions).toEqual([key]);
    expect(lookup().references[origin].usageNote).toEqual(note);
    expect(indexReferenceGraph(g)(target, 'usage-mention').incoming).toEqual([key]);
    for (const change of [{ mentionStart: 0 }, { sourceLine: pin.line + 1 }, { targetReferenceIDs: ['wiktionary:ja-dake-amount'] }]) {
        g.positions[key] = { ...link, ...change };
        expect(lookup).toThrow(/usage mention/);
    }
    g.positions[key] = link;
    note.text = '乙';
    expect(lookup).toThrow(/usage mention/);
});

it('preserves reviewed See also lines and the labels of unresolved positions', () => {
    const origin = 'wiktionary:ja-kai-question', target = 'wiktionary:ja-dai-question';
    const section = wikiSeeAlso.sections[origin];
    const [resolved, unbound] = section.terms;
    const sourceID = 'wiktionary';
    const source = { id: sourceID, licenseID: 'CC-BY-SA-4.0',
        licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
        attribution: 'contributors', modifications: 'See also', attributionURL: 'https://en.wiktionary.org/' };
    function ref(pageTitle, ruleID) {
        const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent(pageTitle);
        return { sourceID, bindings: [{ ruleID, ruleVersion: 1 }], pageTitle, title: pageTitle,
            pageID: 1, revision: 42, selector: { sectionPath: ['Japanese', 'Particle'], definitionPath: [1] },
            sourceURL: base + '&oldid=42#Japanese', historyURL: base + '&action=history',
            wikitextSHA256: 'a'.repeat(64) };
    }
    function link(term, position) {
        return { sourceID, originReferenceID: origin, kind: 'see-also', position,
            headingLine: section.headingLine, sourceLine: term.line, label: term.label,
            targetReferenceIDs: term.target ? [term.target] : [], reviewedAt: wikiSeeAlso.reviewedAt };
    }
    const key = origin + '/see-also/0', unresolved = origin + '/see-also/1';
    const graph = fixture();
    graph.sources = { wiktionary: source };
    graph.references = { [origin]: ref('かい', 'a'), [target]: ref('だい', 'b') };
    graph.positions = { [key]: link(resolved, 0), [unresolved]: link(unbound, 1) };
    Object.assign(graph.rules.a, { outgoing: [key, unresolved], incoming: [], referenceIDs: [origin] });
    Object.assign(graph.rules.b, { outgoing: [], incoming: [key], referenceIDs: [target] });
    const lookup = () => lookupRelationshipGraph(graph, 'a', 'see-also');
    const view = lookup();
    expect(view.outgoing.neighbors.b.positions).toEqual([key]);
    expect(view.outgoing.withoutNeighbor).toEqual([unresolved]);
    expect(view.positions[unresolved].label).toBe(unbound.label);
    expect(indexReferenceGraph(graph)(target, 'see-also').incoming).toEqual([key]);
    for (const change of [{ headingLine: section.headingLine + 1 }, { sourceLine: unbound.line + 1 },
        { label: '違う' }]) {
        graph.positions[unresolved] = { ...link(unbound, 1), ...change };
        expect(lookup).toThrow(/See also declaration/);
    }
});

it('requires attributed Wiktionary senses and retains unbound terms without guessing', () => {
    const source = {
        id: 'wiktionary', licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/',
        attribution: 'contributors', modifications: 'selected terms', attributionURL: 'https://en.wiktionary.org/',
    };
    function ref(pageTitle) {
        const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent(pageTitle);
        return { sourceID: source.id, bindings: [], pageTitle, title: pageTitle, pageID: 1, revision: 42,
            selector: { sectionPath: ['Japanese', 'Particle'], definitionPath: [1] },
            sourceURL: base + '&oldid=42#Japanese', historyURL: base + '&action=history', wikitextSHA256: 'a'.repeat(64) };
    }
    const a = 'wiktionary:a', b = 'wiktionary:b', key = a + '/synonym/0';
    const link = { sourceID: source.id, originReferenceID: a, kind: 'synonym', position: 0,
        label: '乙', sourceLine: 5, reviewedAt: '2026-12-12', targetReferenceIDs: [b] };
    const graph = {
        schemaVersion: 1, sources: { wiktionary: source }, references: { [a]: ref('甲'), [b]: ref('乙') },
        positions: { [key]: link, [a + '/synonym/1']: { ...link, position: 1, label: '丙', qualifier: 'dialectal',
            targetReferenceIDs: [] } },
    };
    const query = indexReferenceGraph(graph);
    expect(query(a, 'synonym').positions[a + '/synonym/1'].qualifier).toBe('dialectal');
    expect(query(b, 'synonym').incoming).toEqual([key]);
    expect(query(a, 'antonym').outgoing).toEqual([]);
    for (const mutate of [
        g => { g.sources.wiktionary.licenseID = 'CC-BY-4.0'; },
        g => { g.references[a].historyURL = ''; }, g => { g.references[b].revision++; },
        g => { g.positions[key].label = '丁'; }, g => { g.positions[key].position = 3; },
        g => { g.positions[key].sourceLine = 0; }, g => { g.positions[key].qualifier = '<invalid>'; },
    ]) {
        const copy = structuredClone(graph);
        mutate(copy);
        expect(() => indexReferenceGraph(copy)(a)).toThrow(/Invalid/);
    }
});

it('rejects unsupported queries, missing source credits and inconsistent bindings', () => {
    const graph = fixture();
    expect(() => lookupRelationshipGraph(graph, 'a', 'unknown')).toThrow(/Unsupported/);
    expect(() => lookupRelationshipGraph(graph, 'constructor')).toThrow(/Missing/);
    expect(() => lookupRelationshipGraph({ ...graph, schemaVersion: 2 }, 'a')).toThrow(/Unsupported/);
    for (const change of [
        g => { g.sources.ninjal.attribution = ' '; }, g => { g.sources.ninjal.licenseID = 'CC0'; },
        g => { g.rules.b.ruleVersion++; }, g => { g.rules.a.incoming.push('group'); },
        g => { g.rules.a.outgoing.push('group'); }, g => { delete g.references['ninjal:3']; },
    ]) {
        const bad = fixture();
        change(bad);
        expect(() => lookupRelationshipGraph(bad, 'a')).toThrow(/relationship/);
    }
});

it('keeps contributor annotations attached to credited declarations and their original replay', () => {
    const graph = fixture();
    const id = 'jgram-wayback:one', key = id + '/archived-related/2';
    const page = 'http://jgram.org/pages/viewOne.php?tagE=one';
    const replay = 'https://web.archive.org/web/20200101000000id_/' + page;
    graph.sources['jgram-wayback'] = { ...graph.sources.ninjal, id: 'jgram-wayback', licenseID: 'CC-BY-SA-2.0',
        licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/' };
    graph.rules.a.outgoing = [key];
    graph.rules.a.incoming = [];
    graph.rules.a.referenceIDs = [id];
    graph.references[id] = { sourceID: 'jgram-wayback', archiveTimestamp: '20200101000000',
        sourceURL: page, archiveURL: replay, label: 'one', collection: 'latest-indexed', bindings: [{ ruleID: 'a', ruleVersion: 1 }] };
    graph.references['jgram-wayback:two'] = { sourceID: 'jgram-wayback', bindings: [],
        captureKey: 'two', label: 'other', collection: 'latest-indexed' };
    const link = { originReferenceID: id, kind: 'archived-related', sourceID: 'jgram-wayback',
        position: 2, credits: 'author', annotation: 'two (甲) [author]', annotationReviewedAt: '2026-12-12',
        targetReferenceIDs: ['jgram-wayback:two'], targetCaptureKey: 'two', targetLabel: 'other' };
    graph.positions[key] = link;
    const read = () => lookupRelationshipGraph(graph, 'a');
    expect(read().positions[key].annotation).toBe(link.annotation);
    for (const changes of [{ credits: null }, { credits: 'other' }, { annotation: '� [author]' },
        { targetLabel: 'wrong' }, { targetCaptureKey: null },
        { position: 3 }, { annotationReviewedAt: undefined }, { annotation: undefined }, { kind: 'note-link' }]) {
        graph.positions[key] = { ...link, ...changes };
        expect(read).toThrow(/annotation/);
    }
    graph.positions[key] = link;
    graph.references[id].archiveURL = 'https://example.org/';
    expect(read).toThrow(/annotation/);
});

it('requires attribution and the original destination for discussion mentions', () => {
    const graph = fixture();
    const id = 'jgram-wayback:one';
    const key = id + '/comment-link/2/3';
    graph.rules.a.outgoing = [key];
    graph.rules.a.incoming = [];
    graph.rules.a.referenceIDs = [id];
    graph.references[id] = { sourceID: 'jgram-wayback', label: 'one', bindings: [{ ruleID: 'a', ruleVersion: 1 }] };
    graph.sources['jgram-wayback'] = { ...graph.sources.ninjal, id: 'jgram-wayback', licenseID: 'CC-BY-SA-2.0',
        licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/' };
    const link = { originReferenceID: id, kind: 'comment-link', sourceID: 'jgram-wayback', targetReferenceIDs: [],
        commentPosition: 2, position: 3, targetCaptureKey: null, credits: 'author', targetLabel: 'two words',
        targetPageURL: 'http://jgram.org/pages/viewOne.php?tagE=two+words' };
    graph.positions[key] = link;
    const read = () => lookupRelationshipGraph(graph, 'a', 'comment-link');
    expect(read().outgoing.withoutNeighbor).toEqual([key]);
    for (const changes of [{ credits: ' ' }, { targetPageURL: 'https://example.org/' },
        { targetLabel: 'other' }, { commentPosition: 3 }, { targetCaptureKey: 'absent' }]) {
        graph.positions[key] = { ...link, ...changes };
        expect(read).toThrow(/discussion reference/);
    }
});

it('browses exact NINJAL categories with unbound senses and no inferred links', () => {
    const graph = fixture();
    for (const [i, label] of ['時｜直後', '時｜期間', '時｜直後', '時｜直後'].entries()) {
        graph.references['ninjal:' + (i + 1)].category = label;
    }
    const before = structuredClone(graph);
    const query = indexNinjalCategories(graph);
    const view = query('a');
    expect(view.categories).toEqual([{ category: '時｜直後', referenceIDs: ['ninjal:1', 'ninjal:3', 'ninjal:4'],
        ruleIDs: ['a', 'b'] }]);
    expect(view.references['ninjal:4'].bindings).toEqual([]);
    expect(view.sources.ninjal).toEqual(graph.sources.ninjal);
    expect(query('b').categories).toHaveLength(2);
    expect(graph).toEqual(before);
    expect(() => query('missing')).toThrow();
    graph.references['ninjal:1'].bindings[0].ruleVersion++;
    expect(() => indexNinjalCategories(graph)).toThrow(/Stale/);
});
