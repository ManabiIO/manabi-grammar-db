// Exercise the packaged API against real, separately generated source catalogs.
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { indexNinjalComparisons } from '../src/ninjal.js';
import { indexCitationGroups, indexNinjalCategories, indexReferenceGraph, indexSharedLessonSources, lookupLessonExamplePreview, lookupLessonExamples, lookupLessonSources, lookupRelationshipGraph, ManabiGrammarDbClient } from '../dist/index.js';

const paths = process.argv.slice(2);
const enrichedPath = paths.at(-2) === '--enriched-db' ? paths.splice(-2)[1] : undefined;
const bundlePath = paths.at(-2) === '--lessons' ? paths.splice(-2)[1] : undefined;
assert.ok(paths.length === 6 || paths.length === 7,
    'Expected JGram, history, English Wiktionary, NINJAL, Stack Exchange, Japanese Wiktionary and optionally a relationship graph');
const read = path => JSON.parse(readFileSync(path, 'utf8'));
const [jgram, history, wiki, ninjal, answers, jaWiki, graph] = paths.map(read);
const registryBytes = readFileSync(new URL('../../dist/reference-registry.json', import.meta.url));
const registry = JSON.parse(registryBytes);
const registrySHA256 = createHash('sha256').update(registryBytes).digest('hex');
const bundle = bundlePath === undefined ? undefined : read(bundlePath);
if (bundlePath !== undefined) assert.equal(bundle?.schemaVersion, 1, 'Invalid lesson sources');
const refs = new Map(registry.references.map(r => [r.id, r]));
const rules = Map.groupBy(registry.bindings, b => b.ruleID);
if (bundle) {
    assert.equal(Object.keys(bundle.lessons).length, rules.size);
    assert.equal(Object.keys(bundle.entries).length, refs.size);
    assert.equal(Object.keys(bundle.sources).length, registry.sources.length);
}
const counts = { rules: 0, guides: 0, placements: 0, directCaptures: 0, comparisons: 0 };
const uniqueLinks = new Set();
const bySource = new Map();
for (const { source } of [jgram, wiki, ninjal, answers, jaWiki]) {
    const pinned = registry.sources.find(s => s.id === source.id);
    assert.ok(pinned && !bySource.has(source.id), 'Unexpected source ' + source.id);
    for (const [key, value] of Object.entries(pinned)) {
        assert.deepEqual(source[key], value, source.id + ' ' + key);
    }
    bySource.set(source.id, { rules: new Set(), references: new Set(), placements: 0 });
}
assert.equal(bySource.size, registry.sources.length);
assert.deepEqual(history.source.release, jgram.source.release, 'Historical and current JGram archives differ');
counts.multiSourceRules = 0;

const resolve = indexNinjalComparisons(ninjal.entries);
counts.resolutions = {};
counts.displayableFormations = 0;
counts.resolvedPositions = 0;
counts.comparisonDestinations = 0;
function checkComparison({ link, targets }) {
    const expected = link.targetReferenceIDs ?? (link.targetReferenceID ? [link.targetReferenceID] : []);
    assert.deepEqual(targets.map(t => t.referenceID), expected);
    return expected.length;
}
for (const entry of ninjal.entries) {
    assert.equal(entry.formationSegments.length, entry.formations.length, entry.referenceID);
    for (const [index, parts] of entry.formationSegments.entries()) {
        const raw = entry.formations[index];
        if (parts === null) {
            assert.equal(entry.referenceID, 'ninjal:9c77ce8f88e46c3d.1');
            assert.equal(raw, 'Ｖ<s>ます</s/>＋ようがない');
            continue;
        }
        const notation = parts.map(({ text, strikethrough }) => {
            assert.equal(typeof strikethrough, 'boolean');
            assert.ok(text && !/[<>]/.test(text), entry.referenceID);
            return strikethrough ? '<s>' + text + '</s>' : text;
        }).join('');
        assert.equal(notation, raw.replaceAll('</s/>', '</s>'), entry.referenceID);
        if (parts.length) counts.displayableFormations++;
    }
    for (const link of entry.relationships) {
        const destinations = checkComparison(resolve(entry, link));
        if (destinations) counts.resolvedPositions++;
        counts.comparisonDestinations += destinations;
        counts.resolutions[link.resolution] = (counts.resolutions[link.resolution] ?? 0) + 1;
        counts.comparisons++;
    }
}

const captures = new Map(history.captures.map(c => [c.captureKey, c]));
const currentLinks = new Map(jgram.relatedEntries.map(link => [
    [link.originEntryID, link.position].join('/'), link,
]));
counts.glossDeclarations = 0;
function checkGlossDeclaration(capture, link) {
    const proof = link.targetBindingEvidence;
    const [from, to] = proof.evidence;
    assert.equal(proof.evidence.length, 2);
    assert.equal(from.entryID, capture.currentBinding.entryID);
    assert.equal(to.entryID, link.targetBinding.entryID);
    assert.equal(link.targetCaptureKey, null);
    assert.equal(link.position, 0);
    assert.match(proof.reviewedAt, /^\d{4}-\d{2}-\d{2}$/);
    assert.deepEqual([link.targetLabel, proof.targetLabel, to.entryID],
        new Map([[1366, ['inaya', 'yainaya', 1303]], [386, ['通して', 'wo tooshite', 1679]]]).get(from.entryID));
    for (const item of proof.evidence) {
        const entry = jgram.entries.find(e => e.entryID === item.entryID);
        assert.equal(item.sourceURL, entry.sourceURL);
        assert.equal(item.credits, entry.credits);
        // The build checks the raw archive's meaning_example. The portable
        // catalog intentionally excludes this field.
        if (item.field === 'entries.meaning_example') {
            assert.equal(item.entryID, 386);
            assert.equal(item.sha256, 'f1965a636dc1262f9f83a7bcc8dfe8e74ec3cf1180b45653b8da358fb0b48f19');
        } else {
            const value = item.field === 'meaning_notes.ja.0' ?
                entry.meaningNotes.find(n => n.language === 'ja' && n.position === 0).text : entry.meaning;
            assert.equal(item.sha256, createHash('sha256').update(value).digest('hex'));
        }
    }
    counts.glossDeclarations++;
}

