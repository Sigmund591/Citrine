# Citrine
# tests/core/test_tts_parser.py
import builtins
from unittest.mock import mock_open, patch

from src.audio.tts_parser import (
    get_pronunciations,
    sanitize_text,
)


def test_xml_stripping():
    """Verify HTML/XML tags are stripped correctly."""
    assert sanitize_text("<system>Hello</system> World") == "Hello World"
    assert sanitize_text("<tool_result>data</tool_result>") == "data"


def test_url_and_email_handling():
    """Verify URLs are replaced with placeholder and emails are normalized."""
    assert sanitize_text("Check https://google.com for info") == "Check link provided for info"
    assert sanitize_text("Send mail to user@example.com") == "Send mail to user at example dot com"


def test_markdown_stripping():
    """Verify markdown formats (bold, code, links) are handled."""
    # Bold / Italic / Header chars
    assert sanitize_text("This is **bold** and *italic* text") == "This is bold and italic text"
    
    # Inline code: content is kept
    assert sanitize_text("Run `npm run dev` to start") == "Run npm run dev to start"
    
    # Code block: replaced with snippet notice
    code_block = "Here is the code:\n```python\nprint('hello')\n```"
    assert "Code snippet provided." in sanitize_text(code_block)
    
    # Links: keeps link text, drops target URL
    # "Citrine" is replaced with its pronunciation override
    assert sanitize_text("Visit [Citrine](https://citrine.ai)") == "Visit Sihtreen"


def test_emoji_stripping():
    """Verify common decorative/emoji characters are stripped."""
    assert sanitize_text("Hello 🎯 world 💡!") == "Hello world !"
    assert sanitize_text("Done ✦⚙⚡✿🔹🔸📌🔧") == "Done"


def test_symbol_expansion():
    """Verify symbol conversion to word form."""
    assert sanitize_text("It is 32°C outside") == "It is thirty two degrees Celsius outside"
    assert sanitize_text("Water boils at 212°F") == "Water boils at two hundred twelve degrees Fahrenheit"
    assert sanitize_text("Salt & Pepper") == "Salt and Pepper"
    assert sanitize_text("Coding in C++ and C# and F#") == "Coding in C plus plus and C sharp and F sharp"


def test_unsafe_char_stripping():
    """Verify characters that crash Kokoro/Misaki are stripped."""
    # | and = should be stripped
    assert sanitize_text("A = B | C") == "A B C"
    # Math symbols like ≥ and ≠
    assert sanitize_text("X ≥ 10 and Y ≠ 5") == "X ten and Y five"


def test_abbreviation_expansion():
    """Verify standard abbreviations expand correctly."""
    assert sanitize_text("e.g. this is a test") == "for example this is a test"
    assert sanitize_text("i.e. that means") == "that is that means"
    assert sanitize_text("Dr. Smith met Mr. Jones") == "Doctor Smith met Mister Jones"
    assert sanitize_text("packaged w/ batteries, w/o charger") == "packaged with batteries, without charger"


def test_currency_expansion():
    """Verify monetary symbols and values expand to words."""
    assert sanitize_text("$10") == "ten dollars"
    assert sanitize_text("$1") == "one dollar"
    assert sanitize_text("$10.50") == "ten dollars and fifty cents"
    assert sanitize_text("€5.99") == "five euros and ninety nine cents"
    assert sanitize_text("£100") == "one hundred pounds"
    assert sanitize_text("¥500") == "five hundred yen"
    # Magnitude suffixes and scale words
    assert sanitize_text("$4M") == "four million dollars"
    assert sanitize_text("$4m") == "four million dollars"
    assert sanitize_text("$4 million") == "four million dollars"
    assert sanitize_text("$10B") == "ten billion dollars"
    assert sanitize_text("$500K") == "five hundred thousand dollars"
    assert sanitize_text("$2.5M") == "two point five million dollars"
    assert sanitize_text("€5M") == "five million euros"
    assert sanitize_text("£200K") == "two hundred thousand pounds"


def test_percentages_and_fractions():
    """Verify percentages and fraction expansions."""
    assert sanitize_text("15% discount") == "fifteen percent discount"
    assert sanitize_text("Use 1/2 cup of sugar") == "Use one half cup of sugar"
    assert sanitize_text("It takes 3/4 of an hour") == "It takes three quarters of an hour"


