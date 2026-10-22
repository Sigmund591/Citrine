# Citrine
# src/audio/tts_parser.py
# Purpose: SSOT for comprehensive text normalization and pronunciation override pipeline for Kokoro TTS.
# Handles: numbers, currencies, abbreviations, URLs, emails, emojis, markdown,
#           Roman numerals, pronunciation dictionary with Kokoro bracket notation support,
#           and unsafe character stripping.

import logging
import os
import re
import threading

import yaml

from src.core.paths import INSTALL_DIR, get_pronunciations_path

logger = logging.getLogger("citrine.tts_parser")

# ── Pronunciation Dictionary Cache ──────────────────────────────────────────────

_PRONUNCIATION_CACHE: dict = {}
_COMPILED_PATTERNS: list[tuple[re.Pattern, str]] = []
_LAST_MODIFIED_TIME: float = 0.0
_pronunciation_lock = threading.Lock()


def get_pronunciations() -> dict:
    """Loads the pronunciations.yaml file, caching it unless it has been modified."""
    global _PRONUNCIATION_CACHE, _COMPILED_PATTERNS, _LAST_MODIFIED_TIME

    config_path = get_pronunciations_path(INSTALL_DIR)

    if not config_path.exists():
        return {}

    with _pronunciation_lock:
        try:
            current_mtime = os.path.getmtime(config_path)
            if current_mtime > _LAST_MODIFIED_TIME:
                with open(config_path, "r", encoding="utf-8") as f:
                    data = yaml.safe_load(f)
                    if isinstance(data, dict):
                        _PRONUNCIATION_CACHE = data
                    else:
                        _PRONUNCIATION_CACHE = {}
                _LAST_MODIFIED_TIME = current_mtime
                # Precompile regex patterns for all dictionary entries
                _COMPILED_PATTERNS = _compile_pronunciation_patterns(_PRONUNCIATION_CACHE)
        except Exception as e:
            logger.warning(f"Could not load pronunciations.yaml: {e}")

        return _PRONUNCIATION_CACHE


def _compile_pronunciation_patterns(
    pronunciations: dict,
) -> list[tuple[re.Pattern, str]]:
    """Precompile regex patterns from the pronunciation dictionary for efficient reuse."""
    patterns = []
    for word, phonetic in pronunciations.items():
        escaped = re.escape(word)
        # Use case-insensitive matching by default for natural text.
        # Prevent word-level overrides (like 'JSON') from matching file extensions (like '.json').
        if word.startswith("."):
            pattern = re.compile(rf"(^|[\s\/]){escaped}\b", re.IGNORECASE)
        else:
            pattern = re.compile(rf"(?<![\.\/])\b{escaped}\b", re.IGNORECASE)
        patterns.append((pattern, str(phonetic)))
    return patterns


# ── Number-to-Words Conversion ──────────────────────────────────────────────────

_ONES = [
    "", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
]
_TENS = [
    "", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
]
_SCALES = ["", "thousand", "million", "billion", "trillion"]


def _int_to_words(n: int) -> str:
    """Convert a non-negative integer to English words."""
    if n == 0:
        return "zero"
    if n < 0:
        return "negative " + _int_to_words(-n)

    parts = []
    scale_idx = 0
    while n > 0:
        chunk = n % 1000
        if chunk:
            chunk_words = _three_digit_to_words(chunk)
            scale = _SCALES[scale_idx] if scale_idx < len(_SCALES) else ""
            if scale:
                parts.append(f"{chunk_words} {scale}")
            else:
                parts.append(chunk_words)
        n //= 1000
        scale_idx += 1

    return " ".join(reversed(parts))


