"""Luna dashboard (Alex, 2026-12-15): http://192.168.1.202:5005/luna on the home WiFi.
Log in once with the room code (only its salted hash is kept; a random token in a cookie for 90 days).
Chat with Luna by text (same brain as speaking to her), say something out loud in the room, quick buttons,
room status, study stats, timers/alarms/reminders, lists, notes, automations and habits, phone notifications
she sent, and the logbook. Nothing here works without the code."""
import hashlib
import json
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, make_response, request

import pet_skills

dash = Blueprint("dash", __name__)
TOKENS = os.path.expanduser("~/.luna_dash_tokens")
EVENTS = os.path.expanduser("~/.luna_events.json")
chat_fn = template = None
chats = []          # this page's chat, newest last
pushes = []         # phone notifications she sent
fails = []          # wrong codes (time), for a slowdown
lock = threading.Lock()


def setup(chat_, template_):
    global chat_fn, template
    chat_fn, template = chat_, template_
    import pet_phone
    original = pet_phone.push

    def push(title, text):
        with lock:
            pushes.append({"at": time.time(), "title": title, "text": text})
            del pushes[:-40]
        import pet_panel
        if pet_panel.enabled("ha_push"):  # Alex switched these off: the Luna app shows them instead
            return original(title, text)
    pet_phone.push = push


def tokens():
    try:
        return set(json.load(open(TOKENS)))
    except (OSError, ValueError):
        return set()


def logged_in():
    t = request.cookies.get("luna", "")
    return bool(t) and hashlib.sha256(t.encode()).hexdigest() in tokens()


@dash.route("/luna/login", methods=["POST"])
def login():
    import pet_code
    now = time.time()
    with lock:
        fails[:] = [f for f in fails if now - f < 300]
        if len(fails) >= 5:
            return jsonify(ok=False, why="Too many tries. Wait 5 minutes."), 429
    code = str((request.get_json(silent=True) or {}).get("code", ""))[:20]
    if not code or not pet_code.right(code):
        with lock:
            fails.append(now)
        return jsonify(ok=False, why="That's not the code."), 403
    t = secrets.token_urlsafe(24)
    have = tokens() | {hashlib.sha256(t.encode()).hexdigest()}
    with open(TOKENS, "w") as f:
        json.dump(sorted(have)[-20:], f)
    os.chmod(TOKENS, 0o600)
    r = make_response(jsonify(ok=True))
    r.set_cookie("luna", t, max_age=90 * 86400, httponly=True, samesite="Strict")
    return r


@dash.route("/luna/logout", methods=["POST"])
def logout():
    r = make_response(jsonify(ok=True))
    r.delete_cookie("luna")
    return r


def room():
    import pet_routines
    names = [("Light 1", pet_routines.LIGHT[1]), ("Light 2", pet_routines.LIGHT[2]), ("Light 3", pet_routines.LIGHT[3]),
             ("Light 4", pet_routines.LIGHT[4]), ("Fan", "fan.alex_s_fan_fan"), ("Bed strip", pet_routines.STRIP),
             ("Bulb 1", pet_routines.MY_BULBS["1"]), ("Bulb 2", pet_routines.MY_BULBS["2"]),
             ("Someone in the room", "binary_sensor.human_presence_sensor_occupancy")]
    try:
        got = template("{{ " + " ~ '|' ~ ".join(f"states('{e}')" for _, e in names) + " }}").split("|")
    except Exception:
        got = ["?"] * len(names)
    return [{"name": n, "state": s} for (n, _), s in zip(names, got)]


def study():
    import pet_study
    today = date.today()
    week = sum(pet_study.studied(today - timedelta(days=i)) for i in range(7))
    days = [{"day": (today - timedelta(days=i)).strftime("%a"), "min": round(pet_study.studied(today - timedelta(days=i)) / 60)} for i in range(6, -1, -1)]
    return {"today": round(pet_study.studied(today) / 60), "week": round(week / 60), "days": days}


def when(t):
    d = datetime.fromtimestamp(t)
    if d.date() == date.today():
        return d.strftime("%I:%M %p").lstrip("0")
    return d.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def tests_list():
    try:
        import pet_tests
        out = []
        for t in pet_tests.upcoming(10):
            d = date.fromisoformat(t[0])
            day = "Today" if d == date.today() else "Tomorrow" if d == date.today() + timedelta(days=1) else d.strftime("%a %d %b").replace(" 0", " ")
            ch = (" · ch " + t[3]) if t[3] and t[3][0].isdigit() else (" · " + t[3] if t[3] else "")
            out.append({"day": day, "test": t[1], "subject": t[2], "more": ch.replace(" · ", "", 1) if ch else ""})
        return out
    except Exception:
        return []


@dash.route("/luna/data")
def data():
    if not logged_in():
        return jsonify(login=True), 401
    import pet_guard
    import pet_habits
    import pet_disco
    d = pet_skills.data
    with pet_skills.lock:
        items = sorted(({"kind": i["kind"], "at": when(i["at"]), "t": i["at"], "text": i.get("text", "")} for i in d["items"]
                        if i["kind"] in ("timer", "alarm", "reminder", "study") and i["at"] > time.time() - 60), key=lambda i: i["t"])[:12]
        lists = {k: list(v)[-30:] for k, v in d.get("lists", {}).items() if v}
        notes = [{"at": when(n["at"]), "text": n["text"]} for n in d.get("notes", [])[-12:]][::-1]
    try:
        events = json.load(open(EVENTS))[-30:][::-1]
    except (OSError, ValueError):
        events = []
    h = pet_habits.store()
    with lock:
        sent = [{"at": when(p["at"]), "title": p["title"], "text": p["text"]} for p in pushes[-15:]][::-1]
        talk = list(chats[-30:])
    return jsonify(
        room=room(), locked=bool(pet_guard.locked()), away=bool(pet_guard.away()), disco=bool(pet_disco.disco.get("on")),
        studying=any(i["kind"] == "study" for i in d["items"]), study=study(), items=items, lists=lists, notes=notes,
        autos=[{"text": f"{pet_habits.NAMES[a['thing']]} {a['action']} at {pet_habits.clock(a['minute'])} "
                         f"{'on school days' if a['days'] == 'week' else 'every day'}"} for a in h.get("autos", [])],
        habits=[pet_habits.describe(p) for p in pet_habits.found_cache.get("list", [])[:3]],
        tests=tests_list(),
        pushes=sent, events=[{"at": when(e["at"]), "text": e["text"]} for e in events], chat=talk,
        now=datetime.now().strftime("%A %I:%M %p").replace(" 0", " "))


switch = None  # routine_switch from llm_server (LocalTuya for the bulbs and the strip)
ACCENTS = {"red": 3, "orange": 28, "yellow": 50, "green": 135, "cyan": 190, "blue": 220, "purple": 275, "pink": 325}


def entity_of(name):
    import pet_routines
    m = {"light 1": pet_routines.LIGHT[1], "light 2": pet_routines.LIGHT[2], "light 3": pet_routines.LIGHT[3], "light 4": pet_routines.LIGHT[4],
         "fan": "fan.alex_s_fan_fan", "bed strip": pet_routines.STRIP, "bulb 1": pet_routines.MY_BULBS["1"], "bulb 2": pet_routines.MY_BULBS["2"]}
    return m.get(name)


@dash.route("/luna/toggle", methods=["POST"])
def toggle():
    """A tile was tapped: switch it directly (no chat, no cloud). Bulb 1 gets its power from light 4."""
    if not logged_in():
        return jsonify(login=True), 401
    import pet_guard
    import pet_routines
    body = request.get_json(silent=True) or {}
    name, on = str(body.get("name", "")).lower(), bool(body.get("on"))
    e = entity_of(name)
    if not e:
        return jsonify(ok=False, reply="I don't know that one."), 400
    if pet_guard.locked():
        return jsonify(ok=False, reply="Your room is locked. Tell me the code in the chat first.")
    action = "on" if on else "off"
    why = f'because Alex said "turn {action} {name}" in the dashboard'
    try:
        if name == "bulb 1" and on:
            light4 = pet_routines.LIGHT[4]
            pet_guard.reverting[light4] = (time.time(), "on", why)
            switch(light4, "turn_on")  # its power; it comes back the way it was, then gets switched on
            def later():
                for _ in range(30):
                    time.sleep(3)
                    try:
                        pet_guard.reverting[e] = (time.time(), "on", why)
                        switch(e, "turn_on")
                        return
                    except Exception:
                        pass
            threading.Thread(target=later, daemon=True).start()
            reply = "Bulb 1 is waking up, give it about 25 seconds."
        else:
            pet_guard.reverting[e] = (time.time(), action, why)
            switch(e, "turn_" + action)
            reply = f"{name[0].upper() + name[1:]} {action}."
    except Exception as err:
        print(f"[DASH ERROR] toggle {name}: {err!r}", flush=True)
        return jsonify(ok=False, reply=f"{name} didn't answer, it may be offline.")
    return jsonify(ok=True, reply=reply)


