import reviews from '../../references/ninjal-comparisons.json' with { type: 'json' };

// Match both wave dashes, preserving all other spelling and sense distinctions.
const normalize = value => value.replaceAll('～', '〜');

export function indexNinjalComparisons(entries) {
    const labels = new Map();
    const ids = new Set();
    for (const entry of entries) {
        if (!entry.title?.trim() || !entry.member?.endsWith('.xml') || ids.has(entry.referenceID) ||
            !Array.isArray(entry.relationships) || !entry.usage?.trim() || entry.contentLanguage !== 'ja' ||
            !/^[a-f0-9]{64}$/.test(entry.memberSHA256) || !Number.isSafeInteger(entry.sense) || entry.sense < 1 ||
            entry.referenceID !== 'ninjal:' + entry.memberSHA256.slice(0, 16) + '.' + entry.sense) {
            throw new Error('Duplicate or invalid NINJAL sense');
        }
        ids.add(entry.referenceID);
        for (const label of new Set([normalize(entry.title), normalize(entry.member.slice(0, -4))])) {
            if (!labels.has(label)) labels.set(label, []);
            labels.get(label).push(entry);
        }
    }

    function candidatesFor(label) {
        return labels.get(normalize(label)) ?? [];
    }

    function onlyInCategory(label, category) {
        const matches = candidatesFor(label).filter(e => e.category === category);
        return matches.length === 1 ? matches[0] : null;
    }

    return (entry, link) => {
        if (!['similar', 'contrasting'].includes(link.kind) || !link.label?.trim() ||
            !Number.isSafeInteger(link.position) || link.position < 0) {
            throw new Error('Invalid NINJAL comparison');
        }
        const candidates = candidatesFor(link.label);
        let target = null;
        let resolution = candidates.length ? 'ambiguous' : 'unmatched';
        if (candidates.length === 1) {
            target = candidates[0];
            resolution = 'unique-label';
        } else if (candidates.length && entry.category) {
            const same = onlyInCategory(link.label, entry.category);
            if (same && same !== entry && same.relationships.some(back =>
                back.kind === link.kind && onlyInCategory(back.label, entry.category) === entry)) {
                target = same;
                resolution = 'reciprocal-category';
            }
        }
        const key = [entry.referenceID, link.kind, link.position].join('/');
        const reviewedID = reviews.targets[key];
        // Older catalogs can safely retain an unresolved comparison.
        if (link.resolution === 'reviewed-sense') {
            const reviewed = candidates.find(e => e.referenceID === reviewedID);
            if (!reviewed || reviewed === entry || resolution !== 'ambiguous' ||
                link.reviewedAt !== reviews.reviewedAt) {
                throw new Error('Unsupported NINJAL comparison review for ' + key);
            }
            target = reviewed;
            resolution = 'reviewed-sense';
        } else if (link.reviewedAt !== undefined) {
            throw new Error('Unexpected NINJAL comparison review date for ' + key);
        }
        const ids = link.candidateReferenceIDs;
        if (!Array.isArray(ids) || candidates.length !== ids.length ||
            candidates.some((candidate, i) => candidate.referenceID !== ids[i]) ||
            link.resolution !== resolution || link.targetReferenceID !== (target?.referenceID ?? null)) {
            throw new Error('Unsupported NINJAL comparison target for ' + entry.referenceID);
        }
        return { link, target, candidates };
    };
}