def _three_digit_to_words(n: int) -> str:
    """Convert a number 1-999 to English words."""
    if n >= 100:
        hundreds = _ONES[n // 100] + " hundred"
        remainder = n % 100
        if remainder:
            return hundreds + " " + _two_digit_to_words(remainder)
        return hundreds
    return _two_digit_to_words(n)


def _two_digit_to_words(n: int) -> str:
    """Convert a number 1-99 to English words."""
    if n < 20:
        return _ONES[n]
    tens = _TENS[n // 10]
    ones = _ONES[n % 10]
    return f"{tens} {ones}".strip() if ones else tens


def _year_to_words(year: int) -> str:
    """Convert a 4-digit year to natural spoken English."""
    if 2000 <= year <= 2009:
        return "two thousand" + (" " + _ONES[year - 2000] if year > 2000 else "")
    if 2010 <= year <= 2099:
        return "twenty " + _two_digit_to_words(year - 2000)
    if 1000 <= year <= 1999:
        first_half = year // 100
        second_half = year % 100
        result = _two_digit_to_words(first_half)
        if second_half == 0:
            return result + " hundred"
        if second_half < 10:
            return result + " oh " + _ONES[second_half]
        return result + " " + _two_digit_to_words(second_half)
    return _int_to_words(year)


_ORDINAL_MAP = {
    "1st": "first", "2nd": "second", "3rd": "third", "4th": "fourth",
    "5th": "fifth", "6th": "sixth", "7th": "seventh", "8th": "eighth",
    "9th": "ninth", "10th": "tenth", "11th": "eleventh", "12th": "twelfth",
    "13th": "thirteenth", "14th": "fourteenth", "15th": "fifteenth",
    "16th": "sixteenth", "17th": "seventeenth", "18th": "eighteenth",
    "19th": "nineteenth", "20th": "twentieth", "21st": "twenty first",
    "22nd": "twenty second", "23rd": "twenty third", "24th": "twenty fourth",
    "25th": "twenty fifth", "26th": "twenty sixth", "27th": "twenty seventh",
    "28th": "twenty eighth", "29th": "twenty ninth", "30th": "thirtieth",
    "31st": "thirty first",
}


def _int_to_ordinal_words(n: int) -> str:
    """Convert an integer to its English ordinal words (e.g. 24 -> twenty fourth)."""
    if n <= 0:
        return _int_to_words(n)
    cardinal = _int_to_words(n)
    words = cardinal.split()
    last = words[-1]
    special = {
        "one": "first",
        "two": "second",
        "three": "third",
        "five": "fifth",
        "eight": "eighth",
        "nine": "ninth",
        "twelve": "twelfth",
    }
    if last in special:
        words[-1] = special[last]
    elif last.endswith("ty"):
        words[-1] = last[:-1] + "ieth"
    else:
        words[-1] = last + "th"
    return " ".join(words)


# ── Roman Numeral Conversion ────────────────────────────────────────────────────

_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
_ROMAN_PATTERN = re.compile(
    r"\b(M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3}))\b"
)


def _roman_to_int(s: str) -> int:
    """Convert a Roman numeral string to an integer."""
    result = 0
    prev = 0
    for char in reversed(s.upper()):
        val = _ROMAN_VALUES.get(char, 0)
        if val < prev:
            result -= val
        else:
            result += val
        prev = val
    return result


def _replace_roman_numerals(text: str) -> str:
    """Replace Roman numerals in context (preceded by chapter/act/part/section/etc.)."""
    # Only replace Roman numerals when preceded by contextual words to avoid
    # false positives on "I" (pronoun), "a" etc.
    context_words = r"(?:chapter|act|part|section|volume|book|episode|appendix|figure|table|item|step|phase|tier|level|grade|class|type|version|v|no\.|number|#)"

    def replace_match(match: re.Match) -> str:
        numeral = match.group(2).upper()
        value = _roman_to_int(numeral)
        if value == 0:
            return match.group(0)
        return f"{match.group(1)} {_int_to_words(value)}"

    return re.sub(
        rf"({context_words})\s+([IVXLCDM]+)\b",
        replace_match,
        text,
        flags=re.IGNORECASE,
    )


# ── Abbreviation Expansion ──────────────────────────────────────────────────────

_ABBREVIATIONS: dict[str, str] = {
    "e.g.": "for example",
    "i.e.": "that is",
    "etc.": "et cetera",
    "vs.": "versus",
    "vs": "versus",
    "Dr.": "Doctor",
    "Mr.": "Mister",
    "Mrs.": "Missus",
    "Ms.": "Miz",
    "Prof.": "Professor",
    "Jr.": "Junior",
    "Sr.": "Senior",
    "St.": "Saint",
    "Dept.": "Department",
    "approx.": "approximately",
    "govt.": "government",
    "Ave.": "Avenue",
    "Blvd.": "Boulevard",
    "Rd.": "Road",
    "Ln.": "Lane",
    "Ct.": "Court",
    "Inc.": "Incorporated",
    "Ltd.": "Limited",
    "Corp.": "Corporation",
    "Co.": "Company",
    "Jan.": "January",
    "Feb.": "February",
    "Mar.": "March",
    "Apr.": "April",
    "Jun.": "June",
    "Jul.": "July",
    "Aug.": "August",
    "Sep.": "September",
    "Oct.": "October",
    "Nov.": "November",
    "Dec.": "December",
    "w/": "with",
    "w/o": "without",
    "b/c": "because",
    "b/w": "between",
}

# Precompile abbreviation patterns (sorted longest-first to prevent partial matches)
_ABBREV_PATTERNS: list[tuple[re.Pattern, str]] = []
for _abbr, _expansion in sorted(_ABBREVIATIONS.items(), key=lambda x: -len(x[0])):
    _escaped = re.escape(_abbr)
    # Use word boundary where appropriate; abbreviations ending in "/" need special handling
    if _abbr.endswith("/"):
        _ABBREV_PATTERNS.append((re.compile(rf"{_escaped}"), _expansion + " "))
    elif _abbr[-1].isalnum():
        _ABBREV_PATTERNS.append((re.compile(rf"\b{_escaped}\b"), _expansion))
    else:
        _ABBREV_PATTERNS.append((re.compile(rf"\b{_escaped}"), _expansion))


# ── Currency Symbols ────────────────────────────────────────────────────────────

_CURRENCY_MAP: dict[str, tuple[str, str]] = {
    "$": ("dollar", "dollars"),
    "€": ("euro", "euros"),
    "£": ("pound", "pounds"),
    "¥": ("yen", "yen"),
    "₹": ("rupee", "rupees"),
    "₩": ("won", "won"),
    "₿": ("bitcoin", "bitcoin"),
}

_MAGNITUDE_MAP: dict[str, str] = {
    "k": "thousand",
    "m": "million",
    "b": "billion",
    "t": "trillion",
}


def _expand_currency(text: str) -> str:
    """Expand currency symbols with amounts and magnitude suffixes to spoken form.

    Handles whole amounts ($10 -> ten dollars), decimals ($10.50 -> ten dollars and fifty cents),
    and magnitude suffixes ($4M -> four million dollars, $2.5B -> two point five billion dollars,
    $500K -> five hundred thousand dollars, $4 million -> four million dollars).
    """
    currency_symbols = re.escape("".join(_CURRENCY_MAP.keys()))
    pattern = rf"([{currency_symbols}])\s*(\d[\d,]*(?:\.\d+)?)\s*(?:([kmbtKMBT])\b|(thousand|million|billion|trillion)\b)?"

    def replace_currency(match: re.Match) -> str:
        symbol = match.group(1)
        amount_str = match.group(2).replace(",", "")
        suffix = match.group(3)
        scale_word = match.group(4)
        sing, plur = _CURRENCY_MAP.get(symbol, ("unit", "units"))

        try:
            if suffix or scale_word:
                magnitude = _MAGNITUDE_MAP.get(suffix.lower()) if suffix else scale_word.lower()
                if "." in amount_str:
                    parts = amount_str.split(".", 1)
                    main_val = int(parts[0]) if parts[0] else 0
                    main_words = _int_to_words(main_val)
                    if parts[1]:
                        dec_digits = " ".join(_ONES[int(d)] if d != "0" else "zero" for d in parts[1])
                        return f"{main_words} point {dec_digits} {magnitude} {plur}"
                    return f"{main_words} {magnitude} {plur}"
                else:
                    val = int(amount_str)
                    return f"{_int_to_words(val)} {magnitude} {plur}"

            if "." in amount_str:
                parts = amount_str.split(".", 1)
                main = int(parts[0]) if parts[0] else 0
                cents = int(parts[1][:2].ljust(2, "0")) if parts[1] else 0  # Truncate/pad to 2 decimal places
                main_words = _int_to_words(main)
                cur_word = sing if main == 1 else plur
                if cents > 0:
                    cents_words = _int_to_words(cents)
                    if symbol == "$":
                        return f"{main_words} {cur_word} and {cents_words} cents"
                    elif symbol == "€":
                        return f"{main_words} {cur_word} and {cents_words} cents"
                    elif symbol == "£":
                        return f"{main_words} {cur_word} and {cents_words} pence"
                    else:
                        return f"{main_words} point {cents_words} {plur}"
                return f"{main_words} {cur_word}"
            else:
                amount = int(amount_str)
                cur_word = sing if amount == 1 else plur
                return f"{_int_to_words(amount)} {cur_word}"
        except ValueError:
            return match.group(0)

    return re.sub(pattern, replace_currency, text, flags=re.IGNORECASE)


# ── Fractions ───────────────────────────────────────────────────────────────────

_FRACTION_MAP: dict[str, str] = {
    "1/2": "one half",
    "1/3": "one third",
    "2/3": "two thirds",
    "1/4": "one quarter",
    "3/4": "three quarters",
    "1/5": "one fifth",
    "2/5": "two fifths",
    "3/5": "three fifths",
    "4/5": "four fifths",
    "1/8": "one eighth",
    "3/8": "three eighths",
    "5/8": "five eighths",
    "7/8": "seven eighths",
    "1/10": "one tenth",
    "1/16": "one sixteenth",
}


def _expand_fractions(text: str) -> str:
    """Replace common fractions with spoken equivalents."""
    for frac, spoken in _FRACTION_MAP.items():
        pattern = rf"(?<![/\w]){re.escape(frac)}(?![/\w])"
        text = re.sub(pattern, spoken, text)
    return text


# ── Percentages ─────────────────────────────────────────────────────────────────

_PERCENT_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*%")


def _expand_percentages(text: str) -> str:
    """Expand percentage notation to spoken form."""
    def replace_pct(match: re.Match) -> str:
        num_str = match.group(1)
        if "." in num_str:
            return f"{num_str} percent"  # Leave decimal for Kokoro
        try:
            num = int(num_str)
            return f"{_int_to_words(num)} percent"
        except ValueError:
            return f"{num_str} percent"
    return _PERCENT_PATTERN.sub(replace_pct, text)


# ── Time Expansion ──────────────────────────────────────────────────────────────

_TIME_PATTERN = re.compile(
    r"\b(\d{1,2}):(\d{2})\s*(AM|PM|am|pm|a\.m\.|p\.m\.)?\b"
)


def _expand_times(text: str) -> str:
    """Expand time notation to spoken form (3:30 PM → three thirty PM)."""
    def replace_time(match: re.Match) -> str:
        hour = int(match.group(1))
        minute = int(match.group(2))
        period = match.group(3) or ""

        hour_word = _int_to_words(hour)
        if minute == 0:
            minute_word = "o'clock" if not period else ""
        elif minute < 10:
            minute_word = f"oh {_int_to_words(minute)}"
        else:
            minute_word = _int_to_words(minute)

        # Normalize period
        period_clean = period.upper().replace(".", "") if period else ""
        if period_clean == "AM":
            period_clean = "A M"
        elif period_clean == "PM":
            period_clean = "P M"

        parts = [hour_word, minute_word, period_clean]
        return " ".join(p for p in parts if p)

    return _TIME_PATTERN.sub(replace_time, text)


# ── Hashtags and Usernames ──────────────────────────────────────────────────────

_HASHTAG_PATTERN = re.compile(r"#([A-Za-z][A-Za-z0-9_]*)")
_USERNAME_PATTERN = re.compile(r"@([A-Za-z][A-Za-z0-9_]*)")


def _split_camel_case(s: str) -> str:
    """Split CamelCase, PascalCase, and trailing acronyms into separate words.

    Examples:
        KokoroTTS -> Kokoro TTS
        OpenSource -> Open Source
        HTMLParser -> HTML Parser
    """
    # Insert space before a run of uppercase followed by lowercase (HTMLParser -> HTML Parser)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    # Insert space between lowercase and uppercase (openSource -> open Source)
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", s)
    return s


def _expand_hashtags(text: str) -> str:
    """Expand #HashTags to spoken form by splitting camelCase."""
    def replace_hashtag(match: re.Match) -> str:
        tag = match.group(1)
        return _split_camel_case(tag)
    return _HASHTAG_PATTERN.sub(replace_hashtag, text)


def _expand_usernames(text: str) -> str:
    """Expand @usernames to spoken form."""
    def replace_username(match: re.Match) -> str:
        name = match.group(1)
        return f"at {name}"
    return _USERNAME_PATTERN.sub(replace_username, text)


# ── Units and Measurements ──────────────────────────────────────────────────────

_UNIT_MAP: dict[str, str] = {
    "kg": "kilograms", "g": "grams", "mg": "milligrams",
    "lb": "pounds", "lbs": "pounds", "oz": "ounces",
    "km": "kilometers", "m": "meters", "cm": "centimeters", "mm": "millimeters",
    "mi": "miles", "ft": "feet", "in": "inches", "yd": "yards",
    "mph": "miles per hour", "kph": "kilometers per hour",
    "GB": "gigabytes", "MB": "megabytes", "KB": "kilobytes", "TB": "terabytes",
    "GHz": "gigahertz", "MHz": "megahertz", "kHz": "kilohertz", "Hz": "hertz",
    "ms": "milliseconds", "ns": "nanoseconds",
    "kW": "kilowatts", "MW": "megawatts",
}

# Build pattern matching number+unit (e.g., 5kg, 100mph, 2.5GB)
# Sort by length descending so "MHz" matches before "Hz"
# Negative lookbehind ensures units only match standalone numbers, not identifiers/hashes like a4f8g or 0x10m
_UNIT_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_\.])(\d+(?:\.\d+)?)\s*(" + "|".join(
        re.escape(u) for u in sorted(_UNIT_MAP.keys(), key=len, reverse=True)
    ) + r")\b"
)


