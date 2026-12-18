import { describe, expect, it, beforeAll, afterAll } from 'vitest';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

import { ManabiGrammarDbClient } from '../dist/index.js';
import { readFile } from 'node:fs/promises';
import { Buffer } from 'node:buffer';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

const DB_PATH = join(__dirname, '..', '..', 'dist', 'manabi-grammar.sqlite');

describe('ManabiGrammarDbClient', () => {
  let client;

  beforeAll(async () => {
    client = await ManabiGrammarDbClient.fromFile(DB_PATH);
  });

  afterAll(() => {
    client?.close();
  });

  it('preserves evidence for alternate forms separately from the credited Japanese wording', () => {
    for (const [id, form] of [[1796, 'にかけては'], [1792, 'ったらありゃしない'], [1267, 'ようじゃないか']]) {
      const { data } = client.getByRuleID('grammar.ja.source.takoboto.' + id);
      const item = data.exampleSentences.find(e => e.illustratedVariant?.form === form);
      expect(data.alternativeForms).toContain(form);
      expect(item.sentence).toContain(form);
      expect(item.sentence).toBe(item.provenance.original.publishedText);
      expect(item.illustratedVariant.guideURLs.length).toBeGreaterThan(0);
      for (const url of item.illustratedVariant.guideURLs) expect(data.info.en.Guides.map(g => g.url)).toContain(url);
    }
  });

  it('keeps AI labels visible and publisher English out of every local translation', () => {
    const providers = new Set();
    for (const { data } of client.all()) {
      for (const item of data.exampleSentences ?? []) {
        const labeled = /^AI translation: \S/.test(item.translations?.en);
        expect(labeled, data.ruleID).toBe(item.translationOrigin === 'ai');
        if (!labeled) continue;
        providers.add(item.provenance.provider);
        expect(item).not.toHaveProperty('translationEvidence');
        expect(item.provenance).not.toHaveProperty('translation');
        expect(item.provenance.sentenceDB).not.toHaveProperty('translationID');
      }
    }
    expect(providers.has('Tatoeba')).toBe(true);
    expect(providers.has('NICT Kyoto')).toBe(true);
  });

  it('distinguishes AI translations from the source dialogue in text and metadata', () => {
    const item = client.get('ja', '今から思えば', 1).data.exampleSentences.find(
      e => e.provenance.provider === 'RealPersonaChat'
    );
    expect(item.translationOrigin).toBe('ai');
    expect(item.translations.en).toMatch(/^AI translation: \S/);
    expect(item.provenance.original.publishedText).toBe(item.sentence);
    expect(item.provenance).not.toHaveProperty('translation');
    expect(item.sourceUrl).toContain('realpersonachat.md#dialogue-01744');
  });

  it('retains a guide on every variant and distinguishes the two senses of まいか', () => {
    const provisionalCore = new Set([
      'grammar.ja.aidani.while', 'grammar.ja.atode.after', 'grammar.ja.kamoshirenai.possibility',
      'grammar.ja.kotogadekiru.ability', 'grammar.ja.nodewanaika.rhetorical-conjecture',
      'grammar.ja.saserareru.causative-passive', 'grammar.ja.teiku.aspect',
      'grammar.ja.temo.concessive', 'grammar.ja.temoii.permission',
      'grammar.ja.tewanaranai.prohibition', 'grammar.ja.toiu.naming',
      'grammar.ja.toiunowa.topic-definition', 'grammar.ja.zurai.hard-to',
    ]);
    for (const { data } of client.all()) {
      if (provisionalCore.has(data.ruleID)) continue;
      expect(Object.values(data.info).some(section => section.Guides?.length), data.ruleID).toBe(true);
    }
    for (const [variant, id] of [[1, 264], [2, 474]]) {
      const { data } = client.get('ja', 'まいか', variant);
      expect(data.info.en.Guides.map(link => link.url)).toContain(`https://takoboto.jp/bunpo/${id}/`);
    }
  });

  it('keeps publisher example targets available when no corpus example fits', () => {
    for (const [id, fragment] of [[1345, ':~:text='], [1598, '#editable_Phrase_6159']]) {
      const { data } = client.getByRuleID('grammar.ja.source.takoboto.' + id);
      const links = data.info.en.Guides.filter(g => g.exampleLink);
      expect(links.some(g => g.url.includes(fragment))).toBe(true);
      expect(links.every(g => new URL(g.url).hash.length > 1)).toBe(true);
    }
  });

  it('retains the Tanaka attribution when the export lists no Japanese owner', () => {
    const item = client.get('ja', 'なり', 2).data.exampleSentences[0];
    expect(item.translationOrigin).toBe('source-unknown');
    expect(item.provenance.original).toMatchObject({
      corpus: 'Tanaka Corpus', corpusID: '119335', sentenceID: '109989',
      attribution: 'Tatoeba contributors, sentence 109989 (no current owner in export)'
    });
    expect(item.provenance.original).not.toHaveProperty('currentOwner');
    expect(item.provenance.translation.currentOwner).toBe('CK');
  });

  it('keeps Wikipedia sentence credits separate from labeled English', () => {
    const item = client.get('ja', '不調法 or 無調法', 1).data.exampleSentences[0];
    expect(item.translationOrigin).toBe('ai');
    expect(item.translations.en).toMatch(/^AI translation: \S/);
    expect(item.provenance).toMatchObject({
      provider: 'Japanese Wikipedia',
      original: { publishedText: item.sentence, url: item.sourceUrl },
      article: { pageID: '673569', earlierRevisionURL: 'https://ja.wikipedia.org/w/index.php?oldid=83747359' },
      license: { id: 'CC-BY-SA-4.0' }
    });
    expect(item.provenance).not.toHaveProperty('translation');
  });

  it('preserves original English and the professional Japanese translation in AMI pairs', () => {
    const { data } = client.getByRuleID('grammar.ja.temoiidesuka.permission');
    const item = data.exampleSentences.find(e => e.translationOrigin === 'human-original');
    expect(item.provenance).toMatchObject({
      provider: 'AMI Meeting Parallel Corpus',
      original: { language: 'en', publishedText: item.translations.en, sentenceID: '195' },
      translation: { language: 'ja', publishedText: item.sentence, sentenceID: '195' },
      translationRelation: 'english-original',
      sentenceDB: { meetingID: 'ES2008a', split: 'dev', reviewState: 'unreviewed' },
      license: { id: 'CC-BY-4.0' }
    });
  });

  it('returns all rows with parsed JSON', () => {
    const rows = client.all();
    expect(rows.length).toBeGreaterThan(0);
    const ga = rows.find((row) => row.headword === 'が');
    expect(ga).toBeDefined();
    expect(ga.variant).toBe(1);
    expect(ga.data).toHaveProperty('examples');
    expect(ga.data).not.toHaveProperty('alternativeForms');
    const teiru = rows.find((row) => row.data.ruleID === 'grammar.ja.teiru.aspect');
    expect(teiru.data.alternativeForms).toContain('てる');
    expect(ga.data.exampleSentences[0]).toMatchObject({
      translationOrigin: 'human',
      translationEvidence: 'https://www.anlp.jp/proceedings/annual_meeting/2018/pdf_dir/C3-5.pdf',
      provenance: { provider: 'TALPCo', license: { id: 'CC-BY-4.0' } }
    });
    expect(ga.data.exampleSentences.find(e => e.provenance.provider === 'Tatoeba')).toMatchObject({
      sentence: '雨が降っている。',
      translationOrigin: 'source-unknown',
      provenance: { provider: 'Tatoeba', original: { sentenceID: '5212' }, translation: { sentenceID: '1862' } }
    });
    for (const field of ['pattern', 'compiledPattern', 'authoringPattern', 'analysisStatus', 'analysisSuppression', 'testData']) {
      expect(ga.data).not.toHaveProperty(field);
    }
    expect(ga.data.info.en.Guides[0]).toMatchObject({
      url: 'https://www.tofugu.com/japanese-grammar/particle-ga/',
      recommended: true
    });
    expect(ga.data.info.en).not.toHaveProperty('Meaning');
  });

  it('distinguishes local English from the NICT source on こととて', () => {
    const [item] = client.get('ja', 'こととて', 1).data.exampleSentences;
    expect(item.translationOrigin).toBe('ai');
    expect(item.translations.en).toMatch(/^AI translation: .+/);
    expect(item).not.toHaveProperty('translationEvidence');
    expect(item.provenance).toMatchObject({
      provider: 'NICT Kyoto', translationRelation: 'original-only',
      original: { sentenceID: '11', publishedText: item.sentence },
      article: { member: 'HST/HST01218.xml' }, license: { id: 'CC-BY-SA-3.0' }
    });
    expect(item.provenance).not.toHaveProperty('translation');
    expect(item.provenance.sentenceDB).not.toHaveProperty('translationID');
    expect(item.provenance.attribution).toBe(item.provenance.article.copyright);
  });

  it('retains article-specific credits and the checked English translation on より', () => {
    const pair = client.get('ja', 'より', 3).data.exampleSentences.find(e => e.provenance.provider === 'NICT Kyoto');
    expect(pair.translationOrigin).toBe('human');
    expect(pair.provenance).toMatchObject({
      article: { member: 'CLT/CLT01308.xml', pageID: '760531' },
      original: { sentenceID: '7', publishedText: pair.sentence },
      translation: { sentenceID: '7', publishedText: pair.translations.en },
      license: { id: 'CC-BY-SA-3.0' }
    });
    expect(pair.provenance.attribution).toContain(pair.provenance.article.copyright);
    expect(pair.provenance.historyURL).toBe(pair.provenance.original.url + '&action=history');
    expect(pair.sourceUrl).toMatch(/kyoto\.md#clt01308$/);
  });

  it('gets a single headword', () => {
    const ha = client.get('ja', 'は', 1);
    expect(ha).not.toBeNull();
    expect(ha.headword).toBe('は');
    expect(ha.data.info.en.Guides[0].url).toContain('particle-wa');
  });

  it('looks up explanations by stable rule identity without interpreting SQL input', () => {
    const entry = client.getByRuleID('grammar.ja.ga.subject');
    expect(entry.headword).toBe('が');
    expect(entry.data.referenceBindings[0].references).toContain('takoboto:754');
    expect(client.getByRuleID('grammar.ja.missing')).toBeNull();
    expect(client.getByRuleID("grammar.ja.ga.subject' OR 1=1 --")).toBeNull();
  });

  it('pairs the cited catalog entry with its source and checks the complete rule binding', () => {
    const ruleID = 'grammar.ja.ga.subject';
    const source = {
      id: 'takoboto', attribution: 'JGram contributors', licenseID: 'CC-BY-SA-2.0',
      licenseURL: 'https://creativecommons.org/licenses/by-sa/2.0/',
      release: { assets: { 'grammar.sqlite': 'a'.repeat(64) } }
    };
    const entry = {
      ruleID, ruleVersion: 5, entryID: 754, referenceID: 'takoboto:754',
      sourceURL: 'https://takoboto.jp/bunpo/754/'
    };
    const catalog = { schemaVersion: 1, source, entries: [entry] };
    expect(client.getSourceEntry(ruleID, catalog)).toEqual({ source, entry });
    expect(client.getSourceEntry('grammar.ja.ha.topic', catalog)).toBeNull();
    for (const entries of [[entry, entry], [{ ...entry, ruleVersion: 4 }],
        [{ ...entry, entryID: 753, referenceID: 'takoboto:753' }]]) {
      expect(() => client.getSourceEntry(ruleID, { ...catalog, entries })).toThrow('binding');
    }
    expect(() => client.getSourceEntry(ruleID, { ...catalog, source: {} })).toThrow('unattributed');
  });

  it('preserves multiple Wiktionary senses, attribution and registry order', () => {
    const ruleID = 'grammar.ja.rerurareru.suffix';
    const source = {
      id: 'wiktionary', attribution: 'English Wiktionary contributors', modifications: 'Markup removed',
      licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/'
    };
    const { data } = client.getByRuleID(ruleID);
    const ids = data.referenceBindings[0].references.filter(id => id.startsWith('wiktionary:'));
    expect(ids).toEqual(expect.arrayContaining(['wiktionary:ja-reru-passive', 'wiktionary:ja-rareru-honorific']));
    const entries = ids.map(referenceID => {
      const pageTitle = referenceID.includes('-rareru-') ? 'られる' : 'れる';
      const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent(pageTitle);
      return {
        ruleID, ruleVersion: data.ruleVersion, referenceID, excerpt: referenceID,
        targetLanguage: 'ja', contentLanguage: 'en', pageTitle, revision: 123,
        sourceURL: base + '&oldid=123#Japanese', historyURL: base + '&action=history',
        wikitextSHA256: 'a'.repeat(64)
      };
    });
    const catalog = { schemaVersion: 1, source, entries: [...entries].reverse() };
    const lookup = changes => client.getWiktionaryDefinitions(ruleID, { ...catalog, ...changes });
    expect(lookup({})).toEqual(entries.map(entry => ({ source, entry })));
    expect(client.getWiktionaryDefinitions('grammar.ja.missing', catalog)).toEqual([]);
    expect(() => lookup({ source: { ...source, attribution: '' } })).toThrow('unattributed');
    expect(() => lookup({ entries: entries.slice(1) })).toThrow('Incomplete');
    expect(() => lookup({ entries: [...entries, entries[0]] })).toThrow('duplicate');
    for (const invalid of [{ ruleVersion: data.ruleVersion + 1 }, { historyURL: '' }, { sourceURL: 'https://example.org' },
        { referenceID: 'wiktionary:ja-ga-subject' }, { excerpt: ' ' }]) {
      expect(() => lookup({ entries: [{ ...entries[0], ...invalid }, ...entries.slice(1)] })).toThrow('binding');
    }
  });

  it('checks usage lines against the definition selector in the English catalog', () => {
    const ruleID = 'grammar.ja.source.takoboto.1619';
    const { data } = client.getByRuleID(ruleID);
    const source = {
      id: 'wiktionary', attribution: 'Contributors', modifications: 'Excerpt',
      licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/'
    };
    const base = 'https://en.wiktionary.org/w/index.php?title=' + encodeURIComponent('ないで');
    const entry = {
      ruleID, ruleVersion: data.ruleVersion, referenceID: 'wiktionary:ja-naide-without',
      excerpt: 'x', pageTitle: 'ないで', revision: 123, targetLanguage: 'ja', contentLanguage: 'en',
      wikitextSHA256: 'a'.repeat(64), sourceURL: base + '&oldid=123#Japanese', historyURL: base + '&action=history',
      selector: { sectionPath: ['Japanese', 'Particle'], definitionPath: [1], usageLines: [26, 28] },
      usageNotes: [{ line: 26, text: 'A' }, { line: 28, text: 'B' }]
    };
    const lookup = change => client.getWiktionaryDefinitions(ruleID,
      { schemaVersion: 1, source, entries: [{ ...entry, ...change }] });
    expect(lookup({})[0].entry.usageNotes).toEqual(entry.usageNotes);
    for (const usageNotes of [undefined, [], [...entry.usageNotes].reverse(),
      [entry.usageNotes[0], { line: 28, text: ' ' }], [entry.usageNotes[0], { line: 28, text: '<br>' }]]) {
      expect(() => lookup({ usageNotes })).toThrow('binding');
    }
    expect(() => lookup({ selector: {} })).toThrow('binding');
  });

  it('keeps Japanese Wiktionary citations separate from the English edition', () => {
    const ruleID = 'grammar.ja.ha.topic';
    const { data } = client.getByRuleID(ruleID);
    const source = {
      id: 'jawiktionary', attribution: 'Japanese Wiktionary contributors', modifications: 'Markup removed',
      licenseID: 'CC-BY-SA-4.0', licenseURL: 'https://creativecommons.org/licenses/by-sa/4.0/'
    };
    const base = 'https://ja.wiktionary.org/w/index.php?title=' + encodeURIComponent('は');
    const entry = {
      ruleID, ruleVersion: data.ruleVersion, referenceID: 'jawiktionary:785.1', excerpt: '語',
      targetLanguage: 'ja', contentLanguage: 'ja', pageTitle: 'は', revision: 123,
      sourceURL: base + '&oldid=123', historyURL: base + '&action=history', wikitextSHA256: 'a'.repeat(64)
    };
    const lookup = changes => client.getWiktionaryDefinitions(ruleID,
      { schemaVersion: 1, source, entries: [{ ...entry, ...changes }] });
    expect(lookup({})).toEqual([{ source, entry }]);
    for (const changes of [{ contentLanguage: 'en' }, { sourceURL: entry.sourceURL.replace('//ja.', '//en.') },
        { historyURL: entry.historyURL.replace('//ja.', '//en.') }, { referenceID: 'wiktionary:ja-ha-topic' }]) {
      expect(() => lookup(changes)).toThrow('binding');
    }
  });

  it('search filters results', () => {
    const onlyGa = client.search((row) => row.headword === 'が');
    expect(onlyGa).toHaveLength(1);
    expect(onlyGa[0].data.info.en.Related).toHaveProperty('は');
  });

  it('returns null when headword missing', () => {
    const missing = client.get('ja', '不存在', 1);
    expect(missing).toBeNull();
  });
});


describe('official SQLite WASM database lifecycle', () => {
    it('handles a byte view with a nonzero offset without modifying the source', async () => {
        const bytes = await readFile(DB_PATH);
        const padded = new Uint8Array(bytes.length + 32);
        padded.set(bytes, 16);
        const view = padded.subarray(16, 16 + bytes.length);
        const snapshot = padded.slice();
        const db = await ManabiGrammarDbClient.fromUint8Array(view);
        try {
            expect(db.get('ja', 'が', 1)?.headword).toBe('が');
            // Native byte comparison covers the database and both padding regions.
            expect(Buffer.compare(padded, snapshot)).toBe(0);
            expect(db.get('ja', "が' OR 1=1 --", 1)).toBeNull();
            expect(db.get('ja', 'が', 99)).toBeNull();
        } finally {
            db.close();
        }
    });

    it('keeps separate connections independent and closes idempotently', async () => {
        const bytes = await readFile(DB_PATH);
        const first = await ManabiGrammarDbClient.fromUint8Array(bytes);
        const second = await ManabiGrammarDbClient.fromUint8Array(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
        try {
            first.close();
            first.close();
            expect(() => first.all()).toThrow('closed');
            expect(second.get('ja', 'は')?.headword).toBe('は');
        } finally {
            first.close();
            second.close();
        }
    });

    it('rejects invalid inputs and WAL snapshots rather than silently losing transactions', async () => {
        const baseline = await ManabiGrammarDbClient.fromFile(DB_PATH);
        const expected = baseline.all();
        baseline.close();
        await expect(ManabiGrammarDbClient.fromUint8Array(new Uint8Array(100))).rejects.toThrow('header');
        await expect(ManabiGrammarDbClient.fromUint8Array('not bytes')).rejects.toThrow('Uint8Array');
        const wal = new Uint8Array(await readFile(DB_PATH));
        wal[18] = wal[19] = 2;
        await expect(ManabiGrammarDbClient.fromUint8Array(wal)).rejects.toThrow('WAL');
        const truncated = new Uint8Array(await readFile(DB_PATH)).subarray(0, 100);
        await expect(ManabiGrammarDbClient.fromUint8Array(truncated)).rejects.toThrow();
        const valid = await ManabiGrammarDbClient.fromFile(DB_PATH);
        expect(valid.all()).toEqual(expected);
        valid.close();
    });
});
