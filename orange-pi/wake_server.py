"""Listens for "Hey Luna" in the desk pet's microphone.

llm_server starts this only while the wake word is switched on. The ESP32 connects to port
5010 and sends raw 16 kHz 16-bit stereo sound: left = mic, right = the song it is playing, which is
subtracted from the mic (pet_echo.py) so that it can hear the words over a song. One byte "W" is sent back when it hears the words.
Nothing is recorded or stored.
"""
import os
import socketserver
import time

import numpy as np
import requests
import sentencepiece
import sherpa_onnx

from pet_echo import AEC

PORT = int(os.environ.get("WAKE_PORT", "5010"))
# (threshold, score): a lower threshold and higher score wake up more easily.
# Singing can sound like the name, so it is stricter during a song.
QUIET, SONG = (0.005, 6.0), (0.01, 5.0)
# That is only the first guess. Then the last 2 seconds are checked again: if the stricter STRICT agrees and it
# was as loud as Alex close by, wake up at once. Otherwise ask Whisper (stt_server /is_luna, about 1.3 s).
STRICT = (0.03, 3.5)
SURE_LOUD, MIN_LOUD = {False: 1500, True: 1800}, 400
CHECK_URL = "http://127.0.0.1:5008/is_luna"
MODEL = os.path.expanduser("~/kws/model/")
# The same name as different people (and the recogniser) may spell it
NAMES = ["HEY LUNA", "HEY LOONA"]
GAIN = float(os.environ.get("WAKE_GAIN", "6"))  # the mic is quiet
BLOCK = 256 * 4  # 16 ms


def load(threshold, score):
    pieces = sentencepiece.SentencePieceProcessor(MODEL + "bpe.model")
    names = os.path.expanduser("~/kws/names.txt")
    with open(names, "w") as f:
        f.writelines(" ".join(pieces.encode(n, out_type=str)) + "\n" for n in NAMES)
    part = MODEL + "{}-epoch-12-avg-2-chunk-16-left-64{}.onnx"
    return sherpa_onnx.KeywordSpotter(
        tokens=MODEL + "tokens.txt", encoder=part.format("encoder", ".int8"), decoder=part.format("decoder", ""),
        joiner=part.format("joiner", ".int8"), keywords_file=names, num_threads=1,
        keywords_score=score, max_active_paths=8, keywords_threshold=threshold)


def agrees(spotter, clip):
    stream = spotter.create_stream()
    clip = np.concatenate([clip, np.zeros(6400, np.float32)])
    for i in range(0, len(clip) - 1279, 1280):
        stream.accept_waveform(16000, clip[i:i + 1280])
        while spotter.is_ready(stream):
            spotter.decode_stream(stream)
            if spotter.get_result(stream):
                return True
    return False


def whisper_agrees(clip):
    try:
        r = requests.post(CHECK_URL, data=clip.tobytes(), timeout=6)
        return r.text == "1", r.headers.get("X-Heard", "")
    except requests.RequestException as e:
        return False, repr(e)


last_sound = [0]
floor, second = [1e9], [0, 0]


class Knocks:
    """A knock = a sudden loud hit that dies away within ~0.1 s (words last longer); 2-8 of them, then quiet"""
    def __init__(self):
        self.prev = [0.0] * 4      # the last blocks' loudness
        self.peak = 0.0            # a hit being checked: its loudness
        self.age = 0               # blocks since that hit started
        self.hits = []             # times of real hits
        self.last = 0.0

    @staticmethod
    def thud(heard):
        """A door knock is a deep thud, a clap a sharp crack: compare low with high sound in the hit"""
        spec = np.abs(np.fft.rfft(heard * np.hanning(len(heard)))) ** 2
        freq = np.fft.rfftfreq(len(heard), 1 / 16000)
        low = spec[(freq > 60) & (freq < 700)].sum()
        high = spec[(freq > 1500) & (freq < 7000)].sum()
        return low > high * 0.8, low / (high + 1e-9)

    def block(self, level, quiet_room, heard=None):
        now = time.time()
        before = sum(self.prev) / len(self.prev)
        self.prev = self.prev[1:] + [level]
        if self.peak:
            self.age += 1
            self.peak = max(self.peak, level) if self.age <= 2 else self.peak
            if self.age >= 3 and level < self.peak * 0.3:   # died away fast: a knock
                if not self.hits or now - self.hits[-1] > 0.12:
                    self.hits.append(now)
                self.peak = 0
            elif self.age > 7:                                # still loud after ~0.11 s: a voice or a bang, not a knock
                self.peak, self.hits = 0, []
        elif level > max(800, 5 * before, 8 * quiet_room):
            deep, ratio = self.thud(heard) if heard is not None else (True, 0)
            if deep:
                self.peak, self.age = level, 0
            else:
                print(f"sharp sound (low/high {ratio:.2f}), not a knock", flush=True)
                self.hits = []
        if self.hits and now - self.hits[-1] > 0.8:
            n, span = len(self.hits), self.hits[-1] - self.hits[0]
            self.hits = []
            if 2 <= n <= 8 and span < 3.5 and now - self.last > 20:
                self.last = now
                print(f"knock: {n} hits in {span:.1f} s", flush=True)
                try:
                    import urllib.request
                    urllib.request.urlopen("http://127.0.0.1:5005/event?kind=knock", timeout=2).read()
                except Exception as e:
                    print(f"knock report failed: {e!r}", flush=True)


