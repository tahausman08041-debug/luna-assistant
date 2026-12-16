"""Everyday things for Luna, none of it needs the AI: maths drills, remembering things, voice notes, repeating alarms,
"I'm leaving" / "I'm home", habit streaks and a bedtime nudge. Data is in pet_skills.data (~/.pet_skills.json)."""
import random
import re
import threading
import time
from datetime import date, datetime, timedelta

import requests

import pet_phone
import pet_routines
import pet_skills
from pet_skills import data, lock, spoken_time, to_you

enabled = lambda name: True
FAN = "fan.alex_s_fan_fan"
drill = {"left": [], "answer": None, "at": 0, "n": 0, "right": 0, "start": 0, "hard": False}
note = {"at": 0}
wipe = {"at": 0}


def save():
    pet_skills.save()


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    threading.Thread(target=watch, daemon=True).start()


# ---- Maths drills: worked out here, so the marking is always right ----
ROUND = 5  # the pet listens by herself for 6 turns


def question(hard):
    r = random.randint
    kind = random.choice(("square", "root", "percent", "equation", "power", "times") if hard else ("times", "times", "times", "divide", "add", "minus"))
    if kind == "times":
        a, b = (r(11, 19), r(3, 9)) if hard else (r(2, 12), r(3, 12))
        return f"What's {a} times {b}?", a * b
    if kind == "divide":
        a, b = r(2, 12), r(3, 12)
        return f"What's {a * b} divided by {b}?", a
    if kind == "add":
        a, b = r(12, 89), r(12, 89)
        return f"What's {a} plus {b}?", a + b
    if kind == "minus":
        a, b = r(40, 99), r(11, 39)
        return f"What's {a} minus {b}?", a - b
    if kind == "square":
        a = r(11, 20)
        return f"What's {a} squared?", a * a
    if kind == "root":
        a = r(6, 20)
        return f"What's the square root of {a * a}?", a
    if kind == "percent":
        p, n = random.choice((5, 10, 20, 25, 50, 75)), r(2, 12) * 20
        return f"What's {p} percent of {n}?", p * n // 100
    if kind == "power":
        a, b = random.choice(((2, 5), (2, 6), (2, 7), (2, 8), (3, 3), (3, 4), (4, 3), (5, 3), (10, 4)))
        return f"What's {a} to the power {b}?", a ** b
    a, x, b = r(2, 9), r(2, 12), r(1, 20)
    return f"If {a} x plus {b} equals {a * x + b}, what's x?", x


def spoken_number(text):
    """The number in an answer: "56", "it's fifty six", "one hundred and forty four", "minus 3". None if there isn't one."""
    low = pet_skills.digits(text.lower().replace(",", ""))
    low = re.sub(r"\b(?:a|1) hundred\b", "100", low)
    low = re.sub(r"\b([2-9]) hundred\b", lambda m: m.group(1) + "00", low)
    low = re.sub(r"\b([1-9]00)(?: and)? (\d{1,2})\b", lambda m: str(int(m.group(1)) + int(m.group(2))), low)
    found = re.findall(r"(minus |negative |-)?\b(\d+)(?:\.0+)?\b", low)
    return None if not found else int(found[-1][1]) * (-1 if found[-1][0] else 1)  # "54, no, 56": the last one counts


def ask_next():
    q, drill["answer"] = drill["left"].pop()
    drill.update(at=time.time(), n=drill["n"] + 1)
    return q


