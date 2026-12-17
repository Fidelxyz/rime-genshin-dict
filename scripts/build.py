"""Generate Rime dictionaries from the Genshin Dictionary dataset."""

import json
import sys
import unicodedata
import urllib.request
from pathlib import Path
from typing import NotRequired, TypedDict, TypeIs

import pypinyin
import regex

DATASET_URL = "https://dataset.genshin-dictionary.com/words.json"

PROJECT_DIRECTORY = Path(__file__).resolve().parent.parent
POLYPHONE_CHARACTERS_PATH = PROJECT_DIRECTORY / "data" / "polyphone_characters.tsv"
POLYPHONE_PHRASES_PATH = PROJECT_DIRECTORY / "data" / "polyphone_phrases.tsv"
OUTPUT_DIRECTORY = PROJECT_DIRECTORY / "dicts"

# The dataset uses 〇 as a placeholder rather than as the numeral, so texts containing it have no reading.
HAN_CHARACTER_CLASS = r"[\p{Han}--\u3007]"
HAN_OR_LATIN_RUN_PATTERN = regex.compile(
    rf"({HAN_CHARACTER_CLASS}+)|([A-Za-z]+)", regex.VERSION1
)
CHINESE_TEXT_PATTERN = regex.compile(
    rf"[{HAN_CHARACTER_CLASS}A-Za-z·]+", regex.VERSION1
)
ENGLISH_TEXT_PATTERN = regex.compile(r"[A-Za-z '-]+")
TONELESS_SYLLABLE_PATTERN = regex.compile(r"[a-z]+")
TONE_NUMBER_BY_COMBINING_MARK = {"\u0304": 1, "\u0301": 2, "\u030c": 3, "\u0300": 4}

DICTIONARY_DESCRIPTIONS = {
    "genshin_zh_cn": "原神词库（简体中文）",
    "genshin_zh_cn_tone": "原神词库（简体中文，带声调）",
    "genshin_zh_tw": "原神詞庫（繁體中文）",
    "genshin_zh_tw_tone": "原神詞庫（繁體中文，帶聲調）",
    "genshin_en": "Genshin Impact dictionary (English)",
}


class PinyinOverride(TypedDict):
    char: str
    pron: str


class Word(TypedDict):
    """The fields of a dataset word that the dictionaries use."""

    id: str
    en: str
    updatedAt: str
    zhCN: NotRequired[str]
    zhTW: NotRequired[str]
    pinyins: NotRequired[list[PinyinOverride]]
    tags: NotRequired[list[str]]


type PolyphoneReading = tuple[str, str]
"""A text and its space-separated toned pinyin."""

type HanRun = tuple[str, dict[str, str]]
"""A run of Han characters and the readings that override pypinyin's for its characters."""

type DictionaryEntry = tuple[str, str]
"""A text and its code."""


def main() -> None:
    words = fetch_words()
    for warning in register_polyphone_readings(words):
        print(f"Warning: {warning}", file=sys.stderr)

    errors: list[str] = []
    dictionaries = build_dictionaries(words, errors)
    if errors:
        sys.exit("Invalid upstream data:\n" + "\n".join(errors))

    version = max(word["updatedAt"] for word in words)
    for dictionary_name, entries in dictionaries.items():
        write_dictionary(dictionary_name, version, entries)


def fetch_words() -> list[Word]:
    # The dataset host rejects the default urllib User-Agent.
    request = urllib.request.Request(
        DATASET_URL, headers={"User-Agent": "rime-genshin-dict"}
    )
    with urllib.request.urlopen(request) as response:
        return json.load(response)


