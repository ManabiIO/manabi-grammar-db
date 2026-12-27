import registrySchema from '../../schemas/reference-registry.schema.json' with { type: 'json' };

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
    if (selector && Object.hasOwn(selector, 'path')) {
        const { path, excerptSHA256 } = selector;
        const same = (a, b) => Array.isArray(a) && a.length === b.length && b.every((tag, i) => a[i] === tag);
        return Object.keys(selector).length === 2 && typeof excerptSHA256 === 'string' &&
            /^[a-f0-9]{64}$/.test(excerptSHA256) && path && Object.keys(path).length === 2 &&
            registrySchema.$defs.reviewedAnswerPath.enum.some(({ skip, take }) =>
                same(path.skip, skip) && same(path.take, take));
    }
    const tags = (list, allowed) => Array.isArray(list) && list.length <= 3 &&
        Array.from(list).every(tag => allowed.includes(tag));
    if (!selector || Object.keys(selector).length !== 2 || !tags(selector.skip, ['p', 'h2', 'h3'])) return false;
    const { take } = selector;
    if (Array.isArray(take) && take.length === 4) {
        return ['p', 'ul', 'p', 'ul'].every((tag, i) => take[i] === tag);
    }
    return tags(take, ['p', 'h2', 'ul', 'ol', 'pattern', 'linkedList']) && take.length > 0;
}

function validExamples(entry) {
    const lines = entry.selector?.exampleLines;
    const examples = entry.usageExamples;
    if (lines === undefined && examples === undefined) return true;
    if (entry.contentLanguage !== 'en' || entry.selector?.sectionPath?.[0] !== 'Japanese' ||
        !Array.isArray(lines) || !lines.length || !Array.isArray(examples) || examples.length !== lines.length) {
        return false;
    }
    return Array.from(lines).every((line, i) => {
        const pair = examples[i];
        const en = pair?.translations?.en;
        return Number.isSafeInteger(line) && line > (i ? lines[i - 1] : 0) &&
            pair?.line === line && pair.translationOrigin === 'source-unknown' &&
            Object.keys(pair).length === 4 && nonempty(pair.sentence) && /[一-龯ぁ-ゖァ-ヺ]/u.test(pair.sentence) &&
            nonempty(en) && Object.keys(pair.translations).length === 1 && /[a-z]/i.test(en) &&
            !en.trimStart().startsWith(aiPrefix) && !/[<>{}\[\]\x00-\x1f]/.test(pair.sentence + en);
    });
}

export function validWiktionaryAnnotations(entry) {
    if (!validExamples(entry)) return false;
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
            wiktionary: () => entry.excerpt?.trim() && entry.historyURL && entry.selector?.sectionPath?.length && validWiktionaryAnnotations(entry),
            jawiktionary: () => entry.excerpt?.trim() && entry.historyURL && entry.selector?.sectionPath?.length && validWiktionaryAnnotations(entry),
        };
        if (!complete[name]()) throw new Error('Incomplete lesson source ' + id);
        return { source, entry };
    });
}

const genjiID = 'grammar.ja.source.takoboto.1345';
const legacyPublisherIDs = [genjiID, 'grammar.ja.source.takoboto.1598'];
const previousPublisherExamples = {
    [genjiID]: {
        ruleVersion: 3, provider: 'Japanese Wikisource', license: ['PDM-1.0', 'publicdomain/mark/1.0'],
        translationOrigin: 'ai', sentenceID: 'wikisource:152341:233-255',
    },
    ...Object.fromEntries([
        [1598, 10, 6159, 0, 'julz'],
        [1167, 3, 3003, 3, 'dc, bamboo4'],
        [1226, 3, 5472, 0, 'ogtob'],
        [1267, 5, 897, 1, 'Amatuka'],
        [1792, 3, 8734, 0, 'masakitenchi'],
    ].map(([entryID, ruleVersion, exampleID, examplePosition, credits]) => [
        'grammar.ja.source.takoboto.' + entryID, {
            entryID, ruleVersion, exampleID, examplePosition, credits,
            provider: 'JGram via Takoboto', license: ['CC-BY-SA-2.0', 'licenses/by-sa/2.0'],
            translationOrigin: 'source-unknown', sentenceID: String(exampleID),
            append: entryID !== 1598, focusedGuide: entryID === 1167,
        },
    ])),
};