def drilling(low):
    running = drill["answer"] is not None and time.time() - drill["at"] < 90
    if not running:
        drill["answer"] = None
    start = re.search(r"\b(maths?|mental|number|times tables?|multiplication|tables) (drills?|practice|sprint|race)\b|\bdrill me\b|\bquick maths?\b|\b(test|quiz|ask) me (on |in )?(my |the )?(times )?tables\b", low)
    again = not running and time.time() - drill["at"] < 120 and drill["n"] and re.fullmatch(r"\W*(again|another( one| round)?|one more( round)?|next round|go again)\W*", low)
    if start or again:
        hard = bool(re.search(r"\b(hard|harder|difficult|tough|class 10)\b", low)) if start else drill["hard"]
        picked = {}
        while len(picked) < ROUND:
            q, a = question(hard)
            picked[q] = a
        pet_skills.asked["at"] = note["at"] = 0
        drill.update(left=list(picked.items()), n=0, right=0, start=time.time(), hard=hard)
        return random.choice(("Let's go!", "Ready? Go!", "Here we go!")) + " " + ask_next()
    if not running:
        return None
    if re.fullmatch(r"\W*(please )?(stop|quit|end|finish|cancel|enough|i'?m done)( it| now)?( the)?( maths?)?( drill)?( please)?\W*", low):
        drill["answer"] = None
        return f"Okay, stopping. You got {drill['right']} right."
    answer = drill["answer"]
    skip = re.search(r"\b(skip|pass|next|no idea|(don'?t|do not) know|not sure)\b", low)
    said = spoken_number(low)
    if not skip and (said is None or len(low.split()) > 9 or re.search(r"\b(light|bulb|fan|timer|alarm|volume|remind|chapter|surah|play|set|turn)\b", low)):
        return None
    if not skip and said == answer:
        drill["right"] += 1
        told = random.choice(("Yes!", "Correct!", "Right!", "Nice!", "You got it!"))
    else:
        told = f"It's {answer}." if skip else f"Not quite, it's {answer}."
    if drill["left"]:
        return f"{told} {ask_next()}"
    drill.update(answer=None, at=time.time())
    score, took = drill["right"], int(time.time() - drill["start"])
    praise = "Perfect!" if score == ROUND else "Good job!" if score >= ROUND - 2 else "Keep practising, you'll get there."
    with lock:
        best = data.setdefault("drill_best", {})
        key = "hard" if drill["hard"] else "normal"
        record = score == ROUND and took < best.get(key, 9999)
        if record:
            best[key] = took
            save()
    return f"{told} That's {score} out of {ROUND} in {took} seconds. {'A new record! ' if record else ''}{praise} Say again for another round."


# ---- Remember things ----
SECRET = re.compile(r"\b(pass ?word|passcode|pin( code| number)?|cvv|card number|otp)\b", re.I)
SMALL = set("a an the is are was were be my your i you me we it its it's that this what what's whats where where's wheres when when's who who's which how do does did to of in on at for and or about tell told "
            "remember know put keep kept leave left again luna please can could have has had said say am i'm much many name called there with from by go going".split())


def words_in(text):
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", re.sub(r"'\w+\b", "", text.lower())) if w not in SMALL}


def subject(text):
    """"my charger is in the bag" -> {"charger"}: a newer fact about the same thing replaces the older one"""
    m = re.match(r"(.+?)\s+(?:is|are|was|were)\b", text, re.I)
    return words_in(m.group(1)) if m else None


def find(query):
    wanted = words_in(query)
    if not wanted:
        return None
    best = max(data.get("facts", []), key=lambda f: (len(wanted & words_in(f["text"])), f["at"]), default=None)
    return best if best and len(wanted & words_in(best["text"])) / len(wanted) >= .6 else None


