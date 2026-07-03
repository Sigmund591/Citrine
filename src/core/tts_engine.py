# Citrine v0.1.0
# src/core/tts_engine.py
# Version: 2
# Purpose: Handles text-to-speech using Kokoro, with lazy initialization to prevent blocking the main asyncio loop.

import queue
import threading
from typing import Any

# Type hints for lazy-loaded globals
torch: Any = None
np: Any = None
sd: Any = None
KPipeline: Any = None


class KokoroTTS:
    def __init__(self, voice=None):
        self.voice = voice
        self.speed = 1.2
        self.device = "cpu"
        self.lang_code = "a"
        self._load_tts_config()

        self.text_queue = queue.Queue()
        self.audio_queue = queue.Queue()
        self._stop_event = threading.Event()

        self.pipeline = None
        self.worker = None
        self.player_thread = None
        self._initialized = False
        self._lock = threading.Lock()

    def _load_tts_config(self) -> None:
        try:
            from src.core import config as citrine_config

            self.voice = self.voice or str(citrine_config.get("tts.voice", "af_heart"))
            self.speed = float(citrine_config.get("tts.speed", 1.2))
            self.device = str(citrine_config.get("tts.device", "cpu"))
            self.lang_code = str(citrine_config.get("tts.lang_code", "a"))
            self.torch_threads = int(citrine_config.get("tts.torch_threads", 4))
            self.samplerate = int(citrine_config.get("tts.samplerate", 24000))
        except Exception as e:
            import logging

            logging.getLogger("citrine.tts").warning(f"Could not load TTS config: {e}")
            self.voice = self.voice or "af_heart"
            self.torch_threads = 4
            self.samplerate = 24000

    def _ensure_initialized(self):
        with self._lock:
            if self._initialized:
                return

            # Start the background worker
            self.worker = threading.Thread(
                target=self._process_queue, daemon=True, name="TTS_Worker"
            )
            self.worker.start()

            self.player_thread = threading.Thread(
                target=self._playback_worker, daemon=True, name="TTS_Player"
            )
            self.player_thread.start()

            self._initialized = True

    def speak(self, text: str):
        """Pushes text chunks to the audio engine."""
        if not text.strip():
            return

        self._ensure_initialized()

        # Sanitize text to remove characters that crash py-kokoro/misaki
        import re

        safe_text = re.sub(r"[#<=\\^|•]+", " ", text)

        # Differentiate 'deamonic' / 'daemon' from 'demonic' / 'demon'
        safe_text = re.sub(r"\bdeamonic\b", "daymonic", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bdaemonic\b", "daymonic", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bdeamon\b", "daymon", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bdaemon\b", "daymon", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bdeamons\b", "daymons", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bdaemons\b", "daymons", safe_text, flags=re.IGNORECASE)

        # Differentiate 'Franz' from 'France'
        safe_text = re.sub(r"\bFranz\b", "Frahnz", safe_text, flags=re.IGNORECASE)

        # Expand WWI and WWII
        safe_text = re.sub(r"\bWWI\b", "World War One", safe_text)
        safe_text = re.sub(r"\bWWII\b", "World War Two", safe_text)
        safe_text = re.sub(r"\bWorld War I\b", "World War One", safe_text)
        safe_text = re.sub(r"\bWorld War II\b", "World War Two", safe_text)

        # Pronunciation for Universitas
        safe_text = re.sub(
            r"\bUniversitas\b", "yoo-nih-ver-sih-tahs", safe_text, flags=re.IGNORECASE
        )

        # Pronunciation for amor fati
        safe_text = re.sub(
            r"\bamor fati\b", "amor fah-tee", safe_text, flags=re.IGNORECASE
        )

        # Pronunciation for Puer Aeternus/Eternus
        safe_text = re.sub(
            r"\bPuer Aeternus\b", "poo-air ee-tur-nus", safe_text, flags=re.IGNORECASE
        )
        safe_text = re.sub(
            r"\bPuer Eternus\b", "poo-air ee-tur-nus", safe_text, flags=re.IGNORECASE
        )

        # Pronunciation for Unus Mundus
        safe_text = re.sub(
            r"\bUnus Mundus\b", "oo-noos moon-doos", safe_text, flags=re.IGNORECASE
        )

        # Character names and specific words
        safe_text = re.sub(r"\bSusano-oh\b", "soo-sah-no-oh", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bEleanor\b", "Elehnor", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bCyrus\b", "Sai Rus", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bBerneal\b", "Bur nail", safe_text, flags=re.IGNORECASE)
        safe_text = re.sub(r"\bLORIAN\b", "Lorian", safe_text)
        safe_text = re.sub(r"\bMai\b", "my", safe_text, flags=re.IGNORECASE)

        # Roman numerals followed by a period (e.g., "VII.")
        def replace_roman(match):
            roman_map = {
                "I": "One",
                "II": "Two",
                "III": "Three",
                "IV": "Four",
                "V": "Five",
                "VI": "Six",
                "VII": "Seven",
                "VIII": "Eight",
                "IX": "Nine",
                "X": "Ten",
                "XI": "Eleven",
                "XII": "Twelve",
                "XIII": "Thirteen",
                "XIV": "Fourteen",
                "XV": "Fifteen",
                "XVI": "Sixteen",
                "XVII": "Seventeen",
                "XVIII": "Eighteen",
                "XIX": "Nineteen",
                "XX": "Twenty",
            }
            numeral = match.group(1).upper()
            if numeral in roman_map:
                return roman_map[numeral] + "."
            return match.group(0)

        safe_text = re.sub(
            r"\b([IVX]+)\.(?=\s|$)", replace_roman, safe_text, flags=re.IGNORECASE
        )

        # Replace single newlines with spaces to preserve sentence flow,
        # but keep double newlines (paragraphs) to prevent a massive block from failing entirely
        safe_text = re.sub(r"(?<!\n)\n(?!\n)", " ", safe_text)

        for chunk in re.split(r"\n+", safe_text):
            chunk = chunk.strip()
            if chunk:
                self.text_queue.put(chunk)

    def _process_queue(self):
        """Consumes text, generates audio, and queues it for playback."""
        # Import heavy libraries here in the background thread to prevent blocking the UI
        global torch, np, sd, KPipeline
        import torch
        import numpy as np
        import sounddevice as sd
        from kokoro import KPipeline

        # Limit PyTorch CPU threads so the TTS generation doesn't starve the Textual UI
        torch.set_num_threads(self.torch_threads)

        # Load the pipeline dynamically from config
        self.pipeline = KPipeline(lang_code=self.lang_code, device=self.device)

        while not self._stop_event.is_set():
            try:
                # Wait for text from the agent
                text = self.text_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                if self.pipeline is None:
                    continue
                # Generate the audio chunks for the whole sentence
                generator = self.pipeline(text, voice=self.voice, speed=self.speed)  # type: ignore
                full_audio = []
                for i, (_, _, audio) in enumerate(generator):
                    if audio is not None:
                        full_audio.append(audio)

                if full_audio:
                    import numpy as np

                    self.audio_queue.put(np.concatenate(full_audio))
            except Exception as e:
                import logging

                logging.getLogger("citrine.tts").error(f"TTS generation failed: {e}")

    def _playback_worker(self):
        """Plays audio chunks sequentially as they are generated."""
        import sounddevice as sd

        while not self._stop_event.is_set():
            try:
                audio = self.audio_queue.get(timeout=0.5)
                sd.play(audio, samplerate=self.samplerate)
                sd.wait()
            except queue.Empty:
                continue

    def shutdown(self):
        """Cleanly terminates the TTS worker threads."""
        self._stop_event.set()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=1.0)
        if self.player_thread and self.player_thread.is_alive():
            self.player_thread.join(timeout=1.0)

        # Stop sounddevice streams if necessary
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass


# Global Singleton
tts = KokoroTTS()
