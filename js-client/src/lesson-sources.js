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
    if (selector === 'firstParagraph' || selector === 'firstSentence') return true;
    const tags = (list, allowed) => Array.isArray(list) && list.length <= 3 &&
        Array.from(list).every(tag => allowed.includes(tag));
    if (!selector || Object.keys(selector).length !== 2 || !tags(selector.skip, ['p', 'h2', 'h3'])) return false;
    const { take } = selector;
    if (Array.isArray(take) && take.length === 4) {
        return ['p', 'ul', 'p', 'ul'].every((tag, i) => take[i] === tag);
    }
    return tags(take, ['p', 'h2', 'ul', 'ol', 'pattern', 'linkedList']) && take.length > 0;
}

export function validUsageNotes(entry) {
    const lines = entry.selector?.usageLines;
    const notes = entry.usageNotes;
    if (lines === undefined && notes === undefined) return true;
    return entry.contentLanguage === 'en' && entry.selector?.sectionPath?.[0] === 'Japanese' &&
        Array.isArray(lines) && lines.length > 0 && Array.isArray(notes) && notes.length === lines.length &&
        Array.from(lines).every((line, i) => Number.isSafeInteger(line) && line > (i ? lines[i - 1] : 0) &&
            notes[i]?.line === line && typeof notes[i].text === 'string' && notes[i].text.trim() &&
            !/[<>]/.test(notes[i].text));
}

export function validStackExchangeEntry(entry) {
    const site = 'https://japanese.stackexchange.com';
    return entry.sourceID === 'jlse' && nonempty(entry.excerpt) && nonempty(entry.author) &&
        validSelector(entry.selector) && typeof entry.bodySHA256 === 'string' && /^[a-f0-9]{64}$/.test(entry.bodySHA256) &&
        typeof entry.revisionGUID === 'string' && /^[0-9A-F]{8}(-[0-9A-F]{4}){3}-[0-9A-F]{12}$/.test(entry.revisionGUID) &&
        typeof entry.reviewedAt === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(entry.reviewedAt) &&
        Number.isFinite(Date.parse(entry.reviewedAt)) && new Date(entry.reviewedAt).toISOString().startsWith(entry.reviewedAt) &&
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
            wiktionary: () => entry.excerpt?.trim() && entry.historyURL && entry.selector?.sectionPath?.length && validUsageNotes(entry),
            jawiktionary: () => entry.excerpt?.trim() && entry.historyURL && entry.selector?.sectionPath?.length && validUsageNotes(entry),
        };
        if (!complete[name]()) throw new Error('Incomplete lesson source ' + id);
        return { source, entry };
    });
}

const publisherExamples = {
    'grammar.ja.source.takoboto.1345': {
        ruleVersion: 3, provider: 'Japanese Wikisource', license: ['PDM-1.0', 'publicdomain/mark/1.0'],
        translationOrigin: 'ai', sentenceID: 'wikisource:152341:233-255',
    },
    'grammar.ja.source.takoboto.1598': {
        ruleVersion: 10, provider: 'JGram via Takoboto', license: ['CC-BY-SA-2.0', 'licenses/by-sa/2.0'],
        translationOrigin: 'source-unknown', sentenceID: '6159',
    },
};

const aiPrefix = 'AI translation: ';
const nonempty = value => typeof value === 'string' && Boolean(value.trim());

function validPublisherExample(example, expected) {
    const provenance = example?.provenance;
    const original = provenance?.original;
    const license = provenance?.license;
    const english = example?.translations?.en;
    if (!nonempty(example?.sentence) || !nonempty(example.sourceUrl) || !nonempty(english) ||
        example.translationOrigin !== expected.translationOrigin ||
        provenance?.provider !== expected.provider || !nonempty(provenance.attribution) ||
        !nonempty(provenance.modifications) || license?.id !== expected.license[0] ||
        license.url !== 'https://creativecommons.org/' + expected.license[1] + '/' ||
        original?.language !== 'ja' || original.publishedText !== example.sentence ||
        !/^[0-9a-f]{64}$/.test(original.publishedTextSHA256) ||
        original.sentenceID !== expected.sentenceID || original.url !== example.sourceUrl) {
        return false;
    }
    if (expected.translationOrigin === 'ai') {
        const page = 'https://ja.wikisource.org/w/index.php?title=Page%3AKokubun+taikan+01.pdf%2F81&';
        return english.startsWith(aiPrefix) && nonempty(english.slice(aiPrefix.length)) &&
            provenance.transcription?.revisionID === 152341 &&
            provenance.transcription.historyURL === page + 'action=history' &&
            provenance.transcription.revisionURL === page + 'oldid=152341' &&
            provenance.scan?.leaf === 81 && provenance.scan.printedPage === 78 &&
            nonempty(provenance.scan.recordURL) && !provenance.translation &&
            example.sourceUrl.startsWith(provenance.transcription.revisionURL + '#:~:text=');
    }
    const translation = provenance.translation;
    return !english.trimStart().startsWith(aiPrefix) && provenance.credits === 'julz' &&
        nonempty(provenance.attributionURL) && provenance.archive?.entryID === 1598 &&
        provenance.archive.exampleID === 6159 && translation?.language === 'en' &&
        translation.sentenceID === expected.sentenceID && translation.url === example.sourceUrl &&
        translation.publishedText === english && /^[0-9a-f]{64}$/.test(translation.publishedTextSHA256) &&
        example.sourceUrl === 'https://takoboto.jp/bunpo/1598/#editable_Phrase_6159';
}

