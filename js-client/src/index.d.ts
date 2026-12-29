export interface GrammarResourceLink {
    name: string;
    url: string;
    recommended?: boolean;
    exampleLink?: boolean;
    description?: string;
}

export interface GrammarGuideRow {
    contentLocale: string;
    guideIndex: number;
    name: string;
    url: string;
    recommended: boolean;
    exampleLink: boolean;
}

export interface GrammarLocaleSections {
    Meaning?: string;
    Guides?: GrammarResourceLink[];
    'Q&A'?: GrammarResourceLink[];
    Related?: Record<string, GrammarResourceLink[]>;
}

export interface GrammarExampleLicense {
    id: string;
    url: string;
}

export interface GrammarIllustratedVariant {
    form: string;
    guideURLs: string[];
}

export interface GrammarExampleVariantRow {
    exampleIndex: number;
    form: string;
    guideURLs: string[];
}

export interface LessonExampleOptions {
    /** Keep documented human translations, reviewed translations and English source texts such as transcripts and story passages. */
    humanEnglishOnly?: boolean;
}

export interface LessonExamplePreview {
    sourceKind: 'sentence-db' | 'publisher';
    /** Zero-based position in the complete, unfiltered lesson. */
    exampleIndex: number;
    example: GrammarExampleSentence;
}

export interface GrammarExampleSentence {
    sentence: string;
    translations?: Record<string, string>;
    sourceUrl?: string;
    translationOrigin?: 'source-unknown' | 'human' | 'human-reviewed' | 'human-original' | 'ai';
    translationEvidence?: string;
    illustratedVariant?: GrammarIllustratedVariant;
    provenance?: Record<string, unknown>;
}

export interface GrammarReferenceBinding {
    ruleVersion: number;
    readerLanguage: string;
    references: string[];
}

export interface GrammarData {
    ruleID: string;
    ruleVersion: number;
    targetLanguage: string;
    headword: string;
    variant: number;
    jmdictId?: number;
    /** Editorially reviewed JMdict word that shares learning progress with this rule. */
    learningEquivalentJmdictId?: number;
    jmdictMappings?: GrammarJmdictMapping[];
    alternativeForms?: string[];
    examples: string[];
    exampleSentences?: GrammarExampleSentence[];
    levelLabel?: string;
    info: Record<string, GrammarLocaleSections>;
    referenceBindings?: GrammarReferenceBinding[];
}

export interface GrammarRow {
    targetLanguage: string;
    headword: string;
    variant: number;
    data: GrammarData;
}

export interface RelationshipSourceArchive {
    tag: string;
    commit: string;
    sha256: string;
    url: string;
}

export interface RelationshipSource {
    id: string;
    name: string;
    attribution: string;
    licenseID: string;
    licenseURL: string;
    attributionURL: string;
    archive: RelationshipSourceArchive;
}

export interface RelationshipNode {
    referenceID: string;
    ruleID: string;
    ruleVersion: number;
}

export interface RelationshipTarget extends RelationshipNode {
    sourceURL: string;
    positions: number[];
}

export interface RelationshipGraph {
    origin: RelationshipNode;
    source: RelationshipSource;
    targets: RelationshipTarget[];
}

export interface IncomingRelationshipOrigin extends RelationshipNode {
    positions: number[];
}

export interface IncomingRelationshipTarget extends RelationshipNode {
    sourceURL: string;
}

export interface IncomingRelationshipGraph {
    target: IncomingRelationshipTarget;
    source: RelationshipSource;
    origins: IncomingRelationshipOrigin[];
}

export interface SourceCatalogEntry {
    entryID: number;
    referenceID: string;
    ruleID: string;
    ruleVersion: number;
    title: string;
    sourceURL: string;
    meaning: string | null;
    meaningNotes: Array<{ position: number; language: string; text: string }>;
    formations: Array<{ position: number; text: string }>;
    sourceJLPTLevel: number | null;
    credits: string | null;
}

