import queue
import threading
from typing import Any

# Type hints for lazy-loaded globals
torch: Any = None
np: Any = None
sd: Any = None
KPipeline: Any = None

class KokoroTTS:
    def __init__(self, voice='af_heart'):
        self.voice = voice
        self.text_queue = queue.Queue()
        self._stop_event = threading.Event()
        
        self.pipeline = None
        self.worker = None
        self._initialized = False
        self._lock = threading.Lock()

    def _ensure_initialized(self):
        with self._lock:
            if self._initialized:
                return
            
            # Import heavy libraries here
            global torch, np, sd, KPipeline
            import torch
            import numpy as np
            import sounddevice as sd
            from kokoro import KPipeline

            # Limit PyTorch CPU threads so the TTS generation doesn't starve the Textual UI
            torch.set_num_threads(4)

            # Load the pipeline (lang_code 'a' = American English)
            self.pipeline = KPipeline(lang_code='a') 

            # Start the background worker
            self.worker = threading.Thread(target=self._process_queue, daemon=True, name="TTS_Worker")
            self.worker.start()
            
            self._initialized = True

    def speak(self, text: str):
        """Pushes text chunks to the audio engine."""
        if text.strip():
            self._ensure_initialized()
            self.text_queue.put(text)

    def _process_queue(self):
        """Consumes text, generates audio, and plays it live."""
        # Ensure imports are available inside the thread context (already imported globally in main thread)
        import numpy as np
        import sounddevice as sd

        while not self._stop_event.is_set():
            try:
                # Wait for text from the agent
                text = self.text_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                if self.pipeline is None:
                    continue
                # Generate the audio chunks for the whole sentence (speed bumped to 1.2x)
                generator = self.pipeline(text, voice=self.voice, speed=1.2)  # type: ignore
                audio_chunks = []
                for i, (_, _, audio) in enumerate(generator):
                    if audio is not None:
                        audio_chunks.append(audio)
                        
                # Play the entire sentence at once so the PortAudio thread doesn't 
                # depend on the Python GIL to fetch the next chunk.
                if audio_chunks:
                    combined_audio = np.concatenate(audio_chunks)
                    sd.play(combined_audio, samplerate=24000)
                    sd.wait() 
            except Exception as e:
                import logging
                logging.getLogger("citrine.tts").error(f"TTS generation failed: {e}") 


# Global Singleton
tts = KokoroTTS()
