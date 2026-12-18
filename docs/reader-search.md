# Profiling grammar search for Reader

Keep one Swift `GrammarKnowledgeBase` per immutable pair of public and companion
databases. Reuse it for autocomplete and JMdict links. Opening a fresh instance
for each keystroke repeats index loading and loses the in-memory display cache.
When installing a new pair, route new work to a new instance. Keep SQLite files
read-only and retain the previous pair until outstanding reads finish.

Run the profile from the grammar database repository on macOS with Python 3.11+
and a local Swift package containing `GrammarReadOnlyMatcherBenchmarkTests`.

```sh
python3 scripts/profile_reader.py \
  --swift-package /path/to/manabi-grammar-swift \
  --companion /path/to/manabi-grammar-companion.sqlite \
  --catalog /path/to/manabi-grammar-ja.mbcat
```

The defaults use `dist/manabi-grammar.sqlite` and `dist/reference-registry.json`.
Use `--grammar-db` and `--registry` to select another trusted build. The launcher
checks the registry digest and compares rule IDs, versions, languages, headwords
and variants. The Swift test compares the packed JMdict mappings with the public
table before timing the client. Keep the source data, Swift toolchain and hardware
fixed when comparing changes.

Omit `--catalog` to run just the database benchmarks. A trusted binary catalog
enables two structural replays. One repeats 猫だけだ。 and one uses six different
sentences from the morphology contract. They use fixed tokens and a small set
of lexical rows. They compare serial and parallel matches, including marker
positions and supplementary matches. Catalog loading, tokenization and
dictionary I/O are outside these timings.

For comparisons on identical data, pass `--expect-fingerprint 90d441a5463556e2`
with the snapshot measured below. For a different build, record the baseline's
`RESULT parityFingerprint` first. The fingerprint covers up to 25 ranked results
for each of 608 distinct headwords and eight additional queries, including
scores and field masks, plus five JMdict streams with token positions. The
benchmark also checks all public-only list fields against fully decoded entries,
ranking against the original SQL on 14 queries, and all 64 long mappings at
their expected positions.

## Article profiling and bundle verification

Pass `--tokens /path/to/cases.json` with `--catalog` to profile an article.
The input uses the tokenized sentence format below. The replay joins the
sentences with newlines and requires a single document within the engine's
32,768-byte input limit and output limits. Use `--documents-only` when testing a
different collection without the search benchmark's specific JMdict chains.
That mode skips the search fingerprint. The profiler reports catalog alignment
separately so an existing mixed-snapshot timing can be reproduced.

Before distributing a set of files to Reader, run the Swift CLI's strict check
from the Swift package. This checks the third file even when the two SQLite
databases agree. Additional searchable public entries are allowed.

```sh
.build/release/manabi-grammar-db verify-bundle /path/to/manabi-grammar.sqlite \
  --companion /path/to/manabi-grammar-companion.sqlite \
  --catalog /path/to/manabi-grammar-ja.mbcat --strict-catalog-versions
```

## Whole EPUB profiling

Use a local UTF-8 HTML/XHTML EPUB, an Apple release build and UTF-8 MeCab
IPADIC. From this repository, set `swift` to the Swift package path, `book` to
the EPUB and `catalog` to a verified binary catalog. For dictionary-backed
results also export `MANABI_PROFILE_LEXICON` pointing to the uncompressed
schema-v2 JMdict SQLite. Leaving it unset supplies empty lexical candidates,
which changes the set of matches.

```sh
set -eo pipefail
swift build --package-path "$swift" -c release --target ManabiGrammarAnalysis --jobs 2
p="$swift/.build/release"
d=$(mktemp -d)
swiftc -parse-as-library -O -I "$p" -import-objc-header /opt/homebrew/include/mecab.h \
  -L/opt/homebrew/lib -lmecab scripts/ProfileEPUB.swift \
  "$p/ManabiGrammarAnalysis.o" -o "$d/ProfileEPUB"
python3 scripts/profile_epub.py "$book" | /usr/bin/time -l "$d/ProfileEPUB" "$catalog" 4 verify
```

The extractor walks the entire spine in order, including navigation pages in
the spine. It trims paragraph boundaries and removes ruby readings, scripts
and styles. A terminating JSON null confirms the extractor finished. The
profiler counts Unicode scalars, projected tokens and matches. `verify` hashes
each complete block result in order. Repeat with `foundation` to independently
encode the results with sorted keys and compare SHA-256. Use `throughput` to
skip serializing the output. All modes include catalog load, MeCab and matching.
The optional dictionary adds a file digest, a prepared statement inside a
read-only transaction and a 4,096-entry expression cache. The profiler shares
one MeCab model across mutable taggers, acquiring at most one per active
worker. Extraction overlaps analysis. The timer and peak physical footprint
cover the Swift process.

### Initial four-worker results on an M1 Max

Single paired runs with the same parser, 641-rule mobile catalog and complete
output verification. The baseline uses Swift revision `fe3d368`, analyzing
documents in batches of eight with four workers, then encoding the batch with
Foundation. The new pipeline overlaps ordered delivery with the next blocks.
The two novels contained 2,201 and 3,313 blocks (58,602 and 92,626 tokens).
The optional dictionary contained 533,480 terms.

