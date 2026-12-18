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
enables the structural replay. The host supplies fixed IPADIC-style tokens and
JMdict rows for 猫だけだ。 so tokenizer and dictionary I/O do not enter the
measurements. The replay compares serial and parallel outputs, including marker
positions and supplementary matches. It excludes catalog loading.

For comparisons on identical data, pass `--expect-fingerprint 90d441a5463556e2`
with the snapshot measured below. For a different build, record the baseline's
`RESULT parityFingerprint` first. The fingerprint covers up to 25 ranked results
for each of 608 distinct headwords and eight additional queries, including
scores and field masks, plus five JMdict streams with token positions. The
benchmark separately checks public-only ranking against the original SQL on
14 queries and verifies all 64 long mappings at their expected positions.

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
