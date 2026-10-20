#!/usr/bin/env python3
# Citrine
# scripts/profile_tts.py
# Purpose: Micro-benchmark and profiling suite for Kokoro TTS pipeline.
#          Measures Text Normalization, Phonemization, Model Inference,
#          RTF (Real-Time Factor), Audio Encoding, and Streaming TTFB.

import sys
import time
from pathlib import Path

# Add project root to path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SAMPLE_TEXTS = {
    "short": (
        "The quick brown fox jumps over the lazy dog near the riverbank on a sunny morning."
    ),
    "medium": (
        "Autonomous software agents require robust architectural guardrails to prevent infinite loops and resource "
        "exhaustion. When building distributed systems, engineers must carefully balance asynchronous message passing "
        "with synchronous confirmation boundaries, ensuring that network failures and dropped packets do not corrupt "
        "persistent session state or leave background tasks hanging indefinitely."
    ),
    "long": (
        "Performance optimization in modern neural text-to-speech architectures requires an end-to-end understanding "
        "of both software runtimes and numerical pipelines. When an application accepts natural language input, the text "
        "must first pass through rigorous normalization stages, expanding numbers, currencies, dates, abbreviations, and "
        "domain-specific acronyms before phonetic transcription begins. The resulting phoneme stream is then converted "
        "into token identifiers and projected through transformer and recurrent neural network layers to predict prosody, "
        "pitch, duration, and acoustic features. In streaming voice pipelines, latency is dominated not only by neural "
        "network matrix multiplication, but also by thread contention, memory allocations, device-to-host memory "
        "transfers, and audio format encoding. If an asynchronous web framework executes heavy PyTorch tensor operations "
        "directly inside the cooperative event loop, the entire server becomes unresponsive to incoming HTTP and WebSocket "
        "frames. By offloading computational tasks to dedicated worker threads, pre-caching voice style embeddings, "
        "enforcing strict inference mode, and streaming PCM WAV chunks sentence-by-sentence, developers can achieve "
        "sub-second response times and seamless real-time playback across diverse hardware environments and client devices."
    ),
}