| Unicode scalars | JMdict | Matches | Baseline | Streaming | Speedup | Peak MB before → after |
| ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 93,473 | yes | 13,591 | 15.36 s | 1.84 s | 8.3× | 57.2 → 41.2 |
| 149,350 | yes | 21,258 | 22.71 s | 2.42 s | 9.4× | 61.8 → 42.5 |
| 93,473 | no | 10,380 | 13.64 s | 1.47 s | 9.3× | 49.3 → 35.3 |
| 149,350 | no | 16,859 | 20.53 s | 1.96 s | 10.5× | 53.8 → 35.7 |

Every pair produced the same SHA-256. These figures include scheduling and
output encoding improvements. The initial streaming measurements used a
single locked MeCab tagger and a read-only connection with a cache of
expression rows. They predate the field masks and per-book evidence cache.

### Second pass with the same four-worker limit

The table compares the initial streaming executable with Swift `5053017`
and the shared MeCab model in this profiler. Each cell is the median of three
fresh processes with JMdict and full output verification. Each novel ran in
the order A/B, B/A, A/B. Wall time includes setup and hashing. CPU time is
user plus system time. MB are decimal peak physical footprint.

| Scalars | Wall time before → after | Speedup | CPU before → after | Peak MB before → after |
| ---: | ---: | ---: | ---: | ---: |
| 93,473 | 1.962 → 1.025 s | 1.91× | 5.90 → 2.80 s | 41.0 → 41.6 |
| 149,350 | 3.124 → 1.593 s | 1.96× | 9.89 → 4.80 s | 41.6 → 42.3 |

First-block latency increased by about 13 ms to 102–116 ms with the extra
catalog indexes. Concurrent builds affected these timings. In a separate
three-pair run under heavier contention the medians were 3.26 → 1.68 s
and 4.44 → 2.68 s. Compare both wall and CPU time on the same hardware.

A final run of the original batch driver followed by the finished profiler
with JMdict measured 16.95 → 1.19 s (14.3×) and 28.90 → 2.50 s (11.5×).
These are single pairs under varying system load. Peak physical footprint
fell from 57.2 to 41.3 MB and from 59.1 to 41.4 MB respectively.

All six book/dictionary combinations, including a 46-block short work, had
identical SHA-256 results across the original matcher, the optimized matcher
and independent Foundation encoding. No EPUB text is included here.

The separate 200-sentence holdout isolates the Swift matcher from EPUB
extraction, MeCab and SQLite. With the same 641 rules and pretokenized input,
the first streaming revision took 182.0 ms and the second took 89.4 ms
(2.04×). Median sentence latency fell from 0.88 to 0.40 ms and p95 from
1.48 to 0.90 ms. Both runs produced 710 matches. The search and JMdict
fingerprint remained `90d441a5463556e2`.

The matcher compiles sets of accepted surface forms, lemmas, IPADIC features
and JMdict IDs into an index in memory. Each scope builds bitsets of matching
token positions. Intersections evaluate a conjunction and rotations line up
adjacent steps. The matcher can reject whole groups of alternatives before
building any match objects. When positions share a bit, the filter keeps
ambiguous candidates for exact validation. Very long scopes, exhausted
prefilters and diagnostic requests retain the existing general traversal.

A book reuses validated lexical rows for identical surface, reading and lemma
bytes. The cache is local to one invocation, holds at most 1,024 entries and
admits at most 1,024 charged bytes per entry. This is an accounting limit,
not a resident memory measurement. Cached rows retain their original input
charge and get fresh source offsets on every use. The pipeline continues to
check the provider generation. Neither optimization changes the distributed
catalog or adds persistent indexes.

These are Mac measurements with a local parser. Measure Reader's own parser,
lexical provider, text extraction and indexing on device before setting a
latency or memory budget.

For Reader, feed `GrammarAnalysisPipeline.analyzeBook` the same independent
text blocks used for rendering. Match IDs and offsets are local to each block.
Never cut a sentence or quote simply to fit a limit. Each block keeps the
32,768-byte source limit and 2 MiB result limit. On iOS, at most four blocks
execute and at most eight are outstanding per call. Stage results incrementally
and commit after success so a late generation change invalidates the whole run.

### Can the next change save another 5×?

At Swift `5053017` the targets for full fresh analysis are **205 ms and
319 ms** on the same M1 Max. These are one fifth of the four-worker medians
above. A new process can still benefit from the OS file cache. None of these
experiments measured a phone.

#### Where a first scan spends time

An instrumented release build timed consecutive stages with a monotonic
clock and **one worker**. These are representative single runs in ms, including
JMdict and full output verification. They explain where to experiment.
Parallel elapsed times must be measured separately.

| Stage | 93,473 scalars | 149,350 scalars |
| --- | ---: | ---: |
| Catalog, lexicon and parser setup | 171 | 101 |
| Input, scheduling, document merge and other work | 197 | 251 |
| MeCab and token projection | 267 | 145 |
| Token evidence including lexical lookup | 321 | 500 |
| Request validation | 79 | 120 |
| Preparation including dispatch | 238 | 325 |
| Rule traversal including candidate registration | 953 | 1,527 |
| Finish admission and resolve span queries | 117 | 151 |
| Complete matches | 231 | 346 |
| Encode and hash output | 83 | 126 |
| **Total (rounded)** | **2,659** | **3,591** |

The rule loop took 43% of the longer run. Even free traversal would give
only 1.74× for this breakdown. Two more runs under load spent 31% there,
with more time between scopes. The counts were stable. The longer novel
made 1,042,559 rule visits before the graph filter, visited 236,480 graphs
after filtering, found possible starts for 17,645 and emitted 21,258 matches.
Only 430 span queries were generated. Timings inside the rule loop overlap,
so adding witness and registration time to traversal would double count.