def register_polyphone_readings(words: list[Word]) -> list[str]:
    """Register readings that take precedence over pypinyin's and return warnings about corrections without effect.

    A character reading replaces the character's default reading, and a phrase reading also applies inside longer words.
    A correction has effect when it changes the reading of some simplified Chinese text in the words.
    """
    character_readings = read_polyphone_readings(POLYPHONE_CHARACTERS_PATH)
    phrase_readings = read_polyphone_readings(POLYPHONE_PHRASES_PATH)
    han_runs: list[HanRun] = [
        (han_run, parse_character_overrides(word.get("pinyins") or []))
        for word in words
        if is_chinese_text(simplified_text := word.get("zhCN"))
        for han_run, _ in HAN_OR_LATIN_RUN_PATTERN.findall(simplified_text)
        if han_run
    ]

    default_syllables = romanize_han_runs(han_runs)
    pypinyin.load_single_dict(
        {ord(character): reading for character, reading in character_readings}
    )
    character_corrected_syllables = romanize_han_runs(han_runs)
    pypinyin.load_phrases_dict(
        {
            phrase: [[syllable] for syllable in reading.split()]
            for phrase, reading in phrase_readings
        }
    )
    corrected_syllables = romanize_han_runs(han_runs)

    # A character correction yields to phrase corrections, so only its lack of effect before them is reported.
    return [
        *correction_warnings(
            character_readings,
            han_runs,
            default_syllables,
            character_corrected_syllables,
            report_overridden=False,
        ),
        *correction_warnings(
            phrase_readings,
            han_runs,
            character_corrected_syllables,
            corrected_syllables,
            report_overridden=True,
        ),
    ]


def read_polyphone_readings(path: Path) -> list[PolyphoneReading]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [
        (text, reading)
        for text, reading in (line.split("\t") for line in lines if line)
    ]


def romanize_han_runs(han_runs: list[HanRun]) -> list[list[str]]:
    return [
        toned_han_syllables(han_run, character_overrides)
        for han_run, character_overrides in han_runs
    ]


def correction_warnings(
    readings: list[PolyphoneReading],
    han_runs: list[HanRun],
    uncorrected_syllables: list[list[str]],
    corrected_syllables: list[list[str]],
    report_overridden: bool,
) -> list[str]:
    """Warn about corrections that change nothing and, when reporting overridden ones, about corrections overridden in some text.

    Uncorrected syllables come from romanizing without the corrections, and corrected syllables from romanizing with them.
    """
    warnings: list[str] = []
    for text, reading in readings:
        syllables = reading.split()
        overridden_warnings: list[str] = []
        effective = False
        for (han_run, _), uncorrected, corrected in zip(
            han_runs, uncorrected_syllables, corrected_syllables, strict=True
        ):
            for start in text_positions(han_run, text):
                end = start + len(text)
                if corrected[start:end] != syllables:
                    overridden_warnings.append(
                        f"{text}\t{reading}: {han_run} reads {' '.join(corrected[start:end])}"
                    )
                elif uncorrected[start:end] != syllables:
                    effective = True
        if report_overridden and overridden_warnings:
            warnings.extend(overridden_warnings)
        elif not effective:
            warnings.append(f"{text}\t{reading}: changes no reading")
    return warnings


def text_positions(han_run: str, text: str) -> list[int]:
    return [
        start
        for start in range(len(han_run) - len(text) + 1)
        if han_run.startswith(text, start)
    ]


def build_dictionaries(
    words: list[Word], errors: list[str]
) -> dict[str, set[DictionaryEntry]]:
    dictionaries: dict[str, set[DictionaryEntry]] = {
        dictionary_name: set() for dictionary_name in DICTIONARY_DESCRIPTIONS
    }
    for word in words:
        for field in ("id", "en", "updatedAt"):
            if not word.get(field):
                errors.append(f"{word.get('id')}: missing {field}")

        character_overrides = parse_character_overrides(word.get("pinyins") or [])
        simplified_text = word.get("zhCN")
        traditional_text = word.get("zhTW")
        simplified_syllables = None

        if is_chinese_text(simplified_text):
            simplified_syllables = toned_chinese_syllables(
                simplified_text, character_overrides
            )
            add_chinese_entries(
                dictionaries,
                "genshin_zh_cn",
                word,
                "zhCN",
                simplified_text,
                simplified_syllables,
                errors,
            )

        if is_chinese_text(traditional_text):
            if simplified_syllables is not None and count_chinese_syllables(
                traditional_text
            ) == len(simplified_syllables):
                traditional_syllables = simplified_syllables
            else:
                traditional_syllables = toned_chinese_syllables(
                    traditional_text, character_overrides
                )
            add_chinese_entries(
                dictionaries,
                "genshin_zh_tw",
                word,
                "zhTW",
                traditional_text,
                traditional_syllables,
                errors,
            )

        if is_english_text(word.get("en")):
            add_english_entry(dictionaries, word, errors)

    return dictionaries


