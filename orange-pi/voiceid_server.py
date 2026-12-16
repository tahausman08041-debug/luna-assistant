"""Luna knows Alex's voice (2026-12-15). Runs in ~/wakeenv (sherpa-onnx), only on 127.0.0.1:5011, started by pet_panel.
Model: ~/voiceid/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx (CAM++, from the sherpa-onnx releases).
POST /check  (WAV body, 16 kHz mono 16 bit) -> "score id"  (score = likeness to Alex 0..1, "none" if not learned yet)
POST /enroll?id=N  -> adds that recording to Alex's voice, answers how many he has
POST /forget       -> forgets Alex's voice
Alex's voice = the average of his recordings, kept in ~/.luna_voiceprint.npy (numbers only, no sound)."""
import io
import os
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import numpy as np
import sherpa_onnx

HOME = os.path.expanduser("~")
MODEL = HOME + "/voiceid/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
PRINT = HOME + "/.luna_voiceprint.npy"
extractor = sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=MODEL, num_threads=1))
lock = threading.Lock()
recent = {}   # id -> embedding of the last recordings
counter = [0]
voice = {"samples": np.load(PRINT) if os.path.exists(PRINT) else np.zeros((0, extractor.dim), np.float32)}


def embed(wav_bytes):
    with wave.open(io.BytesIO(wav_bytes)) as w:
        rate, data = w.getframerate(), w.readframes(w.getnframes())
    samples = np.frombuffer(data, np.int16).astype(np.float32) / 32768
    if len(samples) < rate * 0.8:
        return None  # too short to tell
    s = extractor.create_stream()
    s.accept_waveform(rate, samples)
    s.input_finished()
    if not extractor.is_ready(s):
        return None
    e = np.array(extractor.compute(s), np.float32)
    return e / (np.linalg.norm(e) + 1e-9)


def score(e):
    if e is None or not len(voice["samples"]):
        return None
    mean = voice["samples"].mean(axis=0)
    return float(np.dot(e, mean / (np.linalg.norm(mean) + 1e-9)))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, text):
        body = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        url = urlparse(self.path)
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        with lock:
            if url.path == "/check":
                try:
                    e = embed(body)
                except Exception as ex:
                    print(f"[VOICE ERROR] {ex!r}", flush=True)
                    e = None
                counter[0] += 1
                if e is not None:
                    recent[counter[0]] = e
                    for k in sorted(recent)[:-20]:
                        del recent[k]
                s = score(e)
                return self.answer(f"{'none' if s is None else round(s, 3)} {counter[0] if e is not None else 0}")
            if url.path == "/enroll":
                n = int(parse_qs(url.query).get("id", ["0"])[0])
                if n not in recent:
                    return self.answer("missing")
                voice["samples"] = np.vstack([voice["samples"], recent[n][None]])[-30:]
                np.save(PRINT, voice["samples"])
                return self.answer(str(len(voice["samples"])))
            if url.path == "/forget":
                voice["samples"] = np.zeros((0, extractor.dim), np.float32)
                if os.path.exists(PRINT):
                    os.remove(PRINT)
                return self.answer("0")
        self.send_response(404)
        self.end_headers()


if __name__ == "__main__":
    print(f"voice id ready, knows {len(voice['samples'])} recordings of Alex", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 5011), Handler).serve_forever()
