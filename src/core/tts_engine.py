import queue
import threading
import numpy as np
import sounddevice as sd
from kokoro import KPipeline

class KokoroTTS:
    def __init__(self, voice='af_heart'):
        # Load the pipeline (lang_code 'a' = American English)
        self.pipeline = KPipeline(lang_code='a') 
        self.voice = voice
        self.text_queue = queue.Queue()
        self._stop_event = threading.Event()
        
        # Start the background worker
        self.worker = threading.Thread(target=self._process_queue, daemon=True, name="TTS_Worker")
        self.worker.start()

    def speak(self, text: str):
        """Pushes text chunks to the audio engine."""
        if text.strip():
            self.text_queue.put(text)

    def _process_queue(self):
        """Consumes text, generates audio, and plays it live."""
        while not self._stop_event.is_set():
            try:
                # Wait for text from the agent
                text = self.text_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            try:
                # Generate the audio. The generator returns (graphemes, phonemes, audio_array)
                generator = self.pipeline(text, voice=self.voice, speed=1.0)
                
                for i, (gs, ps, audio) in enumerate(generator):
                    if audio is not None:
                        # Play the numpy array directly to the speakers at 24kHz
                        sd.play(audio, samplerate=24000)
                        # Wait for this chunk to finish before playing the next one
                        sd.wait() 
            except Exception as e:
                import logging
                logging.getLogger("citrine.tts").error(f"TTS generation failed: {e}") 

    def shutdown(self):
        self._stop_event.set()

# Global Singleton
tts = KokoroTTS()