counts.parallelDeclarations = 0;
function checkParallelDeclaration(capture, link) {
    const proof = link.targetBindingEvidence;
    assert.equal(proof.via, 'parallel-declaration');
    assert.match(proof.reviewedAt, /^\d{4}-\d{2}-\d{2}$/);
    assert.equal(capture.collection, 'archivebot-2015-02');
    assert.equal(link.targetCaptureKey, null);
    const peer = captures.get(proof.captureKey);
    assert.equal(peer.collection, 'latest-indexed');
    assert.equal(proof.archiveURL, peer.archiveURL);
    assert.equal(proof.sourceURL, peer.sourceURL);
    assert.equal(peer.label, capture.label);
    assert.deepEqual(peer.currentBinding, capture.currentBinding);
    assert.equal(proof.position, link.position);
    const declarations = c => c.relationships.map(l => [
        l.position, l.credits, l === link ? proof.targetLabel : l.targetLabel,
    ]);
    assert.deepEqual(declarations(capture), declarations(peer));
    const witness = peer.relationships.find(l => l.position === link.position);
    const target = captures.get(witness.targetCaptureKey);
    assert.equal(target.label, proof.targetLabel);
    assert.equal(target.collection, peer.collection);
    assert.deepEqual(witness.targetBinding, link.targetBinding);
    assert.deepEqual(target.currentBinding, link.targetBinding);
    const current = currentLinks.get([capture.currentBinding.entryID, proof.currentPosition].join('/'));
    assert.equal(current.targetReferenceID, link.targetBinding.referenceID);
    counts.parallelDeclarations++;
}

const withComments = history.captures.some(c => c.commentLinks !== undefined);
const historyFields = ['relationships', 'noteLinks'];
if (withComments) historyFields.push('commentLinks');
const expectedHistory = new Map([...rules.keys()].map(id => [id, new Map()]));
for (const capture of history.captures) {
    function hit(binding) {
        const hits = expectedHistory.get(binding.ruleID);
        assert.ok(hits, 'Unknown historical lesson ' + binding.ruleID);
        if (!hits.has(capture)) hits.set(capture, Object.fromEntries(historyFields.map(field => [field, []])));
        return hits.get(capture);
    }
    if (capture.currentBinding) hit(capture.currentBinding);
    for (const field of historyFields) {
        assert.ok(Array.isArray(capture[field]), 'Missing historical ' + field);
        for (const link of capture[field]) {
            if (link.targetBindingEvidence !== undefined) {
                assert.equal(field, 'relationships');
                if (link.targetBindingEvidence.via === 'current-gloss') checkGlossDeclaration(capture, link);
                else checkParallelDeclaration(capture, link);
            }
            if (link.targetBinding) hit(link.targetBinding)[field].push(link);
        }
    }
}
assert.equal(counts.glossDeclarations, 4, 'Expected two reviewed glosses in both collections');
if (withComments) {
    counts.commentMentions = history.captures.reduce((sum, c) => sum + c.commentLinks.length, 0);
    counts.incomingCommentMentions = 0;
}

