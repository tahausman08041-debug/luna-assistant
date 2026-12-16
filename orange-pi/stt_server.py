import numpy as np
import re
# POST a WAV file as the request body to:
#   /stt  -> {"text": "..."}          speech to text only
#   /talk -> WAV with a spoken answer  (speech to text -> chat server -> Piper)
from flask import Flask, Response, request, jsonify
import sys
sys.path.insert(0, '/home/orangepi')
import pet_code
import requests
from faster_whisper import WhisperModel
import faster_whisper.transcribe as whisper_inside

# Whisper fills every recording up to 30 seconds of silence before it listens, also "cozy mode". 12 or 15 seconds is enough
# and 2.5 times faster (measured 2026-12-14: 2.5 s -> 1.0 s, no extra mistakes). Shorter than that and it starts repeating itself.
full_pad = whisper_inside.pad_or_trim
padding = {"on": True}

def short_pad(array, length=3000, **more):
    frames = array.shape[-1]  # 100 a second
    if padding["on"] and length == 3000:
        length = 1200 if frames <= 700 else 1500 if frames <= 1050 else 3000
    return full_pad(array, length, **more)

whisper_inside.pad_or_trim = short_pad

def rambling(text, seconds):
    """Whisper got stuck: far more words than anyone can say in that time, or the same words over and over"""
    w = re.findall(r"[a-z0-9']+", text.lower())
    return len(w) > 12 + 5 * seconds or (len(w) > 14 and len(set(w)) < len(w) * 0.35)
import io, os, threading, time
app = Flask(__name__)
model = WhisperModel(os.environ.get("STT_MODEL", "base.en"), device="cpu", compute_type="int8", cpu_threads=4)
lock = threading.Lock()  # one transcription at a time
PROMPT = ("Hey Luna. Turn on room light 1. Turn off room light 3. Turn on my room fan. Make the lights blue. "
          "Play my playlist. Play Let Down. Play Surah Yaseen. Disco mode. Cozy mode. Bright mode. Good night. Wake up alarm for 7 AM. Regular alarm. Cancel all alarms. Rock, paper, scissors. Next song. Stop the music. Volume up.")

CHAT_URL = "http://127.0.0.1:5005/chat"
TTS_URL = "http://127.0.0.1:5007/tts"
MUSIC_STATUS_URL = "http://192.168.1.201:5006/status"

MAX_PET = 8  # the loudest level the speaker plays cleanly (raise to 10 on the laptop / with a capacitor)


def for_pet(volume):
    """0-21 as Alex sets it -> the pet's own scale, where 10 is the loudest it plays cleanly with one cable (2026-12-13; 12 needs power in both USB ports). Same as on Dany."""
    if volume <= 0:
        return 0
    # 2026-12-15 speaker tests on the wall charger: clean only up to the pet's 8 (10 clipped), so 100% = 8 now
    return max(1, min(MAX_PET, round(MAX_PET * (min(volume, 21) / 21) ** 0.5)))


def current_volume():
    """0-21, kept by the music server; empty if it can't be reached"""
    try:
        return requests.get(MUSIC_STATUS_URL, timeout=2).text.split("|")[1]
    except Exception:
        return ""

def transcribe(audio):
    with lock:
        def listen():
            segments, _ = model.transcribe(io.BytesIO(audio), language="en", beam_size=1, temperature=[0.0, 0.4],  # more tries on noise took 20 s
                                           vad_filter=True, initial_prompt=PROMPT, max_new_tokens=90,
                                           condition_on_previous_text=False)
            return " ".join(s.text.strip() for s in segments).strip()
        text = listen()
        if rambling(text, len(audio) / 32000):
            print(f"stuck, listening once more the slow way: {text[:60]!r}", flush=True)
            padding["on"] = False
            try:
                text = listen()
            finally:
                padding["on"] = True
        return text

small_model = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=4)
LUNA = re.compile(r"\bl(oo|u|ou|ew|i|e)n+(a|ah|ar)\b|\b(hey|hi|hay|okay|ok)[,.!]?\s+(no|nah|na|nuh|la|lo|lu|luh|lo+na|loon)\b|\b(a|e)luna\b", re.I)  # Whisper tiny often writes Hey Luna as Hey, no / Lina / Lunar

@app.route('/is_luna', methods=['POST'])
def is_luna():
    """Second opinion for wake_server: 16 kHz float32 sound in, "1" if somebody says the name. About 1.3 s."""
    sound = np.frombuffer(request.get_data(), np.float32)
    parts, _ = small_model.transcribe(sound, language="en", beam_size=1, initial_prompt="Hey Luna.", temperature=0,
                                      condition_on_previous_text=False, without_timestamps=True)
    text = " ".join(p.text for p in parts).strip()
    return Response("1" if LUNA.search(text) else "0", headers={"X-Heard": text.encode("ascii", "ignore").decode()[:80]})

