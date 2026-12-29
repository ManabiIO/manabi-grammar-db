# Sharing a vocabulary assessment with a grammar lesson

A learner should be able to recognize the whole dictionary item and the lesson for the same reason. A shared spelling or a matching English gloss alone is insufficient. Content authors declare equivalence through the `learningEquivalentJmdictId` field. Learners have no linking step.

## Review method

Review the complete entry, its alternative forms, the lesson examples and the teaching references beside each YAML file. Ask whether someone who recognizes one side could still sensibly need to study the other. Consider polarity, attachment, register, clause structure and alternate word identities. If in doubt, leave the field absent. Keep dictionary search links, related lessons and matcher rules intact.

The December 2026 review joined the 660 source rules to 656 Reader points by rule ID and version. The reference dictionary was the [December 28 English JMdict snapshot](https://github.com/scriptin/jmdict-simplified/releases/tag/3.6.2%2B20261228215504). All 550 IDs across 724 source mappings existed. The counts below describe these versions only.

1. Keep the 169 points consisting solely of ordered combinations independent. For instance, knowing both endpoints in から〜まで does not assess the paired construction.
2. Keep the 32 points with multiple mapping options independent. For example, ている can be indexed as one item and as a sequence. Both are useful for search.
3. Keep the 124 remaining points whose single entry is also a standalone link from another point independent. The [uses of を](https://www.coelang.tufs.ac.jp/mt/ja/gmod/contents/explanation/053.html) exemplify why. Occurrence as part of another point’s longer combination alone does not disqualify an entry.
4. Compare lesson meanings for the 155 remaining entries with multiple senses. No pair in this group was selected. Some target a particular function such as auxiliary おく. Others are close lexical matches but the examples cover only part of the entry, such as the fleeting quality of life for 儚い and absent-mindedness for ぼんやり. Additional senses are a reason to check coverage, not a permanent structural prohibition.
5. Review the remaining 176 individually. Select 16 complete lexical items. Retain 160 separate assessments as detailed below.

## Reviewed pairs

The lesson links lead to the reviewed examples. Each linked reference provides an additional check on usage. The number in the first column is the Reader grammar ID. The YAML is the authority for the live relation.

| ID | Lesson | JMdict | Reason to share |
|---|---|---:|---|
| 85 | [はかどる (捗る)](../grammar-ja/%E3%81%AF%E3%81%8B%E3%81%A9%E3%82%8B%20(%E6%8D%97%E3%82%8B).yaml) | 1430570 | The verb means that work makes good progress. Both the research and castle examples use ordinary verb inflection. [Usage](https://en.wiktionary.org/w/index.php?title=%E6%8D%97%E3%82%8B&oldid=87431946) |
| 193 | [比べものにならない](../grammar-ja/%E6%AF%94%E3%81%B9%E3%82%82%E3%81%AE%E3%81%AB%E3%81%AA%E3%82%89%E3%81%AA%E3%81%84.yaml) | 1640500 | The whole idiom expresses a mismatch in quality. The comparison remains the same in its spelling variants. [Usage](https://en.wiktionary.org/w/index.php?title=%E6%AF%94%E3%81%B9%E7%89%A9%E3%81%AB%E3%81%AA%E3%82%89%E3%81%AA%E3%81%84&oldid=39355086) |
| 239 | [今では](../grammar-ja/%E4%BB%8A%E3%81%A7%E3%81%AF.yaml) | 1288910 | The adverb contrasts the present day with the past in both example sentences. [Usage](https://www.weblio.jp/content/%E4%BB%8A%E3%81%A7%E3%81%AF) |
| 254 | [お茶を濁す](../grammar-ja/%E3%81%8A%E8%8C%B6%E3%82%92%E6%BF%81%E3%81%99.yaml) | 2102530 | The fixed idiom describes evading an awkward issue. Its meaning belongs to the whole expression, never to tea or clouding separately. [Usage](https://kotobank.jp/word/%E5%BE%A1%E8%8C%B6%E3%82%92%E6%BF%81%E3%81%99-452966) |
| 274 | [とっさに](../grammar-ja/%E3%81%A8%E3%81%A3%E3%81%95%E3%81%AB.yaml) | 1565180 | The adverb describes acting in the instant something happens, as in the sudden intervention in the lesson. [Usage](https://www.weblio.jp/content/%E3%81%A8%E3%81%A3%E3%81%95%E3%81%AB) |
| 291 | [あっと言う間](../grammar-ja/%E3%81%82%E3%81%A3%E3%81%A8%E8%A8%80%E3%81%86%E9%96%93.yaml) | 2208410 | The entire expression denotes an instant. The examples use ordinary adverbial and attributive particles after the same noun phrase. [Usage](https://en.wiktionary.org/w/index.php?title=%E3%81%82%E3%81%A3%E3%81%A8%E8%A8%80%E3%81%86%E9%96%93&oldid=92197411) |
| 293 | [わざとらしい](../grammar-ja/%E3%82%8F%E3%81%96%E3%81%A8%E3%82%89%E3%81%97%E3%81%84.yaml) | 2010050 | The adjective describes affected or forced behavior, illustrated by the speaker’s manner of talking. [Usage](https://en.wiktionary.org/w/index.php?title=%E3%82%8F%E3%81%96%E3%81%A8%E3%82%89%E3%81%97%E3%81%84&oldid=91359243) |
| 301 | [次第に](../grammar-ja/%E6%AC%A1%E7%AC%AC%E3%81%AB.yaml) | 1316690 | The adverb means gradually across changes of power, isolation and the darkening sky. [Usage](https://www.weblio.jp/content/%E6%AC%A1%E7%AC%AC%E3%81%AB) |
| 309 | [はっちゃける](../grammar-ja/%E3%81%AF%E3%81%A3%E3%81%A1%E3%82%83%E3%81%91%E3%82%8B.yaml) | 2428090 | The informal verb describes letting loose. The examples use the inflected verb and its request form. [Usage](https://en.wiktionary.org/w/index.php?title=%E3%81%AF%E3%81%A3%E3%81%A1%E3%82%83%E3%81%91%E3%82%8B&oldid=75383618) |
| 313 | [〜ひいては](../grammar-ja/%E3%80%9C%E3%81%B2%E3%81%84%E3%81%A6%E3%81%AF.yaml) | 1010470 | The adverb connects a consequence to a further consequence. The lesson uses that same sense of extension. [Usage](https://www.weblio.jp/content/%E3%81%B2%E3%81%84%E3%81%A6%E3%81%AF) |
| 331 | [未だに](../grammar-ja/%E6%9C%AA%E3%81%A0%E3%81%AB.yaml) | 1527140 | The adverb marks persistence up to the present. The lesson includes both a continuing pain and an answer still outstanding. [Usage](https://www.weblio.jp/content/%E6%9C%AA%E3%81%A0%E3%81%AB) |
| 340 | [時間がたつ](../grammar-ja/%E6%99%82%E9%96%93%E3%81%8C%E3%81%9F%E3%81%A4.yaml) | 2847488 | The dictionary phrase and lesson both describe time passing. Only the full phrase qualifies, never the noun or verb in isolation. [Usage](https://en.wiktionary.org/w/index.php?title=%E7%B5%8C%E3%81%A4&oldid=92162441) |
| 444 | [かえって](../grammar-ja/%E3%81%8B%E3%81%88%E3%81%A3%E3%81%A6.yaml) | 1226610 | The adverb signals an outcome contrary to expectation, illustrated by the unexpectedly costly purchase. [Usage](https://www.weblio.jp/content/%E3%81%8B%E3%81%88%E3%81%A3%E3%81%A6) |
| 625 | [ふと](../grammar-ja/%E3%81%B5%E3%81%A8.yaml) | 1493240 | The lesson illustrates an unplanned action or sudden thought. The mapping is to the adverb alone. [Usage](https://en.wiktionary.org/w/index.php?title=%E3%81%B5%E3%81%A8&oldid=92260707) |
| 627 | [うっかり](../grammar-ja/%E3%81%86%E3%81%A3%E3%81%8B%E3%82%8A.yaml) | 1001010 | The chopsticks and laughter examples both use the ordinary adverb of inadvertence. The dictionary headword and the lesson target this everyday reading. [Usage](https://kotobank.jp/word/%E3%81%86%E3%81%A4%E3%81%8B%E3%82%8A-3207615) |
| 641 | [辛うじて](../grammar-ja/%E8%BE%9B%E3%81%86%E3%81%98%E3%81%A6.yaml) | 1365870 | The examples describe barely escaping and only just finishing a letter. The adverb marks the same narrow margin. [Usage](https://en.wiktionary.org/w/index.php?title=%E8%BE%9B%E3%81%86%E3%81%98%E3%81%A6&oldid=92236045) |

## Single-sense candidates kept separate

Each point appears under one principal reason. These are editorial decisions, not additional automated filters.

**Variants** — Other spellings, inflections or reductions complicate choosing a single word identity.

7 かもしれない · 14 なければならない · 99 かたがた(旁) · 168 どちらかといえば · 202 せねばならない · 259 やむをえない (已むを得無い) · 324 ～としたところで, ～としたって, ～にしたところで · 358 故に, 故の · 389 たび、たびに · 443 〜んです、〜のです · 555 けれども · 595 ざるをえない · 637 に応じて、に応じた

**Correlated forms** — The lesson requires a second marker, a contrasting clause or a particular polarity.

4 だけでなく～も · 33 よもや · 56 しか · 60 くらいなら〜〜ほうがいい · 101 なくして · 122 〜ずにはいられない · 169 少しも〜ない · 191 到底 · 198 たりとも · 219 もさることながら (も然る事乍ら) · 262 唯でさえ · 268 なぜなら · 306 だからといって · 366 〜といい〜といい · 409 ないことには · 422 ばかりか · 433 からといって · 482 ないではいられない · 510 必ずしも・・・でない · 550 たとえ · 623 せめて

**Attachment** — Affixation, part of speech or inflection determines the construction or the form it attaches to.

78 まみれ　(塗れ） · 86 がてら · 129 〜に難くない · 140 〜べからざる · 141 〜まじき · 162 にくい · 179 めく · 197 〜尽くめ · 232 ずに · 290 〜放題 · 319 ～なき · 380 あるまじき · 527 なさい · 530 がたい · 531 げ · 532 気味 · 534 かねない · 539 っこない · 580 つつある · 582 べき · 660 づらい

**Discourse** — Contrast, rhetorical force, register or a discourse relation is part of the lesson.

35 くせに · 47 〜ものだから · 54 〜ものの · 75 〜だに · 126 ものか · 151 〜でなくてなんだろう · 161 そうすると · 175 それで · 182 〜なのに · 183 だからこそ · 189 であろう · 204 ましてや · 206 ものを · 216 〜からこそ · 253 まだしも · 277 とはいえ · 278 それに · 310 ときたら · 332 さもないと · 348 といえども · 349 のだ · 385 かい。 · 393 というのに · 447 といっても · 451 もので · 518 ものですから · 558 しかし (然し・併し) · 562 である · 601 むしろ · 629 というより

**Scope** — A particle, a noun or a short phrase has a specific scope, role or attachment here.

2 あとで · 21 に反して · 50 にとって · 61 としては · 82 をもとにして · 92 からいうと · 100 ながらに · 104 〜にしては · 110 にもまして · 124 なしに · 127 にあって · 134 にひきかえ · 142 〜に沿って · 153 の余り · 157 のみ · 163 に限って · 165 できるだけ · 171 予定 · 180 〜をおいて (を措いて) · 186 ひとつとっても · 234 せいにする · 238 に関して · 282 〜を限りに · 284 によれば · 311 を通して · 325 問わず · 333 か何か · 354 までに · 407 に加えて · 415 〜際 · 440 に限らず · 473 に際して · 475 と共に · 478 に対して · 484 なりに · 491 おかげで · 524 に伴って · 581 〜へ · 619 ついでに · 636 によると · 643 こんな

**Construction** — The lesson teaches how to build or interpret a larger clause. Keep an independent assessment.

9 ことができる · 45 上は · 62 あっての · 125 〜ことから · 147 を禁じ得無い · 148 につれて · 150 〜が早いか · 164 に過ぎない · 215 ような気がする · 217 きらいがある · 225 ならともかく · 226 わけには　いかない · 287 こととて · 302 までもない · 322 そばから, 傍から · 329 〜とあれば · 342 そうもない · 357 とあって · 391 とのこと · 398 矢先に · 408 だけのことはある · 419 にきまっている · 429 てならない · 432 ほかない · 436 〜ものがある · 445 というもの · 489 訳ではない · 494 からには · 497 恐れがある · 571 ように言う · 573 ようにする · 590 ことになっている · 615 かどうか · 658 とみられる

The [かもしれない lesson](https://bunpro.jp/grammar_points/かもしれない) covers the short and polite forms as well. JMdict 1002970, 2143350 and 1002975 are distinct identities. The [予定 construction](https://www.jpf.go.jp/j/project/japanese/teach/tsushin/grammar/201503.html) uses a noun to express an objective plan. The [しか construction](https://www.coelang.tufs.ac.jp/mt/ja/gmod/contents/explanation/095.html) requires a negative predicate. The [Japanese definition of しかし](https://kotobank.jp/word/然し-517260) includes topic changes and affective remarks in addition to contrast. Retain the independent lesson until that scope is clear.

## Related lessons to watch

Some close matches deserve content review separately from learning status. Examples include をめぐって (117, 308), に基づいて (320, 593), とは限らない and its polite version (294, 476), and the reference from たとたん to 途端（に） (283, 488). Preserve their IDs, activity and links. Merging a lesson or deciding whether one should become an alias is a different operation.

## Maintenance

When a rule, guide, example or dictionary sense changes, recheck its assessment before retaining the field. Run the repository’s content qualification and validate against a dated dictionary snapshot as described in [CONTRIBUTING](../CONTRIBUTING.md). Refresh the Reader catalog from the same checkout. Test both directions and removal. A removed mapping must never copy a stale grammar flag into another word. The content field has no effect on search aliases, matching confidence, or grammar exposure.