const ninjalSense = 'ninjal:f59d15f9eec04173.1';
const publisherExamples = {
    ...previousPublisherExamples,
    'grammar.ja.source.takoboto.1618': {
        ruleVersion: 4, append: true, referenceID: ninjalSense,
        provider: '日本語文型データベース (Nihongo Bunkei Database)',
        license: ['CC-BY-4.0', 'licenses/by/4.0'], translationOrigin: 'ai', sentenceID: ninjalSense + ':3:4',
    },
    'grammar.ja.source.takoboto.1796': {
        ruleVersion: 3, append: true, provider: 'Aozora Bunko',
        license: ['PDM-1.0', 'publicdomain/mark/1.0'], translationOrigin: 'ai',
        sentenceID: 'aozora:762:14960:2553-2643',
    },
};

const aiPrefix = 'AI translation: ';
const nonempty = value => typeof value === 'string' && Boolean(value.trim());
const isSHA256 = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);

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
        !isSHA256(original.publishedTextSHA256) ||
        original.sentenceID !== expected.sentenceID || original.url !== example.sourceUrl) {
        return false;
    }
    if (expected.translationOrigin === 'ai') {
        if (!english.startsWith(aiPrefix) || !nonempty(english.slice(aiPrefix.length)) || provenance.translation) {
            return false;
        }
        if (expected.referenceID === ninjalSense) {
            const { archive } = provenance;
            const base = 'https://repository.ninjal.ac.jp/record/2000610/files/';
            return example.sourceUrl === 'https://doi.org/10.15084/0002000610' &&
                provenance.attributionURL === base + 'readme.txt' &&
                archive?.url === base + 'nihongo_bunkei_database20260126.zip' &&
                archive.sha256 === '21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9' &&
                archive.memberSHA256 === 'f59d15f9eec041738e9d618072d12f8c36f9acf728dce3dd869ffa957c5063cf' &&
                archive.member === '〜に越したことはない.xml' && archive.referenceID === ninjalSense &&
                archive.sense === 1 && archive.connection === 3 && archive.exampleSet === 4;
        }
        if (expected.provider === 'Aozora Bunko') {
            const base = 'https://www.aozora.gr.jp/cards/000148/';
            const page = base + 'files/762_14960.html';
            const { transcription } = provenance;
            return example.sourceUrl === page + '#:~:text=' + encodeURIComponent('この方面にかけると') &&
                provenance.attributionURL === base + 'card762.html' && transcription?.url === page &&
                transcription.sha256 === 'bb619709ac4d75c2dc79426db9a4bafd5e861a353180b9670669198f1b564efb' &&
                transcription.updated === '2004-02-27' && transcription.encoding === 'CP932' &&
                Array.isArray(transcription.codePointRange) && transcription.codePointRange.length === 2 &&
                transcription.codePointRange[0] === 2553 && transcription.codePointRange[1] === 2643;
        }
        const page = 'https://ja.wikisource.org/w/index.php?title=Page%3AKokubun+taikan+01.pdf%2F81&';
        return provenance.transcription?.revisionID === 152341 &&
            provenance.transcription.historyURL === page + 'action=history' &&
            provenance.transcription.revisionURL === page + 'oldid=152341' &&
            provenance.scan?.leaf === 81 && provenance.scan.printedPage === 78 &&
            nonempty(provenance.scan.recordURL) &&
            example.sourceUrl.startsWith(provenance.transcription.revisionURL + '#:~:text=');
    }
    const { archive, translation } = provenance;
    if (expected.append && (!archive || archive.examplePosition !== expected.examplePosition ||
        archive.translationPosition !== 0 || !nonempty(archive.release) ||
        !validEvidence(archive.repository) || typeof archive.commit !== 'string' ||
        !/^[0-9a-f]{40}$/.test(archive.commit) || !isSHA256(archive.sha256))) {
        return false;
    }
    return !english.trimStart().startsWith(aiPrefix) && provenance.credits === expected.credits &&
        nonempty(provenance.attributionURL) && archive?.entryID === expected.entryID &&
        archive.exampleID === expected.exampleID &&
        translation?.language === 'en' &&
        translation.sentenceID === expected.sentenceID && translation.url === example.sourceUrl &&
        translation.publishedText === english && isSHA256(translation.publishedTextSHA256) &&
        example.sourceUrl === `https://takoboto.jp/bunpo/${expected.entryID}/#editable_Phrase_${expected.exampleID}`;
}