For a second check, four workers with an empty catalog, real token evidence
and no serialization took 0.77 and 1.41 s. Full verification in that round
took 1.28 and 2.25 s. This changes the execution path and produces zero
matches. It does not establish a lower bound. Only 85 blocks in
each novel repeated an earlier block byte for byte.

#### Reopening a book

Run the new `highlights` mode with five copies of the same spine. It first
runs full analysis, hashes the complete results as in `verify` and builds
an in-memory index. Pass zero absorbs extractor read-ahead. Use the median
of passes 1–3. Each replay checks each source SHA-256 in order, reads every
span and checks per-rule counts and total highlighted byte length.

```sh
for pass in 0 1 2 3 4; do
  python3 scripts/profile_epub.py "$book"
done | /usr/bin/time -l "$d/ProfileEPUB" "$catalog" 4 highlights
```

| In-memory replay | 93,473 scalars | 149,350 scalars |
| --- | ---: | ---: |
| Rule occurrences / spans | 13,591 / 17,927 | 21,258 / 28,467 |
| Highlight payload | 205,308 B | 318,168 B |
| Highlight replay including piped extraction | **103 ms** | **212 ms** |
| Peak physical footprint including initial scan | 41.2 MB | 42.6 MB |
| Full canonical JSON | 25,958,864 B | 41,136,630 B |
| LZ4 JSON per distinct block | 7,877,169 B | 12,641,473 B |
| LZ4 replay with full typed JSON decoding | 915 ms | 1,447 ms |

Each block uses a 32-byte source hash and a 32-bit end offset. Each match
uses a 16-bit catalog ordinal and span count, followed by 16-bit UTF-8 start
and end offsets per span. Payload excludes array capacity, catalog, identity
metadata and filesystem overhead. Both initial hashes matched the reference.
Replay excludes disk access to an index, UI rendering, match IDs, component
evidence and rebuilding Swift token and match objects. A separate local
experiment compressed unique canonical blocks with Foundation LZ4, then
decompressed, rehashed and decoded every result with `JSONDecoder` on one
thread. Those medians include extraction and cover three typed passes.
Both full hashes and token and match counts agreed.

For Reader, keep the optional index in app storage separate from the
read-only bundle. Bind it to the exact ordered source, parser, dictionary
(including user dictionaries), lexical snapshot, catalog ordering, scope
policy and engine/format version. Publish only after the final generation
check. Rematch a visible block when detailed evidence is needed. Bound cache
size, discard stale entries and apply the book's data protection policy.

#### Storage experiment

