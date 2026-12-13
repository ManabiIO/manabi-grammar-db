import { describe, expect, it } from 'vitest';
import { indexSharedLessonSources, lookupLessonSources } from '../dist/index.js';

const sha = 'a'.repeat(64);
const binding = { readerLanguage: 'en', ruleVersion: 3, references: ['jawiktionary:1.1'] };
const row = { targetLanguage: 'ja', data: { ruleID: 'r', ruleVersion: 3, referenceBindings: [binding] } };
const source = { id: 'jawiktionary', attribution: 'Contributors', modifications: 'Excerpt',
    licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/' };
const entry = { referenceID: binding.references[0], contentLanguage: 'ja', targetLanguage: 'ja',
    sourceID: source.id, sourceURL: 'https://ja.wiktionary.org/', historyURL: 'https://ja.wiktionary.org/',
    excerpt: 'x', selector: { sectionPath: ['日本語'] } };
const bundle = { schemaVersion: 1, registrySHA256: sha, sources: { [source.id]: source },
    lessons: { r: binding }, entries: { [entry.referenceID]: entry } };

describe('portable lesson sources', () => {
    it('keeps the Japanese excerpt with its credit under an English reader binding', () => {
        expect(lookupLessonSources(bundle, row, sha)).toEqual([{ source, entry }]);
    });

    it('rejects unselected usage text on Japanese definitions', () => {
        const b = structuredClone(bundle);
        b.entries[entry.referenceID].usageNotes = [{ line: 1, text: 'A' }];
        expect(() => lookupLessonSources(b, row, sha)).toThrow('Incomplete');
    });

    it('indexes complete versioned rows by exact citation and preserves credits', () => {
        const b = structuredClone(bundle);
        const makeRow = (ruleID, ruleVersion, references) => {
            const other = { ...binding, ruleVersion, references };
            b.lessons[ruleID] = other;
            return { targetLanguage: 'ja', data: { ruleID, ruleVersion, referenceBindings: [other] } };
        };
        const second = makeRow('z', 4, [entry.referenceID]);
        const third = makeRow('a', 5, [entry.referenceID]);
        b.entries['jawiktionary:1.2'] = { ...entry, referenceID: 'jawiktionary:1.2' };
        const isolated = makeRow('i', 6, ['jawiktionary:1.2']);
        const rows = [row, second, third, isolated];
        const shared = indexSharedLessonSources(b, rows, sha);
        expect(shared('r')).toEqual([{ source, entry, others: [
            { ruleID: 'a', ruleVersion: 5 }, { ruleID: 'z', ruleVersion: 4 },
        ] }]);
        expect(shared('i')).toEqual([]);
        expect(() => shared('missing')).toThrow(/Unknown lesson/);
        expect(() => indexSharedLessonSources(b, rows.slice(1), sha)).toThrow(/complete/);
        expect(() => indexSharedLessonSources(b, [...rows, row], sha)).toThrow(/Duplicate/);
        expect(() => indexSharedLessonSources(b, rows, 'b'.repeat(64))).toThrow(/registry/);
        second.data.ruleVersion++;
        expect(() => indexSharedLessonSources(b, rows, sha)).toThrow(/stale/);
    });

    it('fails closed on stale, incomplete or uncredited inputs', () => {
        expect(() => lookupLessonSources(bundle, row, 'f'.repeat(64))).toThrow(/registry/);
        for (const mutate of [
            b => b.lessons.r.ruleVersion++,
            b => b.lessons.r.references.push('extra'),
            b => b.entries = {},
            b => b.sources.jawiktionary.licenseID = 'CC-BY-4.0',
            b => b.sources.jawiktionary.modifications = '',
            b => b.entries[entry.referenceID].historyURL = '',
            b => b.entries[entry.referenceID].contentLanguage = 'en',
        ]) {
            const copy = structuredClone(bundle);
            mutate(copy);
            expect(() => lookupLessonSources(copy, row, sha)).toThrow();
        }
    });
});