def add_chinese_entries(
    dictionaries: dict[str, set[DictionaryEntry]],
    dictionary_name: str,
    word: Word,
    text_field: str,
    text: str,
    toned_syllables: list[str],
    errors: list[str],
) -> None:
    """Add the entry to the toneless dictionary and its toned counterpart."""
    toneless_syllables = [toneless_pinyin(syllable) for syllable in toned_syllables]
    invalid_syllables = [
        syllable
        for syllable in toneless_syllables
        if not TONELESS_SYLLABLE_PATTERN.fullmatch(syllable)
    ]
    if not toneless_syllables or invalid_syllables:
        errors.append(
            f"{word['id']}: cannot romanize {text_field} {text!r} {invalid_syllables}"
        )
        return
    dictionaries[dictionary_name].add((text, " ".join(toneless_syllables)))
    dictionaries[f"{dictionary_name}_tone"].add((text, " ".join(toned_syllables)))


def add_english_entry(
    dictionaries: dict[str, set[DictionaryEntry]], word: Word, errors: list[str]
) -> None:
    """Add the English text and, for a main character, each of its space-separated names."""
    texts = [word["en"]]
    if "character-main" in word.get("tags", []):
        texts.extend(word["en"].split())
    for text in texts:
        code = regex.sub(r"[^A-Za-z]", "", strip_diacritics(text))
        if not code:
            errors.append(f"{word['id']}: cannot encode en {text!r}")
            continue
        dictionaries["genshin_en"].add((text, code))


def is_chinese_text(text: str | None) -> TypeIs[str]:
    return text is not None and CHINESE_TEXT_PATTERN.fullmatch(text) is not None


def is_english_text(text: str | None) -> TypeIs[str]:
    return (
        text is not None
        and ENGLISH_TEXT_PATTERN.fullmatch(strip_diacritics(text)) is not None
    )


def parse_character_overrides(pinyins: list[PinyinOverride]) -> dict[str, str]:
    return {
        override["char"]: unicodedata.normalize("NFC", override["pron"])
        for override in pinyins
    }


def count_chinese_syllables(text: str) -> int:
    return sum(
        len(han_run) or 1 for han_run, _ in HAN_OR_LATIN_RUN_PATTERN.findall(text)
    )


def toned_chinese_syllables(
    text: str, character_overrides: dict[str, str]
) -> list[str]:
    """Romanize Han characters as tone-marked pinyin and each run of Latin letters as one lowercase syllable."""
    syllables: list[str] = []
    for han_run, latin_run in HAN_OR_LATIN_RUN_PATTERN.findall(text):
        if latin_run:
            syllables.append(latin_run.lower())
            continue
        syllables.extend(toned_han_syllables(han_run, character_overrides))
    return syllables


def toned_han_syllables(han_run: str, character_overrides: dict[str, str]) -> list[str]:
    return [
        character_overrides.get(character, syllable)
        for character, syllable in zip(
            han_run,
            pypinyin.lazy_pinyin(han_run, style=pypinyin.Style.TONE),
            strict=True,
        )
    ]


def toneless_pinyin(syllable: str) -> str:
    return strip_diacritics(
        unicodedata.normalize("NFD", syllable).replace("u\u0308", "v")
    )


def strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )


def write_dictionary(
    dictionary_name: str, version: str, entries: set[DictionaryEntry]
) -> None:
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


def code_sort_key(code: str) -> list[tuple[str, int]]:
    """Order codes syllable by syllable, each by its toneless spelling and then its tone with the neutral tone last."""
    return [
        (toneless_pinyin(syllable), tone_number(syllable)) for syllable in code.split()
    ]


def tone_number(syllable: str) -> int:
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
