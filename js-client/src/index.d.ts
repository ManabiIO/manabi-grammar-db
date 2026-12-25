export interface GrammarResourceLink {
    name: string;
    url: string;
    recommended?: boolean;
    description?: string;
}

export interface GrammarGuideRow {
    contentLocale: string;
    guideIndex: number;
    name: string;
    url: string;
    recommended: boolean;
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

export interface GrammarExampleSentence {
    sentence: string;
    translations?: Record<string, string>;
    sourceUrl?: string;
    translationOrigin?: 'source-unknown' | 'human' | 'human-reviewed' | 'ai';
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

export interface WiktionaryCatalogEntry {
    ruleID: string;
    ruleVersion: number;
    referenceID: string;
    title: string;
    pageID: number;
    pageTitle: string;
    revision: number;
    wikitextSHA256: string;
    selector: { sectionPath: string[]; definitionPath: number[]; usageLines?: number[] };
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
    selector: 'firstParagraph' | {
        skip: Array<'p' | 'h2' | 'h3'>;
        take: Array<'p' | 'h2' | 'ul' | 'ol' | 'pattern'>;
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
    getExampleVariants(ruleID: string): GrammarExampleVariantRow[];
    getGuides(ruleID: string, contentLocale?: string): GrammarGuideRow[];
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
