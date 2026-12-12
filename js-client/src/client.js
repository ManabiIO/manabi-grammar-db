import { validCommentLink } from './relationship-graph.js';
import { indexNinjalComparisons } from './ninjal.js';
import { openReadonlySnapshot } from './snapshot.js';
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

function parseRow(row) {
    const [targetLanguage, headword, variant, data] = row;
    return { targetLanguage, headword, variant, data: JSON.parse(data) };
}

export class ManabiGrammarDbClient {
    #db;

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

    #requireDb() {
        if (!this.#db) throw new Error('Grammar database is closed.');
        return this.#db;
    }

    all() {
        const stmt = this.#requireDb().prepare(SELECT_ALL);
        try {
            const rows = [];
            while (stmt.step()) rows.push(parseRow(stmt.get([])));
            return rows;
        } finally {
            stmt.finalize();
        }
    }

    get(targetLanguage, headword, variant = 1) {
        const stmt = this.#requireDb().prepare(SELECT_ONE);
        try {
            stmt.bind([targetLanguage, headword, variant]);
            return stmt.step() ? parseRow(stmt.get([])) : null;
        } finally {
            stmt.finalize();
        }
    }

    search(predicate) {
        if (typeof predicate !== 'function') throw new TypeError('predicate must be a function');
        return this.all().filter(predicate);
    }