export interface SourceCatalog {
    schemaVersion: 1;
    source: Record<string, unknown>;
    entries: SourceCatalogEntry[];
    relatedEntries?: Array<Record<string, unknown>>;
}

export interface JLPTWorkbookPDF {
    url: string;
    sha256: string;
    pdfPage: number;
}

export interface JLPTWorkbookAppearance {
    ruleID: string;
    ruleVersion: number;
    source: string;
    edition: number;
    level: 'N1' | 'N2' | 'N3' | 'N4' | 'N5';
    section: 'grammar';
    /** Absent in snapshots built before the question formats were recorded. */
    questionType?: 'formSelection' | 'sentenceComposition' | 'textGrammar';
    mondai: number;
    questionID: number;
    correctOption: number;
    questionPDF: JLPTWorkbookPDF & { printedPage: number };
    answerKeyPDF: JLPTWorkbookPDF;
    reviewedAt: string;
}

export type JLPTWorkbookQuestion = Pick<JLPTWorkbookAppearance,
    'source' | 'edition' | 'level' | 'section' | 'mondai' | 'questionID' | 'questionPDF' | 'answerKeyPDF'> & {
    questionType: NonNullable<JLPTWorkbookAppearance['questionType']>;
    /** Present for text grammar. The choices are on questionPDF. */
    passagePDF?: JLPTWorkbookPDF & { printedPage: number };
    /** Empty when this snapshot has no reviewed lesson for the question. */
    ruleIDs: string[];
};

export type GrammarJLPTLevel = {
    ruleID: string;
    ruleVersion: number;
    referenceID: string;
    sourceJLPTLevel: 1 | 2 | 3 | 4 | 5;
    sourceURL: string;
} & ({
    kind: 'archive';
    credits: string;
    source: SourceCatalog['source'] & {
        id: 'takoboto';
        name: string;
        attribution: string;
        attributionURL: string;
        licenseID: string;
        licenseURL: string;
        modifications: string;
    };
} | {
    kind: 'guide';
    guideName: string;
    reviewedAt: string;
    titleSHA256: string;
    jmdictId?: number;
    source: { id: string; name: string };
});

/** Keep the parent entry's source, history, attribution and license with these pairs. */
export interface WiktionaryUsageExample {
    line: number;
    sentence: string;
    translations: { en: string };
    translationOrigin: 'source-unknown';
}

export interface WiktionaryCatalogEntry {
    ruleID: string;
    ruleVersion: number;
    referenceID: string;
    title: string;
    pageID: number;
    pageTitle: string;
    revision: number;
    wikitextSHA256: string;
    selector: { sectionPath: string[]; definitionPath: number[]; usageLines?: number[]; exampleLines?: number[] };
    usageExamples?: WiktionaryUsageExample[];
    usageNotes?: Array<{ line: number; text: string }>;
    reviewedAt: string;
    contentLanguage: 'en' | 'ja';
    targetLanguage: string;
    excerpt: string;
    sourceURL: string;
    historyURL: string;
}

export interface WiktionaryCatalog {
    schemaVersion: 1;
    source: Record<string, unknown>;
    entries: WiktionaryCatalogEntry[];
}

export interface NinjalFormationSegment {
    text: string;
    strikethrough: boolean;
}

export interface NinjalRelationship {
    kind: 'similar' | 'contrasting';
    position: number;
    label: string;
    candidateReferenceIDs: string[];
    targetReferenceID: string | null;
    targetReferenceIDs?: string[];
    resolution:
        | 'unique-label'
        | 'reciprocal-category'
        | 'reviewed-sense'
        | 'reviewed-form'
        | 'reviewed-group'
        | 'ambiguous'
        | 'unmatched';
    reviewedAt?: string;
    reviewedVia?: 'group' | 'title' | 'reading' | 'alternativeForm' | 'member';
}

