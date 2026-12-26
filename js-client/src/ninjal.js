import reviews from '../../references/ninjal-comparisons.json' with { type: 'json' };

// Match both wave dashes, preserving all other spelling and sense distinctions.
const normalize = value => value.replaceAll('～', '〜');

export function indexNinjalComparisons(entries) {
    const labels = new Map();
    const ids = new Set();
    for (const entry of entries) {
        if (!entry || typeof entry !== 'object' ||
            !entry.title?.trim() || !entry.member?.endsWith('.xml') || ids.has(entry.referenceID) ||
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

    function reviewedCandidates(entry, link, review) {
        const label = normalize(link.label);
        switch (review.via) {
        case 'reciprocalSenses':
        case 'usageSenses': {
            const hits = candidatesFor(label);
            if (hits.length < 2 || hits.some(e => normalize(e.title) !== label)) return [];
            if (review.via === 'usageSenses') {
                return entry.usageNotes?.includes('事実でも仮定のことでも') && hits.length === 2 &&
                    hits[0].category === '条件｜逆接仮定' && hits[1].category === '条件｜逆接確定' ? hits : [];
            }
            const origins = candidatesFor(entry.title);
            if (origins.length !== 1 || origins[0] !== entry) return [];
            return hits.every(e => e.relationships.some(back =>
                back.kind === link.kind && back.resolution === 'unique-label' &&
                normalize(back.label) === normalize(entry.title) && back.targetReferenceID === entry.referenceID))
                ? hits : [];
        }
        case 'group': {
            const parts = label.split(/[・　]/);
            const groups = parts.map(part => entries.filter(e => normalize(e.title) === part));
            return parts.length > 1 && groups.every(g => g.length === 1) ? groups.flat() : [];
        }
        case 'title':
            return entries.filter(e => normalize(e.title).replace(/^〜/, '') === label.trim().replace(/^〜/, ''));
        case 'reading':
            return entries.filter(e => normalize(e.reading ?? '') === label);
        case 'formation':
        case 'reciprocalTitle': {
            let hits = entries.filter(e => e.title === review.title);
            if (review.via === 'formation' || review.formation !== undefined) {
                hits = hits.filter(e => Array.isArray(e.formations) && e.formations.includes(review.formation));
            }
            if (review.via === 'reciprocalTitle') {
                const origins = candidatesFor(entry.title);
                if (!entry.category || origins.length !== 1 || origins[0] !== entry) return [];
                hits = hits.filter(e => e.category === entry.category && e.relationships.some(back =>
                    back.kind === link.kind && back.resolution === 'unique-label' &&
                    normalize(back.label) === normalize(entry.title) && back.targetReferenceID === entry.referenceID));
            }
            return hits.length === 1 ? hits : [];
        }
        case 'politeForm': {
            const plain = new Map([['〜うか・〜ようか', '〜（よ）うか'], ['〜うか・ようか', '〜（よ）うか'],
                ['〜だろう', '〜だろう']]).get(label);
            if (!plain || entry.category !== review.originCategory) return [];
            const hits = entries.filter(e => e.title === review.title && e.category === review.targetCategory &&
                normalize(e.usage).includes('「' + plain + '」の丁寧'));
            return hits.length === 1 ? hits : [];
        }
        case 'alternativeForm':
            if (!entry.relationships.some(other => other !== link && other.kind === link.kind &&
                review.targets.includes(other.targetReferenceID))) return [];
            return entries.filter(e => normalize(e.alternativeForm ?? '').split('、').includes(label));
        case 'member': {
            if (label !== '〜れる（可能）') return [];
            const options = entries.filter(e => normalize(e.member) === '〜れる・〜られる（可能）.xml');
            return options.some(e => review.targets.includes(e.referenceID) && e.relationships.some(back =>
                back.kind === link.kind && back.targetReferenceID === entry.referenceID)) ? options : [];
        }
        default:
            return [];
        }
    }

    return (entry, link) => {
        if (!link || typeof link !== 'object' || !['similar', 'contrasting'].includes(link.kind) || !link.label?.trim() ||
            !Number.isSafeInteger(link.position) || link.position < 0) {
            throw new Error('Invalid NINJAL comparison');
        }
        let candidates = candidatesFor(link.label);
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
        const grouped = link.resolution === 'reviewed-group';
        const form = link.resolution === 'reviewed-form';
        if ((!grouped && link.targetReferenceIDs !== undefined) ||
            (!grouped && !form && link.reviewedVia !== undefined)) {
            throw new Error('Unexpected NINJAL form metadata for ' + key);
        }
        if (grouped || form) {
            const review = reviews.forms[key];
            const senses = ['reciprocalSenses', 'usageSenses'].includes(review?.via);
            if (!review || resolution !== (senses ? 'ambiguous' : 'unmatched') || link.label !== review.label ||
                grouped !== (senses || review.via === 'group') || link.reviewedVia !== review.via ||
                link.reviewedAt !== (review.reviewedAt ?? reviews.reviewedAt) || review.targets.includes(entry.referenceID)) {
                throw new Error('Unsupported NINJAL form review for ' + key);
            }
            candidates = reviewedCandidates(entry, link, review);
            if (grouped) {
                const group = link.targetReferenceIDs;
                if (!Array.isArray(group) || group.length !== review.targets.length ||
                    candidates.length !== group.length || candidates.some((e, i) =>
                        e.referenceID !== group[i] || group[i] !== review.targets[i])) {
                    throw new Error('Unsupported NINJAL comparison group for ' + key);
                }
            } else {
                target = candidates.find(e => e.referenceID === review.targets[0]);
                if (!target) throw new Error('Missing NINJAL form for ' + key);
            }
            resolution = link.resolution;
        } else if (link.resolution === 'reviewed-sense') {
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
        const targets = grouped ? candidates : target ? [target] : [];
        return { link, target, candidates, targets };
    };
}
