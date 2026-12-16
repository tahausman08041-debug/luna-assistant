"""Luna learns Alex's habits and offers to do them herself (Alex's idea "5", 2026-12-15).

Habits come from the counted logbook (table acts in ~/luna_memory.db): Alex switching the same thing
the same way around the same time of day on at least MIN_DAYS different days of the last 14 (by hand,
or by asking Luna for that one thing). Luna's own switching never counts, so automations can't feed themselves.
When she finds one, near that time and when she may talk, she asks once: "I noticed you usually turn on
light 2 around 7 PM. Want me to do that for you?" Yes = an automation, no = she won't ask again for 30 days.
Automations run at their time, only when Alex is home (not "I'm leaving"), and are marked as Luna's own
(pet_guard.reverting) so the guard and the logbook know.
Voice: "what have you noticed about me", "what are my automations", "delete automation 2",
"stop all my automations", "turn on light 2 every day at 7 PM" (makes one directly).
Panel switch "habits". Data in pet_skills.data["habits"]."""
import os
import re
import sqlite3
import threading
import time
from datetime import datetime

import pet_skills

DB = os.path.expanduser("~/luna_memory.db")
MIN_DAYS = 4          # the same habit on at least this many days
SPREAD = 25 * 60      # "around the same time" = within 25 minutes
LOOK_BACK = 14        # days
ASK_NEAR = 90 * 60    # offers come within 90 minutes of the habit's time
NAMES = {"light 1": "light 1", "light 2": "light 2", "light 3": "light 3", "light 4": "light 4",
         "fan": "the fan", "the bed strip": "the bed strip", "bulb 2": "bulb 2"}
ROUTINE = re.compile(r"leaving|good ?night|night|mode|home|back|disco|study|focus|sleep|awake|morning|code|lock|power|cozy|bright", re.I)

enabled = switch = state = None
lock = threading.Lock()
pending = {"key": None, "at": 0}
found_cache = {"at": 0, "list": []}


def setup(is_enabled, switch_, state_):
    global enabled, switch, state
    enabled, switch, state = is_enabled, switch_, state_
    threading.Thread(target=watch, daemon=True).start()


def entity(thing):
    import pet_routines
    m = re.match(r"light (\d)$", thing)
    if m:
        return pet_routines.LIGHT[int(m.group(1))]
    return {"fan": "fan.alex_s_fan_fan", "the bed strip": pet_routines.STRIP, "bulb 2": pet_routines.MY_BULBS["2"]}.get(thing)


def store():
    h = pet_skills.data.setdefault("habits", {})
    h.setdefault("autos", [])
    h.setdefault("declined", {})
    h.setdefault("asked_day", "")
    return h


def clock(minutes):
    h, m = divmod(int(minutes) % 1440, 60)
    return datetime(2000, 1, 1, h, m).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def key_of(p):
    return f"{p['thing']}|{p['action']}|{p['days']}"


def wishes(now=None):
    """(thing, action, local datetime) for everything Alex switched himself, last LOOK_BACK days"""
    now = now or time.time()
    try:
        c = sqlite3.connect(DB, timeout=5)
        rows = c.execute("select at, thing, action, who, note from acts where at > ? and action in ('on', 'off') and thing in (%s)"
                         % ",".join("?" * len(NAMES)), (now - LOOK_BACK * 86400, *NAMES)).fetchall()
        c.close()
    except sqlite3.Error:
        return []
    out = []
    for at, thing, action, who, note in rows:
        note = note or ""
        asked = re.search(r'because Alex said "([^"]*)"', note)
        if who == "person" or (asked and not ROUTINE.search(asked.group(1))):
            out.append((thing, action, datetime.fromtimestamp(at)))
    return out