if (graph !== undefined) {
    assert.equal(Object.keys(graph.rules).length, rules.size, 'Unexpected graph size');
    const usageLinks = Object.values(graph.positions).filter(link => link.kind === 'usage-link');
    const citations = Object.entries(graph.references).filter(([, ref]) => ref.usageCitation !== undefined);
    const source = { ...ninjal.source };
    if (usageLinks.length || citations.length) {
        source.modifications += ' Indexed selected quoted lists in Japanese usage fields. Retained each complete field ' +
            'and linked reviewed terms to senses. Unassigned terms retain their original labels.';
        const review = read(new URL('../../references/ninjal-usage-links.json', import.meta.url));
        assert.equal(review.archiveSHA256, source.archiveSHA256);
        assert.deepEqual(citations.map(([id]) => id).sort(), Object.keys(review.lists).sort());
        let total = 0;
        for (const [id, { usageCitation: citation }] of citations) {
            const { field, quotePosition, sha256, targets, reviewedAt = review.reviewedAt } = review.lists[id];
            const text = ninjal.entries.find(e => e.referenceID === id)[field];
            assert.equal(createHash('sha256').update(text).digest('hex'), sha256);
            assert.deepEqual(citation, { text, field, sha256, quotePosition, reviewedAt });
            const labels = Array.from(text.matchAll(/「([^「」]+)」/g))[quotePosition][1].split(/[・、]/);
            assert.equal(labels.length, targets.length);
            for (const [position, label] of labels.entries()) {
                const target = targets[position];
                const key = [id, 'usage-link', position].join('/');
                assert.deepEqual(graph.positions[key], {
                    sourceID: 'ninjal', originReferenceID: id, kind: 'usage-link', position, label,
                    targetReferenceIDs: target ? [target] : [],
                }, key);
                total++;
            }
        }
        assert.equal(total, usageLinks.length);
        counts.usageLists = citations.length;
        counts.usageLinks = total;
    }
    const alternatives = Object.values(graph.positions).filter(p => p.kind === 'alternative-form');
    if (alternatives.length || Object.values(graph.references).some(ref => ref.alternativeForm)) {
        source.modifications += ' Indexed the published AlternativeForm fields in order. Linked exact titles in the ' +
            'same category, requiring reciprocal evidence for ambiguous titles.';
        const norm = s => s.replaceAll('～', '〜');
        const titles = Map.groupBy(ninjal.entries, e => norm(e.title));
        let total = 0;
        for (const entry of ninjal.entries) {
            const id = entry.referenceID;
            assert.equal(graph.references[id].alternativeForm, entry.alternativeForm || undefined, id);
            if (!entry.alternativeForm) continue;
            for (const [i, label] of entry.alternativeForm.split('、').entries()) {
                const key = [id, 'alternative-form', i].join('/');
                const candidates = titles.get(norm(label)) ?? [];
                const compatible = candidates.filter(e => e !== entry && entry.category && e.category === entry.category);
                const peer = compatible.length === 1 && compatible[0];
                const unique = peer && candidates.length === 1;
                const reverse = peer && norm(peer.alternativeForm).split('、').includes(norm(entry.title)) &&
                    titles.get(norm(entry.title)).filter(e => e.category === entry.category).length === 1;
                assert.deepEqual(graph.positions[key], {
                    sourceID: 'ninjal', kind: 'alternative-form', originReferenceID: id, position: i, label,
                    candidateReferenceIDs: candidates.map(e => e.referenceID),
                    targetReferenceIDs: unique || reverse ? [peer.referenceID] : [],
                    resolution: unique ? 'unique-category' : reverse ? 'reciprocal-category' :
                        candidates.length ? 'ambiguous' : 'unmatched',
                }, key);
                total++;
            }
        }
        assert.equal(total, alternatives.length);
        counts.alternativeForms = total;
    }
    assert.deepEqual(graph.sources.ninjal, source, 'Graph NINJAL release');
    assert.deepEqual(graph.sources.takoboto.release, jgram.source.release, 'Graph JGram release');
    const categoriesFor = indexNinjalCategories(graph);
    counts.lessonsWithCategoryPeers = 0;
    for (const id of Object.keys(graph.rules)) {
        const view = categoriesFor(id);
        const labels = new Set(ninjal.entries.filter(e => e.bindings.some(b => b.ruleID === id)).map(e => e.category));
        const expected = [...labels].sort().map(category => {
            const entries = ninjal.entries.filter(e => e.category === category);
            const referenceIDs = entries.map(e => e.referenceID).sort();
            const ruleIDs = [...new Set(entries.flatMap(e => e.bindings.map(b => b.ruleID)))].sort();
            return { category, referenceIDs, ruleIDs };
        });
        assert.deepEqual(view.categories, expected, id);
        assert.deepEqual(Object.keys(view.references).sort(), expected.flatMap(g => g.referenceIDs).sort());
        if (labels.size) assert.deepEqual(view.sources.ninjal, graph.sources.ninjal);
        if (expected.some(group => group.ruleIDs.length > 1)) counts.lessonsWithCategoryPeers++;
    }
    for (const entry of ninjal.entries) {
        assert.equal(graph.references[entry.referenceID].category, entry.category, entry.referenceID);
        assert.deepEqual(graph.references[entry.referenceID].bindings, entry.bindings, entry.referenceID);
        for (const link of entry.relationships) {
            const id = [entry.referenceID, link.kind, link.position].join('/');
            const position = graph.positions[id];
            assert.deepEqual(position.targetReferenceIDs, link.targetReferenceIDs ??
                (link.targetReferenceID ? [link.targetReferenceID] : []), id);
            for (const field of ['candidateReferenceIDs', 'resolution', 'reviewedAt', 'reviewedVia', 'label']) {
                assert.deepEqual(position[field], link[field], id + ' ' + field);
            }
        }
    }
    for (const link of jgram.relatedEntries) {
        const key = [link.originReferenceID, 'related', link.position].join('/');
        assert.deepEqual(graph.positions[key], {
            sourceID: 'takoboto', originReferenceID: link.originReferenceID,
            kind: 'related', position: link.position, targetReferenceIDs: [link.targetReferenceID],
        }, key);
    }
    let expectedPositions = counts.comparisons + jgram.relatedEntries.length + usageLinks.length + alternatives.length;
    const glossLinks = Object.values(graph.positions).filter(p => p.kind === 'gloss-mention');
    const glossIDs = Object.keys(graph.references).filter(id => graph.references[id].glossCitation);
    if (glossLinks.length || glossIDs.length) {
        const review = read(new URL('../../references/jgram-gloss-mentions.json', import.meta.url));
        assert.equal(review.archiveSHA256, jgram.source.release.assets['grammar.sqlite']);
        assert.deepEqual(glossIDs.sort(), Object.keys(review.notes).sort());
        assert.ok(graph.sources.takoboto.modifications.includes('Japanese meaning notes'));
        let total = 0;
        for (const id of glossIDs) {
            const { notePosition, sha256, mentions } = review.notes[id];
            const entry = jgram.entries.find(e => e.referenceID === id);
            const note = entry.meaningNotes.find(n => n.position === notePosition);
            assert.equal(createHash('sha256').update(note.text).digest('hex'), sha256, id);
            assert.deepEqual(graph.references[id].glossCitation, {
                ...note, entryCredits: entry.credits, reviewedAt: review.reviewedAt, sha256,
            }, id);
            for (const [position, { start, length, target }] of mentions.entries()) {
                const key = [id, 'gloss-mention', position].join('/');
                assert.deepEqual(graph.positions[key], {
                    sourceID: 'takoboto', originReferenceID: id, kind: 'gloss-mention', position,
                    targetReferenceIDs: [target], mentionStart: start,
                    label: Array.from(note.text).slice(start, start + length).join(''),
                }, key);
                total++;
            }
        }
        assert.equal(total, glossLinks.length);
        counts.glossMentions = total;
        expectedPositions += total;
    }
    if (graph.sources.wiktionary) {
        const source = graph.sources.wiktionary;
        for (const field of ['id', 'licenseID', 'licenseURL', 'attribution']) {
            assert.equal(source[field], wiki.source[field], 'Wiktionary graph ' + field);
        }
        const review = read(new URL('../../references/wiktionary-relationships.json', import.meta.url));
        const entries = Map.groupBy(wiki.entries, entry => entry.referenceID);
        const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
        const ids = Object.keys(graph.references).filter(id => graph.references[id].sourceID === 'wiktionary');
        const pins = { ...review.senses };
        const mentions = Object.values(graph.positions).filter(p => p.kind === 'usage-mention');
        const origins = ids.filter(id => graph.references[id].usageNote);
        if (mentions.length || origins.length) {
            const usage = read(new URL('../../references/wiktionary-usage-links.json', import.meta.url));
            assert.ok(source.modifications.includes('usage notes'));
            assert.deepEqual(origins.sort(), Object.keys(usage.notes).sort());
            for (const [id, pin] of Object.entries(usage.senses)) {
                if (id in pins) assert.equal(pin, pins[id], id);
                pins[id] = pin;
            }
            let total = 0;
            for (const id of origins) {
                const { line, sha256, mentions: spans } = usage.notes[id];
                const reviewedAt = usage.reviewedAt;
                for (const entry of entries.get(id)) {
                    const note = entry.usageNotes.find(n => n.line === line);
                    assert.equal(createHash('sha256').update(note.text).digest('hex'), sha256, id);
                    assert.deepEqual(graph.references[id].usageNote, { ...note, sha256, reviewedAt }, id);
                }
                for (const [position, { start, target }] of spans.entries()) {
                    const key = [id, 'usage-mention', position].join('/');
                    const label = entries.get(target)[0].pageTitle;
                    const text = Array.from(graph.references[id].usageNote.text);
                    assert.equal(text.slice(start, start + Array.from(label).length).join(''), label, key);
                    assert.deepEqual(graph.positions[key], {
                        sourceID: 'wiktionary', originReferenceID: id, kind: 'usage-mention', position,
                        targetReferenceIDs: [target], mentionStart: start, label, sourceLine: line, reviewedAt,
                    }, key);
                    total++;
                }
            }
            assert.equal(total, mentions.length);
            counts.wiktionaryUsageMentions = total;
            expectedPositions += total;
        }
        const seeAlso = Object.values(graph.positions).filter(p => p.kind === 'see-also');
        if (seeAlso.length) {
            const review = read(new URL('../../references/wiktionary-see-also.json', import.meta.url));
            assert.ok(source.modifications.includes('See also'));
            for (const [id, pin] of Object.entries(review.senses)) {
                if (id in pins) assert.equal(pin, pins[id], id);
                pins[id] = pin;
            }
            let total = 0;
            for (const [id, { headingLine, terms }] of Object.entries(review.sections)) {
                for (const [position, { line, label, target }] of terms.entries()) {
                    const key = [id, 'see-also', position].join('/');
                    if (target) assert.equal(entries.get(target)[0].pageTitle, label);
                    assert.deepEqual(graph.positions[key], {
                        sourceID: 'wiktionary', originReferenceID: id, kind: 'see-also', position,
                        targetReferenceIDs: target ? [target] : [],
                        headingLine, sourceLine: line, label, reviewedAt: review.reviewedAt,
                    }, key);
                    total++;
                }
            }
            assert.equal(total, seeAlso.length);
            counts.wiktionarySeeAlso = total;
            expectedPositions += total;
        }
        assert.deepEqual(ids.sort(), Object.keys(pins).sort());
        for (const [id, pin] of Object.entries(pins)) {
            const ref = graph.references[id];
            const placements = entries.get(id);
            assert.deepEqual(ref.bindings.map(b => [b.ruleID, b.ruleVersion]).sort(),
                placements.map(e => [e.ruleID, e.ruleVersion]).sort(), id);
            for (const entry of placements) {
                for (const field of ['revision', 'pageID', 'pageTitle', 'wikitextSHA256', 'selector', 'title',
                    'sourceURL', 'historyURL']) assert.deepEqual(ref[field], entry[field], id + ' ' + field);
            }
            assert.equal(digest([ref.revision, ref.pageID, ref.pageTitle, ref.wikitextSHA256,
                ref.selector.sectionPath, ref.selector.definitionPath]), pin, id);
        }
        counts.wiktionaryPositions = 0;
        for (const [id, group] of Object.entries(review.groups)) {
            const terms = [];
            for (const [i, target] of group.targets.entries()) {
                const key = [id, group.kind, i].join('/');
                const link = graph.positions[key];
                assert.equal(link.originReferenceID, id);
                assert.equal(link.sourceLine, group.line, key);
                assert.equal(link.reviewedAt, review.reviewedAt, key);
                assert.deepEqual(link.targetReferenceIDs, target ? [target] : [], key);
                terms.push(['label', 'reading', 'romanization', 'qualifier', 'register', 'gloss'].map(k => link[k] ?? null));
                counts.wiktionaryPositions++;
            }
            assert.equal(digest(terms), group.termsSHA256, id + ' terms and qualifiers');
        }
        expectedPositions += counts.wiktionaryPositions;
    }
    // Reconstruct both indexes, including repeated positions but only one
    // incoming entry per lesson when several senses land on that lesson.
    const indexes = new Map([...rules.keys()].map(id => [id, { incoming: [], outgoing: [] }]));
    for (const [key, p] of Object.entries(graph.positions)) {
        for (const b of graph.references[p.originReferenceID].bindings) indexes.get(b.ruleID).outgoing.push(key);
        const ids = p.targetReferenceIDs.flatMap(id => graph.references[id].bindings.map(b => b.ruleID));
        for (const id of new Set(ids)) indexes.get(id).incoming.push(key);
    }
    for (const [id, index] of indexes) {
        for (const direction of ['outgoing', 'incoming']) {
            assert.deepEqual(graph.rules[id][direction], index[direction], id + ' ' + direction);
        }
    }
    const queryGroups = indexCitationGroups(graph);
    const lists = new Set();
    counts.lessonsInCitationGroups = 0;
    for (const id of rules.keys()) {
        const view = queryGroups(id);
        if (view.groups.length) counts.lessonsInCitationGroups++;
        for (const group of view.groups) {
            lists.add(group.positions[0]);
            const members = new Set();
            for (const [ref, keys] of Object.entries(group.targets)) {
                assert.notEqual(ref, group.originReferenceID);
                for (const b of view.references[ref].bindings) {
                    assert.equal(view.lessons[b.ruleID].ruleVersion, b.ruleVersion);
                    members.add(b.ruleID);
                }
                assert.deepEqual(keys, group.positions.filter(key => view.positions[key].targetReferenceIDs.includes(ref)));
            }
            assert.ok(members.has(id) && members.size >= 2 && Object.keys(group.targets).length >= 2);
            for (const key of group.positions) {
                const p = view.positions[key];
                for (const field of ['originReferenceID', 'kind', 'notePosition', 'commentPosition', 'sourceLine', 'headingLine']) {
                    if (field === 'sourceLine' && group.kind === 'see-also') continue;
                    assert.equal(p[field], group[field], key);
                }
                assert.deepEqual(view.sources[p.sourceID], graph.sources[p.sourceID]);
            }
        }
    }
    counts.citationGroups = lists.size;
    const queryReference = indexReferenceGraph(graph);
    const reached = new Set();
    counts.graphReferences = 0;
    for (const [id, ref] of Object.entries(graph.references)) {
        const view = queryReference(id);
        assert.deepEqual(view.references[id], ref);
        assert.deepEqual(view.sources[ref.sourceID], graph.sources[ref.sourceID]);
        for (const key of view.outgoing) {
            assert.equal(view.positions[key].originReferenceID, id);
            reached.add(key);
        }
        for (const key of view.incoming) assert.ok(view.positions[key].targetReferenceIDs.includes(id));
        counts.graphReferences++;
    }
    counts.graphPositions = Object.keys(graph.positions).length;
    assert.equal(reached.size, counts.graphPositions);
    counts.positionsOutsideLessons = Object.values(graph.positions).filter(p =>
        [p.originReferenceID, ...p.targetReferenceIDs].every(id => !graph.references[id].bindings.length)).length;
    counts.annotationPositions = Object.values(graph.positions).filter(p => p.annotation !== undefined).length;
    const archive = graph.sources['jgram-wayback'];
    if (archive) {
        for (const field of ['release', 'attributionURL', 'licenseURL', 'licenseID', 'attribution']) {
            assert.deepEqual(archive[field], history.source[field], 'Historical graph ' + field);
        }
        const review = read(new URL('../../references/jgram-annotations.json', import.meta.url));
        assert.equal(review.archiveSHA256, archive.release.assets['grammar.sqlite']);
        const selected = counts.annotationPositions ? review.positions : {};
        assert.equal(counts.annotationPositions, Object.keys(selected).length, 'Missing or extra graph annotations');
        for (const capture of history.captures) {
            const origin = 'jgram-wayback:' + capture.captureKey;
            const reference = graph.references[origin];
            const b = capture.currentBinding;
            assert.deepEqual(reference.bindings, b ? [{ ruleID: b.ruleID, ruleVersion: b.ruleVersion }] : [], origin);
            for (const field of ['sourceURL', 'archiveURL', 'credits', 'collection', 'bindingEvidence']) {
                assert.deepEqual(reference[field], capture[field], origin + ' ' + field);
            }
            for (const field of ['omittedNoteLinkCount', 'omittedCommentLinkCount', 'samePageCommentLinkCount']) {
                assert.equal(reference[field], capture[field], origin + ' ' + field + ' (match history and graph options)');
            }
            for (const [field, kind, scope] of [
                ['noteLinks', 'note-link', 'notePosition'], ['commentLinks', 'comment-link', 'commentPosition'],
            ]) {
                for (const link of capture[field] ?? []) {
                    const key = [origin, kind, link[scope], link.position].join('/');
                    const expected = {
                        sourceID: archive.id, originReferenceID: origin, kind, position: link.position,
                        targetLabel: link.targetLabel, targetCaptureKey: link.targetCaptureKey, credits: link.credits,
                        targetReferenceIDs: link.targetCaptureKey ? ['jgram-wayback:' + link.targetCaptureKey] :
                            link.targetBinding ? [link.targetBinding.referenceID] : [],
                        [scope]: link[scope],
                    };
                    if (kind === 'comment-link') expected.targetPageURL = link.targetPageURL;
                    assert.deepEqual(graph.positions[key], expected, key);
                    expectedPositions++;
                }
            }
            for (const link of capture.relationships) {
                expectedPositions++;
                const key = origin + '/archived-related/' + link.position;
                const position = graph.positions[key];
                const ids = selected[capture.captureKey + '/' + link.position];
                assert.equal(position.credits, link.credits, key);
                assert.equal(position.targetLabel, link.targetLabel, key);
                assert.equal(position.targetCaptureKey, link.targetCaptureKey, key);
                assert.deepEqual(position.targetBindingEvidence, link.targetBindingEvidence, key);
                assert.deepEqual(position.targetReferenceIDs, link.targetCaptureKey ?
                    ['jgram-wayback:' + link.targetCaptureKey] : link.targetBinding ? [link.targetBinding.referenceID] : [], key);
                assert.equal(position.annotation, ids ? link.annotation : undefined, key);
                assert.equal(position.annotationReviewedAt, ids ? review.reviewedAt : undefined, key);
                if (ids) assert.deepEqual(ids, [capture.currentBinding.entryID, link.targetBinding.entryID], key);
            }
        }
    } else {
        assert.equal(counts.annotationPositions, 0, 'Historical annotations without archive');
    }
    assert.equal(counts.graphPositions, expectedPositions, 'Unexpected graph positions');
}

