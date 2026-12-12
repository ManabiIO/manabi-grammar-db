import { describe, expect, it } from 'vitest';
import { lookupLessonSources } from '../dist/index.js';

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