function checkPublisherPlacement(id, placement, ruleVersion) {
    const expected = Object.hasOwn(publisherExamples, id) && publisherExamples[id];
    if (!expected || placement?.ruleVersion !== expected.ruleVersion || ruleVersion !== expected.ruleVersion ||
        !Object.hasOwn(placement, 'example') || Object.keys(placement).length !== 2 ||
        !validPublisherExample(placement.example, expected)) {
        throw new Error('Invalid or stale publisher example for ' + id);
    }
    return expected;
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
        const { append, focusedGuide, referenceID } = checkPublisherPlacement(ruleID, placement, ruleVersion);
        const { example } = placement;
        const linked = referenceID
            ? row.data.referenceBindings?.some(binding => binding.readerLanguage === 'en' &&
                binding.ruleVersion === ruleVersion && binding.references.includes(referenceID))
            : Object.values(info ?? {}).some(sections =>
                sections.Guides?.some(guide => guide.url === example.sourceUrl &&
                    (focusedGuide || guide.exampleLink === true)));
        // A publisher supplement may follow reviewed variants, whose corpus indices remain unchanged.
        const compatible = Array.isArray(examples) && (append
            ? examples.length > 0 && Array.from(examples).every(item =>
                nonempty(item?.sentence) && item.sentence !== example.sentence && item.sourceUrl !== example.sourceUrl &&
                nonempty(item.illustratedVariant?.form) && Array.isArray(item.illustratedVariant.guideURLs) &&
                item.illustratedVariant.guideURLs.length > 0 && Array.from(item.illustratedVariant.guideURLs).every(nonempty))
            : examples.length === 0);
        if (!compatible || !linked) {
            throw new Error('Conflicting, stale or unlinked publisher example for ' + ruleID);
        }
        examples = [...examples, example];
    }
    return options.humanEnglishOnly ? examples.filter(hasHumanEnglish) : examples;
}

export function lessonExamplePreviewForRow(row, placement, options) {
    const eligible = lessonExamplesForRow(row, placement, options);
    if (eligible.length === 0) return null;
    const corpus = row.data.exampleSentences ?? [];
    if (placement && eligible.at(-1) === placement.example) {
        return { sourceKind: 'publisher', exampleIndex: corpus.length, example: placement.example };
    }
    const example = eligible[0];
    return { sourceKind: 'sentence-db', exampleIndex: corpus.indexOf(example), example };
}

function publisherPlacement(bundle, row, registrySHA256) {
    lookupLessonSources(bundle, row, registrySHA256);
    const { ruleID } = row.data;
    const placements = bundle.sourceExamples;
    if (placements === undefined) return undefined;
    if (!placements || typeof placements !== 'object' || Array.isArray(placements)) {
        throw new Error('Invalid publisher example coverage');
    }
    const count = Object.keys(placements).length;
    const previousIDs = Object.keys(previousPublisherExamples);
    const expectedIDs = count === legacyPublisherIDs.length ? legacyPublisherIDs
        : count === previousIDs.length ? previousIDs : Object.keys(publisherExamples);
    if (count !== expectedIDs.length || !expectedIDs.every(id => Object.hasOwn(placements, id))) {
        throw new Error('Invalid publisher example coverage');
    }
    for (const id of expectedIDs) {
        checkPublisherPlacement(id, placements[id], bundle.lessons[id]?.ruleVersion);
    }
    return Object.hasOwn(placements, ruleID) ? placements[ruleID] : undefined;
}

export function lookupLessonExamples(bundle, row, registrySHA256, options) {
    return lessonExamplesForRow(row, publisherPlacement(bundle, row, registrySHA256), options);
}

export function lookupLessonExamplePreview(bundle, row, registrySHA256, options) {
    return lessonExamplePreviewForRow(row, publisherPlacement(bundle, row, registrySHA256), options);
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