def remembering(message, low):
    m = re.search(r"\b(?:save|keep|store|put down|set) (my [a-z ]{3,30}?) (?:as|is|to|on) (?:the )?([\w ,]{2,60})", message, re.I)
    if m and not re.search(r"\b(light|bulb|fan|volume|alarm|timer|voice|music|song|reminder)\b", low):
        message = f"remember {m.group(1)} is {m.group(2).strip()}"
        low = message.lower()
    facts = data.setdefault("facts", [])
    if re.search(r"\bwhat (do you|did i|have i|can you) (remember|tell you to remember|told you|ask(ed)? you to remember)\b", low) and "about" not in low:
        if not facts:
            return "Nothing yet. Say it like: remember my charger is in the blue bag."
        told = [to_you(f["text"]) for f in facts[-5:]]
        return f"I remember {len(facts)} thing{'s' if len(facts) > 1 else ''}. " + " ".join(t[:1].upper() + t[1:] + "." for t in told)
    m = re.match(r"\W*(?:please )?forget (?:about |that |where |what )*(.+)", message, re.I)
    if m:
        if re.match(r"\W*(it|that|everything|all)?\W*$", m.group(1), re.I):
            return None
        with lock:
            gone = find(m.group(1))
            if not gone:
                return None
            facts.remove(gone)
            save()
        return f"Okay, I forgot that {to_you(gone['text'])}."
    m = re.match(r"\W*(?:(?:can|could|will) you |please |luna )*(?:remember|keep in mind|don'?t forget)(?: that)?[\s,:]+(.+)", message, re.I)
    if m:
        what = m.group(1).strip(" .,!?")
        if re.match(r"to\s+\w+", what, re.I):  # "remember to buy milk" is something to do
            todo = to_you(re.sub(r"^to\s+", "", what, flags=re.I))
            with lock:
                data["lists"].setdefault("to-do", []).append(todo)
                save()
            return f"I put {todo} on your to-do list."
        if re.match(r"(when|me|how|what|who|why|where|the time)\b", what, re.I) or len(what.split()) < 3:
            return None
        if SECRET.search(what):
            return "I'd rather not keep passwords or codes, I might say them out loud."
        with lock:
            about = subject(what)
            if about:
                facts[:] = [f for f in facts if subject(f["text"]) != about]
            facts.append({"text": what, "at": time.time()})
            del facts[:-100]
            save()
        return f"Got it, I'll remember that {to_you(what)}."
    if not re.search(r"\b(my|i|me|we|our)\b", low) or not re.match(r"\W*(do you (remember|know)|where|what|when|who|which|how|did i|tell me)\b", low) or len(low.split()) > 14:
        return None
    if re.search(r"\b(timer|alarm|list|notes?|streaks?|reminders?|volume)\b", low):
        return None
    hit = find(message)
    if hit:
        days = (date.today() - date.fromtimestamp(hit["at"])).days
        said = to_you(hit["text"])
        return said[:1].upper() + said[1:] + "." + ("" if days < 2 else f" You told me {days} days ago.")
    m = re.match(r"\W*where(?:'s| is| are| did i (?:put|leave|keep))\s+my\s+([\w ]+)", low)
    if m and not re.search(r"\b(phone|mobile|order|parcel)\b", low) and len(m.group(1).split()) <= 3:
        return f"You haven't told me that. Next time say: remember my {m.group(1).strip()} is, and the place."
    return None


# ---- What her AI remembers about Alex ----
LEARN = [re.compile(p, re.I) for p in (
    r"i (?:really |also |just )*(?:like|love|hate|enjoy|prefer|play|support|collect) (?!you\b|u\b|it\b|that\b|this\b|him\b|her\b|them\b|when\b|how\b|the (?:song|sound|voice|way)\b|your\b|a (?:song|game)\b)[\w' ]{3,50}",
    r"my (?:favou?rite [\w ]{3,25}|(?:best )?friend|brother|sister|cat|dog|school|teacher|birthday|dream|hobby|hobbies)(?:'s [\w ]{3,20})? (?:is|are) [\w' ]{2,50}",
    r"i (?:want|would like|hope) to (?:be|become) an? [\w ]{3,40}", r"i(?:'m| am) (?:learning|building|making|a fan of|allergic to) [\w' ]{3,50}", r"i have an? (?:brother|sister|cat|dog|bike|pc|laptop|raspberry pi|3d printer)[\w' ]{0,40}")]
PASSING = re.compile(r"\b(now|today|right here|here|gone|hungry|tired|sick|sleeping|late|angry|sad)\b|\?", re.I)


def learn(message):
    """Keeps lasting things Alex says about themself while chatting: "I like robots", "my favourite subject is physics" """
    if not enabled("learn") or len(message.split()) > 16 or PASSING.search(message) or SECRET.search(message):
        return None
    text = re.sub(r"^\W*(?:(?:well|so|and|yeah|yes|no|actually|honestly|luna|okay|you know)\W+)*|\W+$", "", message.replace("\u2019", "'"), flags=re.I)
    if not any(p.fullmatch(text) for p in LEARN):
        return None
    with lock:
        facts = data.setdefault("facts", [])
        if any(words_in(f["text"]) == words_in(text) for f in facts):
            return None
        about = subject(text) if text.lower().startswith("my ") else None
        if about:
            facts[:] = [f for f in facts if subject(f["text"]) != about]
        facts.append({"text": text, "at": time.time(), "learned": True})
        del facts[:-100]
        save()
    print(f"[LEARNED] {text!r}", flush=True)
    return text


def memory():
    """For the AI's instructions: what Alex told her, newest last"""
    with lock:
        facts = [f["text"] for f in data.get("facts", [])[-15:]]
        going = [f"{h} ({streak(d)} days in a row)" for h, d in data.get("habits", {}).items() if streak(d) > 1][:3]
    said = " Things Alex told you before, in Alex's own words, so \"I\" and \"my\" mean Alex: " + "; ".join(f'"{t}"' for t in facts) + ". Use them only when they fit." if facts else ""
    return said + (" Alex's habits: " + ", ".join(going) + "." if going else "")


