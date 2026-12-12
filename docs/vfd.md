# Yahoo VFD

VFD Dataset: Hisashi Kamezawa, Noriki Nishida, Nobuyuki Shimizu, Takashi Miyazaki and Hideki Nakayama (EMNLP 2020), Yahoo Japan Corporation and contributing crowdworkers. Spoken Japanese selected and segmented by Manabi Sentence DB. Images, gaze annotations and non-verbal action descriptions are not included.

The [publisher’s license](https://github.com/yahoojapan/VFD-Dataset/blob/5cb774f44d8fa64e288cbb9b8e96c7aa5959ad62/README.md#license) is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Section 3.2 of the [paper](https://aclanthology.org/2020.emnlp-main.267/) describes the crowdwriting process.

Each Japanese example comes from the complete `verbal_response` field of one independent pair in [vfd.tsv](https://github.com/yahoojapan/VFD-Dataset/blob/5cb774f44d8fa64e288cbb9b8e96c7aa5959ad62/vfd.tsv). The source ID counts data rows from one, excluding the header. Each example also records the physical start line and Sentence DB occurrence ID. Manabi normalizes the text to NFC and trims outer whitespace.

The Japanese is crowdwritten dialogue about an image. Manabi added the English translations using AI. Keep the AI label, source link, license, contributor credits and modification notice with each example.
