"""Desk pet music server: finds songs on YouTube and streams them to the ESP32.

The ESP32 polls /status ("version|volume|url"), plays the url, and calls /finished
when a song has ended so that the next one in the queue starts.
"""
import glob
import json
import os
import random
import re
import subprocess
import threading
import time
import urllib.request
from difflib import SequenceMatcher
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import yt_dlp
from flask import Flask, Response, jsonify, request, send_file

app = Flask(__name__)
MUSIC_DIR = os.environ.get("MUSIC_DIR", "/tmp/petmusic")
PORT = int(os.environ.get("MUSIC_PORT", "5006"))
HOST = "192.168.1.201"
os.makedirs(MUSIC_DIR, exist_ok=True)

PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLSRvJQWTzUC4"  # Alex's playlist
PLAYLIST_FILE = os.path.expanduser("~/.petmusic_playlist.json")
VOLUME_FILE = os.path.expanduser("~/.petmusic_volume")
# Alex only listens to acapellas, for religious reasons. Never play a search result
# unless its title says it is vocals only. (The playlist and pasted links are Alex's own choice.)
SEARCH_EXTRA = " vocals only acapella"
VOCALS_ONLY = re.compile(r"a\W?cc?app?ell?a|vocals?\W+only|only\W+vocals?|isolated\W+vocals?|(without|no)\W+(any\W+)?(music|instruments?)\b", re.I)
WITH_MUSIC = re.compile(r"\binstrumental\b|\bkaraoke\b|with\W+music", re.I)
PCM_RATE = 22050      # the ESP32 plays raw 16-bit mono at this rate, so it needs no decoder
MAX_SECONDS = 1200
QURAN = "https://cdn.mp3quran.net/audio/mishary-alafasy/r1/{:03d}.mp3"  # real recordings, no music
KURSI = "https://everyayah.com/data/Alafasy_128kbps/002255.mp3"
SURAHS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "surahs.json")))

BASE = {"quiet": True, "no_warnings": True, "noplaylist": True, "format": "bestaudio/best", "socket_timeout": 10}


def log(*a):
    print(*a, flush=True)


def saved_volume():
    try:
        return max(0, min(21, int(open(VOLUME_FILE).read())))
    except (OSError, ValueError):
        return 8


# version starts at the clock time so it never repeats after a restart
state = {"version": int(time.time()), "url": "", "volume": saved_volume(), "msg": "Ready"}
lock = threading.RLock()       # protects everything below
load_lock = threading.Lock()   # one song is prepared at a time, Dany is slow
wanted = 0                     # goes up with every play/stop, so old work can notice it is outdated
queue = []                     # what comes after the current song: {"link", "title"}
current = None                 # the Song being played
upcoming = None                # the next Song, already being prepared
found = {}                     # search text -> item, so repeats skip the search
searches = {}                  # search text -> all the items, for the web page


# ---- Finding songs ----
def watch_link(video_id):
    return "https://www.youtube.com/watch?v=" + video_id


def clean(url):
    p = urlparse(url)
    q = parse_qs(p.query)
    for k in ("list", "index", "start_radio", "pp"):
        q.pop(k, None)
    return urlunparse(p._replace(query=urlencode(q, doseq=True)))


def usable(entry):
    return entry and entry.get("duration") and 30 < entry["duration"] < MAX_SECONDS


def as_item(entry):
    return {"link": watch_link(entry["id"]), "title": entry["title"], "id": entry["id"], "seconds": int(entry["duration"])}


def search(query, count=10):
    """YouTube results that say they are vocals only"""
    extra = "" if re.search(r"acapella|a cappella|vocals|nasheed", query.lower()) else SEARCH_EXTRA
    with yt_dlp.YoutubeDL({**BASE, "extract_flat": True}) as y:
        entries = y.extract_info(f"ytsearch{count}:" + query + extra, download=False)["entries"]
    return [as_item(h) for h in entries if usable(h) and VOCALS_ONLY.search(h["title"]) and not WITH_MUSIC.search(h["title"])]


