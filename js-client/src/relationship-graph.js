// Query a trusted, separately built relationship graph without opening SQLite.
// Keep the result shape and ordering in sync with query_relationship_graph.py.
const kinds = new Map([
    ['related', 'takoboto'],
    ['similar', 'ninjal'], ['contrasting', 'ninjal'],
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

function graphView(graph, kind) {
    if (graph?.schemaVersion !== 1 || (kind !== null && !kinds.has(kind))) {
        throw new Error('Unsupported relationship graph version or kind');
    }
    const sources = new Map(), positions = new Map(), references = new Map();

    function reference(id) {
        if (references.has(id)) return references.get(id);
        const ref = requireRecord(graph.references, id);
        const source = requireRecord(graph.sources, ref.sourceID);
        const ninjal = source.id === 'ninjal';
        if (source.id !== ref.sourceID || !id.startsWith(source.id + ':') ||
            source.licenseID !== (ninjal ? 'CC-BY-4.0' : 'CC-BY-SA-2.0') ||
            source.licenseURL !== (ninjal ? 'https://creativecommons.org/licenses/by/4.0/' :
                'https://creativecommons.org/licenses/by-sa/2.0/') ||
            !source.attribution?.trim() || !source.modifications?.trim() || !source.attributionURL) {
            throw new Error('Invalid relationship source: ' + id);
        }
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
                !(link.sourceID === 'jgram-wayback' && r.sourceID === 'takoboto'))) {
            throw new Error('Invalid relationship position: ' + key);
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

export function lookupRelationshipGraph(graph, ruleID, kind = null) {
    const view = graphView(graph, kind);
    const rule = requireRecord(graph.rules, ruleID);

    function lesson(id) {
        const { ruleVersion, targetLanguage, headword, variant } = requireRecord(graph.rules, id);
        return { ruleVersion, targetLanguage, headword, variant };
    }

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
                    if (!neighbors.has(other)) neighbors.set(other, { ...lesson(other), positions: [] });
                    neighbors.get(other).positions.push(key);
                }
            }
            if (!found.size) withoutNeighbor.push(key);
        }
        return { neighbors: Object.fromEntries(neighbors), withoutNeighbor };
    }

    const outgoing = direction('outgoing'), incoming = direction('incoming');
    return { ruleID, lesson: lesson(ruleID), ...view.records(), outgoing, incoming };
}