def _expand_units(text: str) -> str:
    """Expand number+unit combinations to spoken form."""
    def replace_unit(match: re.Match) -> str:
        num = match.group(1)
        unit = match.group(2)
        spoken_unit = _UNIT_MAP.get(unit, unit)
        if "." not in num:
            try:
                num_words = _int_to_words(int(num))
                return f"{num_words} {spoken_unit}"
            except ValueError:
                pass
        return f"{num} {spoken_unit}"
    return _UNIT_PATTERN.sub(replace_unit, text)


# ── Symbol Expansion ────────────────────────────────────────────────────────────

def _expand_symbols(text: str) -> str:
    """Expand common symbols to their spoken equivalents."""
    # Degree symbol
    text = re.sub(r"(\d+)°([CF])\b", lambda m: f"{m.group(1)} degrees {'Fahrenheit' if m.group(2) == 'F' else 'Celsius'}", text)
    text = re.sub(r"(\d+)°", r"\1 degrees", text)
    # Ampersand
    text = text.replace(" & ", " and ")
    text = re.sub(r"&(?=[A-Za-z])", "and ", text)
    # C++ and similar
    text = re.sub(r"\bC\+\+", "C plus plus", text)
    text = re.sub(r"\bC\#", "C sharp", text)
    text = re.sub(r"\bF\#", "F sharp", text)
    # At sign (standalone, not username)
    text = re.sub(r"(?<![A-Za-z0-9])@(?![A-Za-z])", "at ", text)
    return text


