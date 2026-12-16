"""Luna's logbook: everything that happens in the room and everything her scripts do. Her AI reads it whenever a question is about
that, so nothing is hidden from it. Kept in ~/.luna_events.json on the Orange Pi (the last 400 things), never passwords or keys."""
import json
import os
import re
import threading
import time
from datetime import datetime

import requests

import pet_archive
import pet_guard
import pet_life
import pet_mind
import pet_skills

FILE = os.path.expanduser("~/.luna_events.json")
VOICES = {"lessac": "your first voice", "hfc_female": "Hannah", "amy": "Amy", "jenny_dioco": "Jenny", "kristin": "Kristin"}
ha_state = music_info = volume = features = None
events = []  # {"at", "text"}
seen = {}
pressed = []  # switches used by hand in the last 45 seconds
command = {"at": 0, "text": ""}  # the last thing Alex told Luna to do
lock = threading.RLock()
try:
    with open(FILE) as f_:
        events.extend(json.load(f_))
except (OSError, ValueError):
    pass

# Questions about what happened, and about how things are right now
PAST = re.compile(r"\b(who|when|why|what|how|did|has|have|was|were)\b.*\b(go(es)? (out|off|on|down|offline)|gone|lose|lost|broke|stop(ped)?|work(ing|ed)?|offline|disconnect(ed)?|power cut|turn(ed)?|switch(ed)?|chang(e|ed)|happen(ed|ing)?|went|go off|play(ed)?|rang|ring|did you (do|say)|you (do|did|said)|just (do|did|say|said)|came on|come on|last (song|thing|time)|while i was|earlier|today)\b", re.I)
NOW = re.compile(r"\b(status|report|everything|what'?s (on|going on|happening|up in)|what is (on|going on|happening|playing)|which (lights?|things)|(is|are) (the |my |any )?(\w+ )?(lights?|fan|bulbs?|strip|music|song|alarm|timer)s?( \w+)? (on|off|running|set|playing)|what are you (doing|controlling)|what do you control|what can you (do|control|see)|how('?s| is) (my|the) room|anything (on|playing|running)|what do you know)\b", re.I)
QUESTION = re.compile(r"^\W*(?:(?:hey|so|and|okay|ok|wait|luna|but|tell me|do you know|can you tell me)\W+)*(who|whose|when|why|what|what's|how|how's|which|did|has|have|is|are|was|were|give me|report|status|anything)\b", re.I)


def write(text, at=None):
    with lock:
        if events and events[-1]["text"] == text and time.time() - events[-1]["at"] < 20:
            return
        events.append({"at": at or time.time(), "text": text})
        pet_archive.add("event", text, at)
        del events[:-400]
        try:
            with open(FILE + ".tmp", "w") as f:
                json.dump(events, f)
            os.replace(FILE + ".tmp", FILE)
        except OSError as e:
            print(f"[JOURNAL ERROR] {e}", flush=True)


def told(message, reply, method):
    """Every command Alex gives. Plain chatting is in the conversation already."""
    if method in ("chat", "hands", "small_talk", "web", "fact", "noise", "timeout", "time_weather"):
        return
    if pet_life.SECRET.search(message):
        return
    said = message.strip(" .!?")[:60]
    if not pet_guard.away() or method != "guard":  # an answer to the guard is no command: switches touched right after it are touched by hand
        command.update(at=time.time(), text=said)
    write(f'{"Somebody" if pet_guard.away() and method == "guard" else "Alex"} told you "{said}" and you answered "{" ".join((reply or "").split())[:90]}"')


def things():
    r = pet_life.pet_routines
    return {**{e: f"light {n}" for n, e in r.LIGHT.items()}, pet_life.FAN: "the fan", r.MY_BULBS["1"]: "bulb 1", r.MY_BULBS["2"]: "bulb 2", r.STRIP: "the bed strip"}


def how(s):
    """The state of one thing in words"""
    a = s.get("attributes") or {}
    if s["state"] != "on":
        return {"off": "off", "unavailable": "offline or without power"}.get(s["state"], s["state"])
    if a.get("percentage") is not None:
        return f"on at {a['percentage']} percent"
    if a.get("brightness"):
        return f"on at {round(a['brightness'] / 2.55)} percent"
    return "on"


