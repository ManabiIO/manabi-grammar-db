# Storybooks Japan

The eleven examples use Japanese sentences from [Manabi Sentence DB](https://github.com/ManabiIO/manabi-sentence-db/tree/0a023538f2ab6823e5160c270b288530d82f0bea) and corresponding passages from the English editions of the same stories. The publisher [documents translation and proofreading](https://github.com/global-asp/storybooks-japan/blob/812deb4d7089a6f616363c92c21750e077aac4d2/about/index.html). Each Japanese colophon credits a translator and identifies the English work. The corresponding English edition credits the same writer and links the same African Storybook work. Both pages state the same license.

Here `human-original` identifies the published English source edition. It makes no claim about the first language of an oral tradition. Sentence DB leaves translation method and direction unknown. Manabi checks the additional publisher evidence and selects the corresponding English passage within the shared block. The sentence alignment is Manabi’s selection. The project imports no illustrations or recordings.

## Passage credits

Retain the full attribution, edition links, license and modification notice from each record. The table links directly to the selected blocks.

| Story | Text | Japanese translation | Illustration credit | English | License |
| --- | --- | --- | --- | --- | --- |
| [なにしてるの？](https://global-asp.github.io/storybooks-japan/stories/ja/0008/#text09) | [Nina Orange](https://africanstorybook.org/reader.php?id=7292) | dohliam | Wiehan de Jager | [text09](https://global-asp.github.io/storybooks-japan/stories/en/0008/#text09) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [ノジベレと三本の髪の毛](https://global-asp.github.io/storybooks-japan/stories/ja/0066/#text08) | [Tessa Welch](https://africanstorybook.org/reader.php?id=1880) | Masato Tanaka | Wiehan de Jager | [text08](https://global-asp.github.io/storybooks-japan/stories/en/0066/#text08) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [ノジベレと三本の髪の毛](https://global-asp.github.io/storybooks-japan/stories/ja/0066/#text11) | [Tessa Welch](https://africanstorybook.org/reader.php?id=1880) | Masato Tanaka | Wiehan de Jager | [text11](https://global-asp.github.io/storybooks-japan/stories/en/0066/#text11) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [ミツオシエの仕返し](https://global-asp.github.io/storybooks-japan/stories/ja/0072/#text03) | [Zulu folktale](https://africanstorybook.org/reader.php?id=2099) | Akiko Nagayama | Wiehan de Jager | [text03](https://global-asp.github.io/storybooks-japan/stories/en/0072/#text03) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [ミツオシエの仕返し](https://global-asp.github.io/storybooks-japan/stories/ja/0072/#text08) | [Zulu folktale](https://africanstorybook.org/reader.php?id=2099) | Akiko Nagayama | Wiehan de Jager | [text08](https://global-asp.github.io/storybooks-japan/stories/en/0072/#text08) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [本を読むのが好き！](https://global-asp.github.io/storybooks-japan/stories/ja/0087/#text03) | [Letta Machoga](https://africanstorybook.org/reader.php?id=10547) | Tetsuya Okabe | Wiehan de Jager | [text03](https://global-asp.github.io/storybooks-japan/stories/en/0087/#text03) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [鶏とヤスデ](https://global-asp.github.io/storybooks-japan/stories/ja/0141/#text08) | [Winny Asara](https://africanstorybook.org/reader.php?id=9094) | Rion Nakamichi | Magriet Brink | [text08](https://global-asp.github.io/storybooks-japan/stories/en/0141/#text08) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [おばあちゃんのバナナ](https://global-asp.github.io/storybooks-japan/stories/ja/0294/#text08) | [Ursula Nafula](https://africanstorybook.org/reader.php?id=2094) | Yoshimi Matsui | Catherine Groenewald | [text08](https://global-asp.github.io/storybooks-japan/stories/en/0294/#text08) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [ワックスの子供たち](https://global-asp.github.io/storybooks-japan/stories/ja/0337/#text06) | [Southern African Folktale](https://africanstorybook.org/reader.php?id=2181) | Shinji Kanda | Wiehan de Jager | [text06](https://global-asp.github.io/storybooks-japan/stories/en/0337/#text06) | [CC-BY-3.0](https://creativecommons.org/licenses/by/3.0/) |
| [草木に話しかけるカライ](https://global-asp.github.io/storybooks-japan/stories/ja/0089/#text08) | [Ursula Nafula](https://africanstorybook.org/reader.php?id=13545) | Aiko Komatsu | Jesse Pietersen | [text08](https://global-asp.github.io/storybooks-japan/stories/en/0089/#text08) | [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/) |
| [サキマの歌](https://global-asp.github.io/storybooks-japan/stories/ja/0315/#text08) | [Ursula Nafula](https://africanstorybook.org/reader.php?id=13244) | Miho Irie | Peris Wachuka | [text08](https://global-asp.github.io/storybooks-japan/stories/en/0315/#text08) | [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/) |

## Reproduce the selections

Use the linked Sentence DB revision with its dependencies installed. From that checkout, choose a new absolute output directory and run

```sh
output="$(mktemp -d)"
for source in storybooks-japan-ja storybooks-japan-by4-ja; do
  python -m manabi_sentence_db snapshot --source "$source" --mode full --output "$output/$source"
  python -m manabi_sentence_db build --snapshot "$output/$source/manifest.json" \
    --output "$output/$source-build" --format jsonl --shard-compression none
done
```

From Grammar DB with the same shell, run `python scripts/storybook_examples.py "$output" --fetch-english`. It saves only missing, hash-verified English pages in `paired/` and prints the selected YAML by rule. Omit the fetch flag for offline use. Pass `--storybooks-root "$output"` to [the full verifier](../README.md#examples-and-translations).

The [selection file](../references/storybooks-selection.json) pins both HTML files, the Japanese build, the occurrence, the two text hashes and the complete credited record. Line numbers start at one. English ranges count Unicode code points from zero, exclude the end offset and apply after collapsing whitespace to single spaces. The full Japanese page must agree across editions and with the Sentence DB source unit. No Japanese wording is rewritten.