# ── URL and Email Handling ──────────────────────────────────────────────────────

_URL_PATTERN = re.compile(
    r"https?://[^\s<>\"\'\)]+|www\.[^\s<>\"\'\)]+",
    re.IGNORECASE,
)
_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"
)

def _expand_urls(text: str) -> str:
    """Replace URLs with a spoken placeholder.

    Spelling out URLs character-by-character ("h t t p s colon slash slash...")
    is objectively worse than a concise placeholder. Mirrors the code block
    pattern ("Code snippet provided.") so listeners know a link existed.
    """
    return _URL_PATTERN.sub("link provided", text)


def _expand_emails(text: str) -> str:
    """Segment email pronunciation."""
    def replace_email(match: re.Match) -> str:
        email = match.group(0)
        email = email.replace("@", " at ")
        email = email.replace(".", " dot ")
        email = email.replace("-", " dash ")
        email = email.replace("_", " underscore ")
        return email
    return _EMAIL_PATTERN.sub(replace_email, text)


# ── File Extension and Filename Expansion ───────────────────────────────────────

_FILE_EXTENSION_MAP: dict[str, str] = {
    # Multi-part compound extensions
    "tar.gz": "dot tar dot G Z",
    "tar.bz2": "dot tar dot B Z two",
    "tar.xz": "dot tar dot X Z",
    "test.ts": "dot test dot T S",
    "test.js": "dot test dot J S",
    "test.tsx": "dot test dot T S X",
    "test.jsx": "dot test dot J S X",
    "spec.ts": "dot spec dot T S",
    "spec.js": "dot spec dot J S",
    "spec.tsx": "dot spec dot T S X",
    "spec.jsx": "dot spec dot J S X",
    "min.js": "dot min dot J S",
    "min.css": "dot min dot C S S",
    "env.local": "dot env dot local",
    # Python
    "py": "dot P Y",
    "pyw": "dot P Y W",
    "ipynb": "dot I Python notebook",
    # JavaScript / TypeScript / Web
    "js": "dot J S",
    "mjs": "dot M J S",
    "cjs": "dot C J S",
    "ts": "dot T S",
    "mts": "dot M T S",
    "cts": "dot C T S",
    "tsx": "dot T S X",
    "jsx": "dot J S X",
    "html": "dot H T M L",
    "htm": "dot H T M",
    "css": "dot C S S",
    "scss": "dot S C S S",
    "sass": "dot SASS",
    "less": "dot LESS",
    # Config / Data / Serialization
    "json": "dot json",
    "jsonc": "dot J S O N C",
    "yaml": "dot yaml",
    "yml": "dot yaml",
    "toml": "dot toml",
    "xml": "dot X M L",
    "csv": "dot C S V",
    "tsv": "dot T S V",
    "sql": "dot sequel",
    "env": "dot env",
    "ini": "dot ini",
    "cfg": "dot config",
    "conf": "dot config",
    # Systems / Native Languages
    "rs": "dot R S",
    "go": "dot go",
    "c": "dot C",
    "h": "dot H",
    "cpp": "dot C P P",
    "cc": "dot C C",
    "cxx": "dot C X X",
    "hpp": "dot H P P",
    "hh": "dot H H",
    "cs": "dot C sharp",
    "java": "dot Java",
    "kt": "dot K T",
    "kts": "dot K T S",
    "swift": "dot Swift",
    "rb": "dot Ruby",
    "php": "dot P H P",
    "lua": "dot Lua",
    "r": "dot R",
    "dart": "dot Dart",
    "wasm": "dot wasm",
    "proto": "dot proto",
    # Shell / Scripting
    "sh": "dot S H",
    "bash": "dot bash",
    "zsh": "dot Z S H",
    "bat": "dot bat",
    "cmd": "dot command",
    "ps1": "dot P S one",
    # Documentation / Plaintext
    "md": "dot M D",
    "markdown": "dot markdown",
    "rst": "dot R S T",
    "txt": "dot text",
    "log": "dot log",
    "pdf": "dot P D F",
    # Dotfiles / Tools
    "gitignore": "dot git ignore",
    "dockerignore": "dot docker ignore",
    "eslintrc": "dot E S lint R C",
    "prettierrc": "dot prettier R C",
    # Archives & Media
    "tar": "dot tar",
    "gz": "dot G Z",
    "zip": "dot zip",
    "svg": "dot S V G",
    "png": "dot P N G",
    "jpg": "dot J P G",
    "jpeg": "dot J P E G",
    "gif": "dot GIF",
    "webp": "dot web P",
}