@dash.route("/luna/accent", methods=["POST"])
def accent():
    """The page's colour; with luna=true her own light gets the same colour"""
    if not logged_in():
        return jsonify(login=True), 401
    body = request.get_json(silent=True) or {}
    color = body.get("color")
    if color not in ACCENTS:
        return jsonify(ok=False), 400
    if body.get("luna"):
        with pet_skills.lock:
            pet_skills.data["light"].update(hue=ACCENTS[color], sat=100, mode="theme")  # new firmware: all her moods in this colour
            pet_skills.save()
        pet_skills.add_item("news", time.time(), f"How do I look in {color}?")  # her LED is off at rest: talking shows the colour
    return jsonify(ok=True)


GROUPS = [("Security", "guard code voice_id voice_unlock presence_guard laptop_lock phone_watch away"),
          ("Room", "routines disco auto_off power_back day_light habits agent hands sunrise power_alerts"),
          ("Study", "study study_lights focus_dnd books prayer_study care weekly_report drills streaks bedtime laptop_bedtime"),
          ("Talking", "wake ai_talk initiative learn remember web wikidata repeat voice talk"),
          ("Phone & laptop", "phone phone_alerts laptop_voice notes")]


@dash.route("/luna/features")
def features():
    """Luna's abilities (the panel's switches), for the app"""
    if not logged_in():
        return jsonify(login=True), 401
    import pet_panel
    names = {n: g for g, ns in GROUPS for n in ns.split()}
    out = [{"name": n, "title": t, "about": a, "on": pet_panel.enabled(n), "group": names.get(n, "Everything else")}
           for n, (_, t, a) in pet_panel.FEATURES.items()]
    return jsonify(features=out, groups=[g for g, _ in GROUPS] + ["Everything else"])


@dash.route("/luna/feature", methods=["POST"])
def feature():
    if not logged_in():
        return jsonify(login=True), 401
    import pet_panel
    body = request.get_json(silent=True) or {}
    if body.get("name") not in pet_panel.FEATURES:
        return jsonify(ok=False), 400
    with pet_skills.lock:
        pet_skills.data.setdefault("features", {})[body["name"]] = bool(body.get("on"))
        pet_skills.save()
    return jsonify(ok=True)


@dash.route("/luna/pushes")
def new_pushes():
    """For the app's background check: alerts newer than ?since= (seconds)"""
    if not logged_in():
        return jsonify(login=True), 401
    since = float(request.args.get("since", 0) or 0)
    wait = min(55.0, float(request.args.get("wait", 0) or 0))  # the app keeps this open: answers the moment there is news
    end = time.time() + wait
    while True:
        with lock:
            got = [p for p in pushes if p["at"] > since]
        if got or time.time() >= end:
            return jsonify(now=time.time(), pushes=got[-10:])
        time.sleep(1)


APK = os.path.expanduser("~/apk")


@dash.route("/luna/app/version")
def app_version():
    """The app asks this at start: a higher number = offer the update (no login needed, the APK holds nothing private)"""
    try:
        return jsonify(json.load(open(os.path.join(APK, "version.json"))))
    except (OSError, ValueError):
        return jsonify(version=0)


@dash.route("/luna/app/Luna.apk")
def app_file():
    from flask import send_from_directory
    return send_from_directory(APK, "Luna.apk", mimetype="application/vnd.android.package-archive", as_attachment=True)


TEXTING = [(r"\bu\b", "you"), (r"\bur\b", "your"), (r"\bu r\b", "you are"), (r"\br\b", "are"), (r"\by\b", "why"),
           (r"\bpl[sz]+\b|\bplox\b", "please"), (r"\bthx\b|\bthnx\b|\bthanx\b", "thanks"), (r"\bty\b", "thank you"),
           (r"\bw[au]t\b|\bwht\b", "what"), (r"\bw[au]ts\b|\bwhats\b", "what's"), (r"\bgud\b|\bgd\b", "good"),
           (r"\blemme\b", "let me"), (r"\bgonna\b", "going to"), (r"\bwanna\b", "want to"), (r"\bgimme\b", "give me"),
           (r"\bidk\b", "I don't know"), (r"\brn\b", "right now"), (r"\b(bc|cuz|coz|cos)\b", "because"),
           (r"\btmrw?\b|\btmmrw\b|\b2morrow\b", "tomorrow"), (r"\btonite\b", "tonight"), (r"\bnite\b", "night"),
           (r"^gn\b|\bgn$", "good night"), (r"^gm\b", "good morning"), (r"\babt\b", "about"), (r"\bmsg\b", "message"),
           (r"\bppl\b", "people"), (r"\bim\b", "I'm"), (r"\bdont\b", "don't"), (r"\bcant\b", "can't"), (r"\bwont\b", "won't"),
           (r"\bdoesnt\b", "doesn't"), (r"\bisnt\b", "isn't"), (r"\bits\b(?= (on|off|too|so|very|late|time|hot|cold|dark))", "it's"),
           (r"\bhw\b", "homework"), (r"\bmins?\b", "minutes"), (r"\bhrs?\b", "hours"), (r"\bsec\b", "second"),
           (r"\bturn of\b(?= (the|my|all|light|fan|bulb|strip))", "turn off"), (r"\blite\b", "light"), (r"\blites\b", "lights"),
           (r"\bvol\b", "volume"), (r"\bk\b|\bkk\b|\bokk+\b|\bokie\b", "okay"), (r"\bya+s*\b|\byea+h*\b|\byup+\b|\byep+\b", "yes"),
           (r"\bnah+\b|\bnope\b", "no"), (r"\bbruh+\b|\blol+\b|\blmao+\b|\bxd\b", ""), (r"(.)\1{3,}", r"\1\1")]


def texting(text):
    """Texting style -> normal English, only for typed chats (Whisper never writes like this)"""
    import re
    out = text
    for pat, to in TEXTING:
        out = re.sub(pat, to, out, flags=re.I)
    out = re.sub(r"\s{2,}", " ", out).strip(" ,") or text
    if out != text:
        print(f"[DASH] texting: {text!r} -> {out!r}", flush=True)
    return out


MUSIC = "http://192.168.1.201:5006"
music_cache = {"at": 0, "songs": [], "surahs": []}


@dash.route("/luna/music", methods=["GET", "POST"])
def music():
    """The app's Music tab: talks to Dany's music server (the acapella-only rules stay there)"""
    if not logged_in():
        return jsonify(login=True), 401
    import requests
    if request.method == "POST":
        b = request.get_json(silent=True) or {}
        act = b.get("act")
        calls = {"stop": ("/stop", None), "next": ("/next", None), "playlist": ("/playlist", None), "shuffle": ("/playlist?shuffle=1", None)}
        try:
            if act in calls:
                path, body = calls[act]
            elif act == "song":
                path, body = "/pick", {"id": str(b.get("id", ""))[:20]}
            elif act == "volume":
                path, body = f"/volume?v={max(0, min(21, round(int(b.get('v', 0)) * 21 / 100)))}", None
            elif act == "surah":
                n = b.get("n")
                path, body = (f"/recite?n={int(n)}" if str(n).isdigit() and 1 <= int(n) <= 114 else "/recite?n=kursi"), None
            elif act == "sound":
                kind = b.get("kind") if b.get("kind") in ("rain", "ocean", "wind", "stream", "fire", "birds", "crickets", "white", "brown") else "rain"
                path, body = f"/nature?kind={kind}&minutes={max(5, min(60, int(b.get('minutes', 30))))}", None
            elif act == "disco":
                import pet_disco
                pal = b.get("palette") if b.get("palette") in pet_disco.PALETTES else ""
                reply = pet_disco.handle(f"{pal} disco mode" if b.get("on") else "stop disco mode") or ""
                return jsonify(ok=True, msg=reply, disco=bool(pet_disco.disco.get("on")))
            elif act == "search":
                path, body = "/play", {"query": str(b.get("q", ""))[:80]}
            else:
                return jsonify(ok=False), 400
            r = requests.post(MUSIC + path, json=body or {}, timeout=8)
            return jsonify(ok=r.ok, msg=(r.json().get("msg") if "json" in r.headers.get("content-type", "") else "") or "")
        except (requests.RequestException, ValueError) as e:
            print(f"[DASH ERROR] music {e!r}", flush=True)
            return jsonify(ok=False, msg="The music server isn't answering.")
    now = {}
    try:
        now = requests.get(MUSIC + "/now", timeout=3).json()
        if time.time() - music_cache["at"] > 300 or not music_cache["songs"]:
            music_cache.update(at=time.time(), songs=requests.get(MUSIC + "/songs", timeout=5).json(), surahs=requests.get(MUSIC + "/surahs", timeout=5).json())
    except (requests.RequestException, ValueError):
        pass
    import pet_disco
    return jsonify(now=now, songs=music_cache["songs"], surahs=music_cache["surahs"], disco=bool(pet_disco.disco.get("on")), palettes=list(pet_disco.PALETTES))