# ---- Voice notes ----
def noting(message, low):
    notes = data.setdefault("notes", [])
    if waiting():
        note["at"] = 0
        if re.fullmatch(r"\W*(never ?mind|cancel|forget it|no|nothing|stop)( it| that)?\W*", low):
            return "Okay, no note."
        return add_note(message)
    if time.time() - wipe["at"] < 30:
        wipe["at"] = 0
        if re.match(r"\W*(yes|yeah|yep|sure|do it|delete)\b", low):
            with lock:
                notes.clear()
                save()
            return "Okay, all your notes are gone."
        if re.match(r"\W*(no|nope|don'?t|cancel|never)\b", low):
            return "Okay, I kept them."
    if re.search(r"\b(read|what are|what'?s in|what was|what is|what note|which note|show|tell me|check|any)\b.*\bnotes?\b|\bwhat note\b", low) and not re.search(r"\b(book|chapter|music)\b", low):
        if not notes:
            return "You don't have any notes."
        last = re.search(r"\b(last|latest|newest|the|what) note\b|\bjust\b", low)
        some = notes[-1:] if last else notes[-5:]
        return ("" if last else f"You have {len(notes)} note{'s' if len(notes) > 1 else ''}. ") + " ".join(f"{n['text'].rstrip('.')}." for n in some)
    if re.search(r"\b(delete|remove|clear|erase)\b.*\bnotes?\b", low):
        if not notes:
            return "You don't have any notes."
        if re.search(r"\b(all|every|notes)\b", low):
            wipe["at"] = time.time()
            return f"Delete all {len(notes)} notes?" if len(notes) > 1 else "Delete your note?"
        with lock:
            gone = notes.pop()
            save()
        return f"Okay, I deleted: {gone['text'].rstrip('.')}."
    m = re.match(r"\W*(?:(?:can you|please|luna) )*(?:(?:take|make|write|save|add|start|new)(?: down)?(?: an?| another| new)* (?:voice )?note\b|note down\b|note that\b|(?:start |do |make )?(?:an? )?(?:voice|audio) (?:note|recording|reminder|memo|message)\b|(?:start )?record(?:ing)?(?: an?| my)?(?: (?:voice|note|message|memo))*\b|write (?:this|that) down\b)(.*)", message, re.I)
    if not m:
        return None
    text = re.sub(r"^[\s,.:]*(?:(?:that|saying|to say|of this|about)\b)?[\s,.:]*", "", m.group(1), flags=re.I)
    if len(text) > 2:
        return add_note(text)
    note["at"] = time.time()
    pet_skills.asked["at"] = 0
    return "Sure, what should I write?"


def add_note(text):
    text = text.strip()
    text = text[:1].upper() + text[1:]
    with lock:
        data.setdefault("notes", []).append({"text": text, "at": time.time()})
        del data["notes"][:-200]
        save()
    pet_phone.push("Note", text)
    return f"Saved, and sent to your phone: {text.rstrip('.')}."


# ---- Repeating alarms ----
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
ONE = "(?:mon|tues|wednes|thurs|fri|satur|sun)day"
REPEAT = re.compile(rf"\b(every ?day|daily|each day|every (morning|school ?day|week ?day|working day|week ?end|night|evening|week|{ONE}s?)|(school|week) ?days|week ?ends|repeat(ing|ed)?|recurring|{ONE} (to|till|until|through) {ONE})\b")


def which_days(low):
    m = re.search(rf"\b({ONE}) (?:to|till|until|through) ({ONE})\b", low)
    if m:
        a, b = DAYS.index(m.group(1)), DAYS.index(m.group(2))
        return sorted({(a + i) % 7 for i in range((b - a) % 7 + 1)})
    if re.search(r"\bweek ?ends?\b", low):
        return [5, 6]
    if re.search(r"\b(school|week|working) ?days?\b", low):
        return [0, 1, 2, 3, 4]
    return [i for i, d in enumerate(DAYS) if re.search(rf"\b{d}s?\b", low)] or list(range(7))


def say_days(days):
    if len(days) == 7:
        return "every day"
    names = [DAYS[d].capitalize() for d in days]
    if len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
        return f"{names[0]} to {names[-1]}"
    return "every " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1])