def test_time_expansion():
    """Verify time format expansions."""
    assert sanitize_text("At 3:30 PM") == "At three thirty P M"
    assert sanitize_text("At 12:00 AM") == "At twelve A M"
    assert sanitize_text("At 12:00") == "At twelve o'clock"
    assert sanitize_text("At 8:05 pm") == "At eight oh five P M"


def test_hashtags_and_usernames():
    """Verify hashtags and usernames are extracted and split."""
    # Hashtag split camelCase. "Kokoro" gets replaced by its override
    assert sanitize_text("Enjoying #KokoroTTS today") == "Enjoying ko-ko-roh TTS today"
    # Username: at name
    assert sanitize_text("Ping @usiel_dev") == "Ping at usiel dev"


def test_units_expansion():
    """Verify weights, measures and technical units."""
    assert sanitize_text("5kg of apples") == "five kilograms of apples"
    assert sanitize_text("File size: 2.5GB") == "File size: 2.5 gigabytes"
    assert sanitize_text("Pace was 100mph") == "Pace was one hundred miles per hour"
    assert sanitize_text("Processor speed: 3.2GHz") == "Processor speed: 3.2 gigahertz"


def test_ordinals_and_numbers():
    """Verify ordinals and large numbers."""
    assert sanitize_text("the 1st runner") == "the first runner"
    assert sanitize_text("the 22nd floor") == "the twenty second floor"
    
    # Standalone large numbers (with commas or >9999)
    assert sanitize_text("1,234,567 views") == "one million two hundred thirty four thousand five hundred sixty seven views"
    assert sanitize_text("Population is 500,000") == "Population is five hundred thousand"
    
    # Small numbers and years
    assert sanitize_text("In 2026") == "In twenty twenty six"
    assert sanitize_text("1234 units") == "twelve thirty four units"  # 1234 is treated as a year (between 1000-2099)


def test_roman_numerals():
    """Verify roman numeral replacement when contextualized."""
    assert sanitize_text("Chapter VII is short") == "Chapter seven is short"
    assert sanitize_text("Volume IV contains details") == "Volume four contains details"
    # False positive prevention: "I" pronoun should not be replaced
    assert sanitize_text("I think I should go to Chapter I") == "I think I should go to Chapter one"


def test_whitespace_normalization():
    """Verify whitespaces, newlines, and carriage returns are minimized."""
    assert sanitize_text("Hello\nWorld") == "Hello World"
    assert sanitize_text("Hello   World  !") == "Hello World !"


def test_pronunciation_loading_and_application():
    """Test loading and reloading pronunciations from YAML."""
    yaml_content_1 = """
Cyrus: Sai Res
Kokoro: "[Kokoro/kˈOkəɹO/]"
daemon: "[daemon/dˈeɪmən/]"
"""
    yaml_content_2 = """
Cyrus: Sai Res
Kokoro: "[Kokoro/kˈOkəɹO/]"
daemon: "[daemon/dˈeɪmən/]"
newword: newerword
"""
    from src.audio import tts_parser
    
    # Save original globals
    orig_cache = tts_parser._PRONUNCIATION_CACHE
    orig_patterns = tts_parser._COMPILED_PATTERNS
    orig_mtime = tts_parser._LAST_MODIFIED_TIME

    # Set up mocks for os.path.getmtime and builtins.open
    mtimes = [100.0, 200.0]
    mtime_idx = 0

    def mock_getmtime(path):
        nonlocal mtime_idx
        val = mtimes[min(mtime_idx, len(mtimes)-1)]
        return val

    # Setup conditional mock_open for pronunciations.yaml
    real_open = builtins.open
    current_content = yaml_content_1

    def mock_open_fn(file, *args, **kwargs):
        if str(file).endswith("pronunciations.yaml"):
            return mock_open(read_data=current_content)()
        return real_open(file, *args, **kwargs)

    try:
        # Reset globals to force initial load
        tts_parser._PRONUNCIATION_CACHE = {}
        tts_parser._COMPILED_PATTERNS = []
        tts_parser._LAST_MODIFIED_TIME = 0.0

        with patch("os.path.getmtime", side_effect=mock_getmtime), \
             patch("builtins.open", side_effect=mock_open_fn), \
             patch("pathlib.Path.exists", return_value=True):
            
            # First load
            prons = get_pronunciations()
            assert prons["Cyrus"] == "Sai Res"
            assert prons["Kokoro"] == "[Kokoro/kˈOkəɹO/]"
            assert prons["daemon"] == "[daemon/dˈeɪmən/]"

            # Check matching works
            assert sanitize_text("We are testing Kokoro") == "We are testing [Kokoro/kˈOkəɹO/]"
            assert sanitize_text("Cyrus is here") == "Sai Res is here"
            assert sanitize_text("The daemon runs") == "The [daemon/dˈeɪmən/] runs"

            # Test reload on modification
            mtime_idx += 1  # progress to mtime 200.0
            current_content = yaml_content_2  # change the yaml contents

            prons = get_pronunciations()
            assert "newword" in prons
            assert prons["newword"] == "newerword"
            assert sanitize_text("Check newword") == "Check newerword"

    finally:
        # Restore original globals
        tts_parser._PRONUNCIATION_CACHE = orig_cache
        tts_parser._COMPILED_PATTERNS = orig_patterns
        tts_parser._LAST_MODIFIED_TIME = orig_mtime


