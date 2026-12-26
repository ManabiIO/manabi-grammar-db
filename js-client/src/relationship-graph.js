// Query a trusted, separately built relationship graph without opening SQLite.
// Keep the result shape and ordering in sync with query_relationship_graph.py.
import wikiUsage from '../../references/wiktionary-usage-links.json' with { type: 'json' };
import wikiSeeAlso from '../../references/wiktionary-see-also.json' with { type: 'json' };
import glossReview from '../../references/jgram-gloss-mentions.json' with { type: 'json' };

const kinds = new Map([
    ['synonym', 'wiktionary'], ['antonym', 'wiktionary'], ['usage-mention', 'wiktionary'], ['see-also', 'wiktionary'],
    ['related', 'takoboto'], ['gloss-mention', 'takoboto'],
    ['similar', 'ninjal'], ['contrasting', 'ninjal'], ['usage-link', 'ninjal'], ['alternative-form', 'ninjal'],
    ['archived-related', 'jgram-wayback'], ['note-link', 'jgram-wayback'], ['comment-link', 'jgram-wayback'],
]);

function requireRecord(records, id) {
    if (!records || typeof id !== 'string' || !Object.hasOwn(records, id) || !records[id]) {
        throw new Error('Missing relationship graph record: ' + id);
    }
    return records[id];
}

const jgramPage = /^http:\/\/(?:www\.)?jgram\.org(?::80)?\/pages\/viewOne\.php\?tagE=[^&#\s]+(?:&date=2015-2-24)?$/;

function validDestination(link, origin, targets) {
    const target = targets[0];
    if (link.targetCaptureKey === null) return !target || target.sourceID === 'takoboto';
    return target?.sourceID === 'jgram-wayback' && target.captureKey === link.targetCaptureKey &&
        target.label === link.targetLabel && target.collection === origin.collection;
}

function checkAnnotation(key, link, origin, targets) {
    if (link.annotation === undefined && link.annotationReviewedAt === undefined) return;
    if (link.kind !== 'archived-related' || targets.length !== 1 ||
        !Number.isSafeInteger(link.position) || link.position < 0 ||
        key !== [link.originReferenceID, link.kind, link.position].join('/') ||
        typeof link.annotation !== 'string' || /[<\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]/.test(link.annotation) ||
        !link.credits?.trim() || !link.annotation.endsWith(' [' + link.credits + ']') ||
        !/^\d{4}-\d{2}-\d{2}$/.test(link.annotationReviewedAt) ||
        !/^\d{14}$/.test(origin.archiveTimestamp) ||
        !validDestination(link, origin, targets) || !jgramPage.test(origin.sourceURL) ||
        new URL(origin.sourceURL).searchParams.get('tagE') !== origin.label ||
        origin.archiveURL !== 'https://web.archive.org/web/' + origin.archiveTimestamp + 'id_/' + origin.sourceURL) {
        throw new Error('Invalid JGram relationship annotation: ' + key);
    }
}

export function validCommentLink(link, origin) {
    return typeof link?.credits === 'string' && !!link.credits.trim() &&
        Number.isSafeInteger(link.commentPosition) && link.commentPosition >= 0 &&
        Number.isSafeInteger(link.position) && link.position >= 0 &&
        typeof link.targetPageURL === 'string' && jgramPage.test(link.targetPageURL) &&
        new URL(link.targetPageURL).searchParams.get('tagE') === link.targetLabel &&
        link.targetLabel !== origin.label && !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]/.test(link.targetLabel + link.credits);
}

function checkComment(key, link, origin, targets) {
    if (!validCommentLink(link, origin) ||
        key !== [link.originReferenceID, link.kind, link.commentPosition, link.position].join('/') ||
        targets.length > 1 || !validDestination(link, origin, targets)) {
        throw new Error('Invalid JGram discussion reference: ' + key);
    }
}