export interface NinjalBinding {
    ruleID: string;
    ruleVersion: number;
    reviewedAt: string;
}

export interface NinjalEntry {
    referenceID: string;
    member: string;
    memberSHA256: string;
    sense: number;
    contentLanguage: 'ja';
    title: string;
    reading: string;
    generalExplanation: string;
    category: string;
    sourceLevel: string | null;
    usage: string;
    usageNotes: string;
    style: string;
    commonWords: string;
    orthography: string;
    alternativeForm: string;
    formations: string[];
    formationSegments: Array<NinjalFormationSegment[] | null>;
    relationships: NinjalRelationship[];
    bindings: NinjalBinding[];
}

export interface NinjalCatalog {
    schemaVersion: 1;
    source: Record<string, unknown>;
    entries: NinjalEntry[];
}

export interface NinjalSenseHit {
    source: NinjalCatalog['source'];
    entry: NinjalEntry;
    binding: NinjalBinding;
}

export interface NinjalComparisonHit extends NinjalSenseHit {
    link: NinjalRelationship;
    target: NinjalEntry | null;
    candidates: NinjalEntry[];
    targets: NinjalEntry[];
}

export interface StackExchangeEntry {
    referenceID: string;
    ruleID: string;
    ruleVersion: number;
    sourceID: 'jlse';
    targetLanguage: string;
    contentLanguage: 'en';
    answerID: number;
    revisionGUID: string;
    revisionNumber: number;
    authorID: number;
    author: string;
    bodySHA256: string;
    selector: 'firstParagraph' | 'firstSentence' | {
        skip: Array<'p' | 'h2' | 'h3'>;
        take: Array<'p' | 'h2' | 'ul' | 'ol' | 'pattern' | 'linkedList'>;
    } | {
        path: {
            skip: Array<'p' | 'h3' | 'quote'>;
            take: Array<'p' | 'ul' | 'illustration' | 'firstLine' | 'secondItem' | 'secondSentence' | 'firstTwoSentences'>;
        };
        excerptSHA256: string;
    };
    reviewedAt: string;
    excerpt: string;
    sourceURL: string;
    authorURL: string;
    revisionURL: string;
}

export interface StackExchangeCatalog {
    schemaVersion: 1;
    source: Record<string, unknown>;
    entries: StackExchangeEntry[];
}

export interface StackExchangeAnswerHit {
    source: StackExchangeCatalog['source'];
    entry: StackExchangeEntry;
}

export interface JGramHistoryCapture {
    captureKey: string;
    sourceEntryID: number | null;
    label: string;
    title: string | null;
    category: string | null;
    sourceURL: string;
    archiveURL: string;
    archiveTimestamp: string;
    credits: string | null;
    currentBinding: (RelationshipNode & { entryID: number }) | null;
    notes: Array<{ position: number; text: string; credits: string }>;
    relationships: Array<Record<string, unknown>>;
    noteLinks: Array<Record<string, unknown>>;
    commentLinks?: Array<Record<string, unknown>>;
}

export interface JGramHistoryCatalog {
    schemaVersion: 1;
    source: Record<string, unknown>;
    captures: JGramHistoryCapture[];
}

export interface JGramHistoryHit {
    source: Record<string, unknown>;
    capture: JGramHistoryCapture;
    direct: boolean;
    relationships: Array<Record<string, unknown>>;
    noteLinks: Array<Record<string, unknown>>;
    commentLinks?: Array<Record<string, unknown>>;
}

export interface GrammarJmdictMapping {
    ids: number[];
    form?: string;
}

export interface GrammarJmdictMappingRow extends GrammarJmdictMapping {
    mappingIndex: number;
    comboKey: string;
}

export interface JmdictCandidate {
    expression: string;
    reading: string;
    jmdictID: number;
    isSearchAlias: boolean;
    applicableCategories?: string[];
}