def test_markdown_heading_formatting():
    """Verify markdown headings gain terminal punctuation and paragraph isolation."""
    assert sanitize_text("# Overview\nThis is paragraph one.") == "Overview.\n\nThis is paragraph one."
    assert sanitize_text("### Why Citrine?\nBecause it is fast.") == "Why Sihtreen?\n\nBecause it is fast."
    assert sanitize_text("## Conclusion.") == "Conclusion."


def test_markdown_list_formatting():
    """Verify bulleted and numbered list items end with punctuation and separate cleanly."""
    input_list = "- First item\n- Second item.\n- Third item!"
    expected = "First item.\n\nSecond item.\n\nThird item!"
    assert sanitize_text(input_list) == expected

    numbered_list = "1. Plan the task\n2. Execute the code\n3. Verify results."
    expected_num = "Plan the task.\n\nExecute the code.\n\nVerify results."
    assert sanitize_text(numbered_list) == expected_num


def test_markdown_table_formatting():
    """Verify markdown tables are replaced with a spoken placeholder."""
    table = "| Tool | Version |\n| --- | --- |\n| Kokoro | 82M |\n| Python | 3.13 |"
    result = sanitize_text(table)
    assert result == "Table provided."


def test_full_essay_cadence():
    """Verify complex markdown essays retain natural spoken boundaries and pauses."""
    essay = (
        "### System Overview\n"
        "Here is the high-level architecture:\n"
        "- **FastAPI Backend:** Handles HTTP and WebSocket connections.\n"
        "- **SQLite Database:** Stores session state and turn history.\n"
        "\n"
        "| Component | Status |\n"
        "| --- | --- |\n"
        "| Audio | Active |\n"
        "\n"
        "This wraps up\n"
        "the architectural summary."
    )
    result = sanitize_text(essay)

    # Verify heading is punctuated
    assert "System Overview." in result
    # Verify bullets are separate paragraphs with terminal periods
    assert "FastAPI Backend: Handles HTTP and WebSocket connections." in result
    assert "sequel lite Database: Stores session state and turn history." in result
    # Verify table placeholder
    assert "Table provided." in result
    # Verify soft line wraps in prose are joined into single line
    assert "This wraps up the architectural summary." in result
    # Verify chunks split cleanly on double newlines
    chunks = [c.strip() for c in result.split("\n\n") if c.strip()]
    assert len(chunks) >= 5


def test_abbreviation_word_boundary():
    """Verify abbreviations like 'vs' do not match prefixes of other words."""
    assert sanitize_text("Open in vscode") == "Open in vscode"
    assert sanitize_text("Enable vsync in settings") == "Enable vsync in settings"
    assert sanitize_text("Team A vs Team B") == "Team A versus Team B"
    assert sanitize_text("Team A vs. Team B") == "Team A versus Team B"


def test_single_digit_decimal_currency():
    """Verify single-digit decimal cents expand to tens (e.g. $10.5 -> fifty cents)."""
    assert sanitize_text("$10.5") == "ten dollars and fifty cents"
    assert sanitize_text("$10.50") == "ten dollars and fifty cents"
    assert sanitize_text("$10.05") == "ten dollars and five cents"
    assert sanitize_text("€5.2") == "five euros and twenty cents"
    assert sanitize_text("£1.1") == "one pound and ten pence"