def shorten(text, limit=400):
    """Cut long answers at the end of a sentence"""
    text = " ".join(text.replace("*", "").replace("#", "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
    return cut[:end + 1] if end > 0 else cut

@app.route('/talk', methods=['POST'])
def talk():
    t0 = time.time()
    try:
        heard = transcribe(request.get_data())
    except Exception:
        app.logger.exception("transcription failed")
        heard = ""
    t1 = time.time()
    if not heard:
        reply = "Sorry, I didn't catch that."
    else:
        try:
            # the ESP32 gives up after 60 s, so answer before that
            r = requests.post(CHAT_URL, json={"message": heard, "voice": True}, timeout=45)
            r.raise_for_status()
            reply = shorten(r.json().get("reply", "")) or "Sorry, I have no answer for that."
        except requests.Timeout:
            reply = "Sorry, that took me too long to think about."
        except Exception:
            app.logger.exception("chat failed")
            reply = "Sorry, something went wrong."
    t2 = time.time()
    wav = requests.get(TTS_URL, params={"text": reply}, timeout=20)
    wav.raise_for_status()
    print(f"heard={heard!r} reply={reply!r} stt={t1-t0:.1f}s chat={t2-t1:.1f}s tts={time.time()-t2:.1f}s", flush=True)
    head = lambda s: s.encode("ascii", "ignore").decode()[:300]
    return Response(wav.content, mimetype="audio/wav", headers={"X-Heard": head(heard), "X-Reply": head(reply), "X-Volume": current_volume()})

SAY_URL = "http://127.0.0.1:5005/say"
# She waits for an answer after these, so the pet listens again by itself
RECORD = re.compile(r"(what should I write\?|I'm recording\.)\W*$", re.I)  # the pet plays its recording sound and waits longer for a pause
ASKS = re.compile(r"(\?|\bagain!|paper or scissors\.|try again, or say i give up\.|6 30 AM\.|going back to sleep\.)\W*$", re.I)

@app.route('/talk_stream', methods=['POST'])
def talk_stream():
    """Like /talk, but every sentence is sent as soon as it is ready.
    Each one is: 4 bytes length (little endian), 1 byte volume, then 16-bit 22050 Hz mono sound. Length 0 ends it."""
    follow = request.headers.get("X-Follow") == "1"
    t0 = time.time()
    audio = request.get_data()
    voice = ["none", "0"]
    def whose():  # ~/voiceid_server.py: "score id", or nothing if it isn't running
        try:
            voice[:] = requests.post("http://127.0.0.1:5011/check", data=audio, timeout=3).text.split()[:2]
        except Exception:
            pass
    asking = threading.Thread(target=whose, daemon=True)
    asking.start()
    try:
        heard = transcribe(audio)
    except Exception:
        app.logger.exception("transcription failed")
        heard = ""
    asking.join(2)
    t1 = time.time()

    def sentences():
        if not heard:
            if not follow:  # after her own question, silence just means: no answer
                yield "Sorry, I didn't catch that."
            return
        try:
            with requests.post(SAY_URL, json={"message": heard, "voice": voice[0], "voice_id": voice[-1]}, stream=True, timeout=55) as r:
                r.raise_for_status()
                r.encoding = "utf-8"
                for line in r.iter_lines(chunk_size=1, decode_unicode=True):
                    if line.strip():
                        yield line.strip()
        except Exception:
            app.logger.exception("chat failed")
            yield "Sorry, something went wrong."

    def sound():
        first, said = None, []
        for s in sentences():
            try:
                wav = requests.get(TTS_URL, params={"text": s[:600]}, timeout=30)
                wav.raise_for_status()
            except requests.RequestException:
                app.logger.exception("speech failed")
                continue
            pcm = wav.content[44:]
            first = first or time.time()
            said.append(s)
            yield len(pcm).to_bytes(4, "little") + bytes([for_pet(int(current_volume() or 8))]) + pcm
        print(f"voice={voice[0]} heard={pet_code.mask(heard)!r} reply={' '.join(said)!r} stt={t1-t0:.1f}s first={(first or time.time())-t1:.1f}s all={time.time()-t1:.1f}s", flush=True)
        yield bytes(4) + bytes([2 if said and RECORD.search(said[-1]) else 1 if said and ASKS.search(said[-1]) else 0])

    head = pet_code.mask(heard).encode("ascii", "ignore").decode()[:300]
    return Response(sound(), mimetype="application/octet-stream", headers={"X-Heard": head})

@app.route('/stt', methods=['POST'])
def stt():
    audio = request.get_data()
    if len(audio) <= 44:
        return jsonify(error="send a WAV file as the request body"), 400
    t = time.time()
    try:
        text = transcribe(audio)
    except Exception as e:
        app.logger.exception("transcription failed")
        return jsonify(error=str(e)), 400
    return jsonify(text=text, seconds=round(time.time() - t, 2))

if __name__ == '__main__':
    from werkzeug.serving import WSGIRequestHandler
    WSGIRequestHandler.protocol_version = "HTTP/1.0"  # no chunk markers in /talk_stream, the ESP32 reads it raw
    app.run(host='0.0.0.0', port=int(os.environ.get("STT_PORT", "5008")), threaded=True)