def clock_of(ts):
    return datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")


def next_time(rep, after):
    t = datetime.fromtimestamp(after)
    for i in range(9):
        at = (t + timedelta(days=i)).replace(hour=rep["h"], minute=rep["m"], second=0, microsecond=0)
        if at.weekday() in rep["days"] and at.timestamp() > after:
            return at.timestamp()


def keep_repeats(now=None):
    """Puts in the next ring once the one before has passed. One that Alex cancels or changes stays that way, the next day is normal again."""
    now = now or time.time()
    with lock:
        for rep in data.get("repeats", []):
            if rep["made"] <= now:
                rep["made"] = next_time(rep, now)
                if not any(i["kind"] == "alarm" and abs(i["at"] - rep["made"]) < 60 for i in data["items"]):
                    pet_skills.add_item("alarm", rep["made"], rep["text"])
                save()


def drop_alarms(times):
    data["items"] = [i for i in data["items"] if not (i["kind"] == "alarm" and any(abs(i["at"] - t) < 60 for t in times))]


def repeating(message, low):
    if "remind" in low or "timer" in low or not re.search(r"\balarms?\b|\bwak(e|ing) (me )?(up)?\b", low) or not REPEAT.search(low):
        return None
    reps = data.setdefault("repeats", [])
    if re.search(r"\b(cancel|stop|delete|remove|clear|turn off|no more|don'?t)\b", low):
        if not reps:
            return "You don't have a repeating alarm."
        with lock:
            drop_alarms([r["made"] for r in reps])
            reps.clear()
            save()
        return "Okay, your repeating alarm is cancelled."
    if re.match(r"\W*(what|when|which|do i|is there|show|list)\b", low):
        if not reps:
            return "You don't have a repeating alarm."
        return "You have " + ", and ".join(f"one at {clock_of(r['made'])}, {say_days(r['days'])}" for r in reps) + "."
    text = pet_skills.digits(low)
    text = re.sub(r"\bhalf past (\d{1,2})\b", r"\1:30", text)
    text = re.sub(r"\bquarter past (\d{1,2})\b", r"\1:15", text)
    text = re.sub(r"\bquarter to (\d{1,2})\b", lambda m: f"{(int(m.group(1)) - 2) % 12 + 1}:45", text)
    m = re.search(r"\b(\d{1,2})(?:[:. ]?([0-5]\d))?(?:\s*([ap])\.?\s?m\b)?", text)
    if not m or int(m.group(1)) > 23:
        return "For what time? Say it all in one go, like: wake me up at 6 15 every day."
    h, minute, half = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if not half and 1 <= h <= 12:
        half = "p" if re.search(r"\b(evening|night|afternoon)\b", low) or (h in (12, 1, 2, 3) and "morning" not in low) else "a"
    if half and h <= 12:
        h = h % 12 + (12 if half == "p" else 0)
    kind = "gentle" if pet_skills.GENTLE.search(low) else ""
    rep = {"h": h, "m": minute, "days": which_days(low), "text": kind, "made": 0}
    with lock:
        old = [r for r in reps if r["text"] == kind and set(r["days"]) & set(rep["days"])]
        first = next_time(rep, time.time())
        drop_alarms([r["made"] for r in old] + [first])
        reps[:] = [r for r in reps if r not in old] + [rep]  # a new time replaces the old one on the same days
        keep_repeats()
    away_days = (date.fromtimestamp(first) - date.today()).days
    when = "today" if away_days == 0 else "tomorrow" if away_days == 1 else "on " + DAYS[date.fromtimestamp(first).weekday()].capitalize()
    return f"{'Wake-up' if kind else 'Regular'} alarm set for {clock_of(first)}, {say_days(rep['days'])}. The first one is {when}."


# ---- I'm leaving / I'm home ----
def is_on(entity):
    try:
        return pet_routines.state(entity)["state"] == "on"
    except Exception:
        return False


keep_on = []  # set by pet_guard: what Alex wants on while away