def load_playlist():
    try:
        with yt_dlp.YoutubeDL({**BASE, "noplaylist": False, "extract_flat": True}) as y:
            entries = y.extract_info(PLAYLIST_URL, download=False)["entries"]
        items = [as_item(e) for e in entries if usable(e)]
        if items:
            with open(PLAYLIST_FILE, "w") as f:
                json.dump(items, f)
            return items
    except Exception as e:
        log("playlist problem:", str(e)[-200:])
    return saved_playlist()


def saved_playlist():
    try:
        return json.load(open(PLAYLIST_FILE))
    except (OSError, ValueError):
        return []


def words(text):
    return re.findall(r"\w+", text.lower())


def in_playlist(query):
    """The playlist song whose title contains every word asked for (small spelling mistakes are fine)."""
    asked = [w for w in words(query) if w not in ("by", "the", "a", "song", "acapella", "vocals", "only")]
    if not asked:
        return None
    for item in saved_playlist():
        title = words(item["title"])
        if all(any(w == t or (len(w) > 3 and SequenceMatcher(None, w, t).ratio() > 0.8) for t in title) for w in asked):
            return item
    return None


def find(query):
    if query.startswith("http"):
        return {"link": clean(query), "title": query}
    key = query.lower()
    if key not in found:
        item = in_playlist(query)
        if not item:
            hits = search(query)
            if not hits:
                raise LookupError("nothing found")
            item = hits[0]
        found[key] = item
    return found[key]