function checkWikiReference(id, ref, source) {
    const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent(ref.pageTitle);
    const path = ref.selector?.definitionPath;
    if (source.attributionURL !== 'https://en.wiktionary.org/' ||
        !ref.pageTitle?.trim() || !ref.title?.trim() ||
        ![ref.pageID, ref.revision].every(n => Number.isSafeInteger(n) && n > 0) ||
        !/^[0-9a-f]{64}$/.test(ref.wikitextSHA256) || ref.selector?.sectionPath?.[0] !== 'Japanese' ||
        !Array.isArray(path) || !path.length || !path.every(n => Number.isSafeInteger(n) && n > 0) ||
        ref.sourceURL !== base + '&oldid=' + ref.revision + '#Japanese' ||
        ref.historyURL !== base + '&action=history') {
        throw new Error('Invalid Wiktionary relationship reference: ' + id);
    }
}

function checkWikiPosition(key, link, targets) {
    const [target] = targets;
    const kana = link.targetReferenceIDs[0] === 'wiktionary:ja-seizei-limit' &&
        target?.pageTitle === '精々' && link.label === 'せいぜい';
    const fields = ['qualifier', 'reading', 'romanization', 'register', 'gloss'];
    if (!Number.isSafeInteger(link.position) || link.position < 0 ||
        !Number.isSafeInteger(link.sourceLine) || link.sourceLine < 2 ||
        key !== [link.originReferenceID, link.kind, link.position].join('/') ||
        !/^\d{4}-\d{2}-\d{2}$/.test(link.reviewedAt) ||
        typeof link.label !== 'string' || !/^[ぁ-ゖァ-ヺ一-龯々ー]+$/.test(link.label) ||
        fields.some(k => k in link && (typeof link[k] !== 'string' ||
            !link[k].trim() || /[<>{}\[\]|\x00-\x1f]/.test(link[k]))) ||
        targets.length > 1 || (target && target.pageTitle !== link.label && !kana)) {
        throw new Error('Invalid Wiktionary declaration: ' + key);
    }
}

function checkWikiMention(key, link, origin, targets) {
    const note = origin.usageNote;
    const pin = wikiUsage.notes[link.originReferenceID];
    const span = pin?.mentions[link.position];
    if (!span || targets.length !== 1 || !targets[0].bindings.length || !origin.bindings.length ||
        link.targetReferenceIDs[0] !== span.target || link.mentionStart !== span.start ||
        link.sourceLine !== pin.line || link.reviewedAt !== wikiUsage.reviewedAt ||
        !Array.isArray(origin.selector.usageLines) || !origin.selector.usageLines.includes(pin.line) ||
        note?.line !== pin.line || note.sha256 !== pin.sha256 || note.reviewedAt !== link.reviewedAt ||
        typeof note.text !== 'string' || /[<>\x00-\x1f\x7f\ufffd]/.test(note.text) ||
        Array.from(note.text).slice(span.start, span.start + Array.from(link.label).length).join('') !== link.label) {
        throw new Error('Invalid Wiktionary usage mention: ' + key);
    }
}

function checkWikiSeeAlso(key, link, targets) {
    const section = wikiSeeAlso.sections[link.originReferenceID];
    const term = section?.terms[link.position];
    if (!term || link.headingLine !== section.headingLine ||
        link.sourceLine !== term.line || term.label !== link.label ||
        link.reviewedAt !== wikiSeeAlso.reviewedAt ||
        targets.length !== (term.target ? 1 : 0) ||
        (term.target && link.targetReferenceIDs[0] !== term.target)) {
        throw new Error('Invalid Wiktionary See also declaration: ' + key);
    }
}

function checkGloss(key, link, origin, targets, source) {
    const note = origin.glossCitation;
    const pin = glossReview.notes[link.originReferenceID];
    const span = pin?.mentions[link.position];
    if (!pin || !span || !Number.isSafeInteger(link.position) || link.position < 0 ||
        source.release?.assets?.['grammar.sqlite'] !== glossReview.archiveSHA256 ||
        key !== [link.originReferenceID, link.kind, link.position].join('/') ||
        note?.language !== 'ja' || note.position !== pin.notePosition || note.sha256 !== pin.sha256 ||
        origin.sourceURL !== 'https://takoboto.jp/bunpo/' + link.originReferenceID.slice(9) + '/' ||
        note.reviewedAt !== glossReview.reviewedAt || typeof note.entryCredits !== 'string' ||
        !note.entryCredits.trim() || /[<\x00-\x1f\x7f\ufffd]/.test(note.entryCredits) ||
        typeof note.text !== 'string' || /[<\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]/.test(note.text) ||
        span.start !== link.mentionStart || typeof link.label !== 'string' || !link.label.trim() ||
        Array.from(note.text).slice(span.start, span.start + span.length).join('') !== link.label ||
        Array.from(link.label).length !== span.length || targets.length !== 1 ||
        link.targetReferenceIDs[0] !== span.target || !targets[0].bindings.length) {
        throw new Error('Invalid JGram gloss mention: ' + key);
    }
}