def leave(ticket):
    keep = list(keep_on)
    light, go = pet_routines.LIGHT, pet_routines.attempt
    go(lambda: requests.post(f"{pet_routines.MUSIC_URL}/stop", timeout=4).raise_for_status())
    pet_routines.stop_disco()
    things = [light[n] for n in (3, 1, 2, 4)] + [pet_routines.OWN_POWER, FAN, pet_routines.STRIP]
    on = [e for e in things if is_on(e)]
    old = data.get("away")
    if old and time.time() - old["at"] < 900:
        on = [e for e in things if e in on or e in old["on"]]  # said twice: don't forget what was on
    with lock:
        data["away"] = {"at": time.time(), "on": on}
        save()
    for e in things:
        if e in keep:
            go(pet_routines.switch, e, "turn_on")
        elif e != pet_routines.STRIP or e in on:
            go(pet_routines.switch, e, "turn_off")
    time.sleep(3)  # Tuya's routine for switch 3 may light the bulbs and the strip
    for e in (pet_routines.OWN_POWER, pet_routines.STRIP):
        if ticket == pet_routines.latest[0] and is_on(e) and e not in keep:
            go(pet_routines.switch, e, "turn_off")
    pet_routines.insist({e: "turn_on" if e in keep else "turn_off" for e in [*light.values(), FAN]}, ticket)


def come_home(on, ticket):
    for e in on:
        pet_routines.attempt(pet_routines.switch, e, "turn_on")
    pet_routines.insist({e: "turn_on" for e in on if e != pet_routines.OWN_POWER}, ticket, 3)


def away(low):
    text = re.sub(r"^\W+|\W+$", "", low)
    text = re.sub(r"^(okay|ok|alright|hey|bye|goodbye|so|well)\W+", "", text)
    if re.fullmatch(r"(i'?m|i am|we'?re) (leaving|going out|heading out|going outside|(going|off|leaving|heading) (to|for) (school|college|academy|tuition|work|the mosque|the masjid|mosque|masjid))( now| home)?( luna)?( bye)?|(leaving|away) (mode|routine|now)", text):
        pet_routines.start(leave)
        return random.choice(("See you, Alex! Turning everything off.", "Bye! Lights and fan are going off.", "Take care! I'll switch your room off."))
    home = re.fullmatch(r"(i'?m|i am|we'?re) (back|home|back home|back from \w+( \w+)?)( now)?( luna)?|home (mode|routine)", text)
    if not data.get("away"):
        return random.choice(("Welcome back, Alex!", "Hey, welcome back!")) + " The room isn't locked, everything works." if home else None
    if home:
        with lock:
            left = data.pop("away", None)
            save()
        if not left or time.time() - left["at"] > 86400:
            return None
        if not left["on"]:
            return "Welcome home, Alex! Everything was off when you left, so I left it like that."
        pet_routines.start(come_home, left["on"])
        return random.choice(("Welcome home, Alex!", "Welcome back!", "Hey, you're back!")) + " Putting your room back how it was."
    return None


# ---- Habit streaks ----
DID = {"read": "reading", "red": "reading", "studied": "studying", "exercised": "exercise", "worked out": "exercise", "revised": "revising", "ran": "running",
       "walked": "walking", "coded": "coding", "practiced": "practice", "practised": "practice", "stretched": "stretching", "memorized": "memorising", "memorised": "memorising",
       "prayed": "praying", "cleaned my room": "cleaning your room", "made my bed": "making your bed"}


def streak(days):
    """Days in a row up to today (or yesterday, when today isn't done yet)"""
    have, day, n = set(days), date.today(), 0
    if day.isoformat() not in have:
        day -= timedelta(days=1)
    while day.isoformat() in have:
        n, day = n + 1, day - timedelta(days=1)
    return n


def many(n):
    return f"{n} day{'' if n == 1 else 's'}"


