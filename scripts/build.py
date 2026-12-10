"""Generate Rime dictionaries from the Genshin Dictionary dataset."""

import json
import re
import sys
import unicodedata
import urllib.request
from pathlib import Path

import pypinyin

DATASET_URL = "https://dataset.genshin-dictionary.com/words.json"

PROJECT_DIRECTORY = Path(__file__).resolve().parent.parent
POLYPHONE_CHARACTERS_PATH = PROJECT_DIRECTORY / "data" / "polyphone_characters.tsv"
POLYPHONE_PHRASES_PATH = PROJECT_DIRECTORY / "data" / "polyphone_phrases.tsv"
OUTPUT_DIRECTORY = PROJECT_DIRECTORY / "dicts"

HAN_CHARACTER_RANGES = "〇㐀-䶿一-鿿豈-﫿\U00020000-\U0003ffff"
HAN_OR_LATIN_RUN_PATTERN = re.compile(f"([{HAN_CHARACTER_RANGES}]+)|([A-Za-z]+)")
CHINESE_TEXT_PATTERN = re.compile(f"[{HAN_CHARACTER_RANGES}A-Za-z·]+")
ENGLISH_TEXT_PATTERN = re.compile(r"[A-Za-z '-]+")
TONELESS_SYLLABLE_PATTERN = re.compile(r"[a-z]+")
TONE_NUMBER_BY_COMBINING_MARK = {"̄": 1, "́": 2, "̌": 3, "̀": 4}

DICTIONARY_DESCRIPTIONS = {
    "genshin_zh_cn": "原神词库（简体中文）",
    "genshin_zh_cn_tone": "原神词库（简体中文，带声调）",
    "genshin_zh_tw": "原神詞庫（繁體中文）",
    "genshin_zh_tw_tone": "原神詞庫（繁體中文，帶聲調）",
    "genshin_en": "Genshin Impact dictionary (English)",
}


def main():
    register_polyphone_readings()
    words = fetch_words()
    errors = []
    dictionaries = build_dictionaries(words, errors)
    if errors:
        sys.exit("Invalid upstream data:\n" + "\n".join(errors))

    version = max(word["updatedAt"] for word in words)
    for dictionary_name, entries in dictionaries.items():
        write_dictionary(dictionary_name, version, entries)


def register_polyphone_readings():
    """Register readings that take precedence over pypinyin's.

    A character reading replaces the character's default reading, and a phrase reading also applies inside longer words.
    """
    pypinyin.load_single_dict(
        {
            ord(character): reading
            for character, reading in read_polyphone_readings(POLYPHONE_CHARACTERS_PATH)
        }
    )
    pypinyin.load_phrases_dict(
        {
            phrase: [[syllable] for syllable in reading.split()]
            for phrase, reading in read_polyphone_readings(POLYPHONE_PHRASES_PATH)
        }
    )