_DOTFILES = {"gitignore", "dockerignore", "eslintrc", "prettierrc", "env", "env.local"}
_SINGLE_LETTER_EXTS = {"c", "h", "r"}
_MULTI_EXTS = {k for k in _FILE_EXTENSION_MAP if k not in _DOTFILES and k not in _SINGLE_LETTER_EXTS}

_DOTFILE_PATTERN = re.compile(
    rf"(^|[\s\/])\.({'|'.join(sorted((re.escape(k) for k in _DOTFILES), key=lambda x: -len(x)))})(?:\.([a-zA-Z0-9_\-]+))?\b",
    re.IGNORECASE,
)

_SINGLE_LETTER_PATTERN = re.compile(
    rf"\b([a-zA-Z0-9_\-]{{2,}})\.({'|'.join(sorted(re.escape(k) for k in _SINGLE_LETTER_EXTS))})\b",
    re.IGNORECASE,
)

_MULTI_EXT_PATTERN = re.compile(
    rf"\b([a-zA-Z0-9_\-]+)\.({'|'.join(sorted((re.escape(k) for k in _MULTI_EXTS), key=lambda x: -len(x)))})\b",
    re.IGNORECASE,
)


def _expand_filenames(text: str) -> str:
    """Expand file extensions and dotfiles to natural spoken form.

    Converts extensions like .py, .js, .ts into 'dot P Y', 'dot J S', etc.,
    preventing Kokoro from misinterpreting periods as sentence terminators
    with artificial pitch drops and long inter-sentence breath pauses.
    """
    def replace_dotfile(m: re.Match) -> str:
        prefix = m.group(1)
        base = m.group(2).lower()
        extra = m.group(3).lower() if m.group(3) else None
        spoken_base = _FILE_EXTENSION_MAP.get(base, f"dot {base}")
        if extra:
            spoken_extra = _FILE_EXTENSION_MAP.get(extra, f"dot {extra}")
            res = f"{spoken_base} {spoken_extra}"
        else:
            res = spoken_base
        if not prefix or prefix.isspace() or prefix == "/":
            return f"{prefix}{res}"
        return f"{prefix} {res}"

    def replace_ext(m: re.Match) -> str:
        stem = m.group(1)
        ext = m.group(2).lower()
        spoken = _FILE_EXTENSION_MAP.get(ext)
        if not spoken:
            return m.group(0)
        return f"{stem} {spoken}"

    text = _DOTFILE_PATTERN.sub(replace_dotfile, text)
    text = _SINGLE_LETTER_PATTERN.sub(replace_ext, text)
    text = _MULTI_EXT_PATTERN.sub(replace_ext, text)
    return text


