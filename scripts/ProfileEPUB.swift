import Foundation
import CryptoKit
import SQLite3
import ManabiGrammarAnalysis

// Local Mac benchmark only. Use Reader’s own parser and lexical provider in the app.
final class Parser: @unchecked Sendable {
    private let lock = NSLock()
    private let model: OpaquePointer
    private var idle = [OpaquePointer]()

    init() throws {
        guard let model = mecab_model_new2("") else { throw GrammarMatchError.invalidSourceEvidence }
        self.model = model
    }

    deinit {
        for tagger in idle { mecab_destroy(tagger) }
        mecab_model_destroy(model)
    }

    func parse(_ source: String) throws -> GrammarParsedScope {
        // One mutable tagger per active call, all sharing one IPADIC model.
        lock.lock()
        let available = idle.popLast() ?? mecab_model_new_tagger(model)
        lock.unlock()
        guard let tagger = available else { throw GrammarMatchError.invalidSourceEvidence }
        defer {
            lock.lock()
            idle.append(tagger)
            lock.unlock()
        }
        var tokens: [MorphologyToken] = []
        try source.withCString { bytes in
            guard var ptr = mecab_sparse_tonode2(tagger, bytes, source.utf8.count) else {
                throw GrammarMatchError.invalidSourceEvidence
            }
            var end = 0
            while let next = ptr.pointee.next {
                ptr = UnsafePointer(next)
                let n = ptr.pointee
                end += Int(n.rlength)
                if n.length == 0 { continue }
                let start = end - Int(n.length)
                guard start >= 0, end <= source.utf8.count else { throw GrammarMatchError.invalidSourceEvidence }
                let surface = String(decoding: UnsafeRawBufferPointer(start: bytes + start, count: Int(n.length)), as: UTF8.self)
                let raw = UnsafeRawBufferPointer(start: n.feature, count: strlen(n.feature))
                var features = [String]()
                features.reserveCapacity(9)
                var field = 0
                for i in raw.indices where raw[i] == 44 {
                    features.append(String(decoding: raw[field..<i], as: UTF8.self))
                    field = i + 1
                }
                features.append(String(decoding: raw[field...], as: UTF8.self))
                tokens.append(.init(surface: surface, startUTF8: start, endUTF8: end, features: features))
            }
        }
        return GrammarParsedScope(tokens: tokens, parserIdentity: "mecab", dictionaryIdentity: "ipadic")
    }
}

// Optional local schema-v2 JMdict fixture. Cache by exact expression bytes.
// Reading and alias selection mirrors the native lexicon provider.
final class BookLexicon: @unchecked Sendable {
    private final class Rows {
        let items: [GrammarLexicalCandidate]
        init(_ items: [GrammarLexicalCandidate]) { self.items = items }
    }
    // Bounded FIFO. Keep the short cache hit path independent of SQL I/O.
    private let cacheLock = NSLock()
    private var cache: [Data: Rows] = [:]
    private var keys = [Data]()
    private var nextKey = 0

    private func cached(_ key: Data) -> Rows? {
        cacheLock.lock()
        defer { cacheLock.unlock() }
        return cache[key]
    }

    private func store(_ rows: Rows, for key: Data) {
        cacheLock.lock()
        defer { cacheLock.unlock() }
        if cache.updateValue(rows, forKey: key) != nil { return }
        if keys.count < 4096 {
            keys.append(key)
        } else {
            cache.removeValue(forKey: keys[nextKey])
            keys[nextKey] = key
            nextKey = (nextKey + 1) % keys.count
        }
    }
    private let lock = NSLock()
    private let db: OpaquePointer
    private let statement: OpaquePointer
    let identity: String
    let categories: [String]

