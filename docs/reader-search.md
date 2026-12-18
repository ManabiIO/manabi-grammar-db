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
  --companion /path/to/manabi-grammar-companion.sqlite
```

The defaults use `dist/manabi-grammar.sqlite` and `dist/reference-registry.json`.
Use `--grammar-db` and `--registry` to select another trusted build. The launcher
checks the registry digest and compares rule IDs, versions, languages, headwords
and variants. The Swift test compares the packed JMdict mappings with the public
table before timing the client. Keep the source data, Swift toolchain and hardware
fixed when comparing changes.

## Local release measurements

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