# ── Date Expansion ──────────────────────────────────────────────────────────────

_DATE_PATTERN_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DATE_PATTERN_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_MONTHS = [
    "", "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
]

def _day_to_ordinal(day: int) -> str:
    if 1 <= day <= 31:
        return _int_to_ordinal_words(day)
    return str(day)

def _expand_dates(text: str) -> str:
    """Expand ISO and US dates to spoken form."""
    def format_date(year: int, month: int, day: int, original: str) -> str:
        if 1 <= month <= 12 and 1 <= day <= 31:
            return f"{_MONTHS[month]} {_day_to_ordinal(day)} {_year_to_words(year)}"
        return original

    def replace_iso(match: re.Match) -> str:
        return format_date(int(match.group(1)), int(match.group(2)), int(match.group(3)), match.group(0))

    def replace_us(match: re.Match) -> str:
        return format_date(int(match.group(3)), int(match.group(1)), int(match.group(2)), match.group(0))

    text = _DATE_PATTERN_ISO.sub(replace_iso, text)
    text = _DATE_PATTERN_US.sub(replace_us, text)
    return text


# ── Emoji Stripping ────────────────────────────────────────────────────────────

_EMOJI_PATTERN = re.compile(
    "["
    "\U0001f300-\U0001f64f"  # Emoticons & Symbols
    "\U0001f680-\U0001f6ff"  # Transport & Map Symbols
    "\U0001f700-\U0001f77f"  # Alchemical Symbols
    "\U0001f780-\U0001f7ff"  # Geometric Shapes Extended
    "\U0001f800-\U0001f8ff"  # Supplemental Arrows-C
    "\U0001f900-\U0001f9ff"  # Supplemental Symbols
    "\U0001fa00-\U0001fa6f"  # Chess Symbols
    "\U0001fa70-\U0001faff"  # Symbols and Pictographs Extended-A
    "\u2600-\u26ff"          # Misc Symbols
    "\u2700-\u27bf"          # Dingbats
    "\u200d"                 # Zero Width Joiner
    "\ufe0f"                 # Variation Selector
    "✦⚙⚡✿🔹🔸💡🎯📌🔧"   # Common decorative chars used in Citrine
    "]+",
    flags=re.UNICODE,
)

# ── Markdown / Markup Stripping ─────────────────────────────────────────────────