# ---- Preparing a song ----
class Song:
    """Streams a video's sound through ffmpeg into a growing file, so it can play before it is complete."""

    def __init__(self, item, ticket):
        self.ticket = ticket
        self.item = item
        self.name = f"{'quran' if item.get('recitation') or item.get('nature') else 'track'}{time.time_ns()}.pcm"  # the pet's light is calmer for "quran"
        self.path = os.path.join(MUSIC_DIR, self.name)
        self.process = None
        for _ in range(2):
            try:
                self.start(item["link"])
                return
            except LookupError:
                self.remove()
                raise
            except Exception as e:
                log("retrying:", str(e)[-300:])
                self.remove()
        raise RuntimeError("could not load " + item["title"])

    def start(self, link):
        if self.item.get("raw"):  # the speaker test: played exactly as it is
            self.title = self.item["title"]
            with open(link, "rb") as f, open(self.path, "wb") as out:
                out.write(f.read())
            self.size = os.path.getsize(self.path)
            return
        if self.item.get("nature"):
            rise = self.item.get("rise", 0)
            seconds = rise + self.item.get("hold", 0) if rise else self.item["nature"] * 60
            # ears hear loudness in steps of dB, so it goes from -38 dB to -3 dB in a straight line
            effect = f"volume='pow(10,(-38+35*min(1,t/{rise}))/20)':eval=frame,afade=t=out:st={seconds - 4}:d=4" if rise else f"afade=t=in:d=2,afade=t=out:st={seconds - 6}:d=6"
            self.title, self.size = self.item["title"], seconds * PCM_RATE * 2
            self.process = subprocess.Popen(
                ["nice", "ffmpeg", "-v", "fatal", "-y", "-nostdin", "-stream_loop", "-1", "-f", "s16le", "-ar", str(PCM_RATE), "-ac", "1",
                 "-i", os.path.expanduser(f"~/nature/{link}.pcm"), "-t", str(seconds),
                 "-af", effect, "-f", "s16le", "-flush_packets", "1", self.path],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return self.wait_for_sound()
        if self.item.get("recitation"):
            length = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", link],
                                    capture_output=True, text=True, timeout=30).stdout
            info = {"title": self.item["title"], "duration": float(length), "url": link}
        else:
            with yt_dlp.YoutubeDL(BASE) as y:
                info = y.extract_info(link, download=False)
        if info.get("is_live") or not info.get("duration") or (info["duration"] > MAX_SECONDS and not self.item.get("recitation")):
            raise LookupError("live or too long")
        self.title = info["title"]
        self.size = int(info["duration"] * PCM_RATE) * 2
        headers = "".join(f"{k}: {v}\r\n" for k, v in info.get("http_headers", {}).items())
        self.process = subprocess.Popen(
            ["ffmpeg", "-v", "fatal", "-y", "-nostdin",
             "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5",
             "-headers", headers, "-i", info["url"], "-vn",
             # Tuned with the speaker test of 2026-12-13: no deep bass, less of the two pitches the speaker
             # exaggerates, quiet and loud parts closer together (louder without higher peaks)
             "-af", f"aresample={PCM_RATE},aformat=channel_layouts=mono,highpass=f=160,equalizer=f=385:t=q:w=2.2:g=-5,equalizer=f=780:t=q:w=3:g=-4,dynaudnorm=p=0.9:g=11,acompressor=threshold=0.12:ratio=2.5:attack=8:release=120:makeup=2.5,alimiter=limit=0.95:level=0",
             "-ac", "1", "-ar", str(PCM_RATE), "-f", "s16le", "-flush_packets", "1", self.path],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.wait_for_sound()

    def wait_for_sound(self):
        give_up = time.time() + 25
        while time.time() < give_up:
            if self.ticket != wanted:
                raise LookupError("no longer wanted")
            if os.path.exists(self.path) and os.path.getsize(self.path) > PCM_RATE * 2 * 4:  # 4 s ready
                return
            if self.done():
                break
            time.sleep(0.1)
        raise RuntimeError("no sound from ffmpeg")

    def done(self):
        return self.process is None or self.process.poll() is not None

    def remove(self):
        if not self.done():
            self.process.kill()
            self.process.wait()
        if os.path.exists(self.path):
            os.remove(self.path)


def put_on(song):
    """Makes a prepared song the current one. Call with lock held."""
    global current
    if current:
        current.remove()
    current = song
    state["msg"] = "Playing: " + song.title
    if not song.item.get("raw"):
        state["test_level"] = song.item.get("level", 0)
    state["url"] = f"http://{HOST}:{PORT}/stream/{song.name}"
    state["version"] += 1


def start_next(ticket):
    """Plays the next song in the queue, then gets the one after it ready."""
    global upcoming
    with load_lock:  # if the next song is being prepared right now, this waits for it
        song = None
        while not song:
            with lock:
                if ticket != wanted:
                    return
                song, upcoming = upcoming, None
                if not song:
                    if not queue:
                        state.update(url="", msg="Finished", version=state["version"] + 1)
                        return
                    item = queue.pop(0)
                    state["msg"] = "Loading: " + item["title"]
            song = song or prepare(item, ticket)
        with lock:
            if ticket != wanted:
                song.remove()
                return
            put_on(song)
    while not song.done():
        time.sleep(1)
    get_next_ready(ticket)


def get_next_ready(ticket):
    """Prepares the song after this one, so that there is no gap"""
    global upcoming
    with load_lock:
        while True:
            with lock:
                if ticket != wanted or upcoming or not queue:
                    return
                item = queue.pop(0)
            ready = prepare(item, ticket)
            if ready:
                with lock:
                    if ticket == wanted:
                        upcoming = ready
                    else:
                        ready.remove()
                return


def prepare(item, ticket):
    """Returns a Song that is ready to play, or None. Call with load_lock held."""
    t = time.time()
    try:
        song = Song(item, ticket)
        log(f"ready in {time.time() - t:.1f}s: {song.title}")
        return song
    except Exception as e:
        log("skipping", item["title"], "-", str(e)[-200:])
        return None


def new_request():
    """Cancels everything that was going on. Returns the ticket for the new work."""
    global wanted, upcoming
    with lock:
        wanted += 1
        queue.clear()
        if upcoming:
            upcoming.remove()
            upcoming = None
        return wanted


def play_query(query, ticket):
    t = time.time()
    try:
        item = find(query)
        log(f"found in {time.time() - t:.1f}s: {item['title']}")
    except Exception as e:
        log("couldn't find", query, "-", str(e)[-200:])
        with lock:
            if ticket == wanted:
                state["msg"] = "Couldn't find: " + query
        return
    with lock:
        if ticket != wanted:
            return
        queue.append(item)
    start_next(ticket)


def play_playlist(shuffle, ticket):
    items = saved_playlist() or load_playlist()
    if shuffle:
        random.shuffle(items)
    with lock:
        if ticket != wanted:
            return
        if not items:
            state["msg"] = "Couldn't open the playlist"
            return
        queue.extend(items)
    background(update_queue, items, shuffle, ticket)
    start_next(ticket)


def update_queue(before, shuffle, ticket):
    """Picks up songs added to or removed from the YouTube playlist since we last looked."""
    time.sleep(20)  # let the first song start, Dany is slow
    if ticket != wanted:
        return
    fresh = load_playlist()
    old, new = {i["link"] for i in before}, {i["link"] for i in fresh}
    with lock:
        if ticket != wanted:
            return
        queue[:] = [i for i in queue if i["link"] in new or i["link"] not in old]
        added = [i for i in fresh if i["link"] not in old]
        for item in added:
            queue.insert(random.randint(0, len(queue)) if shuffle else len(queue), item)
    if added or old - new:
        log(f"playlist changed: {len(added)} added, {len(old - new)} removed")


def background(target, *args):
    threading.Thread(target=target, args=args, daemon=True).start()


# ---- Web page and controls ----
PAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "music_page.html")