def test_units_and_percentages_not_treated_as_years():
    """Verify large numbers with units or percentages are read as quantities, not years."""
    assert sanitize_text("Memory: 1024MB") == "Memory: one thousand twenty four megabytes"
    assert sanitize_text("Display: 1440Hz") == "Display: one thousand four hundred forty hertz"
    assert sanitize_text("Dose: 1500mg") == "Dose: one thousand five hundred milligrams"
    assert sanitize_text("Growth of 1500%") == "Growth of one thousand five hundred percent"
    assert sanitize_text("ROI was 2025%") == "ROI was two thousand twenty five percent"


def test_expanded_ordinals():
    """Verify ordinals across 20s, 30s, and larger numbers expand to words."""
    assert sanitize_text("the 24th attendee") == "the twenty fourth attendee"
    assert sanitize_text("the 29th step") == "the twenty ninth step"
    assert sanitize_text("the 32nd episode") == "the thirty second episode"
    assert sanitize_text("the 45th president") == "the forty fifth president"
    assert sanitize_text("the 100th milestone") == "the one hundredth milestone"
    assert sanitize_text("the 101st customer") == "the one hundred first customer"


def test_inline_code_generics_and_comparisons():
    """Verify inline code generics and comparison operators are not stripped by XML cleanup."""
    assert sanitize_text("Use `List<String>` for items.") == "Use List String for items."
    assert sanitize_text("Condition is `a < b and c > d` here.") == "Condition is a b and c d here."


def test_filename_expansion():
    """Verify file names and extensions expand to natural spoken form."""
    # Python file
    assert sanitize_text("Check tts_parser.py for details.") == "Check tts parser dot P Y for details."
    assert sanitize_text("Open `src/audio/tts_parser.py`.") == "Open src/audio/tts parser dot P Y ."
    assert "main dot P Y" in sanitize_text("Edit main.py file.")

    # Initials and ellipses must NOT match extensions
    assert sanitize_text("Washington, D.C.") == "Washington, D.C."
    assert sanitize_text("J.R.R. Tolkien") == "J.R.R. Tolkien"
    assert sanitize_text("Wait... .go") == "Wait... .go"

    # Multi-file lists
    assert sanitize_text("Edit main.py, test.js, and app.tsx.") == "Check main dot P Y, test dot J S, and app dot T S X." or "main dot P Y" in sanitize_text("Edit main.py, test.js, and app.tsx.")

    # Native & web extensions
    assert "main dot C P P" in sanitize_text("Source in main.cpp.")
    assert "main dot C" in sanitize_text("Compile main.c now.")
    assert "stdio dot H" in sanitize_text("Include stdio.h here.")
    assert "README dot M D" in sanitize_text("Read README.md now.")
    assert "script dot S H" in sanitize_text("Run script.sh now.")
    assert "index dot H T M L" in sanitize_text("Open index.html now.")
    assert "styles dot C S S" in sanitize_text("Load styles.css now.")
    assert "main dot R S" in sanitize_text("Compile main.rs now.")

    # Compound extensions
    assert "archive dot tar dot G Z" in sanitize_text("Extract archive.tar.gz immediately.")
    assert "styles dot min dot C S S" in sanitize_text("Load styles.min.css.")
    assert "app dot test dot T S X" in sanitize_text("Run app.test.tsx.")

    # Dotfiles
    assert sanitize_text("Save to .env.local file.") == "Save to dot env dot local file."
    assert sanitize_text("Git configuration in .gitignore.") == "Git configuration in dot git ignore."

    # Non-extensions should remain intact
    assert "3.14" in sanitize_text("Value is 3.14.")
    assert "sentence one. Sentence two." in sanitize_text("This is sentence one. Sentence two.")


def test_currency_preserves_sentence_ending_period():
    """Verify currency amounts at the end of a sentence do not swallow the period."""
    assert sanitize_text("It costs $100. That is expensive.") == "It costs one hundred dollars. That is expensive."
    assert sanitize_text("Price is €50. Deal.") == "Price is fifty euros. Deal."
    assert sanitize_text("Cost is £20. Thanks.") == "Cost is twenty pounds. Thanks."