function checkUsage(key, link, origin, targets) {
    const citation = origin.usageCitation;
    const quote = citation && Array.from(citation.text.matchAll(/「([^「」]+)」/g))[citation.quotePosition];
    const label = quote?.[1].split(/[・、]/)[link.position];
    if (!label || label !== link.label || !['usage', 'usageNotes'].includes(citation.field) ||
        !Number.isSafeInteger(citation.quotePosition) || !Number.isSafeInteger(link.position) ||
        !/^[0-9a-f]{64}$/.test(citation.sha256) || !/^\d{4}-\d{2}-\d{2}$/.test(citation.reviewedAt) ||
        key !== [link.originReferenceID, link.kind, link.position].join('/') || targets.length > 1 ||
        targets.some(t => t === origin || t.title.replaceAll('～', '〜') !== label.replaceAll('～', '〜'))) {
        throw new Error('Invalid NINJAL usage citation: ' + key);
    }
}

function checkAlternative(key, link, origin, targets, candidates) {
    const normalize = s => s?.replaceAll('～', '〜');
    const label = origin.alternativeForm?.split('、')[link.position];
    const same = candidates.filter(ref => ref !== origin && origin.category && ref.category === origin.category);
    const [target] = targets;
    const resolved = target && same.length === 1 && same[0] === target;
    const reciprocal = target?.alternativeForm?.split('、').some(s => normalize(s) === normalize(origin.title));
    const valid = targets.length === 0
        ? link.resolution === (candidates.length ? 'ambiguous' : 'unmatched')
        : targets.length === 1 && resolved && (candidates.length === 1
            ? link.resolution === 'unique-category'
            : link.resolution === 'reciprocal-category' && reciprocal);
    if (!valid || !Number.isSafeInteger(link.position) || link.position < 0 ||
        key !== [link.originReferenceID, link.kind, link.position].join('/') ||
        !label?.trim() || label !== link.label || !Array.isArray(link.candidateReferenceIDs) ||
        new Set(candidates).size !== candidates.length ||
        candidates.some(ref => normalize(ref.title) !== normalize(label))) {
        throw new Error('Invalid NINJAL alternative form: ' + key);
    }
}

function graphView(graph, kind) {
    if (graph?.schemaVersion !== 1 || (kind !== null && !kinds.has(kind))) {
        throw new Error('Unsupported relationship graph version or kind');
    }
    const sources = new Map(), positions = new Map(), references = new Map();

    function reference(id) {
        if (references.has(id)) return references.get(id);
        const ref = requireRecord(graph.references, id);
        const source = requireRecord(graph.sources, ref.sourceID);
        const ninjal = source.id === 'ninjal', wiki = source.id === 'wiktionary';
        const path = wiki ? 'by-sa/4.0' : ninjal ? 'by/4.0' : 'by-sa/2.0';
        if (source.id !== ref.sourceID || !id.startsWith(source.id + ':') ||
            source.licenseID !== (wiki ? 'CC-BY-SA-4.0' : ninjal ? 'CC-BY-4.0' : 'CC-BY-SA-2.0') ||
            source.licenseURL !== 'https://creativecommons.org/licenses/' + path + '/' ||
            !source.attribution?.trim() || !source.modifications?.trim() || !source.attributionURL) {
            throw new Error('Invalid relationship source: ' + id);
        }
        if (wiki) checkWikiReference(id, ref, source);
        for (const binding of ref.bindings) {
            const bound = requireRecord(graph.rules, binding.ruleID);
            if (bound.ruleVersion !== binding.ruleVersion || !bound.referenceIDs.includes(id)) {
                throw new Error('Stale relationship binding: ' + id);
            }
        }
        references.set(id, ref);
        sources.set(source.id, source);
        return ref;
    }

    function position(key) {
        const link = requireRecord(graph.positions, key);
        if (kind !== null && link.kind !== kind) return null;
        const origin = reference(link.originReferenceID);
        const targets = link.targetReferenceIDs.map(reference);
        const candidates = (link.candidateReferenceIDs ?? []).map(reference);
        if (!kinds.has(link.kind) || kinds.get(link.kind) !== link.sourceID || origin.sourceID !== link.sourceID ||
            candidates.some(r => r.sourceID !== link.sourceID) ||
            targets.some(r => r.sourceID !== link.sourceID &&
                !(link.sourceID === 'jgram-wayback' && r.sourceID === 'takoboto') &&
                !(link.kind === 'gloss-mention' && r.sourceID === 'ninjal'))) {
            throw new Error('Invalid relationship position: ' + key);
        }
        if (link.kind === 'gloss-mention') checkGloss(key, link, origin, targets, graph.sources.takoboto);
        if (link.kind === 'alternative-form') checkAlternative(key, link, origin, targets, candidates);
        if (link.kind === 'usage-link') checkUsage(key, link, origin, targets);
        if (link.sourceID === 'wiktionary') {
            checkWikiPosition(key, link, targets);
            if (link.kind === 'usage-mention') checkWikiMention(key, link, origin, targets);
            if (link.kind === 'see-also') checkWikiSeeAlso(key, link, targets);
        }
        checkAnnotation(key, link, origin, targets);
        if (link.kind === 'comment-link') checkComment(key, link, origin, targets);
        positions.set(key, link);
        return { origin, targets };
    }

    function records() {
        return { sources: Object.fromEntries(sources), positions: Object.fromEntries(positions),
            references: Object.fromEntries(references) };
    }
    return { reference, position, records };
}

