// The caller verifies the artifact's own digest before parsing. The separate
// registry digest prevents pairing it with a different set of source revisions.
const licenses = {
    takoboto: ['CC-BY-SA-2.0', 'by-sa/2.0', 'en'],
    wiktionary: ['CC-BY-SA-4.0', 'by-sa/4.0', 'en'],
    jawiktionary: ['CC-BY-SA-4.0', 'by-sa/4.0', 'ja'],
    jlse: ['CC-BY-SA-4.0', 'by-sa/4.0', 'en'],
    ninjal: ['CC-BY-4.0', 'by/4.0', 'ja'],
};

function validSelector(selector) {
    if (selector === 'firstParagraph') return true;
    const tags = (list, allowed) => Array.isArray(list) && list.length <= 3 &&
        Array.from(list).every(tag => allowed.includes(tag));
    return selector && Object.keys(selector).length === 2 &&
        tags(selector.skip, ['p', 'h2', 'h3']) && tags(selector.take, ['p', 'h2', 'ul', 'ol']) &&
        selector.take.length > 0;
}

export function validStackExchangeEntry(entry) {
    const site = 'https://japanese.stackexchange.com';
    return entry.excerpt?.trim() && entry.author?.trim() && validSelector(entry.selector) &&
        /^[a-f0-9]{64}$/.test(entry.bodySHA256) &&
        [entry.answerID, entry.authorID, entry.revisionNumber].every(n => Number.isSafeInteger(n) && n > 0) &&
        entry.referenceID === 'jlse:' + entry.answerID + '.' + entry.revisionNumber &&
        entry.sourceURL === site + '/a/' + entry.answerID &&
        entry.authorURL === site + '/users/' + entry.authorID &&
        entry.revisionURL === site + '/revisions/' + entry.answerID + '/' + entry.revisionNumber;
}

export function lookupLessonSources(bundle, row, registrySHA256) {
    if (bundle?.schemaVersion !== 1 || !/^[a-f0-9]{64}$/.test(registrySHA256) ||
        bundle.registrySHA256 !== registrySHA256) {
        throw new Error('Unsupported lesson sources or mismatched reference registry');
    }
    const { ruleID, ruleVersion, referenceBindings } = row?.data ?? {};
    const lesson = bundle.lessons?.[ruleID];
    const binding = referenceBindings?.find(b => b.readerLanguage === 'en');
    if (!lesson || lesson.readerLanguage !== 'en' || lesson.ruleVersion !== ruleVersion ||
        binding?.ruleVersion !== ruleVersion || !Array.isArray(binding?.references) ||
        !binding.references.length || !Array.isArray(lesson.references) ||
        binding.references.length !== lesson.references.length ||
        binding.references.some((id, i) => id !== lesson.references[i])) {
        throw new Error('Missing, stale or reordered lesson sources for ' + ruleID);
    }
    return binding.references.map(id => {
        const entry = bundle.entries?.[id];
        const name = entry?.sourceID;
        const source = bundle.sources?.[name];
        if (!Object.hasOwn(licenses, name) || source?.id !== name || entry.referenceID !== id ||
            !id.startsWith(name + ':') || entry.targetLanguage !== row.targetLanguage) {
            throw new Error('Missing or mismatched lesson reference ' + id);
        }
        const [license, path, language] = licenses[name];
        if (source.licenseID !== license || source.licenseURL !== 'https://creativecommons.org/licenses/' + path + '/' ||
            !source.attribution?.trim() || !source.modifications?.trim() || entry.contentLanguage !== language ||
            !(entry.sourceURL ?? source.sourceURL)?.startsWith('https://')) {
            throw new Error('Uncredited or mislabeled lesson source ' + id);
        }
        const complete = {
            takoboto: () => entry.meaning?.trim() && Object.hasOwn(entry, 'credits') &&
                source.attributionURL && source.release?.assets?.['grammar.sqlite'],
            ninjal: () => entry.usage?.trim() && entry.memberSHA256 && source.attributionURL && source.archiveSHA256,
            jlse: () => validStackExchangeEntry(entry),
            wiktionary: () => entry.excerpt?.trim() && entry.historyURL && entry.selector?.sectionPath?.length,
            jawiktionary: () => entry.excerpt?.trim() && entry.historyURL && entry.selector?.sectionPath?.length,
        };
        if (!complete[name]()) throw new Error('Incomplete lesson source ' + id);
        return { source, entry };
    });
}
