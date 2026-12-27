import { lessonExamplePreviewForRow, lessonExamplesForRow, validStackExchangeEntry, validWiktionaryAnnotations } from './lesson-sources.js';
import { validCommentLink } from './relationship-graph.js';
import { indexNinjalComparisons } from './ninjal.js';
import { openReadonlySnapshot } from './snapshot.js';
export { indexNinjalComparisons } from './ninjal.js';
export { ManabiJmdictLexiconClient } from './lexicon.js';

const SELECT_ALL = `
    SELECT targetLanguage, headword, variant, data
    FROM grammar
    ORDER BY targetLanguage, headword, variant
`;

const SELECT_ONE = `
    SELECT targetLanguage, headword, variant, data
    FROM grammar
    WHERE targetLanguage = ? AND headword = ? AND variant = ?
    LIMIT 1
`;

const SELECT_RELATIONSHIPS = `
    SELECT originReferenceID, originRuleID, originRuleVersion,
           targetReferenceID, targetRuleID, targetRuleVersion, position,
           sourceID, sourceName, attribution, licenseID, licenseURL, sourceURL,
           attributionURL, archiveTag, archiveCommit, archiveSHA256, archiveURL
    FROM grammar_relationships
    WHERE originRuleID = ?
    ORDER BY position, targetReferenceID
`;

const SELECT_INCOMING_RELATIONSHIPS = `
    SELECT originReferenceID, originRuleID, originRuleVersion,
           targetReferenceID, targetRuleID, targetRuleVersion, position,
           sourceID, sourceName, attribution, licenseID, licenseURL, sourceURL,
           attributionURL, archiveTag, archiveCommit, archiveSHA256, archiveURL
    FROM grammar_relationships
    WHERE targetRuleID = ?
    ORDER BY originRuleID, position, originReferenceID
`;

const SELECT_GUIDES_BY_RULE = `
    SELECT contentLocale, guideIndex, name, url, recommended, exampleLink
    FROM grammar_guides
    WHERE ruleID = ?
    ORDER BY contentLocale, guideIndex
`;

const SELECT_GUIDES_BY_RULE_AND_LOCALE = `
    SELECT contentLocale, guideIndex, name, url, recommended, exampleLink
    FROM grammar_guides
    WHERE ruleID = ? AND contentLocale = ?
    ORDER BY guideIndex
`;

const SELECT_JLPT_WORKBOOKS = `
    SELECT data FROM grammar_jlpt_workbooks WHERE ruleID = ?
    ORDER BY edition, level, mondai, questionID
`;

const SELECT_WORKBOOK_MATCHES = `
    SELECT data FROM grammar_jlpt_workbooks
    WHERE edition = ? AND level = ? AND (? IS NULL OR questionID = ?)
    ORDER BY questionID, ruleID
`;

const SELECT_WORKBOOK_QUESTIONS = `
    SELECT data FROM grammar_jlpt_questions
    WHERE edition = ? AND level = ? AND (? IS NULL OR questionID = ?)
    ORDER BY questionID
`;

const SELECT_JLPT_LEVEL = `
    SELECT ruleID, ruleVersion, referenceID, sourceJLPTLevel, sourceURL, credits, sourceData,
           reviewedAt, titleSHA256, jmdictId, guideName
    FROM grammar_jlpt_levels
    WHERE ruleID = ? ORDER BY citationIndex
`;

const SELECT_BY_REFERENCE_ID = `
    SELECT DISTINCT g.targetLanguage, g.headword, g.variant, g.data
    FROM grammar_reference_bindings AS b
    JOIN grammar AS g
      ON g.targetLanguage = b.targetLanguage
     AND g.headword = b.headword
     AND g.variant = b.variant
    WHERE b.referenceID = ?
    ORDER BY g.targetLanguage, g.headword, g.variant
`;

const SELECT_BY_RULE_ID = `
    SELECT targetLanguage, headword, variant, data
    FROM grammar
    WHERE json_extract(data, '$.ruleID') = ?
    LIMIT 2
`;

const SELECT_BY_JMDICT_ID = `
    SELECT targetLanguage, headword, variant, data
    FROM grammar
    WHERE json_extract(data, '$.jmdictId') = ?
      AND json_extract(data, '$.jmdictId') IS NOT NULL
    ORDER BY targetLanguage, headword, variant
`;

const SELECT_BY_JMDICT_COMBO = `
    SELECT DISTINCT g.targetLanguage, g.headword, g.variant, g.data
    FROM grammar_jmdict_mappings AS m
    JOIN grammar AS g
      ON g.targetLanguage = m.targetLanguage AND g.headword = m.headword AND g.variant = m.variant
    WHERE m.comboKey = ?
    ORDER BY g.targetLanguage, g.headword, g.variant
`;