def known_song(video_id):
    """A song the page may play: from the playlist, or from a vocals-only search result"""
    for items in (saved_playlist(), *list(searches.values())):
        for item in items:
            if item["link"] == watch_link(str(video_id)):
                return item
    return None


def for_page(item):
    return {"id": item["link"].split("v=")[-1], "title": item["title"], "seconds": item.get("seconds", 0)}


def busy():
    return state["msg"].startswith(("Loading: ", "Playing: "))


@app.route("/")
def index():
    return send_file(PAGE_FILE, max_age=0)


@app.route("/songs")
def songs():
    return jsonify([for_page(i) for i in saved_playlist()])


@app.route("/search")
def search_page():
    q = request.args.get("q", "").strip()
    key = q.lower()
    if q and key not in searches:
        try:
            hits = search(q, 25)
        except Exception as e:
            log("search problem:", str(e)[-200:])
            return jsonify([]), 502
        if len(searches) > 50:
            searches.pop(next(iter(searches)))
        searches[key] = hits
    return jsonify([for_page(i) for i in searches.get(key, [])])


@app.route("/now")
def now():
    with lock:
        coming = ([upcoming.item] if upcoming else []) + queue
        return jsonify(msg=state["msg"], volume=state["volume"], busy=busy(), next=[for_page(i) for i in coming],
                       id=for_page(current.item)["id"] if current and state["url"] else "")


@app.route("/pick", methods=["POST"])
def pick():
    """Plays the tapped song. With "then", the rest of the playlist follows it."""
    body = request.get_json(silent=True) or {}
    item = known_song(body.get("id"))
    if not item:
        return "unknown song", 404
    items = saved_playlist()
    links = [i["link"] for i in items]
    with lock:
        ticket = new_request()
        queue.append(item)
        if body.get("then") and item["link"] in links:
            queue.extend(items[links.index(item["link"]) + 1:])
        state["msg"] = "Loading: " + item["title"]
    background(start_next, ticket)
    return "ok"


@app.route("/test_sound", methods=["POST"])
def test_sound():
    """Speaker test: plays ~/speaker_test.pcm without any filter. level = the pet's own volume, until /stop"""
    state["test_level"] = max(0, min(14, int(request.args.get("level", 0))))
    with lock:
        ticket = new_request()
        queue.append({"link": os.path.expanduser("~/speaker_test.pcm"), "title": "Speaker test", "raw": True})
        state["msg"] = "Loading: Speaker test"
    background(start_next, ticket)
    return "ok"