    init(path: String) throws {
        identity = grammarSHA256(try Data(contentsOf: URL(fileURLWithPath: path), options: .mappedIfSafe))
        var handle: OpaquePointer?
        guard sqlite3_open_v2(path, &handle, SQLITE_OPEN_READONLY, nil) == SQLITE_OK, let handle else {
            sqlite3_close(handle)
            throw GrammarMatchError.invalidIdentity
        }
        do {
            // One immutable snapshot per book avoids per-term lock acquisition.
            guard sqlite3_exec(handle, "BEGIN", nil, nil, nil) == SQLITE_OK else {
                throw GrammarMatchError.invalidIdentity
            }
            var info: OpaquePointer?
            defer { sqlite3_finalize(info) }
            guard sqlite3_prepare_v2(handle, "SELECT value FROM lexicon_metadata WHERE key='categoryCoverage'", -1, &info, nil) == SQLITE_OK,
                  sqlite3_step(info) == SQLITE_ROW, let text = sqlite3_column_text(info, 0) else {
                throw GrammarMatchError.invalidIdentity
            }
            categories = try JSONDecoder().decode([String].self, from: Data(String(cString: text).utf8))
            let sql = """
                SELECT t.reading, t.jmdictID, t.isSearchAlias, group_concat(c.category)
                FROM jmdict_terms t
                LEFT JOIN jmdict_term_categories tc USING(expression, reading, jmdictID)
                LEFT JOIN jmdict_category_types c USING(categoryID)
                WHERE t.expression = ?
                GROUP BY t.reading, t.jmdictID, t.isSearchAlias
                """
            var query: OpaquePointer?
            guard sqlite3_prepare_v2(handle, sql, -1, &query, nil) == SQLITE_OK, let query else {
                throw GrammarMatchError.invalidIdentity
            }
            db = handle
            statement = query
        } catch {
            sqlite3_close(handle)
            throw error
        }
    }

    deinit {
        sqlite3_finalize(statement)
        sqlite3_close(db)
    }

    func lookup(_ expression: String, _ reading: String?) throws -> [GrammarLexicalCandidate] {
        let key = Data(expression.utf8)
        let rows: Rows
        if let found = cached(key) {
            rows = found
        } else {
            lock.lock()
            defer { lock.unlock() }
            defer { sqlite3_reset(statement) }
            let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)
            guard sqlite3_bind_text(statement, 1, expression, Int32(expression.utf8.count), transient) == SQLITE_OK else {
                throw GrammarMatchError.invalidLexicalEvidence
            }
            var items: [GrammarLexicalCandidate] = []
            while true {
                let code = sqlite3_step(statement)
                if code == SQLITE_DONE { break }
                guard code == SQLITE_ROW, let text = sqlite3_column_text(statement, 0) else {
                    throw GrammarMatchError.invalidLexicalEvidence
                }
                let cats = sqlite3_column_text(statement, 3).map { String(cString: $0).components(separatedBy: ",").sorted() } ?? []
                items.append(GrammarLexicalCandidate(jmdictID: Int(sqlite3_column_int64(statement, 1)),
                    expression: expression, reading: String(cString: text), isSearchAlias: sqlite3_column_int(statement, 2) != 0,
                    matchedBy: .surface, applicableCategories: cats))
            }
            rows = Rows(items)
            store(rows, for: key)
        }
        guard let reading else { return rows.items }
        return rows.items.filter { $0.reading.utf8.elementsEqual(reading.utf8) || ($0.reading.isEmpty && $0.isSearchAlias) }
    }
}

// Measure the cost of reopening the same book for highlights and rule counts.
// This index lives only for one run with one immutable parser and catalog.
// It cannot answer evidence, identity or component queries.
private struct HighlightStudy {
    private let ordinal: [String: UInt16]
    private var sources: [SHA256.Digest] = []
    private var ends: [UInt32] = []
    private var words: [UInt16] = []
    private var totals: [Int]
    private var spanBytes = 0