_XML_TAG_PATTERN = re.compile(r"</?[a-zA-Z][a-zA-Z0-9_\-:]*(?:\s+[^>]*)?/?>")
_MARKDOWN_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\((?:[^\(\)]|\([^\(\)]*\))+\)")
_MARKDOWN_FORMATTING = re.compile(r"[*~`]+")
_CODE_BLOCK_PATTERN = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_PATTERN = re.compile(r"`[^`]+`")
_MARKDOWN_TABLE_PATTERN = re.compile(
    r"^\s*\|.+\|\s*\n\s*\|[-:| ]+\|\s*\n(?:\s*\|.+\|\s*(?:\n|$))+",
    re.MULTILINE,
)
_MARKDOWN_HEADING_PATTERN = re.compile(
    r"^(#{1,6})\s+(.+?)\s*$",
    re.MULTILINE,
)
_MARKDOWN_LIST_ITEM_PATTERN = re.compile(
    r"^\s*(?:[-*+]|\d+[\.)])\s+(.+?)\s*$",
    re.MULTILINE,
)


def _format_markdown_structure(text: str) -> str:
    """Format markdown headings, lists, and tables into punctuated spoken prose.

    Ensures that headings and list items end with terminal punctuation and are
    separated by paragraph boundaries so Kokoro breathes and drops pitch naturally
    between sections rather than rushing through run-on clauses.
    """
    # 1. Replace tables with spoken placeholder
    text = _MARKDOWN_TABLE_PATTERN.sub("\n\nTable provided.\n\n", text)

    # 2. Convert headings to punctuated statements
    def replace_heading(match: re.Match) -> str:
        title = match.group(2).strip()
        if not title:
            return ""
        if title[-1] not in ".!?:;":
            title += "."
        return f"\n\n{title}\n\n"

    text = _MARKDOWN_HEADING_PATTERN.sub(replace_heading, text)

    # 3. Convert list items to punctuated sentences
    def replace_list_item(match: re.Match) -> str:
        item = match.group(1).strip()
        if not item:
            return ""
        if item[-1] not in ".!?:;":
            item += "."
        return f"\n\n{item}\n\n"

    text = _MARKDOWN_LIST_ITEM_PATTERN.sub(replace_list_item, text)
    return text

# ── Unsafe Characters for Kokoro / Misaki ────────────────────────────────────────
# NOTE: Do NOT strip characters that have spoken equivalents (°, &, %, +).
# Those are handled by dedicated expansion functions above.

_UNSAFE_CHARS = re.compile(r"[#<=>\\|•→←↑↓≥≤≠±×÷∞∑∏∫√∂∇∈∉⊂⊃∪∩]+")


# ── Core Pipeline ────────────────────────────────────────────────────────────────