@dash.route("/luna/voice", methods=["POST"])
def voice_message():
    """A voice message recorded in the Luna app: played on Luna's speaker (Dany converts it)"""
    if not logged_in():
        return jsonify(login=True), 401
    import requests
    data = request.get_data()
    if len(data) < 2000:
        return jsonify(ok=False, msg="That was too short."), 400
    try:
        r = requests.post(MUSIC + "/voicemsg", data=data, timeout=60)
        j = r.json()
    except (requests.RequestException, ValueError) as e:
        print(f"[DASH ERROR] voice message {e!r}", flush=True)
        return jsonify(ok=False, msg="The speaker isn't answering.")
    if j.get("ok"):
        import pet_journal
        pet_journal.write(f"Alex sent a {j.get('seconds', '?')} second voice message from the app, you played it in the room")
        with lock:
            chats.append({"at": datetime.now().strftime("%H:%M"), "you": f"🎙 Voice message ({j.get('seconds', '?')} s)", "luna": "Playing it in your room now."})
    return jsonify(ok=bool(j.get("ok")), msg="Playing it in your room now." if j.get("ok") else "Couldn't play it.")


@dash.route("/luna/chat", methods=["POST"])
def chat():
    if not logged_in():
        return jsonify(login=True), 401
    body = request.get_json(silent=True) or {}
    text = str(body.get("text", "")).strip()[:300]
    if not text:
        return jsonify(reply="")
    if body.get("announce"):
        pet_skills.add_item("news", time.time(), text)
        reply = "Okay, I'm saying that in your room now."
    else:
        try:
            reply = chat_fn(texting(text)) or "Hmm, I've got nothing for that."
        except Exception as e:
            print(f"[DASH ERROR] {e!r}", flush=True)
            reply = "Something went wrong on my side, try again."
        if body.get("speak") and reply:
            pet_skills.add_item("news", time.time(), reply)
    with lock:
        chats.append({"at": datetime.now().strftime("%H:%M"), "you": ("📢 " if body.get("announce") else "") + text, "luna": reply})
        del chats[:-60]
    return jsonify(reply=reply)


ICONS = os.path.expanduser("~/luna_icons")