    init(catalog: GrammarCatalog) throws {
        guard catalog.rules.count <= 65536 else { throw GrammarMatchError.inputLimit }
        ordinal = Dictionary(uniqueKeysWithValues: catalog.rules.enumerated().map { ($0.element.ruleID, UInt16($0.offset)) })
        totals = Array(repeating: 0, count: catalog.rules.count)
    }

    mutating func append(_ doc: GrammarDocumentResult) throws {
        sources.append(SHA256.hash(data: Data(doc.source.utf8)))
        for match in doc.matches {
            guard let id = ordinal[match.ruleID], let count = UInt16(exactly: match.spans.count) else {
                throw GrammarMatchError.inputLimit
            }
            totals[Int(id)] += 1
            words.append(id)
            words.append(count)
            for span in match.spans {
                guard let start = UInt16(exactly: span.startUTF8), let end = UInt16(exactly: span.endUTF8) else {
                    throw GrammarMatchError.inputLimit
                }
                words.append(start)
                words.append(end)
                spanBytes += span.endUTF8 - span.startUTF8
            }
        }
        guard let end = UInt32(exactly: words.count) else { throw GrammarMatchError.inputLimit }
        ends.append(end)
    }

    // Read every record and validate the source for each block in spine order.
    func replay(pass: Int, next: () throws -> String?) throws {
        let start = ContinuousClock.now
        var counts = Array(repeating: 0, count: totals.count)
        var offset = 0, bytes = 0
        for (index, expected) in sources.enumerated() {
            guard let source = try next(), SHA256.hash(data: Data(source.utf8)) == expected else {
                throw GrammarMatchError.invalidSourceEvidence
            }
            while offset < Int(ends[index]) {
                counts[Int(words[offset])] += 1
                let spans = Int(words[offset + 1])
                offset += 2
                for _ in 0..<spans {
                    bytes += Int(words[offset + 1]) - Int(words[offset])
                    offset += 2
                }
            }
        }
        guard try next() == nil, counts == totals, bytes == spanBytes else {
            throw GrammarMatchError.invalidSourceEvidence
        }
        let elapsed = start.duration(to: .now)
        let payload = words.count * 2 + ends.count * 4 + sources.count * SHA256.Digest.byteCount
        print("pass=\(pass) replay=\(elapsed) payloadBytes=\(payload) distinctRules=\(counts.filter { $0 > 0 }.count) spanBytes=\(bytes)")
    }
}