def sanitize_text(text: str) -> str:
    """Full text normalization pipeline for TTS.

    Applies all transformations in the correct order:
    1. Strip code blocks
    2. Protect inline code content
    3. Strip XML/HTML tags
    4. Format markdown structural elements (headings, lists, tables) into punctuated sentences
    5. Expand dates
    6. Strip markdown links (preserving link text) before bare URL expansion
    7. Expand bare URLs, emails, hashtags, usernames, and strip markdown formatting
    8. Restore protected inline code
    8.5. Apply user pronunciation dictionary (protecting replacements with placeholders)
    9. Strip emojis
    10. Expand filenames and extensions (e.g. tts_parser.py -> tts_parser dot P Y)
    11. Expand symbols (°, &, C++, etc.) — BEFORE stripping unsafe chars
    12. Strip remaining unsafe characters for Kokoro/Misaki
    13. Expand abbreviations
    14. Expand currencies
    15. Expand percentages
    16. Expand fractions
    17. Expand times (3:30 PM → three thirty P M)
    18. Expand units and measurements
    19. Expand ordinals (1st, 2nd, 3rd, 24th, 45th, 100th, etc.)
    20. Expand standalone numbers (including negative integers)
    21. Replace Roman numerals in context
    22. (Moved to 8.5 early protection)
    23. Replace underscores with spaces
    23.5. Restore protected pronunciation overrides
    24. Normalize whitespace while preserving paragraph breaks
    """
    if not text or not text.strip():
        return text

    result = text

    # 1. Strip fenced code blocks first so structure/markup inside them is not parsed
    result = _CODE_BLOCK_PATTERN.sub(" Code snippet provided. ", result)

    # 2. Protect inline code content to prevent XML/markup collision (e.g. `List<String>`)
    inline_code_tokens: list[str] = []

    def protect_inline_code(match: re.Match) -> str:
        code_body = match.group(0)[1:-1].replace("<", " ").replace(">", " ")
        inline_code_tokens.append(code_body)
        return f"\x00INLINE_CODE_{len(inline_code_tokens) - 1}\x00"

    result = _INLINE_CODE_PATTERN.sub(protect_inline_code, result)

    # 3. Strip XML/HTML tags
    result = _XML_TAG_PATTERN.sub("", result)

    # 4. Format markdown structural cadence (headings, lists, tables)
    result = _format_markdown_structure(result)

    # 5. Expand dates before symbols to ensure hyphens/slashes in dates aren't stripped
    result = _expand_dates(result)

    # 6. Strip markdown links BEFORE bare URL expansion so target URLs with parens aren't mangled
    result = _MARKDOWN_LINK_PATTERN.sub(r"\1", result)  # Keep link text

    # 7. Extract semantic content from bare URLs, emails, #, @, and strip markdown formatting
    result = _expand_urls(result)
    result = _expand_emails(result)
    result = _expand_hashtags(result)
    result = _expand_usernames(result)
    result = _MARKDOWN_FORMATTING.sub("", result)

    # 8. Restore protected inline code
    for idx, token_content in enumerate(inline_code_tokens):
        result = result.replace(f"\x00INLINE_CODE_{idx}\x00", f" {token_content} ")

    # 8.5. Apply user pronunciation dictionary early, protecting replacements with placeholders
    # so subsequent steps (filenames, symbols, numbers, units, underscore replacement) do not mutate them.
    _ = get_pronunciations()  # Ensure cache is fresh
    with _pronunciation_lock:
        pron_patterns = list(_COMPILED_PATTERNS)

    pron_tokens: list[str] = []

    def make_protect_pron(replacement_text: str):
        def _repl(_m: re.Match) -> str:
            pron_tokens.append(replacement_text)
            return f"\x00PRONTOKEN{len(pron_tokens) - 1}\x00"
        return _repl

    for pattern, replacement in pron_patterns:
        result = pattern.sub(make_protect_pron(replacement), result)

    # 9. Strip emojis
    result = _EMOJI_PATTERN.sub("", result)

    # 10. Expand filenames and extensions (e.g. tts_parser.py -> tts_parser dot P Y)
    result = _expand_filenames(result)

    # 11. Expand symbols BEFORE stripping unsafe chars (so °, &, ++ get spoken equivalents)
    result = _expand_symbols(result)

    # 12. Strip remaining unsafe characters
    result = _UNSAFE_CHARS.sub(" ", result)

    # 13. Expand abbreviations
    for pattern, expansion in _ABBREV_PATTERNS:
        result = pattern.sub(expansion, result)

    # 14. Expand currencies
    result = _expand_currency(result)

    # 15. Expand percentages (before number expansion to avoid conflicts)
    result = _expand_percentages(result)

    # 16. Expand fractions
    result = _expand_fractions(result)

    # 17. Expand time notation
    result = _expand_times(result)

    # 18. Expand units and measurements
    result = _expand_units(result)

    # 19. Expand ordinals (1st, 2nd, 3rd, 24th, 45th, 100th, etc.)
    def replace_ordinal(match: re.Match) -> str:
        digits_str = match.group(1)
        suffix = match.group(2).lower()
        try:
            num = int(digits_str.replace(",", ""))
            mod100 = num % 100
            mod10 = num % 10
            if 11 <= mod100 <= 13:
                expected = "th"
            elif mod10 == 1:
                expected = "st"
            elif mod10 == 2:
                expected = "nd"
            elif mod10 == 3:
                expected = "rd"
            else:
                expected = "th"
            if suffix == expected:
                return _int_to_ordinal_words(num)
        except ValueError:
            pass
        return match.group(0)

    result = re.sub(
        r"\b(\d{1,3}(?:,\d{3})*|\d+)(st|nd|rd|th)\b",
        replace_ordinal,
        result,
        flags=re.IGNORECASE,
    )

    # 20. Expand standalone numbers (with or without commas, including negative numbers) — except years
    def replace_number(match: re.Match) -> str:
        num_str = match.group(0).replace(",", "")
        try:
            num = int(num_str)
            # Don't expand 4-digit numbers that look like years (1000-2099)
            if 1000 <= num <= 2099 and "," not in match.group(0) and not num_str.startswith("-"):
                return _year_to_words(num)
            return _int_to_words(num)
        except ValueError:
            return match.group(0)

    result = re.sub(
        r"(?<![.,\w])-?\b\d{1,3}(?:,\d{3})+\b(?!\.\d)|(?<![.,\w])-?\b\d+\b(?![.,]\d)",
        replace_number,
        result,
    )

    # 21. Replace Roman numerals in context
    result = _replace_roman_numerals(result)

    # 22. (Moved to Step 8.5 for early protection against downstream expansions)

    # 23. Replace underscores with spaces (for identifiers read aloud)
    result = result.replace("_", " ")

    # 23.5. Restore protected pronunciation overrides
    for idx, token_content in enumerate(pron_tokens):
        result = result.replace(f"\x00PRONTOKEN{idx}\x00", token_content)

    # 24. Normalize whitespace while preserving paragraph breaks
    result = re.sub(r"[ \t]+", " ", result)
    result = re.sub(r"(?<!\n)\n(?!\n)", " ", result)  # Single newlines → spaces
    result = re.sub(r"\n{3,}", "\n\n", result)  # Collapse excessive blank lines
    result = re.sub(r" {2,}", " ", result)  # Collapse multiple spaces
    result = result.strip()

    return result