    getByRuleID(ruleID) {
        if (typeof ruleID !== 'string') throw new TypeError('ruleID must be a string');
        const stmt = this.#requireDb().prepare(`
            SELECT targetLanguage, headword, variant, data FROM grammar
            WHERE json_extract(data, '$.ruleID') = ? LIMIT 2
        `);
        try {
            stmt.bind([ruleID]);
            if (!stmt.step()) return null;
            const entry = parseRow(stmt.get([]));
            if (stmt.step()) throw new Error('Ambiguous grammar rule identity');
            return entry;
        } finally { stmt.finalize(); }
    }

    // A caller supplies the separately distributed catalog from a trusted build.
    getSourceEntry(ruleID, catalog) {
        const row = this.getByRuleID(ruleID);
        if (!row) return null;
        const source = catalog?.source;
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.entries) ||
            source?.id !== 'takoboto' || source.licenseID !== 'CC-BY-SA-2.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/2.0/' ||
            !source.attribution || !source.release?.assets?.['grammar.sqlite']) {
            throw new Error('Invalid or unattributed grammar source catalog');
        }
        const matches = catalog.entries.filter(entry => entry.ruleID === ruleID);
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
        const row = this.getByRuleID(ruleID);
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
        const matches = catalog.entries.filter(entry => entry.ruleID === ruleID);
        const byID = new Map(matches.map(entry => [entry.referenceID, entry]));
        if (matches.length !== references.length || byID.size !== matches.length) {
            throw new Error('Incomplete or duplicate Wiktionary bindings');
        }
        return references.map(id => {
            const entry = byID.get(id);
            const base = 'https://' + edition + '.wiktionary.org/w/index.php?title=' + encodeURIComponent(entry?.pageTitle);
            if (!entry || entry.ruleVersion !== row.data.ruleVersion ||
                entry.contentLanguage !== edition || entry.targetLanguage !== row.targetLanguage ||
                !entry.pageTitle || !entry.excerpt?.trim() ||
                !Number.isSafeInteger(entry.revision) || entry.revision < 1 ||
                !/^[0-9a-f]{64}$/.test(entry.wikitextSHA256) ||
                entry.sourceURL !== base + '&oldid=' + entry.revision + fragment ||
                entry.historyURL !== base + '&action=history') {
                throw new Error('Stale or invalid Wiktionary binding');
            }
            return { source, entry };
        });
    }

    getNinjalSenses(ruleID, catalog) {
        const row = this.getByRuleID(ruleID);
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
        for (const entry of catalog.entries) {
            for (const binding of entry.bindings) {
                if (binding.ruleID !== ruleID) continue;
                if (binding.ruleVersion !== row.data.ruleVersion || !ids.includes(entry.referenceID) ||
                    matches.has(entry.referenceID) || !entry.usage?.trim() || entry.contentLanguage !== 'ja' ||
                    !entry.member?.endsWith('.xml') || !/^[a-f0-9]{64}$/.test(entry.memberSHA256) ||
                    !Number.isSafeInteger(entry.sense) || entry.sense < 1 ||
                    entry.referenceID !== 'ninjal:' + entry.memberSHA256.slice(0, 16) + '.' + entry.sense) {
                    throw new Error('Invalid or stale NINJAL binding');
                }
                matches.set(entry.referenceID, { source, entry, binding });
            }
        }
        if (matches.size !== ids.length) throw new Error('Incomplete NINJAL bindings');
        return ids.map(id => matches.get(id));
    }

    getNinjalComparisons(ruleID, catalog) {
        const origins = this.getNinjalSenses(ruleID, catalog);
        if (!origins.length) return [];
        const resolve = indexNinjalComparisons(catalog.entries);
        return origins.flatMap(origin => origin.entry.relationships.map(link => ({
            ...origin, ...resolve(origin.entry, link),
        })));
    }

    getStackExchangeAnswers(ruleID, catalog) {
        const row = this.getByRuleID(ruleID);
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
        const matches = catalog.entries.filter(entry => entry.ruleID === ruleID);
        const byID = new Map(matches.map(entry => [entry.referenceID, entry]));
        if (matches.length !== ids.length || byID.size !== ids.length) {
            throw new Error('Duplicate or incomplete Stack Exchange bindings');
        }
        const site = 'https://japanese.stackexchange.com';
        return ids.map(id => {
            const entry = byID.get(id);
            if (!entry || entry.ruleVersion !== row.data.ruleVersion || !entry.author?.trim() ||
                entry.contentLanguage !== 'en' || entry.targetLanguage !== row.targetLanguage ||
                !entry.excerpt?.trim() || entry.selector !== 'firstParagraph' ||
                !/^[a-f0-9]{64}$/.test(entry.bodySHA256) ||
                !Number.isSafeInteger(entry.authorID) || entry.authorID < 1 ||
                id !== 'jlse:' + entry.answerID + '.' + entry.revisionNumber ||
                entry.sourceURL !== site + '/a/' + entry.answerID ||
                entry.authorURL !== site + '/users/' + entry.authorID ||
                entry.revisionURL !== site + '/revisions/' + entry.answerID + '/' + entry.revisionNumber) {
                throw new Error('Invalid or stale Stack Exchange binding');
            }
            return { source, entry };
        });
    }

    // Historical annotations and inline cross-references have separate provenance.
    getJGramHistory(ruleID, catalog) {
        const row = this.getByRuleID(ruleID);
        if (!row) return [];
        const source = catalog?.source;
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.captures) ||
            source?.id !== 'jgram-wayback' || source.licenseID !== 'CC-BY-SA-2.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/2.0/' ||
            !source.attribution?.trim() || !source.modifications?.trim()) {
            throw new Error('Invalid or unattributed historical JGram catalog');
        }
        const stmt = this.#requireDb().prepare(
            'SELECT archiveSHA256, attributionURL FROM grammar_relationships LIMIT 1'
        );
        try {
            if (!stmt.step()) throw new Error('Missing JGram archive identity');
            const [digest, attributionURL] = stmt.get([]);
            if (digest !== source.release?.assets?.['grammar.sqlite'] || attributionURL !== source.attributionURL) {
                throw new Error('Historical JGram archive mismatch');
            }
        } finally { stmt.finalize(); }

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
        const seen = new Set();
        const result = [];
        for (const capture of catalog.captures) {
            if (!/^[a-f0-9]{64}$/.test(capture.captureKey) || seen.has(capture.captureKey) ||
                !/^\d{14}$/.test(capture.archiveTimestamp) ||
                !/^http:\/\/(?:www\.)?jgram\.org(?::80)?\/pages\/viewOne\.php\?tagE=[^&#\s]+(?:&date=2015-2-24)?$/.test(capture.sourceURL) ||
                capture.archiveURL !== 'https://web.archive.org/web/' + capture.archiveTimestamp + 'id_/' + capture.sourceURL ||
                !Array.isArray(capture.notes) || !Array.isArray(capture.relationships) || !Array.isArray(capture.noteLinks)) {
                throw new Error('Invalid or duplicate JGram capture');
            }
            seen.add(capture.captureKey);
            const direct = matches(capture.currentBinding);
            const relationships = capture.relationships.filter(link => matches(link.targetBinding));
            const noteLinks = capture.noteLinks.filter(link => matches(link.targetBinding));
            const comments = capture.commentLinks;
            if (comments !== undefined && (!Array.isArray(comments) ||
                comments.some(link => !validCommentLink(link, capture)))) {
                throw new Error('Invalid JGram discussion reference');
            }
            const commentLinks = comments?.filter(link => matches(link.targetBinding));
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
            stmt = this.#requireDb().prepare(SELECT_RELATIONSHIPS);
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
        } finally { stmt.finalize(); }
    }

    close() {
        if (this.#db) {
            this.#db.close();
            this.#db = null;
        }
    }
}

export { lookupLessonSources } from './lesson-sources.js';
export { indexReferenceGraph, lookupRelationshipGraph } from './relationship-graph.js';
export default ManabiGrammarDbClient;