A local [SQLite WITHOUT ROWID](https://www.sqlite.org/withoutrowid.html)
table keyed by expression, reading, JMdict ID and alias flag stored the
17 categories as a bit mask on each term. This made expression lookup a
[single covering search](https://www.sqlite.org/queryplanner.html#covidx).
The 533,480-term file shrank from 53,649,408 to 27,398,144 bytes (49%).
All keys and decoded category memberships agreed in both directions.
To isolate result differences the experiment retained the original logical
identity after this comparison. A shipped schema needs its own verified
artifact digest, versioned metadata and a compatible reader.

Three alternating pairs per novel gave four-worker medians of 1.154 → 1.345 s
and 1.855 → 1.796 s, with identical result hashes. This is a storage option
with no consistent speed gain. No distributed file or schema changed.

#### What to prototype for a faster first scan

1. **Share recognition across rules.** Start with a shadow implementation
   beside the existing Swift filter. Following the [Hyperscan paper](https://www.usenix.org/conference/nsdi19/presentation/wang-xiang),
   select a rare required marker per alternative and share the remaining
   token tests across graphs. Use the existing field IDs and token masks.
   Evaluate common prefixes and suffixes once in compact arrays. Keep an
   always-considered path for forms without a safe marker. Measure memory
   and candidate reduction before adding anything to the distributed catalog.
2. **Separate recognition from evidence.** Keep every viable graph, start
   and end, including overlapping starts. A [Thompson-style state set](https://swtch.com/~rsc/regexp/regexp1.html)
   can merge recognition states, but paths with the same endpoints may
   carry different captures, guards and lexical queries. Pass viable starts
   to the existing exact witness code. Fall back for unsupported graphs,
   diagnostics and excessive scratch use. Preserve work limits, source and
   quote boundaries, cancellation, match order and provider generation checks.
3. **Cut work per token and result.** Test reuse of Reader's
   `parseRawOneBestMorphologyAnalysis` only for identical scope bytes and
   dictionary provenance. Measure a bounded per-worker buffer of field IDs
   and lexical row references. Defer Swift strings and arrays until required
   for confirmation or output. Use [Swift allocation profiling](https://developer.apple.com/videos/play/wwdc2024/10217/)
   to check the effect. Keep a complete-output benchmark alongside any
   highlight-only path so that deferred work stays visible.
4. **Measure the remaining serial costs.** Keep a verified catalog and
   read-only provider open across books, with a separate fresh-process test.
   Extracting the spines to a null sink took 120 and 250 ms (three-run
   medians). Extraction can overlap matching, but the Python harness will
   make further improvements hard to distinguish. Also test pre-extracted
   blocks and Reader's actual text path on a physical iPhone.

Packing nearby scopes into 64-bit words looks less promising on its own.
A counting experiment greedily grouped consecutive scopes up to 64 tokens,
left longer scopes alone and reset every eight blocks. Counting each enabled
graph once per group would reduce visits from 148,353 to 105,248 and from
236,480 to 187,142. That saves just 29% and 21% of graph visits even before
handling boundaries. Individual matches still require confirmation. This
experiment estimates work sharing only.

For each prototype, alternate release binaries on the same inputs and compare
full ordered SHA-256 against both the old engine and Foundation encoding.
Include long scopes, ambiguous witnesses, quotes, missing lexical evidence
and the existing holdout. Check first-block latency, CPU, peak physical
footprint and installed bytes. At four workers the 205/319 ms targets allow
at most 0.82/1.28 CPU seconds of concurrent work, versus the measured
2.80/4.80 CPU seconds. Any serial startup or waiting tightens that budget.
Keep the 5× goal open until the full first scan meets it.

### Native compact index and tap measurements

The Swift package now exposes `GrammarAnalysisPipeline.buildBookIndex`.
Use `index` to time one new book. Use `taps` with two copies of the spine
to build the index, then rematch each paragraph individually. The latter
compares every ordered rule ID and span with the index and hashes the full
details. Compare that digest with `verify`. No neighboring paragraphs are
prefetched. Use the Mac release product directory if cross-compilation last
set `.build/release` to the iPhone SDK products.

```sh
python3 scripts/profile_epub.py "$book" | /usr/bin/time -l "$d/ProfileEPUB" "$catalog" 4 index
for pass in 1 2; do
  python3 scripts/profile_epub.py "$book"
done | "$d/ProfileEPUB" "$catalog" 4 taps
```

Release on M1 Max with the same IPADIC parser and 533,480-term SQLite
provider. Tap timings are one complete pass after indexing. They include
the source check, parsing, lexical lookup, matching and projection check.
They exclude input extraction, final JSON serialization, UI and app startup.

| Paragraphs | Matches | Index bytes | Median tap | p95 tap | p99 tap |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 46 | 1,035 | 11,644 | 0.36 ms | 7.45 ms | 8.18 ms |
| 2,201 | 13,591 | 209,786 | 0.71 ms | 4.04 ms | 6.58 ms |
| 3,313 | 21,258 | 324,870 | 0.95 ms | 3.70 ms | 6.06 ms |

All three full result hashes matched Swift `5053017`. Fresh-process medians
of three runs per mode followed the order A/B/C, C/B/A, A/B/C under varying
machine load. A and B include full JSON and SHA. C builds and checks the
in-memory file, with no disk write. It defers details until a tap.

| Scalars | A old verify | B new verify | C new index | A → C CPU | A → C peak MB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 93,473 | 1.582 s | 1.718 s | 1.344 s | 3.46 → 3.06 s | 41.2 → 42.0 |
| 149,350 | 2.066 s | 2.031 s | 1.758 s | 5.34 → 4.47 s | 41.7 → 44.0 |

The compact path improved first-scan elapsed time by about 1.18× in these
comparisons. Full verification was slower on the shorter novel. Shared
recognition trades additional catalog memory and preparation for fewer
repeated predicate walks. The first-scan 5× target remains open.

### Whole-book scheduling and predicate masks

Compare Swift `cdfe75e` with `a9b6df9` using the same profiler, parser,
lexicon, catalog, inputs and four-worker limit. Both versions generated the
same ordered evidence hashes. The index still uses 209,786 and 324,870 bytes.
Each cell gives the median of four fresh processes per version, with paired
order AB, BA, BA, AB. Each pair ran index mode followed by full verification.
The machine was also running other jobs, so compare versions within each
row. CPU seconds are user plus system time. Peak MB are physical footprint.

| Paragraphs | Mode | Elapsed seconds | Speedup | CPU seconds | Peak MB |
| ---: | --- | ---: | ---: | ---: | ---: |
| 2,201 | Index | 1.572 → 1.194 | 1.32× | 3.28 → 3.04 | 42.6 → 41.9 |
| 3,313 | Index | 2.750 → 2.198 | 1.25× | 5.40 → 5.04 | 43.6 → 43.2 |
| 2,201 | Full JSON and SHA | 1.818 → 1.614 | 1.13× | 3.53 → 3.25 | 42.6 → 42.4 |
| 3,313 | Full JSON and SHA | 3.842 → 3.356 | 1.14× | 5.75 → 5.47 | 43.0 → 43.5 |

The index builder now encodes each completed block on its worker. A slow
paragraph can hold up delivery while the other workers continue scanning.
At four workers the window grew from eight to 32 blocks. Waiting results
contain a digest, length and packed spans. Full evidence retains its original
eight-block window. Both modes can resolve more predicates by integer ID,
inline terminal checks during graph traversal and delay allocating fallback
start positions until needed.

The separate tap sweep on all three EPUBs reproduced the previous complete
hashes after rematching all 5,560 paragraphs. Under heavy load the novel
medians were 2.09 and 1.75 ms, with p95 of 9.36 and 6.15 ms. No tap triggered
analysis of neighboring paragraphs. These results still leave the 5×
first-scan target open.

### Index compatibility and tap verification

Swift `585c963` uses sorted rule IDs for index ordinals. JSON and binary
catalogs can share an identity even when JSON authoring order differs from
binary storage order. Rebuild indexes from the earlier engine revision on
snapshot mismatch. The read-only catalog and dictionary files still work.

Ten paired runs per novel compared `d442a84` and `585c963` with four workers.
Each version ran first in five pairs. Load varied considerably between runs.
The table gives medians for the same index workload on the M1 Max with
the SQLite provider. The larger book showed little change in elapsed time.

| Paragraphs | Elapsed seconds | CPU seconds | Peak MB |
| ---: | ---: | ---: | ---: |
| 2,201 | 0.804 → 0.769 | 2.58 → 2.50 | 42.2 → 42.5 |
| 3,313 | 1.209 → 1.203 | 4.05 → 4.01 | 43.1 → 43.6 |

Taps now check the ordered rule IDs and their spans directly
against packed records. A separate sweep over all 5,560 paragraphs in the
three books reproduced the full evidence hashes. Median and p95 times
were 0.48 and 2.91 ms for the 2,201-paragraph novel and 0.67 and 2.71 ms
for the 3,313-paragraph novel. These timings exclude Reader UI and the
Reader-specific JMdict batch cache, which has separate regression tests.

### Screening the first scan before dictionary lookup

The book index screens candidate paths using token fields with JMdict
conditions left open. It resolves rows for surviving predicates and lexical
boundary exclusions. For possible pronunciation guides, it requests
readings for up to eight consecutive nouns before the opening parenthesis.
Larger scopes and catalogs beyond the screening budget use the full path.
Exact matching, span queries, and on-demand rematching still run against
the same read-only dictionary generation.

The profiler now reports `setup`, `scan`, and total `elapsed` for `index`
and `taps`. Setup opens the catalog and lexicon concurrently. Measure both
the four-worker iOS limit and the eight-worker desktop default on a Mac.

```sh
for workers in 4 8; do
  python3 scripts/profile_epub.py "$book" | /usr/bin/time -l "$d/ProfileEPUB" "$catalog" "$workers" index
done
```

These M1 Max medians compare Swift `49e6f27` and its original profiler
with the screened scan and updated profiler. Each configuration ran eight
times per novel in a fresh process. The order alternated between baseline,
four workers, eight workers and its reverse. Each process received the
same pre-extracted paragraphs after it printed the lexicon identity.
For comparability with the old executable, the scan column measures from
that handoff to the first index result, including parser initialization.
Total elapsed also includes catalog loading and the 51 MB dictionary
digest. No run read a saved book index.

| Paragraphs | Version | Scan | Total elapsed | CPU seconds | Peak MB |
| ---: | --- | ---: | ---: | ---: | ---: |
| 2,201 | Baseline, 4 workers | 1.406 s | 1.574 s | 3.13 | 42.47 |
| 2,201 | Screened, 4 workers | 0.774 s | 0.917 s | 2.09 | 40.49 |
| 2,201 | Screened, 8 workers | 0.722 s | 0.876 s | 2.11 | 41.82 |
| 3,313 | Baseline, 4 workers | 2.239 s | 2.429 s | 5.17 | 42.86 |
| 3,313 | Screened, 4 workers | 1.306 s | 1.454 s | 3.40 | 41.49 |
| 3,313 | Screened, 8 workers | 1.063 s | 1.205 s | 3.42 | 43.24 |

At four workers the scans improved by 1.82× and 1.71×. The desktop default
gave 1.95× and 2.11×, or 1.80× and 2.02× including setup. The Mac was
under varying load. These ratios are specific to this run, and physical
iPhone measurements remain open. On all three EPUBs, rematching 5,560
paragraphs reproduced the prior full evidence hashes, ordered highlights
and index sizes of 11,644, 209,786 and 324,870 bytes.

A separate test piped the EPUB extractor directly into each process under
heavier contention. In four alternating pairs, median elapsed time including
setup changed from 2.049 to 1.148 seconds and from 2.661 to 1.839 seconds.
That is 1.78× and 1.45× for the streaming command. The 3–4× initial-scan
goal remains open.

### Pruning candidate paths on the first scan

Swift `8e36f31` checks distinctive endings of large expanded rules and
rules out impossible scope boundaries before building a match. For
Godan aspect queries, it looks for the required connective and ending
in the original UTF-8 bytes. The spelling can straddle tokens or end
inside one. A surviving spelling still needs exact lexical evidence.

On scopes shorter than 64 tokens, a complete branch mask can identify a
single path. Ambiguous paths still use ordered enumeration. For independent
token captures the index now computes full evidence for tied starts only.
The first captured byte determines the tie, including when two rules share
that byte. Cases involving sequence composition, competing component
assignments or uncertain budgets still use ordinary completion.

Eight order-balanced pairs per row compared release binaries against Swift
`ca6cd2f` on the M1 Max. Both received the same pre-extracted paragraphs
from memory in fresh processes with the 641-rule catalog and read-only
SQLite provider. The table shows medians. Scan includes parsing and
building a new index. Total includes catalog, parser and dictionary setup.
Neither includes EPUB extraction. CPU and peak footprint cover the process.

| Paragraphs | Workers | Scan, ms | Speedup | Total, ms | CPU, s | Peak MB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2,201 | 4 | 363 → 255 | 1.42× | 451 → 344 | 1.505 → 1.100 | 40.76 → 41.13 |
| 3,313 | 4 | 705 → 495 | 1.42× | 802 → 595 | 2.825 → 2.010 | 41.71 → 41.94 |
| 2,201 | 8 | 346 → 240 | 1.44× | 442 → 339 | 1.940 → 1.390 | 42.58 → 42.53 |
| 3,313 | 8 | 464 → 305 | 1.52× | 557 → 398 | 3.055 → 2.090 | 43.54 → 43.89 |

Machine load varied across rows. The four-worker limit matches iOS policy.
Physical iPhone timing and another 2× speedup remain open. Rematching all
5,560 paragraphs across the three EPUBs reproduced the ordered highlights,
full evidence hashes and index sizes above. Median tap times on the novels
were 0.41 and 0.56 ms, with p95 of 2.47 and 2.02 ms. An experimental cache
of per-token postings slightly increased CPU time on both novels and was
discarded.

### Skipping impossible branches before matching

Swift `b06f251` shares a spelling lookup across morphology, rule and
graph indexes. It skips a branch when a required group of literals is
absent. For graph steps that need JMdict, the scan requests rows only
where the remaining steps could still match. Independent component
highlights use the selected source bytes directly. Ties and uncertain
budgets still go through full evaluation.

On the 92,626-token novel, diagnostic runs counted 3,269,061 graph node
visits, down from 6,339,773. The same 21,070 graphs survived screening.
Token positions requested from JMdict fell from 8,586 to 5,094.

These M1 Max release medians use the same 641 rules, read-only SQLite
dictionary and pre-extracted paragraphs as above. Each row covers all six
orders of the three binaries, with a fresh process for every scan and
no saved index. Compare within rows because machine load varied. The
speedups compare the new scan with each earlier version.

| Paragraphs | Workers | `ca6cd2f`, ms | `8e36f31`, ms | `b06f251`, ms | vs. `ca6cd2f` | vs. `8e36f31` |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2,201 | 4 | 378.8 | 253.8 | 238.0 | 1.59× | 1.07× |
| 3,313 | 4 | 646.9 | 457.4 | 397.9 | 1.63× | 1.15× |
| 2,201 | 8 | 279.7 | 192.6 | 184.1 | 1.52× | 1.05× |
| 3,313 | 8 | 563.4 | 378.5 | 334.9 | 1.68× | 1.13× |

With four workers, the iOS limit, total time including setup fell from
340.7 to 326.4 ms and 553.8 to 485.7 ms compared with `8e36f31`. CPU time fell
from 1.085 to 1.000 s and 1.800 to 1.530 s. Peak footprint fell from
41.00 to 40.09 MB and 42.13 to 41.03 MB. These figures exclude EPUB
extraction. The 2× scan target and physical iPhone timing remain open.

Rematching all 5,560 paragraphs preserved ordered highlights, full
evidence hashes and encoded index sizes across the three EPUBs. Median
and p95 tap times were 0.43 and 2.56 ms on the first novel and 0.60 and
2.18 ms on the second.

### Reusing Reader JMdict

Build the alias supplement from an independently verified, complete
schema-v2 lexical database. Choose a fresh physical output path.

```sh
python3 scripts/reader_jmdict_aliases.py "$MANABI_PROFILE_LEXICON" "$d/aliases.bin"
```

On this fixture the file is 395,387 bytes. The Swift adapter returned all
19,406 alias IDs across 19,320 expressions when checked against SQLite.
The supplement contains no ordinary terms or definitions. Reader supplies
the underlying JMdict forms, applicable senses and provenance. The adapter
batches surface and lemma lookups for scopes up to 64 tokens and converts
the applicable parts of speech into the grammar categories.

Before shipping, qualify each Reader dictionary generation against the full
reference projection. A correct alias table alone cannot establish parity
for restricted senses and form pairs. Measure actual Reader lookups, taps,
indexing and thermal behavior on device. These Mac figures use the profiling
lexicon and do not establish a speedup over Reader's dictionary UI.

## Shipping the read-only client on iOS

Use a search-only `GrammarKnowledgeBase` until the reader needs structural
matching. Load the catalog off the main thread and pass it to
`GrammarEngine(catalog:knowledgeBase:)` with that same knowledge base.
Ship one catalog per language. The existing MBGCAT03
format works across platforms. On macOS, pack it once for an Apple client
with Compression.framework support. Use a fresh output path.

```sh
cli=.build/release/manabi-grammar-db
"$cli" pack-catalog rules.mbcat --output mobile.mbcat
"$cli" verify-bundle public.sqlite --companion companion.sqlite \
  --catalog mobile.mbcat --strict-catalog-versions
for file in rules.mbcat mobile.mbcat; do
  /usr/bin/time -l "$cli" verify-catalog "$file"
done
```

The loader verifies the packed body checksum, then streams independent LZ4
blocks through a reusable 64 KiB window with one extra byte for length checks.
Fields crossing blocks may need temporary storage. No expanded catalog is
written to disk. The loader builds the same in-memory rules from either file.
The graph node stride fell from eight to six bytes. For the 687,707 nodes in
this catalog, the node data alone shrank by 1,375,414 bytes (1.31 MiB).

Five alternating pairs of fresh Mac release CLI processes gave the following
medians for 641 rules. Both paths used `.mappedIfSafe`. Decoding includes the
checksum and excludes opening the file. Resident memory includes file-backed
pages, so use the peak physical footprint to judge process memory cost.

| Catalog measurement | Portable MBGCAT03 | Apple MBGLZ401 |
| --- | ---: | ---: |
| File size | 12,291,178 bytes | 5,629,597 bytes |
| Decode | 49.37 ms | 49.74 ms |
| Resident memory after decode | 45.23 MiB | 39.41 MiB |
| Peak physical footprint | 28.11 MiB | 28.64 MiB |

The 54.2% saving applies to the installed catalog alone. It excludes the
SQLite pair, app packaging and any download compression. The aligned
660-entry pair passed strict verification with the packed file. The median
fresh engine open, warmup and teardown took 53.12–63.56 ms across two runs.

On a memory warning or when backgrounding, call `await engine.releaseMemory()`
or `await knowledgeBase.releaseMemory()`. This evicts packed search and JMdict
indexes, decoded lesson and display caches, the public fallback projection
and reclaimable SQLite pages. Active reads can retain or reload those values.
Release the engine and other catalog references to free the compiled rules.

Each parallel iOS document uses at most four workers. A delayed first scope
can hold up to eight scopes in progress or waiting for ordered merge. These
are conservative initial limits. Use the serial API for a mutable parser.
The 2 MiB document limit is checked incrementally using batches of 64 tokens
and 16 matches, including the exact counts of JSON separators and metadata.
Canonical encoding still determines match identities.

### Article memory profile

Five alternating pairs of fresh Mac release processes replayed the same
2,867 tokens through `GrammarAnalysisPipeline.analyzeDocument` in parallel.
The harness used the packed catalog, pretokenized input, and empty lexical
provider from the article benchmark. It stopped after structural analysis,
before SQLite enrichment or drawing. Both builds already had six-byte graph
nodes and bounded parallel merging. The comparison isolates the changes
to JSON size checks in Swift commit `fe3d368`.

| Median per process, measured with `/usr/bin/time -l` | Full document encoding | Incremental counting |
| --- | ---: | ---: |
| Peak physical footprint | 50.77 MiB | 41.20 MiB |
| Wall time including setup | 0.59 s | 0.61 s |
| Structural matches | 710 | 710 |

The peak fell by 18.8%. Wall times overlapped (0.56–0.66 s and 0.51–0.62 s).
Both methods counted exactly 1,414,925 bytes on this input. In the full
release run with the mixed snapshots below, the search and JMdict fingerprint
remained `90d441a5463556e2`. Six warm autocomplete queries took 270 µs and
the mixed 1,000-token JMdict stream took 126 µs. Standalone sentence analysis
returned 710 matches over 200 sentences with p50 7.30 ms and p95 13.22 ms.

The Swift package cross-built in release mode for arm64 iOS 15. All timings
and memory measurements here are from a Mac. Validate on a physical iPhone
with Reader's parser, dictionary, UI and licensed content before choosing
device-specific limits.

## Fourth release profile

The original 647-entry pair and 641-rule catalog used for the earlier timings
are **mixed snapshots**. The two SQLite files agree, but 13 catalog IDs have
no public entry and 201 shared IDs differ in version. This combination is
useful for reproducible performance comparisons only. One article match had
no corresponding public lesson. The profiler now prints these discrepancies,
and strict bundle verification rejects the combination.

The comparison below uses that same input on a Mac in release mode, starting
from Swift commit `8817120`. The 200-sentence article contained 2,867 tokens,
710 structural matches, 205 distinct confirmed rules and 14 supplementary hits.
The replay uses an empty structural lexicon and three fixed JMdict rows for
supplementary matching. Measurements exclude parsing, structural matching and
UI drawing. Each tap sweep queries all 2,867 tokens once. The UTF-8 sweep
queries their starting offsets.

| Operation | Before | After |
| --- | ---: | ---: |
| Add display metadata and mappings to the article | 93.15 ms | 4.78 ms |
| Token tap sweep | 80.17 ms | 0.64 ms |
| UTF-8 tap sweep | 83.34 ms | 0.76 ms |
| Article summary and JLPT breakdown | 0.89 ms | 0.50 ms |

A separate compatibility run used a temporary pair built from the website's
660-entry dataset with the same binary catalog. All 641 rule identities and
versions matched. All 710 confirmed hits resolved to public entries, and the
default display fields, mappings and spans agreed with full lesson resolution.
This fixture has only 13 JMdict mappings and produced no supplementary hits.
Opening the engine, warming the pair and releasing it took a median of 46.61 ms
with the OS file cache available. Neither run included licensed explanations.

For normal article analysis, keep `resolveFullEntries` off. The default reads
identity and mapping fields once per distinct public entry. Request a full
lesson when the reader opens it. The token lookup index is derived in memory,
including after decoding saved results. It is used for at least 32 total hits,
at most 32,768 ordered tokens and at most 131,072 match-to-token references.
Other inputs retain scan behavior. These limits bound index construction and
do not truncate matches. The databases remain read-only.

## Third release profile

Swift commits `96c0c98` and `8817120` are compared with `370a89e` on the same
Mac and artifacts as the second profile. Times below are milliseconds per operation. The last column
shows the range of medians across two runs with the same optimized client code.

| Workload | Baseline | Optimized |
| --- | ---: | ---: |
| Public list, first 25 entries | 247.29 | 0.48–0.52 |
| Public list, 25 entries at offset 323 | 248.39 | 0.48–0.50 |
| Public list, last 12 entries | 244.17 | 0.25–0.27 |
| Fresh public DB, first 25 hits for に | 12.06 | 1.68–2.05 |
| Reused public DB, six queries | 11.58 | 4.30–4.89 |
| Prepared analysis, one short sentence | 3.04 | 1.95–2.52 |
| Six different sentences serially | 22.48 | 15.18–17.73 |
| Six different sentences in parallel | 9.68 | 6.70–7.24 |
| 64 repeated sentences serially | 183.14 | 127.10–131.42 |
| 64 repeated sentences in parallel | 56.93 | 26.22–34.48 |

Public browsing now pages in SQLite. Public list results decode identity,
mappings, alternatives and the first example. Full lesson validation still
runs on detail reads. Search checks a small bitset for missing three-byte
sequences before applying SQLite LIKE to example text. These filters add
256 bytes per cached row (about 162 KiB here, at most 1 MiB of bit storage)
to the lazy projection described below. A first query that needs the projection
still costs more. A fresh public search for `must` took 15.98 ms in the full run.
Use the companion for interactive search when available.

Native analysis retains the admitted candidates only while resolving span
queries. It shares immutable graph data and prepares the subset of rules needed
for sequence composition and source refinement. The public preflight and
completion APIs remain available for external providers.

A separate release run over `real-japanese-holdout-v2.json` used 2,867 fixed
MeCab IPADIC tokens from 200 sentences and an empty lexical provider.
The prepared pipeline returned 710 matches, with median latency of 7.02 ms
per sentence and p95 of 12.64 ms. Outside the timed pass, the test compared
the entire encoded result with explicit preflight and completion for every
sentence. This checks execution parity, not linguistic accuracy. To repeat
the check, set `MANABI_BENCHMARK_MBCAT_PATH` to the binary catalog and
`MANABI_BENCHMARK_TOKENS_PATH` to the tokenized cases, then run
`swift test -c release --filter testHoldoutSentenceLatencyBenchmark` in the
Swift package. Each case supplies `id`, `genre`, `sentence` and an array of
`tokens` with `surface`, `features`, `startUTF8` and `endUTF8`.

For Reader startup, load the prepared binary catalog off the main thread
and reuse the engine. In a separate round-trip check on the 641-rule JSON
catalog, preparing JSON took 12.22 s and decoding the compact binary took
79 ms. These are single Mac observations. Measure launch and passage analysis
again on device with Reader's actual parser and lexicon.

## Second release profile

The baseline is the first optimized client at `0f45f60`. These Mac measurements
use Swift 6.4.2, 647 lessons, 6,573 search tokens, 20,177 postings, 710 JMdict
mappings and 641 compiled rules. There were no editorial overlays or licensed
lesson bodies. Times are medians per operation. The final column shows the range
of medians across two candidate runs. Fresh runs reopen the databases with the
OS file cache available. Reused runs keep one client open.

| Workload | Baseline | Optimized |
| --- | ---: | ---: |
| Fresh public DB, first 25 hits for に | 17.16 ms | 11.75–12.76 ms |
| Reused public DB, six queries | 53.75 ms | 11.56–11.78 ms |
| Fresh pair, first lookup for ほど | 1.85 ms | 1.49–1.51 ms |
| Fresh pair, first JMdict matcher load | 1.51 ms | 1.01–1.25 ms |
| Reused pair, six autocomplete queries | 263 µs | 245–250 µs |
| Packed index, pasted Japanese sentence | 121 µs | 60–62 µs |
| Packed index, five queries | 89 µs | 57–59 µs |
| JMdict, 100 mixed tokens | 50 µs | 19 µs |
| JMdict, 1,000 mixed tokens | 339 µs | 113–118 µs |
| JMdict, 1,000 tokens with contiguous chains | 244 µs | 102–104 µs |
| JMdict, 1,000 tokens with gapped chains | 325 µs | 110–113 µs |
| Search and resolve one lesson with references | 719 µs | 440–443 µs |
| Prepared structural analysis, one sentence | 4.32 ms | 3.00–3.32 ms |
| Prepared analysis, 64 sentences serially | 229.5 ms | 182.7–186.5 ms |
| Prepared analysis, 64 sentences in parallel | 84.7 ms | 51.9–59.5 ms |

The two search modes have different semantics and query sets. Use the paired
index for ranked search in Reader. Without a companion, a page of headword
matches can return immediately. A search that needs alternate forms or examples
lazily projects up to 4 MiB of text across at most 4,096 rows per open public
database. Larger snapshots fall back to SQL. The decoded payload cache has a
64-item limit and a 512 KiB cost budget based on serialized bytes. These are
cache settings, not measurements of resident memory.

The repeated sentence isolates per-scope overhead. It does not predict latency
for a varied article on an iPhone. Measure on device with the production parser,
lexicon, licensed payloads and typical Reader passages before setting a UI budget.

## First release profile

These are medians in microseconds per operation on a Mac with Swift 6.4.2.
The snapshot contained 647 lessons, 6,573 search tokens, 20,177 postings and
710 JMdict mappings. It had no editorial overrides or licensed lesson bodies.
The test reports index decoding separately and warms the interactive paths.
Batch timings cover every query in the batch.

| Operation | Before | After |
| --- | ---: | ---: |
| Pasted Japanese sentence, embedded form fallback | 1,040 | 123 |
| Five packed-index queries | 95 | 85 |
| Autocomplete, six queries with up to 25 results each | 1,741 | 252 |
| Two adjacent JMdict IDs | 1.89 | 1.45 |
| Two JMdict IDs separated by one token | 1.97 | 1.48 |
| Repeated JMdict combination lookup with display metadata | 107 | 1.90 |
| Search and resolve one lesson with references | 914 | 706 |

The mixed 100-token fixture produced 55 hits, including 12 combinations, before
and after optimization. The matcher uses preselected JMdict candidates. These
measurements exclude tokenization, private structural rule evaluation, rendering,
and device-specific I/O in Reader.