def check():
    """Notices every change, also the ones made by hand"""
    rising = (pet_skills.data.get("sunrise") or {}).get("at", 0) > time.time()
    try:
        g = ha_state("sensor.grid_voltage")
        power = "on" if float(g["state"]) > 90 else "out"
        if power != seen.get("grid"):
            at = datetime.fromisoformat(g["last_changed"]).timestamp()
            if seen.get("grid") or power == "out":
                write("the electricity of the house went out, so things without backup power went offline" if power == "out" else "the electricity of the house came back", at if power == "out" else None)
            seen["grid"] = power
    except (KeyError, ValueError, requests.RequestException):
        pass
    for e, name in things().items():
        try:
            new = how(ha_state(e))
        except Exception:
            continue
        old = seen.get(e)
        seen[e] = new
        put = pet_guard.reverting.get(e, (0, '', ''))
        mine = time.time() - put[0] < 12 and new.split()[0] == put[1]  # Luna put it back herself
        if old is None or old == new or (rising and name.startswith("bulb")):
            continue
        # a bulb that fades gives many small steps: only on, off and big changes matter
        if name.startswith("bulb") and old.startswith("on") and new.startswith("on") and events and name in events[-1]["text"] and time.time() - events[-1]["at"] < 60:
            continue
        why = f'by you, Luna, because Alex said "{command["text"]}"' if time.time() - command["at"] < 25 else "by you, Luna, for the sunrise alarm" if rising else "by a person, with the wall switch or an app"
        if mine:
            why = "by you, Luna, " + put[2]
        if pet_guard.away() and (new.startswith("on") or e in pet_life.keep_on) and not mine and not rising:  # Luna switches nothing on while Alex is away
            why = "by a person, with the wall switch or an app"
        if "offline" in new or "offline" in old:
            write(f"{name} {('lost its power in the power cut' if seen.get('grid') == 'out' else 'lost its power or WiFi') if 'offline' in new else 'came back online and is ' + new}")
            continue
        write(f"{name} was turned {new} {why}")
        if why.startswith("by a person") and (name.startswith("light") or name == "the fan"):  # bulbs and strip also follow Tuya's own routine
            pressed.append((time.time(), f"{name} {new}"))
            pet_guard.touched(e, name, old, new)
    pressed[:] = [p for p in pressed if time.time() - p[0] < 45]
    if len(pressed) >= 3 and not pet_guard.away() and pet_mind.whos_there([p[1] for p in pressed]):
        pressed.clear()
    try:
        song = music_info()
        if song != seen.get("song") and not song.startswith("Loading"):
            if seen.get("song") is not None:
                write("the speaker started p" + song[1:90] if song.startswith("Playing") else "the speaker stopped playing")
            seen["song"] = song
    except Exception:
        pass


def clock(at):
    t = datetime.fromtimestamp(at)
    day = (datetime.now().date() - t.date()).days
    return t.strftime("%I:%M %p").lstrip("0") + (" yesterday" if day == 1 else t.strftime(" on %A") if day > 1 else "")


def history(message, most=750):
    """The newest events, or the ones about what the question names"""
    low = message.lower()
    names = [n for n in ("light 1", "light 2", "light 3", "light 4", "bulb 1", "bulb 2", "light", "bulb", "fan", "strip", "alarm", "timer", "playing", "volume") if re.search(rf"\b{n}s?\b", low)]
    if re.search(r"\b(song|music|surah|played)\b", low):
        names.append("playing")
    span = pet_archive.when(message)
    if span and span[0] < time.time() - 86400 or span and not re.search(r"\b(today|tonight)\b", low):  # further back: from the big memory
        rows = pet_archive.search(" ".join(names), ["event"], 12, span)
        return "; ".join(f"{clock(at)}: {text}" for at, _, text in rows)[:most + 200]
    with lock:
        mine = [e for e in events if not names or any(n in e["text"].lower() for n in names) or "electricity" in e["text"]]
        since = [e for e in mine if time.time() - e["at"] < 86400]
    out, size = [], 0
    for e in reversed(since or mine[-3:]):
        line = f"{clock(e['at'])}: {e['text']}"
        if size + len(line) > most:
            break
        out.insert(0, line)
        size += len(line)
    return "; ".join(out)