knocks = Knocks()
SOUND_TIMES, SOUND_MIN = 4, 200  # louder than 4x the background counts as a sound in the room


class Listener(socketserver.BaseRequestHandler):
    def handle(self):
        spotters, strict = {False: load(*QUIET), True: load(*SONG)}, load(*STRICT)
        recent = np.zeros(32000, np.float32)
        during_song, spotter = False, spotters[False]
        stream = spotter.create_stream()
        self.request.settimeout(30)
        waiting, quiet_until, echo, song_left, loudest = b"", 0, AEC(), 0, 0
        try:
            while True:
                got = self.request.recv(8192)
                if not got:
                    return
                waiting += got
                if os.path.exists("/dev/shm/record"):  # only during a speaker test (kept in memory, deleted after)
                    with open("/dev/shm/record.raw", "ab") as f:
                        f.write(got)
                while len(waiting) >= BLOCK:
                    both, waiting = np.frombuffer(waiting[:BLOCK], np.int16).reshape(-1, 2) / 32768, waiting[BLOCK:]
                    heard, song = both[:, 0], both[:, 1]
                    song_left = 60 if song.any() else max(0, song_left - 1)  # it still echoes for a moment
                    if bool(song_left) != during_song:
                        during_song = bool(song_left)
                        spotter = spotters[during_song]
                        stream = spotter.create_stream()
                    if song_left:
                        heard = echo.block(heard, song)[1]
                    recent = np.concatenate([recent[len(heard):], heard.astype(np.float32)])
                    loudest = max(loudest * 0.99, float(np.abs(heard).max()))  # of the last second or so, for the log
                    level = float(np.sqrt(np.mean(heard ** 2))) * 32768
                    # background: follows quiet moments at once, rises only slowly (about half a minute)
                    floor[0] = level if level < floor[0] else floor[0] + (level - floor[0]) * 0.0005
                    second[0] = max(second[0], level)
                    if not song_left:
                        knocks.block(level, floor[0], heard)
                    if time.time() - second[1] >= 1:  # for checking by hand: loudest of the last second, background
                        with open("/dev/shm/luna_level", "w") as f:
                            f.write(f"{second[0]:.0f} {floor[0]:.0f}")
                        second[:] = [0, time.time()]
                    if not song_left and level > max(SOUND_MIN, SOUND_TIMES * floor[0]) and time.time() - last_sound[0] > 1:
                        last_sound[0] = time.time()  # pet_presence: somebody may be in the room
                        with open("/dev/shm/luna_sound", "w") as f:
                            f.write(f"{last_sound[0]} {level:.0f} {floor[0]:.0f}")
                    stream.accept_waveform(16000, np.clip(heard * GAIN, -1, 1).astype(np.float32))
                    while spotter.is_ready(stream):
                        spotter.decode_stream(stream)
                        name = spotter.get_result(stream)
                        if not name:
                            continue
                        spotter.reset_stream(stream)
                        loud, peak = loudest * 32768, float(np.abs(recent).max())
                        if loud < MIN_LOUD or not peak:
                            continue
                        clip = recent / peak
                        if loud >= SURE_LOUD[during_song] and agrees(strict, clip * 0.35):
                            why = "sure"
                        else:
                            ok, text = whisper_agrees(clip * 0.6)
                            if not ok:
                                print(f"ignored, loudness {loud:.0f}, it was: {text}", flush=True)
                                continue
                            why = "double-checked"
                        if time.time() > quiet_until or why == "double-checked":
                            print(f"heard {name}, loudness {loudest * 32768:.0f}{' over a song' if song_left else ''}, {why}", flush=True)
                            self.request.sendall(b"W")
                            quiet_until = time.time() + 2
        except OSError:
            pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    with Server(("0.0.0.0", PORT), Listener) as server:
        print("listening for the wake word", flush=True)
        server.serve_forever()