export type ExternalGrammarCatalog =
    | SourceCatalog
    | WiktionaryCatalog
    | NinjalCatalog
    | StackExchangeCatalog
    | JGramHistoryCatalog;

export interface NinjalComparisonResolution {
    link: NinjalRelationship;
    target: NinjalEntry | null;
    candidates: NinjalEntry[];
    targets: NinjalEntry[];
}

export function indexNinjalComparisons(
    entries: readonly NinjalEntry[],
): (entry: NinjalEntry, link: NinjalRelationship) => NinjalComparisonResolution;

export class ManabiGrammarDbClient {
    static fromUint8Array(bytes: Uint8Array | ArrayBuffer): Promise<ManabiGrammarDbClient>;
    static fromFile(filePath: string): Promise<ManabiGrammarDbClient>;
    static prepareCatalog<T extends ExternalGrammarCatalog>(catalog: T): Readonly<T>;

    all(): GrammarRow[];
    get(targetLanguage: string, headword: string, variant?: number): GrammarRow | null;
    search(predicate: (row: GrammarRow) => boolean): GrammarRow[];
    getByRuleID(ruleID: string): GrammarRow | null;
    /** Complete example records in lesson order with any credited publisher supplement appended. */
    getLessonExamples(ruleID: string, options?: LessonExampleOptions): GrammarExampleSentence[];
    /** Prefer an eligible publisher headword example, then the first eligible corpus example. */
    getLessonExamplePreview(ruleID: string, options?: LessonExampleOptions): LessonExamplePreview | null;
    getExampleVariants(ruleID: string): GrammarExampleVariantRow[];
    getGuides(ruleID: string, contentLocale?: string): GrammarGuideRow[];
    getJLPTWorkbookAppearances(ruleID: string): JLPTWorkbookAppearance[];
    /** Reviewed answer matches in question and rule ID order. One question may match several lessons. */
    getJLPTWorkbookMatches(edition: number, level: JLPTWorkbookAppearance['level'], questionID?: number): JLPTWorkbookAppearance[];
    /** One entry per question, including questions with no match. Older snapshots return an empty array. */
    getJLPTWorkbookQuestions(edition: number, level: JLPTWorkbookAppearance['level'], questionID?: number): JLPTWorkbookQuestion[];
    getJLPTLevels(ruleID: string): GrammarJLPTLevel[];
    getJLPTLevel(ruleID: string): GrammarJLPTLevel | null;
    getByReferenceID(referenceID: string): GrammarRow[];
    getByJmdictID(jmdictId: number): GrammarRow[];
    getByJmdictCombo(jmdictIds: number[]): GrammarRow[];
    getByAnyJmdictID(jmdictId: number, options?: { includeCombos?: boolean }): GrammarRow[];
    getJmdictMappings(ruleID: string): GrammarJmdictMappingRow[];
    getSourceEntry(ruleID: string, catalog: Readonly<SourceCatalog>): { source: SourceCatalog['source']; entry: SourceCatalogEntry } | null;
    getWiktionaryDefinitions(ruleID: string, catalog: Readonly<WiktionaryCatalog>): Array<{ source: WiktionaryCatalog['source']; entry: WiktionaryCatalogEntry }>;
    getNinjalSenses(ruleID: string, catalog: Readonly<NinjalCatalog>): NinjalSenseHit[];
    getNinjalComparisons(ruleID: string, catalog: Readonly<NinjalCatalog>): NinjalComparisonHit[];
    getStackExchangeAnswers(ruleID: string, catalog: Readonly<StackExchangeCatalog>): StackExchangeAnswerHit[];
    getJGramHistory(ruleID: string, catalog: Readonly<JGramHistoryCatalog>): JGramHistoryHit[];
    getRelatedEntries(ruleID: string): RelationshipGraph | [];
    getIncomingRelatedEntries(ruleID: string): IncomingRelationshipGraph | [];
    close(): void;
}