@dash.route("/luna/manifest.json")
def manifest():
    """Makes the page installable as the "Luna" app (Chrome: Add to Home screen)"""
    return jsonify(id="/luna", name="Luna", short_name="Luna", start_url="/luna/", scope="/luna/", display="standalone",
                   background_color="#101010", theme_color="#101010", description="Alex's desk assistant",
                   icons=[{"src": "/luna/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
                          {"src": "/luna/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"}])


@dash.route("/luna/<name>.png")
def icon(name):
    from flask import send_from_directory
    if name not in ("icon-192", "icon-512", "apple-180"):
        return "", 404
    return send_from_directory(ICONS, name + ".png", max_age=86400)


@dash.route("/luna/sw.js")
def worker():
    """Needed for an installed app; it keeps nothing, every request goes to Luna live"""
    r = make_response("self.addEventListener('install',e=>self.skipWaiting());self.addEventListener('activate',e=>self.clients.claim());self.addEventListener('fetch',e=>{e.respondWith(fetch(e.request).catch(()=>new Response('<h1 style=font-family:sans-serif>Luna is not reachable. Are you on the home WiFi?</h1>',{headers:{'Content-Type':'text/html'}})))});")
    r.headers["Content-Type"] = "application/javascript"
    r.headers["Service-Worker-Allowed"] = "/luna"
    return r


@dash.route("/luna")
@dash.route("/luna/")
def page():
    """?s=app|notebook|gadget|hud picks the look; the choice is kept in a cookie"""
    style = request.args.get("s") or request.cookies.get("lunastyle") or "gadget"
    r = make_response(render_page(style))
    if request.args.get("s") in STYLES:
        r.set_cookie("lunastyle", request.args["s"], max_age=365 * 86400, samesite="Lax")
    return r



# ---- the four looks Alex can pick from (2026-12-15) ----
STYLES = {}

# 1. Phone app: plain, like a real settings/home app
STYLES["app"] = ("", r"""
:root{--bg:#f2f2f7;--box:#fff;--ink:#1c1c1e;--soft:#6e6e73;--line:#e5e5ea;--on:#ffcc00;--onink:#3a2f00;--alert:#ff3b30;--btn:#007aff}
@media(prefers-color-scheme:dark){:root{--bg:#000;--box:#1c1c1e;--ink:#f2f2f7;--soft:#8e8e93;--line:#2c2c2e;--onink:#3a2f00}}
body{background:var(--bg);color:var(--ink);font:16px/1.4 -apple-system,BlinkMacSystemFont,"SF Pro Text",Roboto,"Segoe UI",sans-serif}
main{max-width:640px;margin:0 auto;padding:0 16px 40px}
.top{padding:28px 4px 8px}.top h1{font-size:30px;font-weight:700;margin:0}.top p{color:var(--soft);margin:4px 0 10px}
h2{font-size:20px;font-weight:700;margin:26px 4px 8px}
.box{margin:0}.box>ul,.box>div:not(.tiles):not(.week),.chatbox>#log,#lists{background:var(--box);border-radius:12px}
#log{padding:12px;max-height:300px;overflow:auto;display:flex;flex-direction:column;gap:8px}
.you,.her{max-width:80%;padding:8px 12px;border-radius:18px;white-space:pre-wrap}.you{align-self:flex-end;background:var(--btn);color:#fff}.her{align-self:flex-start;background:var(--line)}
.row{display:flex;gap:8px;margin-top:10px}.row input{flex:1;min-width:0;border:0;background:var(--box);color:var(--ink);border-radius:20px;padding:11px 16px;font-size:16px}
.row button,.go{border:0;background:var(--btn);color:#fff;border-radius:20px;padding:0 18px;font-weight:600;font-size:16px}
.opts{display:flex;flex-direction:column;gap:6px;margin:10px 4px;color:var(--soft);font-size:14px}
.quick{display:flex;gap:8px;overflow-x:auto;padding:4px 0}.quick button{flex:none;border:0;background:var(--box);color:var(--btn);border-radius:16px;padding:8px 14px;font-size:15px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px}
.tile{border:0;text-align:left;background:var(--box);color:var(--ink);border-radius:16px;padding:14px;min-height:78px;font-size:16px}
.tile .n{display:block;font-weight:600}.tile .s{display:block;color:var(--soft);font-size:14px;margin-top:4px}
.tile.on{background:var(--on);color:var(--onink)}.tile.on .s{color:var(--onink)}
.badge{display:inline-block;font-size:13px;padding:4px 10px;border-radius:12px;background:var(--box);color:var(--soft);margin:0 6px 6px 0}.badge.alert{background:var(--alert);color:#fff}.badge.good{background:var(--on);color:var(--onink)}
.sum{color:var(--soft);margin:0 4px 8px}.sum b{color:var(--ink)}
.week{display:flex;gap:6px;align-items:flex-end;height:110px;background:var(--box);border-radius:12px;padding:12px}
.d{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%}.d i{width:100%;max-width:26px;border-radius:6px;background:var(--btn);height:calc(var(--v)*75%);min-height:3px}.d span{font-size:12px;color:var(--soft);margin-top:4px}
ul{list-style:none;margin:0;padding:0 14px}li{padding:11px 0;border-bottom:1px solid var(--line)}li:last-child{border:0}
.when{display:block;color:var(--soft);font-size:13px}.empty{color:var(--soft)}#lists{padding:6px 14px}
.styles,.out{text-align:center;color:var(--soft);font-size:14px;margin-top:28px}.styles a{color:var(--btn);margin:0 6px}
.out button{border:0;background:none;color:var(--alert);font-size:15px}
#login{max-width:320px;margin:20vh auto;padding:0 16px;text-align:center}#login h1{font-size:30px}#why{color:var(--alert)}
""")

# 2. Notebook: a school notebook page
STYLES["notebook"] = ("https://fonts.googleapis.com/css2?family=Kalam:wght@400;700&family=Patrick+Hand&display=swap", r"""
:root{--paper:#fdfbf4;--ruled:#c9dcef;--margin:#e88a8a;--ink:#23324d;--pencil:#6b6b6b;--hl:#fff176;--sticky:#ffe680;--red:#c0392b}
body{background:#e9e4d6;color:var(--ink);font:19px/1.6 "Patrick Hand",Comic Sans MS,cursive}
main{max-width:720px;margin:18px auto;padding:34px 22px 40px 70px;background:var(--paper);
 background-image:linear-gradient(90deg,transparent 52px,var(--margin) 52px,var(--margin) 54px,transparent 54px),repeating-linear-gradient(var(--paper) 0 29px,var(--ruled) 29px 30px);
 box-shadow:0 1px 0 #d8d2c0,0 8px 24px rgba(60,50,20,.18);border-radius:3px;min-height:100vh}
@media(max-width:600px){main{margin:0;padding-left:64px;padding-right:14px}}
h1,h2{font-family:Kalam,cursive;font-weight:700;margin:0}
.top h1{font-size:38px;line-height:1.1}.top p{color:var(--pencil);margin:4px 0 8px}
h2{font-size:27px;margin:30px 0 4px;display:inline-block;background:linear-gradient(transparent 60%,var(--hl) 60%)}
#log{max-height:330px;overflow:auto;display:flex;flex-direction:column;gap:2px}
.you,.her{white-space:pre-wrap}.you::before{content:"Me: ";color:var(--red);font-weight:700}.her::before{content:"Luna: ";color:#2e7d5b;font-weight:700}
.row{display:flex;gap:10px;margin-top:8px}.row input{flex:1;min-width:0;border:0;border-bottom:2px dashed var(--pencil);background:transparent;font:inherit;color:var(--ink);padding:2px 4px}
.row button,.go{font:inherit;font-family:Kalam,cursive;font-weight:700;border:2px solid var(--ink);background:transparent;color:var(--ink);border-radius:255px 15px 225px 15px/15px 225px 15px 255px;padding:2px 16px}
.opts{display:flex;flex-direction:column;color:var(--pencil);font-size:17px;margin-top:6px}
.quick{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:6px}.quick button{font:inherit;border:0;background:none;color:#1f5fbf;text-decoration:underline wavy #9bb7e6;padding:0}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:0 18px}
.tile{font:inherit;border:0;background:none;text-align:left;color:var(--ink);padding:0;line-height:30px}
.tile::before{content:"\2610  ";font-size:22px}.tile.on::before{content:"\2611  ";color:#2e7d5b}.tile .s{color:var(--pencil);margin-left:6px}.tile .s::before{content:"("}.tile .s::after{content:")"}
.badge{display:inline-block;color:var(--red);font-family:Kalam,cursive;border:2px solid var(--red);border-radius:50%;padding:0 10px;margin-right:8px;transform:rotate(-4deg)}.badge.good{color:#2e7d5b;border-color:#2e7d5b}
.sum{margin:0}.week{display:flex;gap:10px;align-items:flex-end;height:120px;margin-top:6px}
.d{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%}
.d i{width:70%;height:calc(var(--v)*80%);min-height:2px;border:2px solid var(--ink);border-bottom:0;background:repeating-linear-gradient(45deg,transparent 0 4px,rgba(35,50,77,.55) 4px 6px)}.d span{font-size:16px}
ul{list-style:none;margin:0;padding:0}li{line-height:30px}li::before{content:"- ";color:var(--pencil)}
.notes ul{display:flex;flex-wrap:wrap;gap:14px;padding-top:6px}.notes li{background:var(--sticky);width:150px;min-height:110px;padding:10px 12px;line-height:1.35;box-shadow:2px 3px 6px rgba(0,0,0,.18);transform:rotate(-2deg)}.notes li:nth-child(even){transform:rotate(2deg);background:#c8f0c8}.notes li::before{content:none}
.when{color:var(--pencil);font-size:15px;margin-right:6px}.empty{color:var(--pencil)}
.styles,.out{color:var(--pencil);margin-top:30px}.styles a{color:#1f5fbf;margin-right:10px}.out button{font:inherit;border:0;background:none;color:var(--red);text-decoration:underline}
#login{max-width:420px;margin:12vh auto;padding:34px 22px 34px 70px;background:var(--paper);background-image:linear-gradient(90deg,transparent 52px,var(--margin) 52px,var(--margin) 54px,transparent 54px),repeating-linear-gradient(var(--paper) 0 29px,var(--ruled) 29px 30px)}#login h1{font-size:40px}#why{color:var(--red)}
""")

# 3. Gadget screen: a small device display, dot-matrix type
STYLES["gadget"] = ("https://fonts.googleapis.com/css2?family=Doto:wght@700;900&family=Instrument+Sans:wght@400;600&display=swap", r"""
:root{--bg:#101010;--panel:#1a1a1a;--ink:#efefe9;--soft:#8c8c84;--line:#333331;--red:var(--accent,#ff3b2f);color-scheme:dark;accent-color:var(--red)}
body{background:var(--bg);color:var(--ink);font:15px/1.45 "Instrument Sans",system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:22px 14px 40px}
.top{border:2px solid var(--ink);border-radius:28px;background:var(--panel);padding:20px 22px;position:relative}
.top::after{content:"";position:absolute;top:18px;right:20px;width:12px;height:12px;border-radius:50%;background:var(--red);animation:blink 2s steps(1) infinite}
@keyframes blink{50%{opacity:0}}
.top h1{font-family:Doto,monospace;font-weight:900;font-size:40px;line-height:1;letter-spacing:1px;margin:0}
.top p{color:var(--soft);margin:10px 0 6px}
h2{font-family:Doto,monospace;font-weight:900;font-size:22px;margin:30px 4px 10px;letter-spacing:.5px}
#log{max-height:280px;overflow:auto;display:flex;flex-direction:column;gap:10px;padding:14px;background:var(--panel);border:2px solid var(--ink);border-radius:22px}
.you{align-self:flex-end;max-width:82%;background:var(--ink);color:var(--panel);padding:8px 13px;border-radius:16px;white-space:pre-wrap}
.her{align-self:flex-start;max-width:82%;border:1.5px solid var(--ink);padding:8px 13px;border-radius:16px;white-space:pre-wrap}
.row{display:flex;gap:8px;margin-top:10px}.row input{flex:1;min-width:0;border:2px solid var(--ink);background:var(--panel);border-radius:999px;padding:11px 16px;font:inherit}
.row button,.go{border:0;background:var(--red);color:#fff;border-radius:999px;padding:0 20px;font-weight:600;font-size:15px}
.opts{display:flex;flex-direction:column;gap:4px;color:var(--soft);font-size:13px;margin:10px 6px}
.quick{display:flex;gap:8px;overflow-x:auto;padding:2px 0}.quick button{flex:none;border:1.5px solid var(--line);background:var(--panel);color:var(--ink);border-radius:999px;padding:7px 13px;font:inherit;font-size:14px}.quick button:active{border-color:var(--red)}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(120px,1fr));gap:10px}
.tile{border:2px solid var(--ink);background:var(--panel);border-radius:22px;padding:14px;text-align:left;font:inherit;color:var(--ink);position:relative;min-height:84px}
.tile .n{display:block;font-weight:600}.tile .s{display:block;font-family:Doto,monospace;font-weight:900;font-size:24px;margin-top:6px;text-transform:uppercase}
.tile.on{background:var(--ink);color:var(--panel)}.tile.on::after{content:"";position:absolute;top:12px;right:12px;width:9px;height:9px;border-radius:50%;background:var(--red)}
.badge{display:inline-block;font-size:12px;padding:3px 10px;border:1.5px solid var(--ink);border-radius:999px;margin:0 6px 4px 0}.badge.alert{background:var(--red);border-color:var(--red);color:#fff}
.sum{margin:0 4px 10px;color:var(--soft)}.sum b{font-family:Doto,monospace;font-weight:900;font-size:26px;color:var(--ink)}
.week{display:flex;gap:6px;justify-content:space-between;background:var(--panel);border:2px solid var(--ink);border-radius:22px;padding:14px}
.d{display:flex;flex-direction:column;align-items:center;gap:3px;flex:1}
.d i{width:14px;height:72px;background:radial-gradient(circle,var(--ink) 2.4px,transparent 2.6px) 0 0/7px 7px;-webkit-mask:linear-gradient(to top,#000 calc(var(--v)*100%),rgba(0,0,0,.12) 0);mask:linear-gradient(to top,#000 calc(var(--v)*100%),rgba(0,0,0,.12) 0)}
.d span{font-size:11px;color:var(--soft)}
ul{list-style:none;margin:0;padding:0}li{padding:10px 4px;border-bottom:1.5px dashed var(--line)}
.when{display:block;color:var(--soft);font-size:12px}.empty{color:var(--soft)}
.styles,.out{text-align:center;color:var(--soft);margin-top:26px;font-size:14px}.styles a{color:var(--ink);margin:0 6px}.out button{border:0;background:none;color:var(--red);font:inherit}
.search{width:100%;margin:4px 0 6px;border:2px solid var(--line);background:var(--panel);color:var(--ink);border-radius:999px;padding:10px 16px;font:inherit}
.abg{font-family:Doto,monospace;font-weight:900;font-size:16px;margin:22px 4px 6px;color:var(--soft)}
.ab{display:flex;gap:14px;align-items:center;justify-content:space-between;padding:12px 14px;background:var(--panel);border:2px solid var(--line);border-radius:20px;margin-bottom:8px}
.ab b{font-weight:600}.ab p{margin:3px 0 0;color:var(--soft);font-size:13px;line-height:1.35;display:none}.ab.open p{display:block}.ab .info{color:var(--soft);font-size:12px;margin-left:6px}.ab>div{cursor:pointer;flex:1}
.sw{flex:none;width:52px;height:30px;border-radius:999px;border:2px solid var(--line);background:var(--bg);position:relative}
.sw::after{content:"";position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:var(--soft);transition:left .15s}
.sw.on{background:var(--red);border-color:var(--red)}.sw.on::after{left:25px;background:#fff}
.np{padding:16px;border:2px solid var(--ink);border-radius:22px;background:var(--panel)}.np-l{display:block;color:var(--soft);font-size:12px;margin-bottom:4px}.np b{font-family:Doto,monospace;font-weight:900;font-size:20px;line-height:1.15;display:block}
.mctl{display:grid;grid-template-columns:52px 1fr 1fr 52px;gap:8px;margin-top:10px}.mctl button{border:2px solid var(--line);background:var(--panel);color:var(--ink);border-radius:18px;min-height:48px;font:inherit;font-size:15px}.mctl button:first-child,.mctl button:last-child{font-size:18px}
.vol{display:flex;align-items:center;gap:10px;margin:14px 4px 0;color:var(--soft);font-size:14px}.vol input{flex:1;accent-color:var(--red)}.vol span{width:42px;text-align:right;color:var(--ink)}
.seg{display:flex;gap:6px;background:var(--panel);border:2px solid var(--line);border-radius:999px;padding:4px;margin-bottom:8px}.seg button{flex:1;border:0;background:none;color:var(--soft);border-radius:999px;padding:8px;font:inherit}.seg button.on{background:var(--ink);color:var(--bg)}
.mlist li{padding:0;border:0}.mlist button{width:100%;display:flex;justify-content:space-between;gap:10px;text-align:left;background:var(--panel);border:2px solid var(--line);color:var(--ink);border-radius:16px;padding:12px 14px;margin-bottom:6px;font:inherit}.mlist button span{color:var(--soft);font-size:13px;flex:none}
.disco{margin-top:10px}.disco>button{width:100%;min-height:46px;border-radius:18px;border:2px solid var(--line);background:var(--panel);color:var(--ink);font:inherit;font-weight:600}.disco>button.on{background:var(--red);border-color:var(--red);color:#fff}
.pal{display:flex;gap:6px;overflow-x:auto;margin-top:8px;scrollbar-width:none}.pal button{flex:none;border:1.5px solid var(--line);background:none;color:var(--soft);border-radius:999px;padding:6px 12px;font:inherit;font-size:13px;text-transform:capitalize}
.tests .tt{font-family:Doto,monospace;font-weight:900;color:var(--red);margin-left:6px}.tests .tm{display:block;color:var(--soft);font-size:13px}
.vm{width:100%;margin-top:10px;min-height:52px;border-radius:20px;border:2px solid var(--line);background:var(--panel);color:var(--ink);font:inherit;font-weight:600;user-select:none;-webkit-user-select:none;touch-action:none}.vm.on{background:var(--red);border-color:var(--red);color:#fff}
.tab[data-tab=chat] #log{max-height:calc(100vh - 330px);min-height:260px}
#login{max-width:340px;margin:18vh auto;padding:28px;border:2px solid var(--ink);border-radius:28px;background:var(--panel);text-align:center}#login h1{font-family:Doto,monospace;font-weight:900;font-size:44px;margin:0}#why{color:var(--red)}
""")

# 4. Game HUD: chunky, stats and bars
STYLES["hud"] = ("https://fonts.googleapis.com/css2?family=Chakra+Petch:wght@500;700&display=swap", r"""
:root{--bg:#0a0f1e;--panel:#101a33;--ink:#e6f0ff;--soft:#7f93bd;--cy:#28e1ff;--am:#ffc433;--hp:#ff4d6d;--line:#22345f}
body{background:var(--bg);color:var(--ink);font:16px/1.45 "Chakra Petch",system-ui,sans-serif;background-image:linear-gradient(rgba(40,225,255,.05) 1px,transparent 1px),linear-gradient(90deg,rgba(40,225,255,.05) 1px,transparent 1px);background-size:28px 28px}
main{max-width:760px;margin:0 auto;padding:18px 14px 40px;display:grid;gap:14px;grid-template-columns:1fr}
@media(min-width:720px){main{grid-template-columns:1fr 1fr}.top,.chatbox,.wide{grid-column:1/-1}}
.box,.top{background:var(--panel);border:1px solid var(--line);padding:14px;clip-path:polygon(0 0,calc(100% - 16px) 0,100% 16px,100% 100%,16px 100%,0 calc(100% - 16px))}
.top{border-left:4px solid var(--cy)}.top h1{font-size:30px;font-weight:700;margin:0;color:var(--cy)}.top p{color:var(--soft);margin:6px 0}
h2{font-size:17px;font-weight:700;margin:0 0 10px;color:var(--am)}h2::before{content:"\25B8 ";color:var(--cy)}
#log{max-height:280px;overflow:auto;display:flex;flex-direction:column;gap:8px}
.you,.her{padding:8px 12px;white-space:pre-wrap;max-width:85%}.you{align-self:flex-end;background:rgba(40,225,255,.12);border-right:3px solid var(--cy)}.her{align-self:flex-start;background:rgba(255,196,51,.08);border-left:3px solid var(--am)}
.row{display:flex;gap:8px;margin-top:10px}.row input{flex:1;min-width:0;background:#070b16;border:1px solid var(--line);color:var(--ink);padding:11px 12px;font:inherit}
.row button,.go{background:var(--cy);color:#04121a;border:0;padding:0 18px;font:inherit;font-weight:700;clip-path:polygon(0 0,100% 0,100% 70%,85% 100%,0 100%)}
.opts{display:flex;flex-direction:column;gap:4px;color:var(--soft);font-size:14px;margin-top:8px}
.quick{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}.quick button{background:transparent;border:1px solid var(--line);color:var(--ink);padding:6px 10px;font:inherit;font-size:14px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:8px}
.tile{background:#070b16;border:1px solid var(--line);color:var(--ink);padding:10px;text-align:left;font:inherit}
.tile .n{display:block;font-weight:700}.tile .s{display:block;font-size:13px;color:var(--soft)}.tile.on{border-color:var(--am);box-shadow:inset 0 0 0 1px var(--am),0 0 14px rgba(255,196,51,.25)}.tile.on .s{color:var(--am)}
.badge{display:inline-block;font-size:13px;padding:2px 8px;border:1px solid var(--cy);color:var(--cy);margin:0 6px 6px 0}.badge.alert{border-color:var(--hp);color:var(--hp)}.badge.good{border-color:var(--am);color:var(--am)}
.sum{color:var(--soft);margin:0 0 8px}.sum b{color:var(--am);font-size:22px}
.week{display:flex;flex-direction:column;gap:5px}.d{display:flex;align-items:center;gap:8px}.d span{order:-1;width:34px;font-size:13px;color:var(--soft)}
.d i{flex:1;height:12px;background:linear-gradient(90deg,var(--cy) calc(var(--v)*100%),#070b16 0);border:1px solid var(--line)}
ul{list-style:none;margin:0;padding:0}li{padding:8px 0;border-bottom:1px solid var(--line)}li:last-child{border:0}
.when{color:var(--cy);font-size:13px;margin-right:8px}.empty{color:var(--soft)}
.styles,.out{grid-column:1/-1;text-align:center;color:var(--soft);font-size:14px}.styles a{color:var(--cy);margin:0 6px}.out button{background:none;border:0;color:var(--hp);font:inherit}
#login{max-width:360px;margin:18vh auto;padding:24px;background:var(--panel);border:1px solid var(--line);text-align:center}#login h1{color:var(--cy);margin:0}#why{color:var(--hp)}
""")

NAMES = {"app": "Phone app", "notebook": "Notebook", "gadget": "Gadget", "hud": "Game HUD"}

BODY = r"""
<div id="login" hidden><h1>Luna</h1><p>Type your room code.</p>
<form class="row" onsubmit="return login(event)"><input id="code" type="password" inputmode="numeric" autocomplete="off" placeholder="Room code" aria-label="Room code"><button class="go">Open</button></form><p id="why"></p></div>
<main id="app" hidden>
<div class="tab" data-tab="home">
<header class="top"><h1 id="hello">Hi Alex</h1><p id="status"></p><div id="badges"></div></header>
<section class="box"><h2>Quick</h2><div id="quick" class="quick grid"></div></section>
<section class="box wide"><h2>Room</h2><div id="room" class="tiles"></div></section>
<section class="box"><h2>Coming up</h2><ul id="items"></ul></section>
</div>
<div class="tab" data-tab="chat" hidden>
<section class="box chatbox"><h2>Chat with Luna</h2><div id="log" aria-live="polite"></div>
<form class="row" onsubmit="return send(event)"><input id="msg" type="text" autocomplete="off" placeholder="Message Luna" aria-label="Message Luna"><button>Send</button></form>
<button type="button" id="vm" class="vm" hidden>🎙 Hold to send a voice message to your room</button>
<div class="opts"><label><input type="checkbox" id="speak"> Say her answer in my room</label><label><input type="checkbox" id="announce"> Announce my message in my room</label></div></section>
</div>
<div class="tab" data-tab="study" hidden>
<section class="box"><h2>Study</h2><p class="sum"><b id="today">0</b> min today, <b id="week">0</b> min this week</p><div id="study" class="week"></div></section>
<section class="box"><h2>Upcoming tests</h2><ul id="tests" class="tests"></ul></section>
<section class="box"><h2>Start</h2><div class="quick grid" id="studyquick"></div></section>
</div>
<div class="tab" data-tab="music" hidden>
<section class="box"><div class="np"><span class="np-l">Now playing</span><b id="m_now">Nothing playing</b></div>
<div class="mctl"><button data-m="stop" aria-label="Stop">&#9632;</button><button data-m="playlist">Play my playlist</button><button data-m="shuffle">Shuffle</button><button data-m="next" aria-label="Next">&#9197;</button></div>
<div class="disco"><button id="m_disco">Disco mode</button><div id="m_pal" class="pal"></div></div>
<label class="vol">Volume <input type="range" id="m_vol" min="0" max="100" step="5"><span id="m_volv"></span></label></section>
<section class="box"><div class="seg" id="m_seg"><button data-s="songs" class="on">Songs</button><button data-s="quran">Quran</button><button data-s="sounds">Sounds</button></div>
<input id="m_q" class="search" type="search" placeholder="Search your playlist" aria-label="Search"><ul id="m_list" class="mlist"></ul></section>
</div>
<div class="tab" data-tab="abilities" hidden>
<section class="box"><h2>Abilities</h2><p class="sum" id="abcount"></p><input id="absearch" class="search" type="search" placeholder="Search abilities" aria-label="Search abilities"><div id="ablist"></div></section>
</div>
<div class="tab" data-tab="more" hidden>
<section class="box notes wide"><h2>Notes</h2><ul id="notes"></ul></section>
<section class="box"><h2>Lists</h2><div id="lists"></div></section>
<section class="box"><h2>Automations</h2><ul id="autos"></ul></section>
<section class="box"><h2>Sent to your phone</h2><ul id="pushes"></ul></section>
<section class="box"><h2>Logbook</h2><ul id="events"></ul></section>
<section class="box wide themes"><h2>Colour</h2><div id="dots" class="dots"></div>
<label class="lunatoo"><input type="checkbox" id="lunatoo"> Give Luna's own light the same colour</label></section>
<section class="box" id="appset" hidden><h2>App settings</h2>
<div class="ab"><div><b>Notifications</b><p style="display:block">Luna's alerts on this phone, instantly, on home WiFi.</p></div><button class="sw" id="s_notif" role="switch"></button></div>
<div class="ab"><div><b>Keep screen on</b><p style="display:block">While the app is open.</p></div><button class="sw" id="s_awake" role="switch"></button></div>
<div class="ab"><div><b>Start on</b><p style="display:block">The tab the app opens with.</p></div><select id="s_start" class="search" style="width:auto;margin:0"><option value="">Last used</option><option value="home">Home</option><option value="chat">Chat</option><option value="study">Study</option><option value="music">Music</option><option value="abilities">Abilities</option></select></div>
<div class="quick grid"><button type="button" id="s_quiet">Hide the "Luna running" notice</button><button type="button" id="s_update">Check for updates</button></div>
<p class="sum" id="s_ver"></p></section>
<nav class="styles" id="styles"></nav>
<div class="out"><button onclick="logout()">Log this phone out</button></div>
</div>
<nav class="tabbar" id="tabbar" aria-label="Sections">
<button data-go="home" class="on"><i>&#9679;</i><span>Home</span></button>
<button data-go="chat"><i>&#9670;</i><span>Chat</span></button>
<button data-go="music"><i>&#9835;</i><span>Music</span></button>
<button data-go="study"><i>&#9632;</i><span>Study</span></button>

<button data-go="abilities"><i>&#10022;</i><span>Abilities</span></button>
<button data-go="more"><i>&#8942;</i><span>More</span></button>
</nav>
</main>
"""

JS = r"""
const $=id=>document.getElementById(id);
const esc=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const QUICK=["Cozy mode","Bright mode","Good night","Turn off all the lights","What's the weather?","Give me a report"];
const SQUICK=["Focus mode","What is my test tomorrow?","Study for 1 hour","Stop studying","How much did I study today?","When are the pre-boards?"];
const qb=a=>a.map(q=>'<button type="button" data-q="'+esc(q)+'">'+esc(q)+'</button>').join("");
$("quick").innerHTML=qb(QUICK);$("studyquick").innerHTML=qb(SQUICK);
document.querySelectorAll(".quick").forEach(el=>el.onclick=e=>{const q=e.target.closest("button");if(q&&q.dataset.q){go("chat");$("msg").value=q.dataset.q;send()}});
function go(t){document.querySelectorAll(".tab").forEach(el=>el.hidden=el.dataset.tab!=t);document.querySelectorAll("#tabbar button").forEach(b=>b.classList.toggle("on",b.dataset.go==t));
 try{localStorage.setItem("lunaTab",t)}catch(e){}window.scrollTo(0,0);if(t=="chat"){$("log").scrollTop=1e9}}
$("tabbar").onclick=e=>{const b=e.target.closest("button");if(b){go(b.dataset.go);if(b.dataset.go=="abilities")abilities();if(b.dataset.go=="music")musicLoad()}};
let MU={songs:[],surahs:[]},mseg="songs",volTouch=0;
const SOUNDS=[["rain","Rain"],["ocean","Ocean"],["wind","Wind"],["stream","Stream"],["fire","Fire"],["birds","Birds"],["crickets","Crickets"],["white","White noise"],["brown","Brown noise"]];
async function musicLoad(){try{const r=await fetch("/luna/music");if(!r.ok)return;const j=await r.json();MU=j;const n=j.now||{};
 $("m_now").textContent=(n.msg||"Nothing playing").replace(/^Playing: /,"");if(Date.now()-volTouch>4000&&n.volume!=null){const p=Math.round(n.volume*100/21);$("m_vol").value=p;$("m_volv").textContent=p+"%"}drawMusic()}catch(e){}}
function drawDisco(){$("m_disco").classList.toggle("on",!!MU.disco);$("m_disco").textContent=MU.disco?"Stop disco":"Disco mode";
 $("m_pal").innerHTML=(MU.palettes||[]).map(p=>'<button data-pal="'+esc(p)+'">'+esc(p)+'</button>').join("")}
function drawMusic(){drawDisco();const q=$("m_q").value.toLowerCase();let h="";
 if(mseg=="songs")h=MU.songs.filter(s=>!q||s.title.toLowerCase().includes(q)).map(s=>'<li><button data-song="'+esc(s.id)+'">'+esc(s.title.replace(/\s*[\(\[|].*$/,"")||s.title)+'<span>'+Math.floor(s.seconds/60)+':'+String(s.seconds%60).padStart(2,"0")+'</span></button></li>').join("");
 if(mseg=="quran")h='<li><button data-surah="kursi">Ayat al-Kursi</button></li>'+MU.surahs.map((t,i)=>[t,i+1]).filter(([t])=>!q||t.toLowerCase().includes(q)).map(([t,n])=>'<li><button data-surah="'+n+'">'+n+'. '+esc(t)+'</button></li>').join("");
 if(mseg=="sounds")h=SOUNDS.map(([k,t])=>'<li><button data-sound="'+k+'">'+t+'<span>30 min</span></button></li>').join("");
 $("m_list").innerHTML=h||'<li class="empty">Nothing found.</li>';$("m_q").hidden=mseg=="sounds"}
async function mpost(b){const r=await fetch("/luna/music",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)});const j=await r.json().catch(()=>({}));if(j.msg)$("m_now").textContent=j.msg.replace(/^Playing: /,"");setTimeout(musicLoad,2500)}
document.querySelector(".mctl").onclick=e=>{const b=e.target.closest("button");if(b)mpost({act:b.dataset.m})};
$("m_disco").onclick=()=>mpost({act:"disco",on:!MU.disco}).then(()=>{MU.disco=!MU.disco;drawDisco()});
$("m_pal").onclick=e=>{const b=e.target.closest("button");if(b)mpost({act:"disco",on:true,palette:b.dataset.pal}).then(()=>{MU.disco=true;drawDisco()})};
$("m_seg").onclick=e=>{const b=e.target.closest("button");if(!b)return;mseg=b.dataset.s;document.querySelectorAll("#m_seg button").forEach(x=>x.classList.toggle("on",x==b));$("m_q").value="";$("m_q").placeholder=mseg=="quran"?"Search surahs":"Search your playlist";drawMusic()};
$("m_q").oninput=drawMusic;
$("m_list").onclick=e=>{const b=e.target.closest("button");if(!b)return;if(b.dataset.song)mpost({act:"song",id:b.dataset.song});else if(b.dataset.surah)mpost({act:"surah",n:b.dataset.surah});else if(b.dataset.sound)mpost({act:"sound",kind:b.dataset.sound,minutes:30});$("m_now").textContent="Starting…"};
$("m_vol").oninput=()=>{volTouch=Date.now();$("m_volv").textContent=$("m_vol").value+"%"};$("m_vol").onchange=()=>{volTouch=Date.now();mpost({act:"volume",v:+$("m_vol").value})};
setInterval(()=>{if(!document.hidden&&!$("app").hidden&&document.querySelector(".tab[data-tab=music]")&&!document.querySelector(".tab[data-tab=music]").hidden)musicLoad()},5000);
if((localStorage.getItem("lunaTab")||"")=="music")musicLoad();
let AB=null;
async function abilities(){const r=await fetch("/luna/features");if(!r.ok)return;AB=await r.json();drawAb()}
function drawAb(){if(!AB)return;const q=$("absearch").value.toLowerCase();const on=AB.features.filter(f=>f.on).length;
 $("abcount").textContent=on+" of "+AB.features.length+" switched on";
 $("ablist").innerHTML=AB.groups.map(g=>{const fs=AB.features.filter(f=>f.group==g&&(!q||(f.title+" "+f.about).toLowerCase().includes(q)));
  return fs.length?'<h3 class="abg">'+esc(g)+'</h3>'+fs.map(f=>'<div class="ab"><div class="abt"><b>'+esc(f.title)+'</b><span class="info">ⓘ</span><p>'+esc(f.about)+'</p></div><button role="switch" aria-checked="'+f.on+'" aria-label="'+esc(f.title)+'" class="sw'+(f.on?" on":"")+'" data-n="'+esc(f.name)+'"></button></div>').join(""):""}).join("")||'<p class="empty">Nothing matches.</p>'}
$("absearch").oninput=drawAb;
$("ablist").onclick=async e=>{const t=e.target.closest(".abt");if(t){t.parentNode.classList.toggle("open");return}const b=e.target.closest(".sw");if(!b)return;const f=AB.features.find(x=>x.name==b.dataset.n);f.on=!f.on;drawAb();
 const r=await fetch("/luna/feature",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:f.name,on:f.on})});if(!r.ok){f.on=!f.on;drawAb()}};
if((localStorage.getItem("lunaTab")||"")=="abilities")abilities();
try{go(localStorage.getItem("lunaStart")||localStorage.getItem("lunaTab")||"home")}catch(e){go("home")}
if(window.LunaApp&&window.LunaApp.recStart){const vm=$("vm");vm.hidden=false;let down=false;
 const start=e=>{e.preventDefault();if(down)return;down=true;vm.classList.add("on");vm.textContent="Recording… let go to send";window.LunaApp.recStart()};
 const stop=e=>{e.preventDefault();if(!down)return;down=false;vm.classList.remove("on");vm.textContent="Sending…";window.LunaApp.recStop()};
 vm.addEventListener("touchstart",start);vm.addEventListener("touchend",stop);vm.addEventListener("mousedown",start);vm.addEventListener("mouseup",stop)}
window.voiceSent=(ok,msg)=>{$("vm").textContent=(ok?"✓ ":"✗ ")+(msg||"");setTimeout(()=>{$("vm").textContent="🎙 Hold to send a voice message to your room"},3500);chatLen=-1;load()};
if(window.LunaApp){const A=window.LunaApp;$("appset").hidden=false;
 const sw=(id,v)=>{$(id).classList.toggle("on",v);$(id).setAttribute("aria-checked",v)};
 sw("s_notif",A.notifications());sw("s_awake",A.keepAwake());$("s_ver").textContent="Luna app version "+A.version();
 try{$("s_start").value=localStorage.getItem("lunaStart")||""}catch(e){}
 $("s_start").onchange=()=>{try{localStorage.setItem("lunaStart",$("s_start").value)}catch(e){}};
 $("s_notif").onclick=()=>{const v=!A.notifications();A.setNotifications(v);sw("s_notif",v)};
 $("s_awake").onclick=()=>{const v=!A.keepAwake();A.setKeepAwake(v);sw("s_awake",v)};
 $("s_quiet").onclick=()=>A.quietSettings();$("s_update").onclick=()=>{$("s_ver").textContent=A.checkUpdate()}}
$("styles").innerHTML="Style: "+Object.entries(STYLE_NAMES).map(([k,v])=>k==STYLE?"<b>"+v+"</b>":'<a href="/luna?s='+k+'">'+v+'</a>').join(" ");
try{localStorage.setItem("lunaStyle",STYLE)}catch(e){}
function greet(){const h=new Date().getHours();return h<5?"Still up, Alex?":h<12?"Good morning, Alex":h<17?"Good afternoon, Alex":h<21?"Good evening, Alex":"Late night, Alex"}
let chatLen=-1,busy=false;
function statusLine(d){const on=d.room.filter(x=>x.state=="on"&&/^(Light|Bulb|Bed)/.test(x.name)).length,fan=(d.room.find(x=>x.name=="Fan")||{}).state=="on";
 if(d.locked)return"Your room is locked while you're away.";if(d.away)return"You're out. Your room is unlocked.";
 let s=(on?on+" light"+(on>1?"s":"")+" on":"All lights off")+(fan?", fan on.":".");if(d.study.today)s+=" Studied "+d.study.today+" min today.";
 if(d.items.length)s+=" Next: "+d.items[0].kind+" at "+d.items[0].at+".";return s}
async function load(){const r=await fetch("/luna/data");if(r.status==401){$("app").hidden=true;$("login").hidden=false;return}
 $("login").hidden=true;$("app").hidden=false;const d=await r.json();
 $("hello").textContent=greet();$("status").textContent=statusLine(d);
 const b=[];if(d.locked)b.push('<span class="badge alert">Locked</span>');else if(d.away)b.push('<span class="badge alert">Away</span>');if(d.studying)b.push('<span class="badge good">Studying</span>');if(d.disco)b.push('<span class="badge good">Disco</span>');$("badges").innerHTML=b.join("");
 $("room").innerHTML=d.room.map(x=>{const sensor=x.name.startsWith("Someone");const n=sensor?"Presence":x.name;const s=sensor?(x.state=="on"?"Someone here":"Nobody"):(x.state=="on"?"On":x.state=="off"?"Off":x.state);
  return sensor?'<div class="tile'+(x.state=="on"?" on":"")+'"><span class="n">'+esc(n)+'</span><span class="s">'+esc(s)+'</span></div>':'<button type="button" class="tile'+(x.state=="on"?" on":"")+'" data-name="'+esc(x.name.toLowerCase().replace("bed strip","the bed strip").replace("fan","the fan"))+'" data-on="'+(x.state=="on"?1:0)+'"><span class="n">'+esc(n)+'</span><span class="s">'+esc(s)+'</span></button>'}).join("");
 $("today").textContent=d.study.today;$("week").textContent=d.study.week;
 $("study").innerHTML=d.study.days.map(x=>'<div class="d" style="--v:'+Math.min(1,x.min/120).toFixed(2)+'" title="'+x.min+' min"><i></i><span>'+esc(x.day)+'</span></div>').join("");
 const li=(a,f,e)=>a.length?a.map(f).join(""):'<li class="empty">'+e+'</li>';
 $("tests").innerHTML=li(d.tests||[],t=>'<li><span class="when">'+esc(t.day)+'</span><b>'+esc(t.subject)+'</b> <span class="tt">'+esc(t.test)+'</span>'+(t.more?'<span class="tm">'+esc(t.more)+'</span>':'')+'</li>',"No tests coming up.");
 $("items").innerHTML=li(d.items,i=>'<li><span class="when">'+esc(i.at)+'</span>'+esc(i.kind[0].toUpperCase()+i.kind.slice(1))+(i.text?": "+esc(i.text):"")+'</li>',"Nothing planned.");
 $("notes").innerHTML=li(d.notes,n=>'<li><span class="when">'+esc(n.at)+'</span>'+esc(n.text)+'</li>',"No notes yet. Say: note, buy batteries.");
 const L=Object.entries(d.lists);$("lists").innerHTML=L.length?L.map(([k,v])=>'<p><b>'+esc(k)+'</b></p><ul>'+v.map(x=>'<li>'+esc(typeof x=="object"?x.text:x)+'</li>').join("")+'</ul>').join(""):'<p class="empty">No lists yet.</p>';
 $("autos").innerHTML=li([...d.autos.map(a=>a.text),...d.habits.map(h=>"Noticed: you "+h)],t=>'<li>'+esc(t)+'</li>',"None yet. Say: turn on light 2 every day at 7 PM.");
 $("pushes").innerHTML=li(d.pushes,p=>'<li><span class="when">'+esc(p.at)+'</span><b>'+esc(p.title)+'</b> '+esc(p.text)+'</li>',"Nothing sent since the last restart.");
 $("events").innerHTML=li(d.events.slice(0,15),e=>'<li><span class="when">'+esc(e.at)+'</span>'+esc(e.text)+'</li>',"Quiet so far.");
 if(d.chat.length!=chatLen&&!busy){chatLen=d.chat.length;$("log").innerHTML=d.chat.map(c=>'<div class="you">'+esc(c.you)+'</div><div class="her">'+esc(c.luna)+'</div>').join("")||'<div class="empty">Ask me anything, or tell me what to switch.</div>';$("log").scrollTop=1e9}}
async function send(e,text){e&&e.preventDefault();const t=(text||$("msg").value).trim();if(!t||busy)return false;busy=true;$("msg").value="";
 if($("log").querySelector(".empty"))$("log").innerHTML="";
 $("log").insertAdjacentHTML("beforeend",'<div class="you">'+esc(t)+'</div><div class="her" id="wait">…</div>');$("log").scrollTop=1e9;
 try{const r=await fetch("/luna/chat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text:t,speak:$("speak").checked,announce:$("announce").checked})});const j=await r.json();$("wait").textContent=j.reply||"…"}
 catch(x){$("wait").textContent="Can't reach Luna. Are you on the home WiFi?"}
 $("wait")&&$("wait").removeAttribute("id");$("announce").checked=false;busy=false;chatLen=-1;setTimeout(load,900);return false}
const ACC={red:"#ff3b2f",orange:"#ff8a1f",yellow:"#ffd60a",green:"#30d158",cyan:"#32d2f5",blue:"#3a7bff",purple:"#b26bff",pink:"#ff4fa3"};
let acc="red";try{acc=localStorage.getItem("lunaAccent")||"red"}catch(e){}
function paint(){document.documentElement.style.setProperty("--accent",ACC[acc]);$("dots").innerHTML=Object.entries(ACC).map(([k,v])=>'<button type="button" aria-label="'+k+'" data-c="'+k+'" class="'+(k==acc?"sel":"")+'" style="background:'+v+';color:'+v+'"></button>').join("")}
paint();try{$("lunatoo").checked=localStorage.getItem("lunaToo")=="1"}catch(e){}
$("lunatoo").onchange=()=>{try{localStorage.setItem("lunaToo",$("lunatoo").checked?"1":"0")}catch(e){}if($("lunatoo").checked)fetch("/luna/accent",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({color:acc,luna:true})})};
$("dots").onclick=e=>{const b=e.target.closest("button");if(!b)return;acc=b.dataset.c;try{localStorage.setItem("lunaAccent",acc)}catch(x){}paint();
 fetch("/luna/accent",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({color:acc,luna:$("lunatoo").checked})})};
$("room").onclick=async e=>{const t=e.target.closest("button.tile");if(!t)return;const on=t.dataset.on!="1";t.classList.toggle("on",on);t.dataset.on=on?"1":"0";
 const name=t.dataset.name.replace("the bed strip","bed strip").replace("the fan","fan");
 try{const r=await fetch("/luna/toggle",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({name:name,on:on})});const j=await r.json();
  if(!j.ok){t.classList.toggle("on",!on);t.dataset.on=on?"0":"1"}if(j.reply&&(!j.ok||name=="bulb 1")){$("status").textContent=j.reply}}catch(x){t.classList.toggle("on",!on)}
 setTimeout(load,2500)};
async function login(e){e.preventDefault();const r=await fetch("/luna/login",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({code:$("code").value})});const j=await r.json();$("code").value="";if(j.ok){$("why").textContent="";load()}else $("why").textContent=j.why;return false}
async function logout(){await fetch("/luna/logout",{method:"POST"});location.reload()}
load();setInterval(()=>{if(!document.hidden)load()},6000);
if("serviceWorker" in navigator)navigator.serviceWorker.register("/luna/sw.js",{scope:"/luna/"}).catch(()=>{});
"""

BASE_CSS = r"""main{padding-bottom:calc(150px + env(safe-area-inset-bottom))}
.tabbar{position:fixed;left:50%;transform:translateX(-50%);bottom:max(12px,env(safe-area-inset-bottom));width:min(540px,calc(100% - 24px));display:flex;justify-content:space-around;background:var(--panel,#1a1a1a);backdrop-filter:blur(10px);border:2px solid var(--line,#333);border-radius:26px;padding:8px 6px;z-index:5}
.tabbar button{flex:1;min-width:0;border:0;background:none;color:var(--soft);display:flex;flex-direction:column;align-items:center;gap:2px;font:inherit;font-size:12px;padding:4px 0;border-radius:16px}
.tabbar button i{font-style:normal;font-size:15px;line-height:1}.tabbar button.on{color:var(--ink);background:var(--bg)}.tabbar button.on i{color:var(--red)}
.quick.grid{display:grid;grid-template-columns:1fr 1fr;gap:8px;overflow:visible}.quick.grid button{white-space:normal;text-align:left;padding:12px 14px;border-radius:18px;min-height:48px}
.dots{display:flex;gap:9px;flex-wrap:wrap;margin:6px 4px}.dots button{width:30px;height:30px;border-radius:50%;border:2px solid transparent}.dots button.sel{border-color:currentColor;outline:2px solid var(--bg,#000);outline-offset:-5px}.lunatoo{display:block;margin:12px 4px 0;font-size:14px;opacity:.8}*{box-sizing:border-box}html,body{margin:0}button{cursor:pointer}input[type=checkbox]{margin-right:6px}
:focus-visible{outline:2px solid currentColor;outline-offset:2px}.scroll{max-height:320px;overflow:auto}#lists p{margin:6px 0 2px}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}"""


def render_page(style):
    import json
    style = style if style in STYLES else "gadget"
    font, css = STYLES[style]
    link = f'<link rel="stylesheet" href="{font}">' if font else ""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="theme-color" content="#101010"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<title>Luna</title><link rel="manifest" href="/luna/manifest.json"><link rel="icon" href="/luna/icon-192.png"><link rel="apple-touch-icon" href="/luna/apple-180.png">'
            '<meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="Luna">'
            f'{link}<style>{BASE_CSS}{css}</style></head><body>{BODY}'
            f'<script>const STYLE={json.dumps(style)},STYLE_NAMES={json.dumps(NAMES)};{JS}</script></body></html>')