// Build once for an immutable, trusted graph. Candidate labels are evidence
// only, so they cannot put a position in a reference's incoming index.
export function indexReferenceGraph(graph) {
    if (graph?.schemaVersion !== 1) throw new Error('Unsupported relationship graph version');
    const index = new Map(Object.keys(graph.references).map(id => [id, { outgoing: [], incoming: [] }]));
    function endpoint(id) {
        if (!index.has(id)) throw new Error('Missing relationship graph reference: ' + id);
        return index.get(id);
    }
    for (const [key, link] of Object.entries(graph.positions)) {
        endpoint(link.originReferenceID).outgoing.push(key);
        for (const id of new Set(link.targetReferenceIDs)) endpoint(id).incoming.push(key);
    }
    return (referenceID, kind = null) => {
        const view = graphView(graph, kind);
        view.reference(referenceID);
        const { outgoing, incoming } = endpoint(referenceID);
        const select = key => view.position(key) !== null;
        return { referenceID, outgoing: outgoing.filter(select), incoming: incoming.filter(select), ...view.records() };
    };
}

function lesson(graph, id) {
    const { ruleVersion, targetLanguage, headword, variant } = requireRecord(graph.rules, id);
    return { ruleVersion, targetLanguage, headword, variant };
}

// Browse the publisher's exact sense categories, independently of directed links.
export function indexNinjalCategories(graph) {
    const validated = graphView(graph, null);
    const labels = new Map(Object.keys(graph.rules).map(id => [id, new Set()]));
    const byCategory = new Map();
    for (const [id, ref] of Object.entries(graph.references)) {
        if (ref.sourceID !== 'ninjal') continue;
        validated.reference(id);
        const { category } = ref;
        if (typeof category !== 'string' || !category.trim()) throw new Error('Missing NINJAL category: ' + id);
        if (!byCategory.has(category)) byCategory.set(category, { references: [], lessons: new Set() });
        const group = byCategory.get(category);
        group.references.push(id);
        const seen = new Set();
        for (const { ruleID } of ref.bindings) {
            if (seen.has(ruleID)) throw new Error('Duplicate NINJAL binding: ' + id);
            seen.add(ruleID);
            labels.get(ruleID).add(category);
            group.lessons.add(ruleID);
        }
    }
    return ruleID => {
        const categories = [], references = new Map(), lessons = new Map([[ruleID, lesson(graph, ruleID)]]);
        for (const category of [...labels.get(ruleID)].sort()) {
            const group = byCategory.get(category);
            const referenceIDs = [...group.references].sort(), ruleIDs = [...group.lessons].sort();
            categories.push({ category, referenceIDs, ruleIDs });
            for (const key of referenceIDs) references.set(key, graph.references[key]);
            for (const key of ruleIDs) lessons.set(key, lesson(graph, key));
        }
        return { ruleID, categories, references: Object.fromEntries(references), lessons: Object.fromEntries(lessons),
            sources: categories.length ? { ninjal: graph.sources.ninjal } : {} };
    };
}