export class ManabiJmdictLexiconClient {
    static fromUint8Array(bytes: Uint8Array | ArrayBuffer): Promise<ManabiJmdictLexiconClient>;

    metadata(): Record<string, string>;
    getCandidates(expression: string, reading?: string): JmdictCandidate[];
    close(): void;
}

export default ManabiGrammarDbClient;

export type GraphKind =
    | 'related' | 'gloss-mention' | 'archived-related' | 'comment-link' | 'note-link'
    | 'synonym' | 'antonym' | 'usage-mention' | 'see-also' | 'similar' | 'contrasting' | 'usage-link' | 'alternative-form';

export interface CreditedSource {
    id: string;
    name: string;
    licenseID: string;
    licenseURL: string;
    attribution: string;
    modifications: string;
    [key: string]: unknown;
}

export type LessonIdentity = Pick<RelationshipNode, 'ruleID' | 'ruleVersion'>;

export interface GraphReference {
    sourceID: string;
    title?: string | null;
    sourceURL?: string;
    category?: string;
    bindings: LessonIdentity[];
    alternativeForm?: string;
    historyURL?: string;
    usageNote?: {
        line: number;
        text: string;
        sha256: string;
        reviewedAt: string;
    };
    glossCitation?: {
        text: string;
        language: 'ja';
        position: number;
        entryCredits: string;
        sha256: string;
        reviewedAt: string;
    };
    usageCitation?: {
        text: string;
        field: 'usage' | 'usageNotes';
        quotePosition: number;
        sha256: string;
        reviewedAt: string;
    };
    [key: string]: unknown;
}

export interface GraphPosition {
    sourceID: string;
    originReferenceID: string;
    kind: GraphKind;
    position: number;
    targetReferenceIDs: string[];
    mentionStart?: number;
    candidateReferenceIDs?: string[];
    resolution?: string;
    label?: string;
    notePosition?: number;
    commentPosition?: number;
    sourceLine?: number;
    headingLine?: number;
    [key: string]: unknown;
}

export interface GraphRecords {
    sources: Record<string, CreditedSource & { attributionURL: string }>;
    references: Record<string, GraphReference>;
    positions: Record<string, GraphPosition>;
}

export type GraphLesson = Pick<GrammarData, 'ruleVersion' | 'targetLanguage' | 'headword' | 'variant'>;

export interface PortableRelationshipGraph extends GraphRecords {
    schemaVersion: 1;
    rules: Record<string, GraphLesson & { referenceIDs: string[]; outgoing: string[]; incoming: string[] }>;
}

export interface GraphDirection {
    neighbors: Record<string, GraphLesson & { positions: string[] }>;
    withoutNeighbor: string[];
}

export function indexNinjalCategories(
    graph: PortableRelationshipGraph
): (ruleID: string) => Pick<GraphRecords, 'references' | 'sources'> & {
    ruleID: string;
    categories: Array<{ category: string; referenceIDs: string[]; ruleIDs: string[] }>;
    lessons: Record<string, GraphLesson>;
};

export interface CitationGroup {
    originReferenceID: string;
    kind: GraphKind;
    notePosition?: number;
    commentPosition?: number;
    sourceLine?: number;
    headingLine?: number;
    positions: string[];
    targets: Record<string, string[]>;
}

export function lookupRelationshipGraph(
    graph: PortableRelationshipGraph, ruleID: string, kind?: GraphKind | null
): GraphRecords & { ruleID: string; lesson: GraphLesson; outgoing: GraphDirection; incoming: GraphDirection };

export function indexReferenceGraph(
    graph: PortableRelationshipGraph
): (referenceID: string, kind?: GraphKind | null) => GraphRecords & {
    referenceID: string;
    outgoing: string[];
    incoming: string[];
};

export function indexCitationGroups(
    graph: PortableRelationshipGraph
): (ruleID: string, kind?: GraphKind | null) => GraphRecords & {
    ruleID: string;
    groups: CitationGroup[];
    lessons: Record<string, GraphLesson>;
};