@app.route("/voicemsg", methods=["POST"])
def voicemsg():
    """A voice message from the Luna app (via the Orange Pi): any audio in, played on Luna like a clip"""
    data = request.get_data()
    if not data or len(data) > 10 * 1024 * 1024:
        return jsonify(ok=False, msg="too big or empty"), 400
    os.makedirs("/tmp/petmusic", exist_ok=True)
    src, out = "/tmp/petmusic/voicemsg_in", "/tmp/petmusic/voicemsg.pcm"
    with open(src, "wb") as f:
        f.write(data)
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-ac", "1", "-ar", str(PCM_RATE),
                        "-af", "highpass=f=160,loudnorm=I=-16:TP=-2", "-f", "s16le", out], capture_output=True, timeout=60)
    if r.returncode != 0 or not os.path.getsize(out):
        return jsonify(ok=False, msg="could not convert"), 400
    with lock:
        ticket = new_request()
        queue.append({"link": out, "title": "Voice message", "raw": True})
        state["msg"] = "Voice message"
        state["test_level"] = 0
    background(start_next, ticket)
    return jsonify(ok=True, seconds=round(os.path.getsize(out) / 2 / PCM_RATE, 1))


@app.route("/disco", methods=["GET", "POST"])
def disco():
    """The disco button: passed on to the Orange Pi, which controls the bulbs"""
    body = json.dumps(request.get_json(silent=True) or {}).encode() if request.method == "POST" else None
    try:
        with urllib.request.urlopen(urllib.request.Request("http://192.168.1.202:5005/panel/disco_mode", body, {"Content-Type": "application/json"}), timeout=8) as a:
            return Response(a.read(), mimetype="application/json")
    except OSError as e:
        log("disco problem:", e)
        return jsonify(on=False, colors="", reply="Can't reach Luna's brain right now.", choices=[]), 502


# Made by the Orange Pi (~/kws/nat.py): computed sounds, no recordings and no music. ~1.5 minutes each, looped.
NATURE = {"rain": "Rain", "ocean": "Ocean waves", "wind": "Wind", "stream": "Stream", "fire": "Campfire", "birds": "Birds",
          "crickets": "Night crickets", "white": "White noise", "brown": "Brown noise"}


@app.route("/nature", methods=["POST"])
def nature():
    kind = request.args.get("kind", "rain")
    if kind not in NATURE:
        return "unknown sound", 404
    minutes = max(1, min(60, int(request.args.get("minutes", 60))))
    rise = max(0, min(1800, int(request.args.get("rise", 0))))  # seconds: from a whisper to full, for the gentle alarm
    hold = max(0, min(600, int(request.args.get("hold", 0))))   # and this long at full afterwards
    level = max(0, min(10, int(request.args.get("level", 0))))  # fixed loudness for the pet, 0 = the normal volume
    with lock:
        ticket = new_request()
        queue.append({"link": kind, "title": NATURE[kind] + ("" if "noise" in NATURE[kind] else " sounds"), "nature": minutes, "rise": rise, "hold": hold, "level": level})
        state["msg"] = "Loading: " + queue[-1]["title"]
    background(start_next, ticket)
    return "ok"


@app.route("/surahs")
def surahs():
    return jsonify(SURAHS)


@app.route("/recite", methods=["POST"])
def recite():
    """n = 1-114, or "kursi" for Ayat al-Kursi"""
    n = request.args.get("n", "")
    if n == "kursi":
        link, title = KURSI, "Ayat al-Kursi"
    elif n.isdigit() and 1 <= int(n) <= 114:
        link, title = QURAN.format(int(n)), "Surah " + SURAHS[int(n) - 1]
    else:
        return "unknown surah", 404
    with lock:
        ticket = new_request()
        queue.append({"link": link, "title": title, "recitation": True})
        state["msg"] = "Loading: " + title
    background(start_next, ticket)
    return "ok"


@app.route("/add", methods=["POST"])
def add():
    """Puts a song right after the current one, behind others that were added. Starts it if nothing is on."""
    item = known_song((request.get_json(silent=True) or {}).get("id"))
    if not item:
        return "unknown song", 404
    with lock:
        ticket, idle = wanted, not busy()
        place = next((i for i, q in enumerate(queue) if not q.get("added")), len(queue))
        queue.insert(place, {**item, "added": True})
        if idle:
            state["msg"] = "Loading: " + item["title"]
    background(start_next if idle else get_next_ready, ticket)
    return "ok"


@app.route("/info")
def info():
    return state["msg"]


MAX_PET = 7  # the loudest level the speaker plays cleanly (raise to 10 on the laptop / with a capacitor)


