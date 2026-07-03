import re
import os
import yaml
import logging
from pathlib import Path

_PRONUNCIATION_CACHE = {}
_LAST_MODIFIED_TIME = 0.0

def get_pronunciations() -> dict:
    """Loads the pronunciations.yaml file, caching it unless it has been modified."""
    global _PRONUNCIATION_CACHE, _LAST_MODIFIED_TIME
    
    workspace_root = Path(__file__).resolve().parents[2]
    config_path = workspace_root / ".citrine" / "pronunciations.yaml"
    
    if not config_path.exists():
        return {}
        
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
    except Exception as e:
        logging.getLogger("citrine.tts_parser").warning(f"Could not load pronunciations.yaml: {e}")
        
    return _PRONUNCIATION_CACHE

def sanitize_text(text: str) -> str:
    """Cleans up text and applies phonetic substitutions for the TTS engine."""
    if not text.strip():
        return text

    # Remove characters that crash py-kokoro/misaki
    safe_text = re.sub(r"[#<=\\^|•]+", " ", text)
    
    pronunciations = get_pronunciations()
    
    # Apply user-defined phonetic dictionary substitutions
    for word, phonetic in pronunciations.items():
        escaped_word = re.escape(word)
        safe_text = re.sub(rf"\b{escaped_word}\b", str(phonetic), safe_text, flags=re.IGNORECASE)

    # Convert Roman numerals followed by a period (e.g., "VII.") to words
    def replace_roman(match):
        roman_map = {
            "I": "One", "II": "Two", "III": "Three", "IV": "Four", "V": "Five",
            "VI": "Six", "VII": "Seven", "VIII": "Eight", "IX": "Nine", "X": "Ten",
            "XI": "Eleven", "XII": "Twelve", "XIII": "Thirteen", "XIV": "Fourteen",
            "XV": "Fifteen", "XVI": "Sixteen", "XVII": "Seventeen", "XVIII": "Eighteen",
            "XIX": "Nineteen", "XX": "Twenty"
        }
        numeral = match.group(1).upper()
        if numeral in roman_map:
            return roman_map[numeral] + "."
        return match.group(0)

    safe_text = re.sub(r"\b([IVX]+)\.(?=\s|$)", replace_roman, safe_text, flags=re.IGNORECASE)

    # Replace single newlines with spaces to preserve sentence flow,
    # but keep double newlines (paragraphs) to prevent a massive block from failing entirely
    safe_text = re.sub(r"(?<!\n)\n(?!\n)", " ", safe_text)

    return safe_text