// Index co-citations by the actual source list. A list may have no lesson
// of its own. Its targets are not necessarily related to one another.
export function indexCitationGroups(graph) {
    if (graph?.schemaVersion !== 1) throw new Error('Unsupported relationship graph version');
    const scopes = new Map([['note-link', 'notePosition'], ['comment-link', 'commentPosition'],
        ['synonym', 'sourceLine'], ['antonym', 'sourceLine'], ['usage-mention', 'sourceLine'], ['see-also', 'headingLine']]);
    const lists = new Map();
    for (const [key, link] of Object.entries(graph.positions)) {
        const { originReferenceID, kind } = link;
        const scope = scopes.get(kind);
        if (scope && (!Number.isSafeInteger(link[scope]) || link[scope] < 0)) {
            throw new Error('Invalid citation scope: ' + key);
        }
        const id = JSON.stringify([originReferenceID, kind, scope ? link[scope] : null]);
        if (!lists.has(id)) lists.set(id, { originReferenceID, kind, ...(scope && { [scope]: link[scope] }),
            positions: [], targets: new Map() });
        const group = lists.get(id);
        group.positions.push(key);
        for (const ref of new Set(link.targetReferenceIDs)) {
            if (ref === originReferenceID || !requireRecord(graph.references, ref).bindings.length) continue;
            if (!group.targets.has(ref)) group.targets.set(ref, []);
            group.targets.get(ref).push(key);
        }
    }
    const index = new Map();
    for (const { targets, ...list } of lists.values()) {
        if (targets.size < 2) continue;
        const members = new Set();
        for (const ref of targets.keys()) {
            for (const binding of graph.references[ref].bindings) members.add(binding.ruleID);
        }
        if (members.size < 2) continue;
        const group = { ...list, targets: Object.fromEntries(targets) };
        for (const id of members) {
            if (!index.has(id)) index.set(id, []);
            index.get(id).push(group);
        }
    }
    return (ruleID, kind = null) => {
        const view = graphView(graph, kind);
        const lessons = new Map([[ruleID, lesson(graph, ruleID)]]);
        const groups = (index.get(ruleID) ?? []).filter(g => kind === null || kind === g.kind);
        for (const group of groups) {
            for (const key of group.positions) view.position(key);
            for (const ref of Object.keys(group.targets)) {
                for (const { ruleID: id } of view.reference(ref).bindings) lessons.set(id, lesson(graph, id));
            }
        }
        return { ruleID, groups, lessons: Object.fromEntries(lessons), ...view.records() };
    };
}

export function lookupRelationshipGraph(graph, ruleID, kind = null) {
    const view = graphView(graph, kind);
    const rule = requireRecord(graph.rules, ruleID);

    function direction(name) {
        const incoming = name === 'incoming';
        const neighbors = new Map(), withoutNeighbor = [];
        const seen = new Set();
        for (const key of rule[name]) {
            const hit = view.position(key);
            if (!hit) continue;
            const { origin, targets } = hit;
            const local = incoming ? targets : [origin];
            if (seen.has(key) || !local.some(ref => ref.bindings.some(b => b.ruleID === ruleID))) {
                throw new Error('Invalid relationship position: ' + key);
            }
            seen.add(key);
            // Candidates remain available as evidence but cannot supply a neighbor.
            const found = new Set();
            for (const ref of incoming ? [origin] : targets) {
                for (const { ruleID: other } of ref.bindings) {
                    if (other === ruleID || found.has(other)) continue;
                    found.add(other);
                    if (!neighbors.has(other)) neighbors.set(other, { ...lesson(graph, other), positions: [] });
                    neighbors.get(other).positions.push(key);
                }
            }
            if (!found.size) withoutNeighbor.push(key);
        }
        return { neighbors: Object.fromEntries(neighbors), withoutNeighbor };
    }

    const outgoing = direction('outgoing'), incoming = direction('incoming');
    return { ruleID, lesson: lesson(graph, ruleID), ...view.records(), outgoing, incoming };
}