const SELECT_BY_ANY_JMDICT_ID = `
    SELECT DISTINCT g.targetLanguage, g.headword, g.variant, g.data
    FROM grammar_jmdict_mappings AS m
    JOIN grammar AS g
      ON g.targetLanguage = m.targetLanguage AND g.headword = m.headword AND g.variant = m.variant
    WHERE m.jmdictID = ?
      AND (? = 1 OR m.comboLength = 1)
    ORDER BY g.targetLanguage, g.headword, g.variant
`;

const SELECT_JMDICT_MAPPINGS_BY_RULE = `
    SELECT mappingIndex, position, jmdictID, comboKey, form
    FROM grammar_jmdict_mappings
    WHERE ruleID = ?
    ORDER BY mappingIndex, position
`;

const SELECT_JGRAM_ARCHIVE = `
    SELECT archiveSHA256, attributionURL
    FROM grammar_relationships
    LIMIT 1
`;

const SELECT_PUBLISHER_EXAMPLE = `
    SELECT ruleVersion, data FROM lesson_source_examples WHERE ruleID = ?
`;

const SELECT_EXAMPLE_VARIANTS = `
    SELECT exampleIndex, form, guideURLs
    FROM grammar_example_variants
    WHERE ruleID = ?
    ORDER BY exampleIndex
`;