def status():
    """Everything that is going on right now"""
    parts = ["the electricity is out, the house runs on battery"] if seen.get("grid") == "out" else []
    parts += [f"{name} {seen[e]}" for e, name in things().items() if e in seen]
    song = seen.get("song") or ""
    parts.append(song[:80] if song.startswith("Playing") else "nothing is playing")
    try:
        parts.append(f"volume {round(volume() / 21 * 100)} percent")
    except Exception:
        pass
    with pet_skills.lock:
        items = list(pet_skills.data["items"])
        lists = {n: len(x) for n, x in pet_skills.data["lists"].items() if x}
        notes = len(pet_skills.data.get("notes", []))
    for i in items[:5]:
        name = {"alarm": "wake-up alarm" if i["text"].startswith("gentle") else "alarm", "study": "study bell", "hello": "you planned to ask something", "do": "planned command"}.get(i["kind"], i["kind"])
        parts.append(f"{name} is set for {pet_skills.spoken_time(i['at'])}" + (f" ({i['text'][:40]})" if i["kind"] in ("reminder", "timer", "do") and i["text"] else ""))
    if not any(i["kind"] == "alarm" for i in items):
        parts.append("no alarm is set")
    parts += [f"{n} things on the {name} list" for name, n in lists.items()]
    if notes:
        parts.append(f"{notes} saved notes")
    try:
        parts.append("your voice is " + VOICES.get(requests.get("http://127.0.0.1:5007/voice", timeout=2).json()["voice"], "new"))
    except Exception:
        pass
    off = features() if features else []
    if off:
        parts.append("switched off in your panel: " + ", ".join(off))
    return "; ".join(parts)


# Questions about what was said before
CHAT = re.compile(r"\b(what|when) (did|have|had) (i|we|you) (\w+ )?(say|said|tell|told|ask|asked|talk|talked|discuss|discussed|mention|mentioned|chat)\b(?!.*\bto remember\b)|\bdid (i|we|you) (ever )?(tell|say|ask|mention|talk)\b|\bdo you remember (when|what|me|our|us|the time|talking)\b|\bour (last|first|old) (chat|talk|conversation)s?\b", re.I)


def asks(message):
    """Is this a question about what happened or what is going on at home? Then her AI answers it from the logbook."""
    if len(message.split()) <= 18 and CHAT.search(message):
        return True
    if len(message.split()) > 18 or not QUESTION.search(message):
        return False
    home = re.search(r"\b(lights?|bulbs?|fan|strip|room|you|song|music|surah|alarm|timer|here|happen(ed|ing)?|going on|on|playing|everything|report|status|while i was)\b", message, re.I)
    if re.search(r"\b(chapter|book|how (do|does|can) an?\b.*|physics|chemistry|biology|war|country|president|world|invented|you (think|feel|like|mean|know about (?!me|my)))\b", message, re.I):
        return False
    return bool(NOW.search(message) or (PAST.search(message) and home))


def facts(message):
    """The lines that matter for this question"""
    lines = []
    if CHAT.search(message):
        rows = pet_archive.search(message, ["chat", "fact", "diary"], 5, pet_archive.when(message))
        lines = []
        for at, kind, text in rows:
            m = re.match(r'you said "(.*)" and I said "(.*)"$', text)
            if m:  # only one side, so her AI can't mix up who said what
                text = f'I said "{m.group(2)[:200]}"' if re.search(r"\bdid you (say|tell|ask|mention|talk)\b|\byou (said|told|asked)\b", message, re.I) else f'you said "{m.group(1)[:200]}"'
            lines.append(f"on {datetime.fromtimestamp(at).strftime('%d %B').lstrip('0')} at {clock(at).split(' on ')[0].replace(' yesterday', '')}, {text}")
        return lines
    if PAST.search(message):
        log = history(message)
        lines += log.split("; ") if log else []
    if NOW.search(message) or not lines:
        now = status().split("; ")
        named = [w for w in ("light", "bulb", "fan", "strip", "alarm", "timer", "playing", "volume", "voice") if re.search(rf"\b{w}s?\b", message, re.I)]
        lines += ["right now: " + x for x in now if not named or any(n in x for n in named)] or ["right now: " + x for x in now]
    return lines


