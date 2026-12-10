# rime-genshin-dict

供 [Rime](https://rime.im) 输入法使用的原神词库。词条数据来自 [genshin-langdata](https://github.com/xicri/genshin-langdata)，读音数据来自 [python-pinyin](https://github.com/mozillazg/python-pinyin)。

| 文件 | 语言 | 编码 |
| --- | --- | --- |
| [`dicts/genshin_zh_cn.dict.yaml`](dicts/genshin_zh_cn.dict.yaml) | 简体中文 | 全拼，音节以空格分隔 |
| [`dicts/genshin_zh_cn_tone.dict.yaml`](dicts/genshin_zh_cn_tone.dict.yaml) | 简体中文 | 带声调全拼，音节以空格分隔 |
| [`dicts/genshin_zh_tw.dict.yaml`](dicts/genshin_zh_tw.dict.yaml) | 繁体中文 | 全拼，音节以空格分隔 |
| [`dicts/genshin_zh_tw_tone.dict.yaml`](dicts/genshin_zh_tw_tone.dict.yaml) | 繁体中文 | 带声调全拼，音节以空格分隔 |
| [`dicts/genshin_en.dict.yaml`](dicts/genshin_en.dict.yaml) | 英文 | 去掉空格和标点的字母 |

读音有误的词语可在 `data/corrections.tsv` 中校正，每行为「词语<Tab>带声调符号的拼音」，包含该词语的词条都会使用校正后的读音。

## 许可

词库数据遵循[上游许可证](https://github.com/xicri/genshin-langdata/blob/main/LICENSE.md)。