def for_pet(volume):
    """0-21 as Alex sets it -> the pet's own scale. 10 is the loudest it plays cleanly with one cable (2026-12-13; 12 needs power in both USB ports)."""
    if volume <= 0:
        return 0
    # 2026-12-15 speaker tests on the wall charger: clean only up to the pet's 8 (10 clipped), so 100% = 8 now
    return max(1, min(MAX_PET, round(MAX_PET * (min(volume, 21) / 21) ** 0.5)))


@app.route("/status")
def status():
    pet = request.headers.get("User-Agent", "").startswith("ESP32")
    with lock:
        return f"{state['version']}|{(state.get('test_level') or for_pet(state['volume'])) if pet else state['volume']}|{state['url']}"


@app.route("/play", methods=["POST"])
def play():
    q = str((request.get_json(silent=True) or {}).get("query", "")).strip()
    if q:
        ticket = new_request()
        state["msg"] = "Loading: " + q
        background(play_query, q, ticket)
    return "ok"


@app.route("/find")
def find_title():
    """The title that /play would play, or 404. With playlist=1 it only looks in the playlist."""
    q = request.args.get("q", "").strip()
    try:
        item = in_playlist(q) if request.args.get("playlist") == "1" else find(q)
        return item["title"] if item else ("", 404)
    except Exception as e:
        log("couldn't find", q, "-", str(e)[-200:])
        return "", 404


@app.route("/playlist", methods=["POST"])
def playlist():
    ticket = new_request()
    state["msg"] = "Loading: your playlist"
    background(play_playlist, request.args.get("shuffle") == "1", ticket)
    return "ok"


@app.route("/next", methods=["POST"])
def next_song():
    with lock:
        if not queue and not upcoming:
            return "nothing next"
        ticket = wanted
    background(start_next, ticket)
    return "ok"


@app.route("/finished", methods=["POST"])
def finished():
    """Called by the ESP32 when it has played a song to the end."""
    with lock:
        if request.args.get("v") != str(state["version"]) or not state["url"]:
            return "old"
        state["url"] = ""  # so that a repeated call doesn't skip a song
        ticket = wanted
    background(start_next, ticket)
    return "ok"


@app.route("/stop", methods=["POST"])
def stop():
    global current
    state["test_level"] = 0
    with lock:
        new_request()
        if current:
            current.remove()
            current = None
        state.update(url="", msg="Stopped", version=state["version"] + 1)
    return "ok"


@app.route("/volume", methods=["POST"])
def volume():
    state["test_level"] = 0  # Alex changed it, so that counts from now on
    state["volume"] = max(0, min(21, int(request.args.get("v", 8))))
    with open(VOLUME_FILE, "w") as f:
        f.write(str(state["volume"]))
    return "ok"


@app.route("/stream/<name>")
def stream(name):
    """Sends a song that may still be converting. Its size is known from its length."""
    song = current
    if not song or song.name != name:
        return "gone", 404
    start = 0
    m = re.match(r"bytes=(\d+)-", request.headers.get("Range", ""))
    if m:
        start = int(m.group(1))
        if start >= song.size:
            return "", 416

    def send():
        pos = start
        with open(song.path, "rb") as f:
            f.seek(pos)
            while pos < song.size:
                done = song.done()  # check before reading, so the last part isn't missed
                data = f.read(min(16384, song.size - pos))
                if not data:
                    if song is not current:
                        return
                    if not done:
                        time.sleep(0.1)
                        continue
                    data = bytes(min(16384, song.size - pos))  # a little silence if it came out short
                pos += len(data)
                yield data

    headers = {"Content-Length": str(song.size - start), "Accept-Ranges": "bytes"}
    if m:
        headers["Content-Range"] = f"bytes {start}-{song.size - 1}/{song.size}"
    return Response(send(), 206 if m else 200, headers, mimetype="application/octet-stream")


def keep_playlist_fresh():
    while True:
        log("playlist:", len(load_playlist()), "songs")
        time.sleep(30 * 60)


if __name__ == "__main__":
    for old in glob.glob(os.path.join(MUSIC_DIR, "*.pcm")):
        os.remove(old)
    background(keep_playlist_fresh)
    app.run(host="0.0.0.0", port=PORT, threaded=True)