@main enum Main {
    static func main() async throws {
        guard (3...4).contains(CommandLine.arguments.count), let workers = Int(CommandLine.arguments[2]), workers > 0 else {
            throw GrammarMatchError.inputLimit
        }
        let mode = CommandLine.arguments.count == 4 ? CommandLine.arguments[3] : "verify"
        guard ["verify", "foundation", "throughput", "highlights", "index", "taps"].contains(mode) else {
            throw GrammarMatchError.invalidPattern("Unknown profile mode")
        }
        let start = ContinuousClock.now
        // The two read-only stores share no initialization state. Keep both
        // costs inside elapsed time, even when Reader would already own them.
        let path = ProcessInfo.processInfo.environment["MANABI_PROFILE_LEXICON"]
        async let openingLexicon = path.map { try BookLexicon(path: $0) }
        let catalog = try GrammarCatalog(binarySnapshot: Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]), options: .mappedIfSafe))
        let lexicon = try await openingLexicon
        let identity = lexicon?.identity ?? "fixture"
        let provider = try GrammarLexicalProviderSession(identity: identity,
            categoryCoverage: lexicon?.categories ?? ["adj-i", "int", "n", "v1", "v5b", "v5g", "v5k", "v5m", "v5n", "v5r", "v5s", "v5t", "v5u", "vi-only", "vk", "vs", "vt"],
            lookup: { try lexicon?.lookup($0, $1) ?? [] }, generation: { identity })
        print("lexicon=\(identity)")
        let pipeline = GrammarAnalysisPipeline(catalog: catalog, provider: provider)
        let parser = try Parser()
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.withoutEscapingSlashes, .sortedKeys]
        var digest = SHA256()
        var tokens = 0, matches = 0, docs = 0, scopes = 0, chars = 0
        var first: Duration?
        let decoder = JSONDecoder()
        var highlights = mode == "highlights" ? try HighlightStudy(catalog: catalog) : nil
        // A final JSON null distinguishes successful extraction from a broken pipe.
        let next: @Sendable () throws -> String? = {
            guard let line = readLine() else { throw GrammarMatchError.invalidSourceEvidence }
            return try decoder.decode(String?.self, from: Data(line.utf8))
        }
        if mode == "index" || mode == "taps" {
            // In-memory benchmark. An installed cache must use the real book revision.
            let snapshot = try GrammarBookIndexSnapshot(sourceIdentity: "fixture", extractionIdentity: "spine-v1",
                parserIdentity: "mecab", dictionaryIdentity: "ipadic", catalogIdentity: catalog.identity,
                lexiconIdentity: identity)
            let scanStart = ContinuousClock.now
            let index = try await pipeline.buildBookIndex(snapshot: snapshot, maxConcurrentBlocks: workers,
                nextBlock: next, parse: { try parser.parse($0) })
            let end = ContinuousClock.now
            print("blocks=\(index.paragraphCount) matches=\(index.countsByRuleID.values.reduce(0,+)) indexBytes=\(index.encodedByteCount) elapsed=\(start.duration(to: end)) setup=\(start.duration(to: scanStart)) scan=\(scanStart.duration(to: end))")
            guard index.paragraphCount > 0 else { throw GrammarMatchError.invalidSourceEvidence }
            if mode == "taps" {
                // A separate input pass permits checking every paragraph without
                // retaining the novel or including input/encoding in tap latency.
                var times = [Duration]()
                while let block = try next() {
                    let begin = ContinuousClock.now
                    let details = try await index.details(forParagraph: times.count, source: block, pipeline: pipeline,
                        parse: { try parser.parse($0) })
                    times.append(begin.duration(to: .now))
                    digest.update(data: try details.encodedJSON())
                }
                guard times.count == index.paragraphCount else { throw GrammarMatchError.invalidSourceEvidence }
                let firstTap = times[0]
                times.sort()
                func percentile(_ p: Int) -> Duration { times[(times.count * p - 1) / 100] }
                print("taps=\(times.count) first=\(firstTap) p50=\(percentile(50)) p95=\(percentile(95)) p99=\(percentile(99))")
                print(digest.finalize())
            }
            return
        }
        try await pipeline.analyzeBook(maxConcurrentBlocks: workers, nextBlock: next,
            parse: { try parser.parse($0) }, receive: { index, doc in
            guard index == docs else { throw GrammarMatchError.invalidSourceEvidence }
            if first == nil { first = start.duration(to: .now) }
            chars += doc.source.unicodeScalars.count
            tokens += doc.tokens.count
            matches += doc.matches.count
            scopes += doc.documentScopeCount
            docs += 1
            try highlights?.append(doc)
            if mode == "verify" || mode == "highlights" { digest.update(data: try doc.encodedJSON()) }
            if mode == "foundation" { digest.update(data: try encoder.encode(doc)) }
        })
        guard let first else { throw GrammarMatchError.invalidSourceEvidence }
        print("workerLimit=\(workers) blocks=\(docs) scalars=\(chars) scopes=\(scopes) tokens=\(tokens) matches=\(matches)")
        print("first=\(first) elapsed=\(start.duration(to: .now)) mode=\(mode)")
        if mode != "throughput" { print(digest.finalize()) }
        if let highlights {
            // The extractor may have filled the pipe during analysis. Discard pass zero when timing.
            for pass in 0...3 { try highlights.replay(pass: pass, next: next) }
        }
    }
}