function checkPublisherPlacement(id, placement, ruleVersion) {
    const expected = Object.hasOwn(publisherExamples, id) && publisherExamples[id];
    if (!expected || placement?.ruleVersion !== expected.ruleVersion || ruleVersion !== expected.ruleVersion ||
        !Object.hasOwn(placement, 'example') || Object.keys(placement).length !== 2 ||
        !validPublisherExample(placement.example, expected)) {
        throw new Error('Invalid or stale publisher example for ' + id);
    }
}

function validEvidence(value) {
    if (!nonempty(value) || !/^https:\/\/[^/?#]/i.test(value) || /[\s\\\x00-\x1f\x7f]/.test(value)) return false;
    try {
        const url = new URL(value);
        return Boolean(url.hostname) && !url.username && !url.password && url.port !== '0';
    } catch {
        return false;
    }
}

function hasHumanEnglish(example) {
    const origin = example?.translationOrigin;
    const english = example?.translations?.en;
    if (!['human', 'human-reviewed', 'human-original'].includes(origin) ||
        !nonempty(english) || english.trimStart().startsWith(aiPrefix) ||
        !validEvidence(example.translationEvidence)) {
        return false;
    }
    const { provider, original, translation, translationRelation } = example.provenance ?? {};
    const isOriginal = origin === 'human-original';
    if (!nonempty(provider) || translationRelation !== (isOriginal ? 'english-original' : 'direct')) return false;
    const [en, ja] = isOriginal ? [original, translation] : [translation, original];
    if (ja?.language !== 'ja' || en?.language !== 'en' ||
        ![ja, en].every(c => nonempty(c.sentenceID) && nonempty(c.publishedText) && validEvidence(c.url))) {
        return false;
    }
    // TALPCo annotates Japanese phrase boundaries with spaces in its source file.
    const japanese = provider === 'TALPCo' ? ja.publishedText.replaceAll(' ', '') : ja.publishedText;
    return japanese.trim().normalize('NFC') === example.sentence &&
        en.publishedText.trim().normalize('NFC') === english;
}

// Both SQLite and portable bundles go through the same checks before filtering.
export function lessonExamplesForRow(row, placement, options = {}) {
    if (!options || typeof options !== 'object' || Array.isArray(options) ||
        (options.humanEnglishOnly !== undefined && typeof options.humanEnglishOnly !== 'boolean')) {
        throw new TypeError('Expected an options object with optional boolean humanEnglishOnly');
    }
    if (!row) return [];
    const { ruleID, ruleVersion, exampleSentences, info } = row.data;
    let examples = exampleSentences ?? [];
    if (placement !== undefined) {
        checkPublisherPlacement(ruleID, placement, ruleVersion);
        const linked = Object.values(info ?? {}).some(sections =>
            sections.Guides?.some(guide => guide.exampleLink === true && guide.url === placement.example.sourceUrl));
        if (examples.length || !linked) {
            throw new Error('Conflicting, stale or unlinked publisher example for ' + ruleID);
        }
        examples = [placement.example];
    }
    return options.humanEnglishOnly ? examples.filter(hasHumanEnglish) : examples;
}

export function lookupLessonExamples(bundle, row, registrySHA256, options) {
    lookupLessonSources(bundle, row, registrySHA256);
    const { ruleID } = row.data;
    const placements = bundle.sourceExamples;
    if (placements === undefined) return lessonExamplesForRow(row, undefined, options);
    const expectedIDs = Object.keys(publisherExamples);
    if (!placements || typeof placements !== 'object' || Array.isArray(placements) ||
        Object.keys(placements).length !== expectedIDs.length ||
        !expectedIDs.every(id => Object.hasOwn(placements, id))) {
        throw new Error('Invalid publisher example coverage');
    }
    for (const id of expectedIDs) {
        checkPublisherPlacement(id, placements[id], bundle.lessons[id]?.ruleVersion);
    }
    return lessonExamplesForRow(row, Object.hasOwn(placements, ruleID) ? placements[ruleID] : undefined, options);
}

// Shared citations identify other lessons covered by the same exact passage.
// They do not add publisher declarations to the relationship graph.
export function indexSharedLessonSources(bundle, rows, registrySHA256) {
    const byLesson = new Map();
    const byReference = new Map();
    for (const row of rows) {
        const hits = lookupLessonSources(bundle, row, registrySHA256);
        const { ruleID, ruleVersion } = row.data;
        if (byLesson.has(ruleID) || !Number.isSafeInteger(ruleVersion) || ruleVersion < 1 ||
            new Set(hits.map(hit => hit.entry.referenceID)).size !== hits.length) {
            throw new Error('Duplicate or invalid shared citation binding for ' + ruleID);
        }
        byLesson.set(ruleID, hits);
        for (const { entry } of hits) {
            if (!byReference.has(entry.referenceID)) byReference.set(entry.referenceID, []);
            byReference.get(entry.referenceID).push({ ruleID, ruleVersion });
        }
    }
    if (!byLesson.size || Object.keys(bundle.lessons).length !== byLesson.size) {
        throw new Error('Expected a complete set of lesson rows');
    }
    for (const matches of byReference.values()) {
        matches.sort((a, b) => a.ruleID < b.ruleID ? -1 : a.ruleID > b.ruleID ? 1 : 0);
    }
    return ruleID => {
        const hits = byLesson.get(ruleID);
        if (!hits) throw new Error('Unknown lesson ' + ruleID);
        return hits.flatMap(({ source, entry }) => {
            const others = byReference.get(entry.referenceID)
                .filter(other => other.ruleID !== ruleID)
                .map(other => ({ ...other }));
            return others.length ? [{ source, entry, others }] : [];
        });
    };
}