def benchmark_synthesis(iterations: int = 3):
    from src.audio.tts_engine import tts
    from src.audio.tts_parser import sanitize_text

    print("=" * 80)
    print("KOKORO TTS PIPELINE BENCHMARK & PROFILER")
    print(f"Device: {tts.device} | Torch Threads: {tts.torch_threads} | Voice: {tts.voice} | Speed: {tts.speed}")
    print("=" * 80)

    # 1. Warm-up
    print("\nWarming up TTS pipeline...")
    t_warm_start = time.perf_counter()
    tts._ensure_pipeline()
    _ = tts.synthesize_wav("Warm up execution.")
    t_warm_end = time.perf_counter()
    print(f"Warm-up completed in {t_warm_end - t_warm_start:.3f}s\n")

    results = {}

    for label, text in SAMPLE_TEXTS.items():
        word_count = len(text.split())
        print(f"\nProfiling [{label.upper()}] ({word_count} words, {len(text)} chars)...")

        norm_times = []
        phonemize_times = []
        infer_times = []
        encode_times = []
        ttfb_times = []
        total_times = []
        audio_durations = []

        for it in range(iterations):
            # 1. Measure Text Normalization
            t0 = time.perf_counter()
            clean_text = sanitize_text(text)
            t_norm = time.perf_counter() - t0
            norm_times.append(t_norm)

            # 2. Measure Streaming TTFB
            t0 = time.perf_counter()
            first_chunk_time = None
            stream_gen = tts.iter_synthesize_wav(text)
            for _idx, chunk in enumerate(stream_gen):
                if first_chunk_time is None:
                    first_chunk_time = time.perf_counter() - t0
            if first_chunk_time is not None:
                ttfb_times.append(first_chunk_time)

            # 3. Micro-profile Kokoro pipeline internals
            # Measure G2P vs Inference vs Encoding
            pipeline = tts.pipeline
            model = pipeline.model
            pack = pipeline.load_voice(tts.voice).to(model.device)

            pattern = tts.DEFAULT_STREAM_SPLIT_PATTERN
            segments = tts._split_stream_segments(clean_text, pattern)

            it_phonemize = 0.0
            it_infer = 0.0
            it_encode = 0.0
            it_audio_samples = 0

            t_full_start = time.perf_counter()
            for seg in segments:
                # G2P
                t_g2p_0 = time.perf_counter()
                _, tokens = pipeline.g2p(seg)
                it_phonemize += time.perf_counter() - t_g2p_0

                # Token chunking & Inference
                for gs, ps, tks in pipeline.en_tokenize(tokens):
                    if not ps:
                        continue
                    if len(ps) > 510:
                        ps = ps[:510]

                    t_inf_0 = time.perf_counter()
                    output = pipeline.infer(model, ps, pack, tts.speed)
                    it_infer += time.perf_counter() - t_inf_0

                    if output is not None and output.audio is not None:
                        audio = output.audio
                        it_audio_samples += audio.shape[0] if hasattr(audio, "shape") else len(audio)

                        t_enc_0 = time.perf_counter()
                        _ = tts._chunk_to_wav(audio)
                        it_encode += time.perf_counter() - t_enc_0

            t_full_end = time.perf_counter()
            total_times.append(t_full_end - t_full_start + t_norm)
            phonemize_times.append(it_phonemize)
            infer_times.append(it_infer)
            encode_times.append(it_encode)

            audio_dur = it_audio_samples / tts.samplerate
            audio_durations.append(audio_dur)

        avg_norm = sum(norm_times) / len(norm_times) * 1000
        avg_phon = sum(phonemize_times) / len(phonemize_times) * 1000
        avg_inf = sum(infer_times) / len(infer_times) * 1000
        avg_enc = sum(encode_times) / len(encode_times) * 1000
        avg_ttfb = sum(ttfb_times) / len(ttfb_times) * 1000 if ttfb_times else 0.0
        avg_tot = sum(total_times) / len(total_times) * 1000
        avg_dur = sum(audio_durations) / len(audio_durations)

        # Real-Time Factor (RTF) = Inference Latency / Audio Duration
        # Audio RTF = Total Processing Latency / Audio Duration
        rtf_model = (avg_inf / 1000.0) / avg_dur if avg_dur > 0 else 0
        rtf_total = (avg_tot / 1000.0) / avg_dur if avg_dur > 0 else 0

        results[label] = {
            "words": word_count,
            "chars": len(text),
            "norm_ms": avg_norm,
            "phon_ms": avg_phon,
            "inf_ms": avg_inf,
            "enc_ms": avg_enc,
            "ttfb_ms": avg_ttfb,
            "total_ms": avg_tot,
            "audio_dur_s": avg_dur,
            "rtf_model": rtf_model,
            "rtf_total": rtf_total,
        }

    # Print Report Table
    print("\n" + "=" * 95)
    print("BENCHMARK RESULTS SUMMARY (Averaged over iterations)")
    print("=" * 95)
    header = (
        f"{'Metric':<28} | {'Short (16w)':<18} | {'Medium (48w)':<18} | {'Long (167w)':<18}"
    )
    print(header)
    print("-" * 95)

    def row(label, key, fmt="{:.2f} ms"):
        s = fmt.format(results["short"][key])
        m = fmt.format(results["medium"][key])
        long_val = fmt.format(results["long"][key])
        print(f"{label:<28} | {s:<18} | {m:<18} | {long_val:<18}")

    row("Text Normalization (Regex)", "norm_ms")
    row("Phonemization (G2P/Misaki)", "phon_ms")
    row("Model Inference Latency", "inf_ms")
    row("Audio Encoding (PCM WAV)", "enc_ms")
    row("Time to First Audio (TTFB)", "ttfb_ms")
    row("Total Synthesis Latency", "total_ms")
    row("Generated Audio Duration", "audio_dur_s", fmt="{:.2f} s")
    row("Model RTF (Inference/Dur)", "rtf_model", fmt="{:.3f}x")
    row("Total RTF (Total/Dur)", "rtf_total", fmt="{:.3f}x")
    print("=" * 95)

    return results


if __name__ == "__main__":
    benchmark_synthesis(iterations=3)