function encodeRfc3986(value) {
    return encodeURIComponent(value).replace(/[!'()*]/g, ch => '%' + ch.charCodeAt(0).toString(16).toUpperCase());
}

function parseRow(row) {
    const [targetLanguage, headword, variant, data] = row;
    return { targetLanguage, headword, variant, data: JSON.parse(data) };
}

const CATALOG_INDEXES = new WeakMap();

function deepCloneFreeze(value, active = new WeakSet()) {
    if (value === null || typeof value !== 'object') return value;
    if (active.has(value)) throw new TypeError('Catalog contains a circular reference');
    active.add(value);
    try {
        if (Array.isArray(value)) {
            const copy = value.map(item => deepCloneFreeze(item, active));
            return Object.freeze(copy);
        }
        const copy = {};
        for (const [key, val] of Object.entries(value)) {
            copy[key] = deepCloneFreeze(val, active);
        }
        return Object.freeze(copy);
    } finally {
        active.delete(value);
    }
}

function validateCapture(capture, seen) {
    if (!capture || typeof capture !== 'object' ||
        !/^[a-f0-9]{64}$/.test(capture.captureKey) || seen.has(capture.captureKey) ||
        !/^\d{14}$/.test(capture.archiveTimestamp) ||
        !/^http:\/\/(?:www\.)?jgram\.org(?::80)?\/pages\/viewOne\.php\?tagE=[^&#\s]+(?:&date=2015-2-24)?$/.test(capture.sourceURL) ||
        capture.archiveURL !== 'https://web.archive.org/web/' + capture.archiveTimestamp + 'id_/' + capture.sourceURL ||
        !Array.isArray(capture.notes) || !Array.isArray(capture.relationships) || !Array.isArray(capture.noteLinks)) {
        throw new Error('Invalid or duplicate JGram capture');
    }
    seen.add(capture.captureKey);
    const comments = capture.commentLinks;
    if (comments !== undefined && (!Array.isArray(comments) ||
        comments.some(link => !validCommentLink(link, capture)))) {
        throw new Error('Invalid JGram discussion reference');
    }
}

function validateAndIndexCatalog(catalog) {
    if (catalog?.schemaVersion !== 1 || !catalog.source || typeof catalog.source !== 'object') {
        throw new Error('Invalid or unsupported grammar catalog');
    }
    const id = catalog.source.id;
    if (id === 'takoboto' || id === 'wiktionary' || id === 'jawiktionary' || id === 'jlse') {
        if (!Array.isArray(catalog.entries)) throw new Error('Invalid catalog entries');
        const byRuleID = new Map();
        for (const entry of catalog.entries) {
            if (!entry || typeof entry !== 'object' || typeof entry.ruleID !== 'string') continue;
            let list = byRuleID.get(entry.ruleID);
            if (!list) {
                list = [];
                byRuleID.set(entry.ruleID, list);
            }
            list.push(entry);
        }
        return { kind: id, byRuleID };
    }
    if (id === 'ninjal') {
        if (!Array.isArray(catalog.entries)) throw new Error('Invalid NINJAL catalog entries');
        const byRuleID = new Map();
        for (const entry of catalog.entries) {
            if (!entry || typeof entry !== 'object' || !Array.isArray(entry.bindings)) {
                throw new Error('Invalid or stale NINJAL binding');
            }
            for (const binding of entry.bindings) {
                if (typeof binding?.ruleID !== 'string') continue;
                let list = byRuleID.get(binding.ruleID);
                if (!list) {
                    list = [];
                    byRuleID.set(binding.ruleID, list);
                }
                list.push({ entry, binding });
            }
        }
        return { kind: 'ninjal', byRuleID, resolveComparison: null };
    }
    if (id === 'jgram-wayback') {
        if (!Array.isArray(catalog.captures)) throw new Error('Invalid JGram history captures');
        const seen = new Set();
        const byRuleID = new Map();
        const addRule = (ruleID, capture) => {
            if (typeof ruleID !== 'string') return;
            let list = byRuleID.get(ruleID);
            if (!list) {
                list = [];
                byRuleID.set(ruleID, list);
            }
            if (list[list.length - 1] !== capture) list.push(capture);
        };
        for (const capture of catalog.captures) {
            validateCapture(capture, seen);
            addRule(capture.currentBinding?.ruleID, capture);
            for (const link of capture.relationships) addRule(link?.targetBinding?.ruleID, capture);
            for (const link of capture.noteLinks) addRule(link?.targetBinding?.ruleID, capture);
            for (const link of capture.commentLinks ?? []) addRule(link.targetBinding?.ruleID, capture);
        }
        return { kind: 'jgram-wayback', byRuleID };
    }
    throw new Error('Unsupported grammar catalog source');
}

export class ManabiGrammarDbClient {
    #db;
    #stmts = new Map();
    #rowCache = new Map();
    #noPublisherTable = false;
    #jgramArchive;

    constructor(db) {
        this.#db = db;
    }

    static async fromUint8Array(bytes) {
        return new ManabiGrammarDbClient(await openReadonlySnapshot(bytes, `${SELECT_ALL} LIMIT 0`));
    }

    static async fromFile(filePath) {
        const { readFile } = await import('node:fs/promises');
        return this.fromUint8Array(await readFile(filePath));
    }

    static prepareCatalog(catalog) {
        if (CATALOG_INDEXES.has(catalog)) return catalog;
        const frozen = deepCloneFreeze(catalog);
        const index = validateAndIndexCatalog(frozen);
        CATALOG_INDEXES.set(frozen, index);
        return frozen;
    }

    #requireDb() {
        if (!this.#db) throw new Error('Grammar database is closed.');
        return this.#db;
    }

    #statement(sql) {
        const db = this.#requireDb();
        let stmt = this.#stmts.get(sql);
        if (!stmt) {
            stmt = db.prepare(sql);
            this.#stmts.set(sql, stmt);
        }
        return stmt;
    }

    all() {
        const stmt = this.#statement(SELECT_ALL);
        try {
            const rows = [];
            while (stmt.step()) rows.push(parseRow(stmt.get([])));
            return rows;
        } finally {
            stmt.reset(true);
        }
    }

    get(targetLanguage, headword, variant = 1) {
        if (typeof targetLanguage !== 'string' || typeof headword !== 'string') {
            throw new TypeError('targetLanguage and headword must be strings');
        }
        if (!Number.isSafeInteger(variant) || variant < 1) {
            throw new RangeError('variant must be a positive integer');
        }
        const stmt = this.#statement(SELECT_ONE);
        try {
            stmt.bind([targetLanguage, headword, variant]);
            return stmt.step() ? parseRow(stmt.get([])) : null;
        } finally {
            stmt.reset(true);
        }
    }

    search(predicate) {
        if (typeof predicate !== 'function') throw new TypeError('predicate must be a function');
        return this.all().filter(predicate);
    }

    getByRuleID(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        const stmt = this.#statement(SELECT_BY_RULE_ID);
        try {
            stmt.bind([ruleID]);
            if (!stmt.step()) return null;
            const entry = parseRow(stmt.get([]));
            if (stmt.step()) throw new Error('Ambiguous grammar rule identity');
            return entry;
        } finally { stmt.reset(true); }
    }

    // Internal-only cache for immutable catalog-resolution lookups; never returned directly to callers.
    #getRowInternal(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        this.#requireDb();
        if (this.#rowCache.has(ruleID)) return this.#rowCache.get(ruleID);
        const row = this.getByRuleID(ruleID);
        this.#rowCache.set(ruleID, row);
        return row;
    }

    getLessonExamples(ruleID, options) {
        const row = this.getByRuleID(ruleID);
        return lessonExamplesForRow(row, row && this.#publisherPlacement(ruleID), options);
    }

    getLessonExamplePreview(ruleID, options) {
        const row = this.getByRuleID(ruleID);
        return lessonExamplePreviewForRow(row, row && this.#publisherPlacement(ruleID), options);
    }

    #publisherPlacement(ruleID) {
        if (this.#noPublisherTable) return undefined;
        let stmt;
        try {
            stmt = this.#statement(SELECT_PUBLISHER_EXAMPLE);
        } catch (error) {
            if (/no such table: lesson_source_examples\b/i.test(error.message)) {
                // The snapshot is immutable. Avoid failing a prepare on every base lesson.
                this.#noPublisherTable = true;
                return undefined;
            }
            throw error;
        }
        try {
            stmt.bind([ruleID]);
            let placement;
            if (stmt.step()) {
                const [ruleVersion, data] = stmt.get([]);
                placement = { ruleVersion, example: JSON.parse(data) };
                if (stmt.step()) throw new Error('Ambiguous publisher example for ' + ruleID);
            }
            return placement;
        } finally { stmt.reset(true); }
    }

    getExampleVariants(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        let stmt;
        try {
            stmt = this.#statement(SELECT_EXAMPLE_VARIANTS);
        } catch (error) {
            if (/no such table: grammar_example_variants/i.test(error.message)) {
                const row = this.#getRowInternal(ruleID);
                if (!row) return [];
                const variants = [];
                (row.data.exampleSentences ?? []).forEach((example, exampleIndex) => {
                    if (example?.illustratedVariant && typeof example.illustratedVariant === 'object') {
                        variants.push({
                            exampleIndex,
                            form: example.illustratedVariant.form,
                            guideURLs: [...(example.illustratedVariant.guideURLs ?? [])],
                        });
                    }
                });
                return variants;
            }
            throw error;
        }
        try {
            stmt.bind([ruleID]);
            const variants = [];
            while (stmt.step()) {
                const [exampleIndex, form, guideURLs] = stmt.get([]);
                variants.push({ exampleIndex, form, guideURLs: JSON.parse(guideURLs) });
            }
            return variants;
        } finally { stmt.reset(true); }
    }

    getGuides(ruleID, contentLocale) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        if (contentLocale !== undefined && typeof contentLocale !== 'string') {
            throw new TypeError('contentLocale must be a string');
        }
        const sql = contentLocale === undefined ? SELECT_GUIDES_BY_RULE : SELECT_GUIDES_BY_RULE_AND_LOCALE;
        let stmt;
        try {
            stmt = this.#statement(sql);
        } catch (error) {
            if (/no such (?:table: grammar_guides|column: exampleLink)/i.test(error.message)) {
                const row = this.getByRuleID(ruleID);
                if (!row) return [];
                const locales = contentLocale === undefined
                    ? Object.keys(row.data.info ?? {}).sort()
                    : (row.data.info?.[contentLocale] ? [contentLocale] : []);
                return locales.flatMap(locale => (row.data.info[locale]?.Guides ?? []).map((guide, guideIndex) => ({
                    contentLocale: locale, guideIndex, name: guide.name, url: guide.url,
                    recommended: Boolean(guide.recommended), exampleLink: Boolean(guide.exampleLink)
                })));
            }
            throw error;
        }
        try {
            stmt.bind(contentLocale === undefined ? [ruleID] : [ruleID, contentLocale]);
            const guides = [];
            while (stmt.step()) {
                const [locale, guideIndex, name, url, recommended, exampleLink] = stmt.get([]);
                guides.push({ contentLocale: locale, guideIndex, name, url,
                    recommended: Boolean(recommended), exampleLink: Boolean(exampleLink) });
            }
            return guides;
        } finally { stmt.reset(true); }
    }

    getJLPTWorkbookAppearances(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        return this.#workbookRows(SELECT_JLPT_WORKBOOKS, [ruleID]);
    }

    getJLPTWorkbookMatches(edition, level, questionID) {
        return this.#workbookLookup(SELECT_WORKBOOK_MATCHES, edition, level, questionID);
    }

    getJLPTWorkbookQuestions(edition, level, questionID) {
        return this.#workbookLookup(SELECT_WORKBOOK_QUESTIONS, edition, level, questionID);
    }

    #workbookLookup(sql, edition, level, questionID) {
        if (!Number.isSafeInteger(edition) || edition < 1) {
            throw new RangeError('edition must be a positive integer');
        }
        if (typeof level !== 'string' || !/^N[1-5]$/.test(level)) {
            throw new RangeError('level must be N1 through N5');
        }
        if (questionID !== undefined && (!Number.isSafeInteger(questionID) || questionID < 1)) {
            throw new RangeError('questionID must be a positive integer');
        }
        const id = questionID ?? null;
        return this.#workbookRows(sql, [edition, level, id, id]);
    }

    #workbookRows(sql, params) {
        let stmt;
        try {
            stmt = this.#statement(sql);
        } catch (error) {
            if (/no such table: grammar_jlpt_(?:workbooks|questions)\b/i.test(error.message)) return [];
            throw error;
        }
        try {
            stmt.bind(params);
            const results = [];
            while (stmt.step()) results.push(JSON.parse(stmt.get([])[0]));
            return results;
        } finally { stmt.reset(true); }
    }

    getJLPTLevel(ruleID) {
        return this.getJLPTLevels(ruleID)[0] ?? null;
    }

    getJLPTLevels(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        let stmt;
        try {
            stmt = this.#statement(SELECT_JLPT_LEVEL);
        } catch (error) {
            if (/no such table: grammar_jlpt_levels\b/i.test(error.message)) return [];
            throw error;
        }
        try {
            stmt.bind([ruleID]);
            const levels = [];
            while (stmt.step()) {
                const [id, ruleVersion, referenceID, sourceJLPTLevel, sourceURL, credits, sourceData,
                    reviewedAt, titleSHA256, jmdictId, guideName] = stmt.get([]);
                const source = JSON.parse(sourceData);
                const common = { ruleID: id, ruleVersion, referenceID, sourceJLPTLevel, sourceURL, source };
                levels.push(source.id === 'takoboto' ? { ...common, kind: 'archive', credits }
                    : { ...common, kind: 'guide', guideName, reviewedAt, titleSHA256, ...(jmdictId ? { jmdictId } : {}) });
            }
            return levels;
        } finally { stmt.reset(true); }
    }

    getByReferenceID(referenceID) {
        if (typeof referenceID !== 'string') throw new TypeError('referenceID must be a string');
        let stmt;
        try {
            stmt = this.#statement(SELECT_BY_REFERENCE_ID);
        } catch (error) {
            if (/no such table: grammar_reference_bindings/i.test(error.message)) {
                return this.search(row => Boolean(
                    row.data.referenceBindings?.some(binding => binding.references?.includes(referenceID))
                ));
            }
            throw error;
        }
        try {
            stmt.bind([referenceID]);
            const rows = [];
            while (stmt.step()) rows.push(parseRow(stmt.get([])));
            return rows;
        } finally { stmt.reset(true); }
    }

    getByJmdictID(jmdictId) {
        if (!Number.isSafeInteger(jmdictId) || jmdictId < 1 || jmdictId > 2147483647) {
            throw new RangeError('jmdictId must be a positive 32-bit integer');
        }
        const stmt = this.#statement(SELECT_BY_JMDICT_ID);
        try {
            stmt.bind([jmdictId]);
            const rows = [];
            while (stmt.step()) rows.push(parseRow(stmt.get([])));
            return rows;
        } finally { stmt.reset(true); }
    }

    getByJmdictCombo(jmdictIds) {
        if (!Array.isArray(jmdictIds) || jmdictIds.length < 1 || jmdictIds.length > 6 ||
            !jmdictIds.every(id => Number.isSafeInteger(id) && id >= 1 && id <= 2147483647)) {
            throw new RangeError('jmdictIds must be a non-empty array of 1 to 6 positive 32-bit integers');
        }
        const stmt = this.#statement(SELECT_BY_JMDICT_COMBO);
        try {
            stmt.bind([jmdictIds.join('+')]);
            const rows = [];
            while (stmt.step()) rows.push(parseRow(stmt.get([])));
            return rows;
        } finally { stmt.reset(true); }
    }

    getByAnyJmdictID(jmdictId, { includeCombos = true } = {}) {
        if (!Number.isSafeInteger(jmdictId) || jmdictId < 1 || jmdictId > 2147483647) {
            throw new RangeError('jmdictId must be a positive 32-bit integer');
        }
        const stmt = this.#statement(SELECT_BY_ANY_JMDICT_ID);
        try {
            stmt.bind([jmdictId, includeCombos ? 1 : 0]);
            const rows = [];
            while (stmt.step()) rows.push(parseRow(stmt.get([])));
            return rows;
        } finally { stmt.reset(true); }
    }

    getJmdictMappings(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        const stmt = this.#statement(SELECT_JMDICT_MAPPINGS_BY_RULE);
        try {
            stmt.bind([ruleID]);
            const grouped = new Map();
            while (stmt.step()) {
                const [mappingIndex, _pos, jmdictID, comboKey, form] = stmt.get([]);
                let entry = grouped.get(mappingIndex);
                if (!entry) {
                    entry = { mappingIndex, ids: [], comboKey, ...(form ? { form } : {}) };
                    grouped.set(mappingIndex, entry);
                }
                entry.ids.push(jmdictID);
            }
            return [...grouped.values()];
        } finally { stmt.reset(true); }
    }

    // A caller supplies the separately distributed catalog from a trusted build.
    getSourceEntry(ruleID, catalog) {
        const row = this.#getRowInternal(ruleID);
        if (!row) return null;
        const source = catalog?.source;
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.entries) ||
            source?.id !== 'takoboto' || source.licenseID !== 'CC-BY-SA-2.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/2.0/' ||
            !source.attribution?.trim() || !source.release?.assets?.['grammar.sqlite']) {
            throw new Error('Invalid or unattributed grammar source catalog');
        }
        const prepared = CATALOG_INDEXES.get(catalog);
        const matches = prepared?.kind === 'takoboto'
            ? (prepared.byRuleID.get(ruleID) ?? [])
            : catalog.entries.filter(entry => entry?.ruleID === ruleID);
        if (!matches.length) return null;
        const [entry] = matches;
        const bound = row.data.referenceBindings?.some(binding =>
            binding.ruleVersion === entry.ruleVersion && binding.references.includes(entry.referenceID));
        if (matches.length !== 1 || entry.ruleVersion !== row.data.ruleVersion ||
            entry.referenceID !== 'takoboto:' + entry.entryID || !bound || !entry.sourceURL) {
            throw new Error('Ambiguous or stale grammar source binding');
        }
        return { source, entry };
    }

    getWiktionaryDefinitions(ruleID, catalog) {
        const row = this.#getRowInternal(ruleID);
        if (!row) return [];
        const source = catalog?.source;
        const japanese = source?.id === 'jawiktionary';
        const edition = japanese ? 'ja' : 'en';
        const fragment = japanese ? '' : '#Japanese';
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.entries) ||
            (!japanese && source?.id !== 'wiktionary') || source.licenseID !== 'CC-BY-SA-4.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/4.0/' ||
            !source.attribution?.trim() || !source.modifications?.trim()) {
            throw new Error('Invalid or unattributed Wiktionary catalog');
        }
        const references = (row.data.referenceBindings ?? [])
            .filter(b => b.readerLanguage === 'en' && b.ruleVersion === row.data.ruleVersion)
            .flatMap(b => b.references.filter(id => id.startsWith(source.id + ':')));
        const prepared = CATALOG_INDEXES.get(catalog);
        const matches = prepared?.kind === source.id
            ? (prepared.byRuleID.get(ruleID) ?? [])
            : catalog.entries.filter(entry => entry?.ruleID === ruleID);
        const byID = new Map(matches.map(entry => [entry.referenceID, entry]));
        if (matches.length !== references.length || byID.size !== matches.length) {
            throw new Error('Incomplete or duplicate Wiktionary bindings');
        }
        return references.map(id => {
            const entry = byID.get(id);
            const pageTitle = typeof entry?.pageTitle === 'string' ? entry.pageTitle : '';
            const base = 'https://' + edition + '.wiktionary.org/w/index.php?title=' + encodeRfc3986(pageTitle);
            if (!entry || entry.ruleVersion !== row.data.ruleVersion ||
                entry.contentLanguage !== edition || entry.targetLanguage !== row.targetLanguage ||
                !pageTitle || !entry.excerpt?.trim() ||
                !Number.isSafeInteger(entry.revision) || entry.revision < 1 ||
                !/^[0-9a-f]{64}$/.test(entry.wikitextSHA256) ||
                !validWiktionaryAnnotations(entry) ||
                entry.sourceURL !== base + '&oldid=' + entry.revision + fragment ||
                entry.historyURL !== base + '&action=history') {
                throw new Error('Stale or invalid Wiktionary binding');
            }
            return { source, entry };
        });
    }

    getNinjalSenses(ruleID, catalog) {
        const row = this.#getRowInternal(ruleID);
        if (!row) return [];
        const source = catalog?.source;
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.entries) ||
            source?.id !== 'ninjal' || source.licenseID !== 'CC-BY-4.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by/4.0/' ||
            source.sourceURL !== 'https://doi.org/10.15084/0002000610' ||
            source.archiveSHA256 !== '21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9' ||
            !source.attribution?.trim() || !source.modifications?.trim() || !source.attributionURL) {
            throw new Error('Invalid or unattributed NINJAL catalog');
        }
        const ids = (row.data.referenceBindings ?? [])
            .filter(b => b.ruleVersion === row.data.ruleVersion && b.readerLanguage === 'en')
            .flatMap(b => b.references.filter(id => id.startsWith('ninjal:')));
        const matches = new Map();
        const prepared = CATALOG_INDEXES.get(catalog);
        const pairs = prepared?.kind === 'ninjal'
            ? (prepared.byRuleID.get(ruleID) ?? [])
            : (() => {
                const collected = [];
                for (const entry of catalog.entries) {
                    if (!entry || typeof entry !== 'object' || !Array.isArray(entry.bindings)) {
                        throw new Error('Invalid or stale NINJAL binding');
                    }
                    for (const binding of entry.bindings) {
                        if (binding?.ruleID === ruleID) collected.push({ entry, binding });
                    }
                }
                return collected;
            })();
        for (const { entry, binding } of pairs) {
            if (binding.ruleVersion !== row.data.ruleVersion || !ids.includes(entry.referenceID) ||
                matches.has(entry.referenceID) || !entry.usage?.trim() || entry.contentLanguage !== 'ja' ||
                !entry.member?.endsWith('.xml') || !/^[a-f0-9]{64}$/.test(entry.memberSHA256) ||
                !Number.isSafeInteger(entry.sense) || entry.sense < 1 ||
                entry.referenceID !== 'ninjal:' + entry.memberSHA256.slice(0, 16) + '.' + entry.sense) {
                throw new Error('Invalid or stale NINJAL binding');
            }
            matches.set(entry.referenceID, { source, entry, binding });
        }
        if (matches.size !== ids.length) throw new Error('Incomplete NINJAL bindings');
        return ids.map(id => matches.get(id));
    }

    getNinjalComparisons(ruleID, catalog) {
        const origins = this.getNinjalSenses(ruleID, catalog);
        if (!origins.length) return [];
        const prepared = CATALOG_INDEXES.get(catalog);
        let resolve;
        if (prepared?.kind === 'ninjal') {
            prepared.resolveComparison ??= indexNinjalComparisons(catalog.entries);
            resolve = prepared.resolveComparison;
        } else {
            resolve = indexNinjalComparisons(catalog.entries);
        }
        return origins.flatMap(origin => {
            if (!Array.isArray(origin.entry.relationships)) throw new Error('Duplicate or invalid NINJAL sense');
            return origin.entry.relationships.map(link => ({
                ...origin, ...resolve(origin.entry, link),
            }));
        });
    }

    getStackExchangeAnswers(ruleID, catalog) {
        const row = this.#getRowInternal(ruleID);
        if (!row) return [];
        const source = catalog?.source;
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.entries) || source?.id !== 'jlse' ||
            source.licenseID !== 'CC-BY-SA-4.0' || source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/4.0/' ||
            !source.attribution?.trim() || !source.modifications?.trim()) {
            throw new Error('Invalid or unattributed Stack Exchange catalog');
        }
        const ids = (row.data.referenceBindings ?? [])
            .filter(b => b.ruleVersion === row.data.ruleVersion && b.readerLanguage === 'en')
            .flatMap(b => b.references.filter(id => id.startsWith('jlse:')));
        const prepared = CATALOG_INDEXES.get(catalog);
        const matches = prepared?.kind === 'jlse'
            ? (prepared.byRuleID.get(ruleID) ?? [])
            : catalog.entries.filter(entry => entry?.ruleID === ruleID);
        const byID = new Map(matches.map(entry => [entry.referenceID, entry]));
        if (matches.length !== ids.length || byID.size !== ids.length) {
            throw new Error('Duplicate or incomplete Stack Exchange bindings');
        }
        return ids.map(id => {
            const entry = byID.get(id);
            if (!entry || entry.ruleVersion !== row.data.ruleVersion || entry.contentLanguage !== 'en' ||
                entry.targetLanguage !== row.targetLanguage || !validStackExchangeEntry(entry)) {
                throw new Error('Invalid or stale Stack Exchange binding');
            }
            return { source, entry };
        });
    }

    // Historical annotations and inline cross-references have separate provenance.
    getJGramHistory(ruleID, catalog) {
        const row = this.#getRowInternal(ruleID);
        if (!row) return [];
        const source = catalog?.source;
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.captures) ||
            source?.id !== 'jgram-wayback' || source.licenseID !== 'CC-BY-SA-2.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/2.0/' ||
            !source.attribution?.trim() || !source.modifications?.trim()) {
            throw new Error('Invalid or unattributed historical JGram catalog');
        }
        if (this.#jgramArchive === undefined) {
            const stmt = this.#statement(SELECT_JGRAM_ARCHIVE);
            try {
                this.#jgramArchive = stmt.step() ? stmt.get([]) : null;
            } finally { stmt.reset(true); }
        }
        if (!this.#jgramArchive) throw new Error('Missing JGram archive identity');
        const [digest, attributionURL] = this.#jgramArchive;
        if (digest !== source.release?.assets?.['grammar.sqlite'] || attributionURL !== source.attributionURL) {
            throw new Error('Historical JGram archive mismatch');
        }

        const matches = binding => {
            if (binding?.ruleID !== ruleID) return false;
            if (binding.ruleVersion !== row.data.ruleVersion ||
                binding.referenceID !== 'takoboto:' + binding.entryID ||
                !row.data.referenceBindings?.some(b => b.ruleVersion === binding.ruleVersion &&
                    b.references.includes(binding.referenceID))) {
                throw new Error('Stale historical JGram binding');
            }
            return true;
        };
        const prepared = CATALOG_INDEXES.get(catalog);
        const result = [];
        const captures = prepared?.kind === 'jgram-wayback'
            ? (prepared.byRuleID.get(ruleID) ?? []) : catalog.captures;
        const seen = new Set();
        for (const capture of captures) {
            validateCapture(capture, seen);
            const direct = matches(capture.currentBinding);
            const relationships = capture.relationships.filter(link => matches(link.targetBinding));
            const noteLinks = capture.noteLinks.filter(link => matches(link.targetBinding));
            const commentLinks = capture.commentLinks?.filter(link => matches(link.targetBinding));
            if (direct || relationships.length || noteLinks.length || commentLinks?.length) {
                if ((direct && capture.sourceEntryID !== capture.currentBinding.entryID) ||
                    capture.notes.some(note => !note.credits?.trim() || !note.text?.trim())) {
                    throw new Error('Uncredited or mismatched JGram capture');
                }
                const hit = { source, capture, direct, relationships, noteLinks };
                if (commentLinks) hit.commentLinks = commentLinks;
                result.push(hit);
            }
        }
        return result;
    }

    getRelatedEntries(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        let stmt;
        try {
            stmt = this.#statement(SELECT_RELATIONSHIPS);
        } catch (error) {
            // Older snapshots predate the additive graph table.
            if (/no such table: grammar_relationships/i.test(error.message)) return [];
            throw error;
        }
        try {
            stmt.bind([ruleID]);
            const targets = new Map();
            let origin = null;
            let source = null;
            while (stmt.step()) {
                const [originReferenceID, originRuleID, originRuleVersion,
                    targetReferenceID, targetRuleID, targetRuleVersion, position,
                    sourceID, sourceName, attribution, licenseID, licenseURL, sourceURL,
                    attributionURL, archiveTag, archiveCommit, archiveSHA256, archiveURL] = stmt.get([]);
                origin ??= { referenceID: originReferenceID, ruleID: originRuleID, ruleVersion: originRuleVersion };
                source ??= {
                    id: sourceID, name: sourceName, attribution, licenseID, licenseURL,
                    attributionURL, archive: { tag: archiveTag, commit: archiveCommit,
                        sha256: archiveSHA256, url: archiveURL }
                };
                let target = targets.get(targetReferenceID);
                if (!target) {
                    target = { referenceID: targetReferenceID, ruleID: targetRuleID,
                        ruleVersion: targetRuleVersion, sourceURL, positions: [] };
                    targets.set(targetReferenceID, target);
                }
                target.positions.push(position);
            }
            return origin ? { origin, source, targets: [...targets.values()] } : [];
        } finally { stmt.reset(true); }
    }

    getIncomingRelatedEntries(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        let stmt;
        try {
            stmt = this.#statement(SELECT_INCOMING_RELATIONSHIPS);
        } catch (error) {
            if (/no such table: grammar_relationships/i.test(error.message)) return [];
            throw error;
        }
        try {
            stmt.bind([ruleID]);
            const origins = new Map();
            let target = null;
            let source = null;
            while (stmt.step()) {
                const [originReferenceID, originRuleID, originRuleVersion,
                    targetReferenceID, targetRuleID, targetRuleVersion, position,
                    sourceID, sourceName, attribution, licenseID, licenseURL, sourceURL,
                    attributionURL, archiveTag, archiveCommit, archiveSHA256, archiveURL] = stmt.get([]);
                target ??= {
                    referenceID: targetReferenceID, ruleID: targetRuleID,
                    ruleVersion: targetRuleVersion, sourceURL
                };
                source ??= {
                    id: sourceID, name: sourceName, attribution, licenseID, licenseURL,
                    attributionURL, archive: { tag: archiveTag, commit: archiveCommit,
                        sha256: archiveSHA256, url: archiveURL }
                };
                let origin = origins.get(originReferenceID);
                if (!origin) {
                    origin = { referenceID: originReferenceID, ruleID: originRuleID,
                        ruleVersion: originRuleVersion, positions: [] };
                    origins.set(originReferenceID, origin);
                }
                origin.positions.push(position);
            }
            return target ? { target, source, origins: [...origins.values()] } : [];
        } finally { stmt.reset(true); }
    }

    close() {
        if (this.#db) {
            for (const stmt of this.#stmts.values()) stmt.finalize();
            this.#stmts.clear();
            this.#rowCache.clear();
            this.#jgramArchive = undefined;
            this.#db.close();
            this.#db = null;
        }
    }
}

export { indexSharedLessonSources, lookupLessonExamplePreview, lookupLessonExamples, lookupLessonSources } from './lesson-sources.js';
export { indexCitationGroups, indexNinjalCategories, indexReferenceGraph, lookupRelationshipGraph } from './relationship-graph.js';
export default ManabiGrammarDbClient;