function canonicalJSON(value) {
    if (Array.isArray(value)) return '[' + value.map(canonicalJSON).join(',') + ']';
    if (value !== null && typeof value === 'object') {
        return '{' + Object.keys(value).sort().map(key =>
            JSON.stringify(key) + ':' + canonicalJSON(value[key])).join(',') + '}';
    }
    return JSON.stringify(value);
}

let exampleReview;
if (bundle?.sourceExamples !== undefined) {
    const pins = read(new URL('../../references/source-examples.json', import.meta.url));
    const placementIDs = Object.keys(bundle.sourceExamples).sort();
    const legacyIDs = ['grammar.ja.source.takoboto.1345', 'grammar.ja.source.takoboto.1598'];
    const previousIDs = [...legacyIDs, ...[1167, 1226, 1267, 1792].map(id => 'grammar.ja.source.takoboto.' + id)].sort();
    const expectedIDs = { 2: legacyIDs, 6: previousIDs, 8: Object.keys(pins).sort() };
    assert.deepEqual(placementIDs, expectedIDs[placementIDs.length],
        'Unexpected publisher example coverage');
    assert.ok(placementIDs.every(id => Object.hasOwn(pins, id)), 'Unpinned publisher example');
    exampleReview = Object.fromEntries(placementIDs.map(id => [id, pins[id]]));
    counts.lessonsWithExamples = 0;
    counts.publisherExamples = 0;
}
const workbooks = read(new URL('../../references/jlpt-workbooks.json', import.meta.url));
counts.workbookAppearances = 0;
const levelReviews = read(new URL('../../references/guide-levels.json', import.meta.url));
const publishers = read(new URL('../../references/trusted-sources.json', import.meta.url)).hosts;
const archiveRatings = new Map(jgram.entries.map(entry => [entry.ruleID, entry]));
counts.levelCitations = 0;
counts.classifiedLessons = 0;
if (enrichedPath) assert.ok(exampleReview, 'Expected --lessons with publisher examples before --enriched-db');
const client = await ManabiGrammarDbClient.fromFile(enrichedPath ??
    fileURLToPath(new URL('../../dist/manabi-grammar.sqlite', import.meta.url)));
