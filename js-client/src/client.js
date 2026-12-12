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
        if (catalog?.schemaVersion !== 1 || !Array.isArray(catalog.entries) ||
            source?.id !== 'wiktionary' || source.licenseID !== 'CC-BY-SA-4.0' ||
            source.licenseURL !== 'https://creativecommons.org/licenses/by-sa/4.0/' ||
            !source.attribution?.trim() || !source.modifications?.trim()) {
            throw new Error('Invalid or unattributed Wiktionary catalog');
        }
        const references = (row.data.referenceBindings ?? [])
            .filter(b => b.readerLanguage === 'en' && b.ruleVersion === row.data.ruleVersion)
            .flatMap(b => b.references.filter(id => id.startsWith('wiktionary:')));
        const matches = catalog.entries.filter(entry => entry.ruleID === ruleID);
        const byID = new Map(matches.map(entry => [entry.referenceID, entry]));
        if (matches.length !== references.length || byID.size !== matches.length) {
            throw new Error('Incomplete or duplicate Wiktionary bindings');
        }
        return references.map(id => {
            const entry = byID.get(id);
            const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent(entry?.pageTitle);
            if (!entry || entry.ruleVersion !== row.data.ruleVersion ||
                entry.contentLanguage !== 'en' || entry.targetLanguage !== row.targetLanguage ||
                !entry.pageTitle || !entry.excerpt?.trim() ||
                !Number.isSafeInteger(entry.revision) || entry.revision < 1 ||
                !/^[0-9a-f]{64}$/.test(entry.wikitextSHA256) ||
                entry.sourceURL !== base + '&oldid=' + entry.revision + '#Japanese' ||
                entry.historyURL !== base + '&action=history') {
                throw new Error('Stale or invalid Wiktionary binding');
            }
            return { source, entry };
        });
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

export default ManabiGrammarDbClient;