def read_polyphone_readings(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return [line.split("\t") for line in lines if line]


def fetch_words():
    # The dataset host rejects the default urllib User-Agent.
    request = urllib.request.Request(
        DATASET_URL, headers={"User-Agent": "rime-genshin-dict"}
    )
    with urllib.request.urlopen(request) as response:
        return json.load(response)


def build_dictionaries(words, errors):
    dictionaries = {
        dictionary_name: set() for dictionary_name in DICTIONARY_DESCRIPTIONS
    }
    for word in words:
        for field in ("id", "en", "updatedAt"):
            if not word.get(field):
                errors.append(f"{word.get('id')}: missing {field}")

        character_overrides = parse_character_overrides(word.get("pinyins") or [])
        simplified_syllables = None

        if is_chinese_text(word.get("zhCN")):
            simplified_syllables = toned_chinese_syllables(
                word["zhCN"], character_overrides
            )
            add_chinese_entries(
                dictionaries,
                "genshin_zh_cn",
                word,
                "zhCN",
                simplified_syllables,
                errors,
            )

        if is_chinese_text(word.get("zhTW")):
            if simplified_syllables is not None and count_chinese_syllables(
                word["zhTW"]
            ) == len(simplified_syllables):
                traditional_syllables = simplified_syllables
            else:
                traditional_syllables = toned_chinese_syllables(
                    word["zhTW"], character_overrides
                )
            add_chinese_entries(
                dictionaries,
                "genshin_zh_tw",
                word,
                "zhTW",
                traditional_syllables,
                errors,
            )

        if is_english_text(word.get("en")):
            add_english_entry(dictionaries, word, errors)

    return dictionaries


def add_chinese_entries(
    dictionaries, dictionary_name, word, text_field, toned_syllables, errors
):
    """Add the entry to the toneless dictionary and its toned counterpart."""
    toneless_syllables = [toneless_pinyin(syllable) for syllable in toned_syllables]
    invalid_syllables = [
        syllable
        for syllable in toneless_syllables
        if not TONELESS_SYLLABLE_PATTERN.fullmatch(syllable)
    ]
    if not toneless_syllables or invalid_syllables:
        errors.append(
            f"{word['id']}: cannot romanize {text_field} {word[text_field]!r} {invalid_syllables}"
        )
        return
    dictionaries[dictionary_name].add((word[text_field], " ".join(toneless_syllables)))
    dictionaries[f"{dictionary_name}_tone"].add(
        (word[text_field], " ".join(toned_syllables))
    )


def add_english_entry(dictionaries, word, errors):
    code = re.sub(r"[^A-Za-z]", "", strip_diacritics(word["en"]))
    if not code:
        errors.append(f"{word['id']}: cannot encode en {word['en']!r}")
        return
    dictionaries["genshin_en"].add((word["en"], code))


def is_chinese_text(text):
    return text is not None and CHINESE_TEXT_PATTERN.fullmatch(text) is not None


def is_english_text(text):
    return (
        text is not None
        and ENGLISH_TEXT_PATTERN.fullmatch(strip_diacritics(text)) is not None
    )


def parse_character_overrides(pinyins):
    return {
        override["char"]: unicodedata.normalize("NFC", override["pron"])
        for override in pinyins
    }


def count_chinese_syllables(text):
    return sum(
        len(han_run) or 1 for han_run, _ in HAN_OR_LATIN_RUN_PATTERN.findall(text)
    )


def toned_chinese_syllables(text, character_overrides):
    """Romanize Han characters as tone-marked pinyin and each run of Latin letters as one lowercase syllable."""
    syllables = []
    for han_run, latin_run in HAN_OR_LATIN_RUN_PATTERN.findall(text):
        if latin_run:
            syllables.append(latin_run.lower())
            continue
        for character, syllable in zip(
            han_run,
            pypinyin.lazy_pinyin(han_run, style=pypinyin.Style.TONE),
            strict=True,
        ):
            syllables.append(character_overrides.get(character, syllable))
    return syllables


def toneless_pinyin(syllable):
    return strip_diacritics(unicodedata.normalize("NFD", syllable).replace("ü", "v"))


def strip_diacritics(text):
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )


def write_dictionary(dictionary_name, version, entries):
    header = (
        "# Rime dictionary\n"
        "# encoding: utf-8\n"
        "#\n"
        f"# {DICTIONARY_DESCRIPTIONS[dictionary_name]}\n"
        "# Generated from https://github.com/xicri/genshin-langdata\n"
        "---\n"
        f"name: {dictionary_name}\n"
        f'version: "{version}"\n'
        "sort: by_weight\n"
        "...\n\n"
    )
    sorted_entries = sorted(
        entries, key=lambda entry: (code_sort_key(entry[1]), entry[0])
    )
    lines = [f"{text}\t{code}\n" for text, code in sorted_entries]
    (OUTPUT_DIRECTORY / f"{dictionary_name}.dict.yaml").write_text(
        header + "".join(lines), encoding="utf-8"
    )


def code_sort_key(code):
    """Order codes syllable by syllable, each by its toneless spelling and then its tone with the neutral tone last."""
    return [
        (toneless_pinyin(syllable), tone_number(syllable)) for syllable in code.split()
    ]


def tone_number(syllable):
    decomposed = unicodedata.normalize("NFD", syllable)
    return next(
        (
            TONE_NUMBER_BY_COMBINING_MARK[character]
            for character in decomposed
            if character in TONE_NUMBER_BY_COMBINING_MARK
        ),
        5,
    )


if __name__ == "__main__":
    main()
