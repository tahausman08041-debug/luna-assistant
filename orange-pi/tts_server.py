from flask import Flask, jsonify, request, send_file
from piper import PiperVoice
import glob, io, os, threading, time, wave
import numpy as np
from scipy.signal import butter, lfilter, sosfilt
app = Flask(__name__)
FILES = {f.split("-")[1]: f for f in (os.path.basename(p) for p in glob.glob("/home/orangepi/voices/*-medium.onnx"))}  # "amy": "en_US-amy-medium.onnx"
CHOICE = "/home/orangepi/.luna_voice"
lock = threading.Lock()
now = {}
spoken = {}  # (voice, text) -> sound: what she says often is ready at once


def choose(name):
    """Loads a voice; the one before it is forgotten, so only one takes up memory"""
    new = PiperVoice.load("/home/orangepi/voices/" + FILES[name])
    now.update(name=name, voice=new)


try:
    with open(CHOICE) as f:
        choose(f.read().strip())
except Exception:
    choose("lessac")
# Tuned with the speaker test of 2026-12-13 (beeps heard by the pet's own mic)
HIGHPASS_HZ = 220  # the small speaker can do no deeper
PEAKS = ((385, 2.2, -5), (780, 3, -4))  # Hz, Q, dB: the two pitches the speaker exaggerates


def peaking(hz, q, db, rate):
    A, w = 10 ** (db / 40), 2 * np.pi * hz / rate
    al, c = np.sin(w) / 2 / q, np.cos(w)
    sos = np.array([1 + al * A, -2 * c, 1 - al * A, 1 + al / A, -2 * c, 1 - al / A])
    return (sos / sos[3])[None]


def denser(x, rate):
    """Quiet parts up, loud parts down: sounds louder without higher peaks, which the power can't deliver"""
    k = np.exp(-1 / (0.012 * rate))
    level = np.sqrt(np.maximum(lfilter([1 - k], [1, -k], x * x, axis=0), 1e-9))
    x = x * np.minimum(1, (level / 0.08) ** (1 / 2.5 - 1))
    top = np.percentile(np.abs(x), 99.8)
    return 0.95 * np.tanh(x * (0.85 / top)) if top > 1e-4 else x


def highpass(buf):
    buf.seek(0)
    with wave.open(buf, 'rb') as wf:
        params = wf.getparams()
        pcm = np.frombuffer(wf.readframes(params.nframes), dtype=np.int16)
    pcm = pcm.reshape(-1, params.nchannels).astype(np.float64)
    sos = butter(4, HIGHPASS_HZ, btype='highpass', fs=params.framerate, output='sos')
    pcm = sosfilt(sos, pcm / 32768, axis=0)
    for hz, q, db in PEAKS:
        pcm = sosfilt(peaking(hz, q, db, params.framerate), pcm, axis=0)
    pcm = np.clip(np.rint(denser(pcm, params.framerate) * 32767), -32768, 32767).astype(np.int16)
    out = io.BytesIO()
    with wave.open(out, 'wb') as wf:
        wf.setnchannels(params.nchannels)
        wf.setsampwidth(params.sampwidth)
        wf.setframerate(params.framerate)
        wf.writeframes(pcm.tobytes())
    out.seek(0)
    return out

@app.route('/tts')
def tts():
    text = request.args.get('text', 'Hello')
    key = (now['name'], text)
    if key in spoken:
        spoken[key] = spoken.pop(key)  # used again: goes to the end
        return send_file(io.BytesIO(spoken[key]), mimetype='audio/wav')
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        with lock:
            key = (now['name'], text)
            now['voice'].synthesize_wav(text, wf)
    sound = highpass(buf).getvalue()
    if len(text) <= 90 and not any(c.isdigit() for c in text):  # times and numbers rarely come back
        spoken[key] = sound
        while len(spoken) > 120:
            spoken.pop(next(iter(spoken)))
    return send_file(io.BytesIO(sound), mimetype='audio/wav')


@app.route('/voice', methods=['GET', 'POST'])
def which_voice():
    """GET: which voice is on. POST ?name=amy: switch to it"""
    if request.method == 'POST':
        name = request.args.get('name', '')
        if name not in FILES:
            return jsonify(error='unknown voice'), 404
        with lock:
            choose(name)
            with open(CHOICE, 'w') as f:
                f.write(name)
    return jsonify(voice=now['name'], voices=sorted(FILES))


app.run(host='0.0.0.0', port=5007)