export interface LessonSourceEntry {
    referenceID: string;
    sourceID: 'takoboto' | 'wiktionary' | 'jawiktionary' | 'jlse' | 'ninjal';
    targetLanguage: string;
    contentLanguage: string;
    sourceURL?: string;
    excerpt?: string;
    meaning?: string;
    usage?: string;
    usageExamples?: WiktionaryUsageExample[];
    [key: string]: unknown;
}

export interface PublisherExampleSentence extends GrammarExampleSentence {
    translations: Record<string, string> & { en: string };
    sourceUrl: string;
    translationOrigin: 'ai' | 'source-unknown';
    provenance: {
        [key: string]: unknown;
        provider: 'Japanese Wikisource' | 'JGram via Takoboto' | 'Aozora Bunko'
            | '日本語文型データベース (Nihongo Bunkei Database)';
        original: {
            language: 'ja';
            publishedText: string;
            publishedTextSHA256: string;
            url: string;
            sentenceID: string;
        };
        license: GrammarExampleLicense;
        attribution: string;
        modifications: string;
    };
}

export interface PublisherExamplePlacement {
    ruleVersion: number;
    example: PublisherExampleSentence;
}

type AdditionalPublisherExamplePlacements = {
    'grammar.ja.source.takoboto.1167': PublisherExamplePlacement & { ruleVersion: 3 };
    'grammar.ja.source.takoboto.1226': PublisherExamplePlacement & { ruleVersion: 3 };
    'grammar.ja.source.takoboto.1267': PublisherExamplePlacement & { ruleVersion: 5 };
    'grammar.ja.source.takoboto.1792': PublisherExamplePlacement & { ruleVersion: 3 };
};

type HeadwordExamplePlacements = {
    'grammar.ja.source.takoboto.1618': PublisherExamplePlacement & { ruleVersion: 4 };
    'grammar.ja.source.takoboto.1796': PublisherExamplePlacement & { ruleVersion: 3 };
};

type WithoutPlacements<T> = Partial<Record<keyof T, never>>;

/** The two original placements, the six-placement expansion, or all eight. */
export type PublisherExamplePlacements = {
    'grammar.ja.source.takoboto.1345': PublisherExamplePlacement & { ruleVersion: 3 };
    'grammar.ja.source.takoboto.1598': PublisherExamplePlacement & { ruleVersion: 10 };
} & (
    | WithoutPlacements<AdditionalPublisherExamplePlacements & HeadwordExamplePlacements>
    | (AdditionalPublisherExamplePlacements & (HeadwordExamplePlacements | WithoutPlacements<HeadwordExamplePlacements>))
);

export interface LessonSourceBundle {
    schemaVersion: 1;
    registrySHA256: string;
    sources: Record<string, CreditedSource>;
    entries: Record<string, LessonSourceEntry>;
    lessons: Record<string, GrammarReferenceBinding & { readerLanguage: 'en' }>;
    sourceExamples?: PublisherExamplePlacements;
}

export interface LessonSourceHit {
    source: CreditedSource;
    entry: LessonSourceEntry;
}

export function lookupLessonSources(
    bundle: LessonSourceBundle, row: GrammarRow, registrySHA256: string
): LessonSourceHit[];

export function lookupLessonExamples(
    bundle: LessonSourceBundle, row: GrammarRow, registrySHA256: string, options?: LessonExampleOptions
): GrammarExampleSentence[];

export function lookupLessonExamplePreview(
    bundle: LessonSourceBundle, row: GrammarRow, registrySHA256: string, options?: LessonExampleOptions
): LessonExamplePreview | null;

export function indexSharedLessonSources(
    bundle: LessonSourceBundle, rows: Iterable<GrammarRow>, registrySHA256: string
): (ruleID: string) => Array<LessonSourceHit & { others: LessonIdentity[] }>;