def habits(now=None):
    """Patterns found: [{thing, action, minute, days ('all' or 'week'), count, of}] best first"""
    now = now or time.time()
    rows = wishes(now)
    seen_days = {d.date() for _, _, d in rows}
    found = []
    for thing in NAMES:
        for action in ("on", "off"):
            times = [d for t, a, d in rows if t == thing and a == action]
            best = None
            for d in times:
                centre = d.hour * 60 + d.minute
                hits = {}
                for e in times:
                    m = e.hour * 60 + e.minute
                    if abs(m - centre) * 60 <= SPREAD:
                        hits.setdefault(e.date(), m)  # the first one that day
                if not best or len(hits) > len(best):
                    best = hits
            if not best or len(best) < MIN_DAYS or len(best) * 2 < len(seen_days):
                continue
            minute = sorted(best.values())[len(best) // 2]
            minute = int(round(minute / 5.0) * 5)
            week = all(day.weekday() < 5 for day in best)
            found.append({"thing": thing, "action": action, "minute": minute, "days": "week" if week and len(best) >= MIN_DAYS else "all",
                          "count": len(best), "of": len(seen_days)})
    found.sort(key=lambda p: -p["count"])
    return found


def describe(p):
    when = "on school days" if p["days"] == "week" else "most days"
    return f"turn {p['action']} {NAMES[p['thing']]} around {clock(p['minute'])} {when}"


def automated(p, h):
    return any(a["thing"] == p["thing"] and a["action"] == p["action"] and abs(a["minute"] - p["minute"]) <= 30 for a in h["autos"])


def offer(now=None):
    """Asks about one new habit, at most once a day, near its time, when she may talk"""
    import pet_mind
    import pet_journal
    now = now or time.time()
    h = store()
    t = datetime.fromtimestamp(now)
    if h["asked_day"] == t.strftime("%Y-%m-%d") or pending["key"] and now - pending["at"] < 150:
        return False
    if now - found_cache["at"] > 1800:
        found_cache.update(at=now, list=habits(now))
    minute_now = t.hour * 60 + t.minute
    for p in found_cache["list"]:
        k = key_of(p)
        if automated(p, h) or h["declined"].get(k, 0) > now or abs(p["minute"] - minute_now) * 60 > ASK_NEAR:
            continue
        if p["days"] == "week" and t.weekday() >= 5:
            continue
        if not pet_mind.may_speak(now) or not pet_mind.look():
            return False
        text = f"Alex, I noticed you usually {describe(p)}. Want me to do that for you automatically?"
        pending.update(key=k, at=now, habit=p)
        h["asked_day"] = t.strftime("%Y-%m-%d")
        d = pet_mind.today()
        d.update(count=d["count"] + 1, last=now)
        pet_skills.save()
        pet_skills.add_item("hello", now, text)
        pet_journal.write(f'you noticed a habit and asked Alex: "{text}"')
        print(f"[HABITS] asked: {text}", flush=True)
        return True
    return False


def run_due(now=None):
    """Carries out the automations whose time has come"""
    import pet_guard
    import pet_journal
    import pet_routines
    now = now or time.time()
    t = datetime.fromtimestamp(now)
    day, minute = t.strftime("%Y-%m-%d"), t.hour * 60 + t.minute
    h = store()
    for a in h["autos"]:
        if a.get("last") == day or not 0 <= minute - a["minute"] <= 3:
            continue
        if a["days"] == "week" and t.weekday() >= 5:
            continue
        a["last"] = day
        pet_skills.save()
        if pet_skills.data.get("away"):
            pet_journal.write(f"you skipped Alex's {clock(a['minute'])} automation ({a['thing']} {a['action']}) because Alex was away")
            continue
        if a["action"] == "on" and now - pet_routines.slept["at"] < 9 * 3600 and t.hour >= 20:
            continue  # he already said good night
        e = entity(a["thing"])
        try:
            if e and state and state(e) == a["action"]:
                continue
        except Exception:
            pass
        why = f"because of Alex's {clock(a['minute'])} automation"
        pet_guard.reverting[e] = (now, a["action"], why)
        try:
            switch(e, "turn_" + a["action"])
            print(f"[HABITS] {a['thing']} {a['action']} ({why})", flush=True)
        except Exception as err:
            print(f"[HABITS ERROR] {a['thing']}: {err!r}", flush=True)


def watch():
    while True:
        time.sleep(20)
        try:
            if enabled and enabled("habits"):
                run_due()
                offer()
        except Exception as e:
            print(f"[HABITS ERROR] {e!r}", flush=True)


def add(thing, action, minute, days):
    h = store()
    h["autos"] = [a for a in h["autos"] if not (a["thing"] == thing and a["action"] == action and abs(a["minute"] - minute) <= 30)]
    h["autos"].append({"thing": thing, "action": action, "minute": minute, "days": days, "made": time.time(),
                       "last": datetime.now().strftime("%Y-%m-%d") if datetime.now().hour * 60 + datetime.now().minute > minute else ""})
    h["autos"].sort(key=lambda a: a["minute"])
    pet_skills.save()


def listing(h):
    return "; ".join(f"{i}: {NAMES[a['thing']]} {a['action']} at {clock(a['minute'])} {'on school days' if a['days'] == 'week' else 'every day'}"
                     for i, a in enumerate(h["autos"], 1))


THING = r"(light ?[1-4]|light (?:one|two|three|four)|(?:the )?fan|(?:the )?(?:bed|led|light) ?strips?|(?:the )?under ?bed lights?|bulb ?(?:2|two))"


def thing_name(text):
    text = text.lower()
    for word, n in (("one", "1"), ("two", "2"), ("three", "3"), ("four", "4")):
        text = text.replace(word, n)
    m = re.search(r"light ?([1-4])", text)
    if "strip" in text or "under" in text:
        return "the bed strip"
    if "bulb" in text:
        return "bulb 2"
    if m:
        return f"light {m.group(1)}"
    if "fan" in text:
        return "fan"
    return None


def parse_time(text):
    m = re.search(r"\bat (\d{1,2})(?:[:. ](\d{2}))? ?(a\.? ?m\.?|p\.? ?m\.?)?", text.lower())
    if not m:
        return None, False
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    half = (m.group(3) or "").replace(".", "").replace(" ", "")
    if half == "pm" and hour < 12:
        hour += 12
    elif half == "am" and hour == 12:
        hour = 0
    elif not half and 1 <= hour <= 11:
        return None, True  # AM or PM?
    if hour > 23 or minute > 59:
        return None, False
    return hour * 60 + minute, False


def handle(message):
    if not enabled or not enabled("habits"):
        return None
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    h = store()
    now = time.time()
    if pending["key"] and now - pending["at"] < 150:
        p = pending["habit"]
        if re.match(r"(yes|yeah|yep|yup|sure|okay|ok|alright|please|do it|go ahead|why not|of course)\b", low) and len(low.split()) <= 8:
            pending["key"] = None
            add(p["thing"], p["action"], p["minute"], p["days"])
            when = "on school days" if p["days"] == "week" else "every day"
            return f"Done. From now on I'll turn {p['action']} {NAMES[p['thing']]} at {clock(p['minute'])} {when}. Say stop my automations whenever you like."
        if re.match(r"(no|nope|nah|don'?t|never|not really|i'?m good)\b", low):
            pending["key"] = None
            h["declined"][key_of(p)] = now + 30 * 86400
            pet_skills.save()
            return "Okay, I'll leave that to you."
        if re.match(r"(not now|later|maybe|ask me later)\b", low):
            pending["key"] = None
            h["declined"][key_of(p)] = now + 3 * 86400
            pet_skills.save()
            return "Sure, I'll ask another day."
    if re.search(r"\b(what|anything) (have you|did you|do you) notic\w*\b|\bmy habits\b|\bhabits? (have you|did you) (learn|notice)\w*", low):
        found = habits(now)
        if not found:
            return ("Nothing solid yet. I need to see you do the same thing at the same time on at least four days. "
                    "I'll tell you when I spot something.")
        return "Here's what I noticed: you " + "; and you ".join(describe(p) for p in found[:3]) + "."
    if re.search(r"\b(what are|list|tell me|which are|show)( all)? (my |the |your )?automations?\b|\bdo i have (any )?automations?\b|\bhow many automations\b", low):
        return "Your automations: " + listing(h) + "." if h["autos"] else "You don't have any automations yet."
    if re.search(r"\b(stop|delete|remove|cancel|clear|turn off|switch off)( all)? (my |the |your )?automations\b", low):
        n = len(h["autos"])
        h["autos"] = []
        pet_skills.save()
        return (f"Done, I removed all {n} automations." if n > 1 else "Done, I removed your automation.") if n else "You don't have any automations."
    m = re.search(r"\b(?:stop|delete|remove|cancel)(?: the)? automation (?:number )?(\d+|one|two|three|four|five)\b", low)
    if m:
        n = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}.get(m.group(1)) or int(m.group(1))
        if not 1 <= n <= len(h["autos"]):
            return f"I only have {len(h['autos'])} automations." if h["autos"] else "You don't have any automations."
        a = h["autos"].pop(n - 1)
        pet_skills.save()
        return f"Okay, I won't turn {a['action']} {NAMES[a['thing']]} at {clock(a['minute'])} anymore."
    m = re.search(r"\b(?:turn|switch|put) (on|off) " + THING + r".*\bevery ?(day|night|morning|evening|school ?day|week ?day)s?\b"
                  r"|\bevery ?(day|night|morning|evening|school ?day|week ?day)s?\b.*\b(?:turn|switch|put) (on|off) " + THING, low)
    if m:
        action = m.group(1) or m.group(6)
        thing = thing_name(m.group(2) or m.group(7) or "")
        every = m.group(3) or m.group(5) or "day"
        minute, ampm = parse_time(low)
        if not thing:
            return None
        if ampm:
            return "AM or PM? Say it again with the time, like at 7 PM."
        if minute is None:
            return "At what time? Say it like: turn on light 2 every day at 7 PM."
        days = "week" if re.search(r"school|week", every) else "all"
        add(thing, action, minute, days)
        return f"Done. I'll turn {action} {NAMES[thing]} at {clock(minute)} {'on school days' if days == 'week' else 'every day'}."
    return None