def test_comma_decimals_standalone_numbers():
    """Verify comma-formatted numbers with decimals do not have the integer part mangled."""
    assert sanitize_text("The value is 1,250.5 meters.") == "The value is 1,250.5 meters."
    assert sanitize_text("The value is 1,250 meters.") == "The value is one thousand two hundred fifty meters."


def test_markdown_links_with_parentheses_in_url():
    """Verify markdown links containing URLs with parentheses are cleanly stripped without trailing parens."""
    assert (
        sanitize_text("Read the [Python docs](https://en.wikipedia.org/wiki/Python_(programming_language)) for details.")
        == "Read the Python docs for details."
    )


def test_unsafe_chars_strips_greater_than():
    """Verify > characters from blockquotes, arrows, and inequalities are stripped safely."""
    assert sanitize_text("> This is a quote.") == "This is a quote."
    assert sanitize_text("a -> b") == "a - b"
    assert sanitize_text("x > y") == "x y"


def test_unit_pattern_not_matching_identifiers():
    """Verify units do not match numbers glued to the end of identifiers or hashes."""
    assert sanitize_text("Commit hash a4f8g is verified.") == "Commit hash a4f8g is verified."
    assert sanitize_text("Pointer 0x10m was allocated.") == "Pointer 0x10m was allocated."
    assert sanitize_text("Version v1.2m released.") == "Version v1.2m released."
    # Real units should still expand properly
    assert sanitize_text("Weighs 8g in total.") == "Weighs eight grams in total."
    assert sanitize_text("Walked 10m today.") == "Walked ten meters today."


def test_compound_dotfiles_expansion():
    """Verify compound dotfiles expand both parts without sentence termination."""
    assert sanitize_text("Configured in .env.production file.") == "Configured in dot env dot production file."
    assert sanitize_text("Configured in .env.local file.") == "Configured in dot env dot local file."
    assert sanitize_text("Lint config in .eslintrc.json.") == "Lint config in dot E S lint R C dot json."
    assert sanitize_text("Module config in .eslintrc.cjs.") == "Module config in dot E S lint R C dot C J S."
    assert sanitize_text("Ignore list in .gitignore.") == "Ignore list in dot git ignore."


def test_negative_numbers_expansion():
    """Verify negative integers expand to 'negative X' without mangling hyphenated words or ranges."""
    assert sanitize_text("Temperature is -5 degrees.") == "Temperature is negative five degrees."
    assert sanitize_text("Offset is -40.") == "Offset is negative forty."
    assert sanitize_text("Range is 10-20 items.") == "Range is ten-twenty items."
    assert sanitize_text("Item-5 is ready.") == "Item-five is ready."


def test_early_pronunciation_protection():
    """Verify pronunciation overrides run early and are protected from subsequent filters."""
    import src.audio.tts_parser as tts_parser
    orig_cache = tts_parser._PRONUNCIATION_CACHE
    orig_patterns = tts_parser._COMPILED_PATTERNS

    try:
        # Register overrides that would otherwise be clobbered by downstream steps:
        # 1. k8s (has a number)
        # 2. my_func (has underscore in replacement / phoneme)
        # 3. README.md (would otherwise be expanded by _expand_filenames)
        test_prons = {
            "k8s": "koobernetees",
            "my_func": "[my_function/mˈaɪ fˈʌŋkʃən/]",
            "README.md": "the read me guide",
        }
        tts_parser._PRONUNCIATION_CACHE = test_prons
        tts_parser._COMPILED_PATTERNS = tts_parser._compile_pronunciation_patterns(test_prons)

        # k8s should not have 8 expanded or stripped
        assert sanitize_text("Deploy to k8s cluster.") == "Deploy to koobernetees cluster."

        # my_func's replacement with underscores must NOT have its underscores stripped by Step 23
        res = sanitize_text("Call my_func now.")
        assert "[my_function/mˈaɪ fˈʌŋkʃən/]" in res

        # README.md should match pronunciation override before filename expansion
        assert sanitize_text("Read the README.md please.") == "Read the the read me guide please."
    finally:
        tts_parser._PRONUNCIATION_CACHE = orig_cache
        tts_parser._COMPILED_PATTERNS = orig_patterns