def habit(low):
    habits = data.setdefault("habits", {})
    today = date.today().isoformat()
    if re.search(r"\bstreaks?\b", low):
        name = next((h for h in habits if h in low or any(w in low.split() and DID[w] == h for w in DID)), None)
        if re.search(r"\b(delete|remove|forget|reset|clear|cancel)\b", low):
            if not name:
                return "Which streak? Say it like: delete my reading streak."
            with lock:
                del habits[name]
                save()
            return f"Okay, I deleted your {name} streak."
        if not habits:
            return "No streaks yet. Tell me something like: I read today, and I'll count it."
        if name:
            n = streak(habits[name])
            if not n:
                return f"Your {name} streak is over for now. Today is a good day to start again."
            return f"Your {name} streak is {many(n)}." + ("" if today in habits[name] else " You haven't told me about today yet.")
        going = sorted(((streak(d), h) for h, d in habits.items() if streak(d)), reverse=True)
        return "Your streaks: " + ", ".join(f"{h} {many(n)}" for n, h in going[:5]) + "." if going else "All your streaks are over for now. Start a new one today!"
    text = re.sub(r"^\W+|\W+$", "", low)
    m = re.fullmatch(rf"(?:luna |so |okay |and )*i(?:'ve| have)?(?: just| already)? ({'|'.join(sorted(DID, key=len, reverse=True))})\b(?: [\w ]{{1,25}}?)? today", text)
    name = DID[m.group(1)] if m else None
    if not name:
        m = re.fullmatch(r"(?:luna |so |okay |and )*i(?:'ve| have)?(?: just| already)? (?:did|done|finished) (?:my |the |some )?([a-z]+(?: [a-z]+)?) today", text)
        if not m or re.search(r"\b(good|well|bad|badly|nothing|it|that|this|great|okay|something|lot|not|what|test|exam|paper)\b", m.group(1)):
            return None
        name = m.group(1)
    with lock:
        days = habits.setdefault(name, [])
        if today in days:
            return f"Already counted! Your {name} streak is {many(streak(days))}."
        days.append(today)
        del days[:-400]
        save()
    n = streak(days)
    if n == 1:
        return f"Nice! Day one of {name}. Tell me again tomorrow."
    return f"{random.choice(('Nice!', 'Yes!', 'Mashallah!', 'Keep going!'))} That's {n} days of {name} in a row." + (" A whole week!" if n == 7 else " A whole month!" if n == 30 else "")


# ---- Bedtime ----
SLEEP = 8 * 3600


def morning_alarm(now):
    """The next alarm that gets Alex out of bed"""
    with lock:
        return min((i["at"] for i in data["items"] if i["kind"] == "alarm" and i["text"] in ("", "gentle") and 0 < i["at"] - now < 20 * 3600
                    and 3 <= datetime.fromtimestamp(i["at"]).hour < 11), default=None)


def nudge(now=None):
    now = now or time.time()
    at = morning_alarm(now)
    if not at or data.get("nudged") == at or not at - SLEEP - 1800 <= now < at - SLEEP:
        return
    with lock:
        data["nudged"] = at
        pet_skills.add_item("bed", now, f"Hey Alex, your alarm is at {clock_of(at)}. For eight hours of sleep, be in bed by {clock_of(at - SLEEP)}.")


def bedtime(low):
    if re.search(r"\b(when|what time) (do|should|will|must|am) i (have to |need to |gonna |going to |supposed to )?(wake|get) up\b", low):
        at = morning_alarm(time.time())
        return f"Your alarm is at {spoken_time(at)}." if at else "You don't have a morning alarm. Want one? Say: wake up alarm."
    if not re.search(r"\b(when|what time) should i (go to )?(sleep|bed)\b|\bwhen('?s| is) (my )?bed ?time\b|\bhow (much|long|many hours of) (sleep )?(will|can|do) i (get|sleep)( sleep)?\b", low):
        return None
    now = time.time()
    at = morning_alarm(now)
    if not at:
        return "You don't have a morning alarm. Set one, and I'll tell you when to sleep."
    if now < at - SLEEP:
        return f"Your alarm is at {clock_of(at)}, so be in bed by {clock_of(at - SLEEP)} for eight hours."
    return f"Your alarm is at {clock_of(at)}. If you sleep right now, you get {pet_skills.spoken_duration(int(at - now) // 60 * 60)}."


# ---- Together ----
def waiting():
    """Luna has just asked what to write: the next sentence is the note, whatever it looks like"""
    return time.time() - note["at"] < 60


def handle(message):
    message = message.replace("’", "'")
    low = message.lower()
    if waiting():
        return noting(message, low)
    for name, skill in (("drills", lambda: drilling(low)), ("away", lambda: away(low)), ("repeat", lambda: repeating(message, low)), ("notes", lambda: noting(message, low)),
                        ("bedtime", lambda: bedtime(low)), ("streaks", lambda: habit(low)), ("remember", lambda: remembering(message, low))):
        reply = skill() if enabled(name) else None
        if reply:
            return reply
    return None


def watch():
    while True:
        try:
            if enabled("repeat"):
                keep_repeats()
            if enabled("bedtime"):
                nudge()
        except Exception as e:
            print(f"[LIFE ERROR] {e!r}", flush=True)
        time.sleep(20)