try {
    const indexedHistory = ManabiGrammarDbClient.prepareCatalog(history);
    const indexedJapanese = ManabiGrammarDbClient.prepareCatalog(jaWiki);
    const rows = client.all();
    const byBooklet = new Map();
    for (const item of workbooks.appearances) {
        const key = item.edition + '-' + item.level;
        if (!byBooklet.has(key)) byBooklet.set(key, []);
        byBooklet.get(key).push({ ...item, reviewedAt: workbooks.reviewedAt });
    }
    counts.workbookDistinctQuestions = 0;
    for (const expected of byBooklet.values()) {
        const { edition, level } = expected[0];
        expected.sort((a, b) => a.questionID - b.questionID || (a.ruleID < b.ruleID ? -1 : a.ruleID > b.ruleID ? 1 : 0));
        assert.deepEqual(client.getJLPTWorkbookMatches(edition, level), expected);
        for (const id of new Set(expected.map(item => item.questionID))) {
            assert.deepEqual(client.getJLPTWorkbookMatches(edition, level, id),
                expected.filter(item => item.questionID === id));
            counts.workbookDistinctQuestions++;
        }
    }
    const queryShared = bundle && indexSharedLessonSources(bundle, rows, registrySHA256);
    const illustratedSenses = new Set();
    const illustratedLessons = new Set();
    counts.wiktionaryExamplePlacements = 0;
    counts.wiktionaryExamples = 0;
    counts.lessonsWithHumanEnglish = 0;
    for (const row of rows) {
        const { data } = row;
        const { ruleID, ruleVersion } = data;
        const bindings = rules.get(ruleID);
        if (graph !== undefined) {
            const { lesson } = lookupRelationshipGraph(graph, ruleID);
            for (const field of ['ruleVersion', 'targetLanguage', 'headword', 'variant']) {
                assert.equal(lesson[field], data[field], ruleID + ' ' + field);
            }
        }
        assert.ok(bindings?.length && bindings.every(b => b.references.length && b.ruleVersion === ruleVersion),
            'Missing or stale binding for ' + ruleID);
        const expected = bindings.map(({ ruleID: _, ...binding }) => binding);
        assert.deepEqual(data.referenceBindings, expected, 'Registry and database disagree for ' + ruleID);
        assert.deepEqual(client.getGuides(ruleID), Object.keys(data.info).sort().flatMap(contentLocale =>
            (data.info[contentLocale].Guides ?? []).map((guide, guideIndex) => ({
                contentLocale, guideIndex, name: guide.name, url: guide.url,
                recommended: Boolean(guide.recommended), exampleLink: Boolean(guide.exampleLink),
            }))), 'Guide rows disagree for ' + ruleID);
        const humanEnglish = (data.exampleSentences ?? []).filter(example =>
            ['human', 'human-reviewed', 'human-original'].includes(example.translationOrigin));
        assert.deepEqual(client.getLessonExamples(ruleID, { humanEnglishOnly: true }), humanEnglish,
            'Human English examples disagree for ' + ruleID);
        if (humanEnglish.length) counts.lessonsWithHumanEnglish++;
        const appearances = client.getJLPTWorkbookAppearances(ruleID);
        assert.deepEqual(appearances, workbooks.appearances.filter(item => item.ruleID === ruleID)
            .map(item => ({ ...item, reviewedAt: workbooks.reviewedAt })), ruleID);
        counts.workbookAppearances += appearances.length;
        const expectedRatings = [];
        const archiveRating = archiveRatings.get(ruleID);
        if (archiveRating?.sourceJLPTLevel != null) {
            const { referenceID, sourceJLPTLevel, sourceURL, credits } = archiveRating;
            expectedRatings.push({ kind: 'archive', ruleID, ruleVersion, referenceID, sourceJLPTLevel,
                sourceURL, credits, source: jgram.source });
        }
        const review = levelReviews.lessons[ruleID];
        if (review) {
            assert.equal(review.ruleVersion, ruleVersion, ruleID);
            for (const item of review.citations) {
                const id = new URL(item.sourceURL).hostname;
                const publisher = publishers[id];
                const guide = client.getGuides(ruleID).find(g => g.url === item.sourceURL);
                assert.ok(publisher?.name && guide?.name, ruleID);
                if (publisher.allowedURLs) assert.ok(publisher.allowedURLs.includes(item.sourceURL), ruleID);
                expectedRatings.push({ ...item, kind: 'guide', ruleID, ruleVersion, guideName: guide.name,
                    referenceID: 'guide:' + createHash('sha256').update(item.sourceURL).digest('hex'),
                    source: { id, name: publisher.name }, reviewedAt: review.reviewedAt ?? levelReviews.reviewedAt });
            }
        }
        assert.deepEqual(client.getJLPTLevels(ruleID), expectedRatings, ruleID);
        assert.deepEqual(client.getJLPTLevel(ruleID), expectedRatings[0] ?? null, ruleID);
        counts.levelCitations += expectedRatings.length;
        if (expectedRatings.length) counts.classifiedLessons++;
        const guides = Object.values(data.info).flatMap(info => info.Guides ?? []).map(g => new URL(g.url));
        assert.ok(guides.some(u => u.protocol === 'https:' && !/(^|\.)takoboto\.jp$/.test(u.hostname)),
            'Missing independent guide for ' + ruleID);
        counts.guides += guides.length;
        for (const url of guides) uniqueLinks.add(url.href);
        const comparisons = client.getNinjalComparisons(ruleID, ninjal);
        const expectedLinks = ninjal.entries.filter(entry => entry.bindings.some(b => b.ruleID === ruleID))
            .flatMap(e => e.relationships);
        assert.equal(comparisons.length, expectedLinks.length, ruleID);
        for (const result of comparisons) {
            assert.ok(result.source === ninjal.source && result.binding.ruleID === ruleID &&
                expectedLinks.includes(result.link), ruleID);
            checkComparison(result);
            assert.deepEqual(result.candidates.map(e => e.referenceID), result.link.candidateReferenceIDs);
            assert.equal(result.target?.referenceID ?? null, result.link.targetReferenceID);
        }
        const results = [
            client.getSourceEntry(ruleID, jgram),
            ...client.getWiktionaryDefinitions(ruleID, wiki),
            ...client.getWiktionaryDefinitions(ruleID, jaWiki),
            ...client.getNinjalSenses(ruleID, ninjal),
            ...client.getStackExchangeAnswers(ruleID, answers),
        ].filter(Boolean);
        assert.deepEqual(results.map(r => r.entry.referenceID).sort(), bindings.flatMap(b => b.references).sort(), ruleID);
        if (bundle) {
            const examples = lookupLessonExamples(bundle, row, registrySHA256);
            assert.deepEqual(lookupLessonExamples(bundle, row, registrySHA256, { humanEnglishOnly: true }),
                humanEnglish, 'Portable human English examples disagree for ' + ruleID);
            const placement = bundle.sourceExamples?.[ruleID];
            const corpus = data.exampleSentences ?? [];
            const corpusPreview = example => example
                ? { sourceKind: 'sentence-db', exampleIndex: corpus.indexOf(example), example } : null;
            const preview = placement
                ? { sourceKind: 'publisher', exampleIndex: corpus.length, example: placement.example }
                : corpusPreview(corpus[0]);
            const humanPreview = corpusPreview(humanEnglish[0]);
            const onlyHuman = { humanEnglishOnly: true };
            assert.deepEqual(lookupLessonExamplePreview(bundle, row, registrySHA256), preview, ruleID);
            assert.deepEqual(lookupLessonExamplePreview(bundle, row, registrySHA256, onlyHuman), humanPreview, ruleID);
            assert.deepEqual(client.getLessonExamplePreview(ruleID), enrichedPath ? preview : corpusPreview(corpus[0]), ruleID);
            assert.deepEqual(client.getLessonExamplePreview(ruleID, onlyHuman), humanPreview, ruleID);
            if (placement) {
                const review = exampleReview[ruleID];
                const { example } = placement;
                const { original, translation, archive } = example.provenance;
                assert.equal(placement.ruleVersion, review.ruleVersion, ruleID);
                assert.equal(createHash('sha256').update(canonicalJSON(example), 'utf8').digest('hex'),
                    review.sha256, ruleID + ' publisher example digest');
                assert.equal(createHash('sha256').update(example.sentence, 'utf8').digest('hex'),
                    original.publishedTextSHA256, ruleID + ' published text digest');
                if (translation) {
                    const release = jgram.source.release;
                    assert.equal(createHash('sha256').update(example.translations.en, 'utf8').digest('hex'),
                        translation.publishedTextSHA256, ruleID + ' published translation digest');
                    assert.deepEqual([archive.release, archive.repository, archive.commit, archive.sha256],
                        [release.tag, release.repository, release.commit, release.assets['grammar.sqlite']],
                        ruleID + ' publisher archive');
                }
                assert.deepEqual(examples, [...corpus, example], ruleID);
                counts.publisherExamples++;
            } else {
                assert.deepEqual(examples, corpus, ruleID);
            }
            if (exampleReview) {
                assert.deepEqual(client.getLessonExamples(ruleID), enrichedPath ? examples : corpus,
                    'Unexpected SQLite lesson examples for ' + ruleID);
                if (examples.length) counts.lessonsWithExamples++;
            }
            const hits = lookupLessonSources(bundle, row, registrySHA256);
            assert.deepEqual(hits.map(h => h.entry.referenceID), expected[0].references, ruleID);
            const indexed = new Map(results.map(r => [r.entry.referenceID, r]));
            for (const { source, entry } of hits) {
                const canonical = indexed.get(entry.referenceID);
                assert.deepEqual(source, canonical.source);
                const { id, ...reference } = refs.get(entry.referenceID);
                const { ruleID: _, ruleVersion: version, bindings: placements, relationships, ...fields } = canonical.entry;
                if (source.id === 'ninjal') delete fields.formations;
                assert.deepEqual(entry, { ...reference, ...fields }, id);
            }
            const shared = queryShared(ruleID);
            const expectedShared = hits.flatMap(({ source, entry }) => {
                const others = registry.bindings
                    .filter(b => b.ruleID !== ruleID && b.readerLanguage === 'en' &&
                        b.references.includes(entry.referenceID))
                    .map(({ ruleID, ruleVersion }) => ({ ruleID, ruleVersion }))
                    .sort((a, b) => a.ruleID < b.ruleID ? -1 : a.ruleID > b.ruleID ? 1 : 0);
                return others.length ? [{ source, entry, others }] : [];
            });
            assert.deepEqual(shared, expectedShared, 'Shared references for ' + ruleID);
            counts.rulesSharingSources = (counts.rulesSharingSources ?? 0) + Number(shared.length > 0);
            counts.sharedReferenceLinks = (counts.sharedReferenceLinks ?? 0) +
                shared.reduce((total, group) => total + group.others.length, 0);
            counts.lessonSources = (counts.lessonSources ?? 0) + hits.length;
        }
        if (new Set(results.map(r => r.source.id)).size > 1) counts.multiSourceRules++;
        for (const { source, entry } of results) {
            const coverage = bySource.get(source.id);
            coverage.rules.add(ruleID);
            coverage.references.add(entry.referenceID);
            coverage.placements++;
            const ref = refs.get(entry.referenceID);
            assert.equal(source.id, ref.sourceID, entry.referenceID);
            if (entry.usageExamples !== undefined) {
                assert.equal(source.id, 'wiktionary', entry.referenceID);
                assert.deepEqual(entry.usageExamples.map(pair => pair.line), ref.selector.exampleLines, entry.referenceID);
                illustratedLessons.add(ruleID);
                counts.wiktionaryExamplePlacements += entry.usageExamples.length;
                if (!illustratedSenses.has(entry.referenceID)) {
                    counts.wiktionaryExamples += entry.usageExamples.length;
                    illustratedSenses.add(entry.referenceID);
                }
            }
            if (source.id === 'takoboto' && entry.senseEvidence) {
                for (const proof of entry.senseEvidence) {
                    assert.ok(results.some(r => r.source.id === 'ninjal' &&
                        r.entry.referenceID === proof.senseReferenceID), 'Unbound JGram evidence ' + entry.referenceID);
                    counts.jgramEvidence = (counts.jgramEvidence ?? 0) + 1;
                }
            }
            const fields = {
                takoboto: ['entryID', 'title', 'sourceURL', 'senseEvidence'],
                wiktionary: ['pageTitle', 'pageID', 'revision', 'wikitextSHA256', 'selector',
                    'title', 'reviewedAt', 'targetLanguage', 'contentLanguage'],
                ninjal: ['member', 'memberSHA256', 'sense', 'title'],
                jlse: ['answerID', 'revisionNumber', 'revisionGUID', 'bodySHA256', 'author', 'authorID', 'selector',
                    'reviewedAt', 'targetLanguage', 'contentLanguage'],
            }[source.id === 'jawiktionary' ? 'wiktionary' : source.id];
            for (const key of fields) assert.deepEqual(entry[key], ref[key], entry.referenceID + ' ' + key);
        }
        const hits = client.getJGramHistory(ruleID, history);
        assert.deepEqual(client.getJGramHistory(ruleID, indexedHistory), hits, ruleID + ' indexed history');
        assert.deepEqual(client.getWiktionaryDefinitions(ruleID, indexedJapanese),
            client.getWiktionaryDefinitions(ruleID, jaWiki), ruleID + ' indexed Japanese Wiktionary');
        const expectedHits = expectedHistory.get(ruleID);
        assert.deepEqual(hits.map(h => h.capture.captureKey), [...expectedHits.keys()].map(c => c.captureKey), ruleID);
        for (const hit of hits) {
            assert.equal(hit.source, history.source);
            assert.equal(hit.direct, hit.capture.currentBinding?.ruleID === ruleID);
            for (const field of historyFields) {
                assert.deepEqual(hit[field], expectedHits.get(hit.capture)[field], ruleID + ' ' + field);
            }
            if (withComments) counts.incomingCommentMentions += hit.commentLinks.length;
            if (hit.direct) counts.directCaptures++;
        }
        counts.placements += results.length;
        counts.rules++;
    }
    if (exampleReview) {
        assert.equal(counts.publisherExamples, Object.keys(exampleReview).length, 'Unverified publisher examples');
        assert.equal(counts.lessonsWithExamples, rows.length, 'Missing lesson examples');
        assert.equal(counts.lessonsWithExamples, 660, 'Unexpected example coverage');
    }
    assert.equal(counts.rules, rules.size, 'Unresolved registry rules');
    assert.equal(counts.placements, jgram.entries.length + wiki.entries.length + jaWiki.entries.length + answers.entries.length +
        ninjal.entries.reduce((n, e) => n + e.bindings.length, 0), 'Unexpected unbound placements');
    assert.equal(counts.directCaptures, history.captures.filter(c => c.currentBinding).length, 'Unresolved JGram captures');
    counts.wiktionaryIllustratedSenses = illustratedSenses.size;
    counts.wiktionaryIllustratedLessons = illustratedLessons.size;
    assert.equal(counts.wiktionaryExamples,
        registry.references.reduce((n, ref) => n + (ref.selector?.exampleLines?.length ?? 0), 0),
        'Missing Wiktionary examples');
    counts.bySource = Object.fromEntries(Array.from(bySource, ([id, { rules, references, placements }]) =>
        [id, { rules: rules.size, references: references.size, placements }]));
    console.log(JSON.stringify({ ...counts, uniqueGuideURLs: uniqueLinks.size }));
} finally {
    client.close();
}