def wrong(reply, lines):
    """Does the answer contradict the facts? A small AI mixes things up, and a wrong word about an alarm is a real problem."""
    low, now = reply.lower(), status().lower()
    if re.search(r"\balarms?\b", low):
        is_set = "alarm is set" in now and "no alarm is set" not in now
        if is_set and re.search(r"\b(no|off|not|isn't|any)\b[^.]*\balarm|\balarm[^.]*\b(off|not|isn't|no)\b", low) or not is_set and re.search(r"\balarm (is|'s) set\b", low):
            return "alarm"
    for e, name in things().items():
        short = name.replace("the ", "")
        m = re.search(rf"\b{short}\b(?: is| are|'s)(?: currently| also| now| still| turned| switched)* (on|off)\b", low)
        if m and e in seen and seen[e].split()[0] in ("on", "off") and m.group(1) != seen[e].split()[0]:
            return name
    said = set(re.findall(r"\d{1,2}:\d{2}", low))
    if said - set(re.findall(r"\d{1,2}:\d{2}", " ".join(lines))):
        return "time"
    return None


def my_words(line):
    """A logbook line the way Luna would say it to Alex"""
    line = re.sub(r"^(.*? [AP]M(?: yesterday| on \w+)?): (.*)$", r"At \1, \2", line.replace("right now: ", ""))
    m = re.match(r"(.*?)((?:light|bulb) \d|the fan|the bed strip) was turned (.+?) by (you, Luna,|a person, with the wall switch or an app)\s*(.*)$", line)
    if m:
        who = "I turned" if m.group(4).startswith("you") else "someone turned"
        tail = " " + m.group(5) if m.group(5) else ""
        line = f"{m.group(1)}{who} {m.group(2)} {m.group(3)}{tail if who == 'I turned' else ' by hand, not me'}"
    return line.replace("because Alex said", "because you said").replace("Alex told you", "you told me").replace("and you answered", "and I answered").replace("your voice is", "my voice is").replace("your timer rang and you said", "the timer rang and I said").replace("your alarm rang and you said", "the alarm rang and I said").replace("you started talking by yourself", "I started talking by myself").replace("in your panel", "in my panel")


def answer(message):
    """Her AI answers from the logbook; if it gets the facts wrong, the facts themselves are read out"""
    lines = facts(message)
    if not lines:
        return "I can't find anything about that in my memory."
    t = time.time()
    mine = [my_words(x) for x in lines]
    reply = pet_mind.ask_ai(f"You are Luna, a friendly voice assistant. It is {datetime.now().strftime('%A %I:%M %p')}. These are your own notes; I means you, Luna, and you means Alex:\n" + "\n".join("- " + x for x in mine)
                            + "\nAnswer Alex's question from these notes in one or two short sentences, the way you would say it out loud. Use the note that fits best. Add nothing that is not in the notes.", message, 70, 0)
    reply = re.sub(r"^(you|luna|me)\s*[:.]\s*", "", reply, flags=re.I)
    bad = wrong(reply, lines) or ("nothing" if re.search(r"\b(don'?t|do not) (know|have)\b|\bnot sure\b", reply, re.I) else None)
    print(f"[JOURNAL] {message!r} {time.time() - t:.0f}s{' WRONG: ' + bad if bad else ''}: {reply!r}", flush=True)
    if bad or not reply:
        return "Here's what I have. " + ". ".join(x[:1].upper() + x[1:] for x in mine[-6:]) + "."
    return reply


def setup(**what):
    globals().update(what)
    threading.Thread(target=watch, daemon=True).start()


def watch():
    while True:
        try:
            check()
        except Exception as e:
            print(f"[JOURNAL ERROR] {e!r}", flush=True)
        time.sleep(2 if pet_guard.away() else 8)
