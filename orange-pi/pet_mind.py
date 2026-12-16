"""Luna's long-term memory with a limit, and her own initiative: noticing that Alex is there and starting a conversation.
Everything stays in pet_skills.data (~/.pet_skills.json) on the Orange Pi."""
import random
import re
import threading
import time
from datetime import date, datetime

import requests

import pet_archive
import pet_life
import pet_skills
from pet_skills import data, lock

# ---- Set by llm_server ----
enabled = lambda name: True
ha_state = None       # ha_state(entity) -> {"state": ...}
model = None          # model() -> name
options = {}
last_talk = lambda: 0  # when Alex and Luna last spoke
busy = lambda: False   # True while the AI is answering
playing = lambda: False

SENSOR = "binary_sensor.human_presence_sensor_occupancy"
LIMIT = 100000        # letters of saved facts she has at hand; above that the least important ones only stay in the big memory (pet_archive)
DIARY_LIMIT = 2500    # letters of diary


def setup(**what):
    globals().update(what)
    threading.Thread(target=watch, daemon=True).start()


def ask_ai(system, text, most=45, heat=.3):
    r = requests.post("http://localhost:11434/api/chat", timeout=60, json={"model": model(), "stream": False, "keep_alive": -1, "options": {**options, "num_predict": most, "temperature": heat},
                      "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]})
    r.raise_for_status()
    return re.sub(r"\s+", " ", re.sub(r"[*_#\"]", "", r.json()["message"]["content"])).strip()


# ---- Memory ----
def worth(fact, now=None):
    """How important a fact is: what Alex asked to remember counts more than what she picked up, and using it keeps it alive"""
    months = ((now or time.time()) - fact.get("at", 0)) / 2.6e6
    return (5 if fact.get("important") else 2 if fact.get("learned") else 3) + min(3, fact.get("uses", 0) * .5) - min(3, months * .25)


def size():
    return sum(len(f["text"]) for f in data.get("facts", []))


def tidy():
    """Over the limit: the least important facts go until it fits again, with some room to spare"""
    gone = []
    with lock:
        facts = data.setdefault("facts", [])
        if size() > LIMIT:
            for f in sorted(facts, key=worth):
                if size() <= LIMIT * .85 or f.get("important"):
                    break
                facts.remove(f)
                pet_archive.add("fact", f"you once told me: {f['text']}", f.get("at"))
                gone.append(f["text"])
            pet_skills.save()
    if gone:
        print(f"[MEMORY] full, dropped {gone}", flush=True)
    return gone


def always():
    """For the start of the AI's instructions: the most important facts and the last few diary lines. Rarely changes, so it stays quick."""
    if data.get("guest_until", 0) > time.time():
        return ""  # guest mode: nothing personal for her AI
    with lock:
        facts = sorted(data.get("facts", []), key=worth, reverse=True)
        diary = [f"{datetime.fromtimestamp(d['at']).strftime('%d %B')}: {d['text']}" for d in data.get("diary", [])[-3:]]
        going = [f"{h} ({pet_life.streak(d)} days in a row)" for h, d in data.get("habits", {}).items() if pet_life.streak(d) > 1][:3]
    said, letters = [], 0
    for f in facts:
        if letters + len(f["text"]) > 600:
            break
        said.append(f'"{f["text"]}"')
        letters += len(f["text"])
    text = " Things Alex told you before, in Alex's own words, so \"I\" and \"my\" mean Alex: " + "; ".join(sorted(said)) + "." if said else ""
    if going:
        text += " Alex's habits: " + ", ".join(going) + "."
    if diary:
        text += " What you two talked about lately: " + " ".join(diary)
    return text + (" Use these only when they fit." if text else "")


def reminded(message):
    """A saved fact that has to do with this message and isn't in always()"""
    words = pet_life.words_in(message)
    with lock:
        hits = [(len(words & pet_life.words_in(f["text"])), f) for f in data.get("facts", [])]
        hits = [h for h in hits if h[0]]
        if not hits:
            return ""
        best = max(hits, key=lambda h: (h[0], worth(h[1])))[1]
        best["uses"] = best.get("uses", 0) + 1
    return f'(You remember Alex said: "{best["text"]}".) '


pending = []  # what Alex said since the last diary line


talked = {"at": 0}
said_first = lambda text, why=None: None  # tells the AI what she started with


def heard(message):
    talked["at"] = time.time()
    if enabled("learn") and len(message.split()) >= 3 and not pet_life.SECRET.search(message):
        pending.append(message[:160])
        del pending[:-20]


def write_diary():
    """After a chat, one line about it. When the diary is full, the oldest lines are put together into one."""
    if len(pending) < 4:
        pending.clear()
        return
    lines = list(pending)
    pending.clear()
    text = ask_ai("Below is what Alex said to a voice assistant. Write one line of at most 20 words with only the topics Alex talked about. No guesses, no advice. Start with: Alex talked about", "\n".join("- " + x for x in lines))
    text = re.split(r"(?<=[.!?])\s", text)[0][:200]
    if not text.lower().startswith("alex"):
        return
    with lock:
        diary = data.setdefault("diary", [])
        diary.append({"text": text, "at": time.time()})
        old = diary[:8] if sum(len(d["text"]) for d in diary) > DIARY_LIMIT else []
        pet_skills.save()
    print(f"[DIARY] {text}", flush=True)
    pet_archive.add("diary", text)
    if old:
        short = ask_ai("Put these diary lines together into one line of at most 30 words. Keep only what matters most about Alex.", "\n".join(d["text"] for d in old), 60)[:260]
        with lock:
            diary[:8] = [{"text": short, "at": old[-1]["at"]}]
            pet_skills.save()


# ---- Is Alex there? ----
room = {"there": False, "since": 0, "left": 0, "sensor": None, "seen": {}, "signal": 0, "why": ""}
SIGNAL = 1500  # seconds that touching something counts as "Alex is there"


def watched():
    """Things Alex uses by hand in the room"""
    r = pet_life.pet_routines
    return {**{e: f"light {n}" for n, e in r.LIGHT.items()}, pet_life.FAN: "the fan", r.MY_BULBS["2"]: "bulb 2"}


def look(now=None):
    """Updates room. Talking to her, or any light or the fan being changed, counts for a while. The presence sensor is
    unreliable (Alex says), so "on" is only one more hint and "off" means nothing."""
    now = now or time.time()
    try:
        sensor = ha_state(SENSOR)["state"]
    except Exception:
        sensor = "unavailable"
    room["sensor"] = sensor
    rising = (data.get("sunrise") or {}).get("at", 0) > now  # the sunrise switches lights by itself
    for e, name in watched().items():
        try:
            s = ha_state(e)
        except Exception:
            continue
        state = (s["state"], (s.get("attributes") or {}).get("percentage"))
        before = room["seen"].get(e)
        if state[0] not in ("on", "off"):
            continue  # offline for a moment: keep what we knew
        if before and before != state and not rising:
            room.update(signal=now, why=name)
        room["seen"][e] = state
    talked = now - last_talk() < SIGNAL
    import pet_laptop
    there = talked or now - room["signal"] < SIGNAL or sensor == "on" or pet_laptop.in_use(now)
    import pet_presence  # the sensor works since 2026-12-15: nobody seen for 3 minutes = nobody there
    if sensor == "off" and pet_presence.empty_for(now) > 180 and now - last_talk() > 120:
        there = False
    if data.get("away") or pet_life.pet_routines.slept["at"] > max(room["signal"] - 60, last_talk() + 60):
        there = False  # "I'm leaving" or "good night" was the last thing that happened
    if there and not room["there"]:
        room["since"] = now
        print(f"[ROOM] Alex is there: {'talking' if talked else room['why'] if now - room['signal'] < SIGNAL else 'the sensor'}", flush=True)
    if room["there"] and not there:
        room["left"] = now
        print("[ROOM] nobody noticed for a while", flush=True)
    room["there"] = there
    return there


# ---- Her own initiative ----
later = {"yes": None, "at": 0, "text": ""}  # asked to come back to it
offer = {"yes": None, "at": 0, "text": ""}  # what "yes" means after she started


def today():
    d = data.setdefault("initiative", {})
    if d.get("day") != date.today().isoformat():
        d.clear()
        d.update(day=date.today().isoformat(), count=0, last=0, used=[], quiet=False)
    return d


def idea(now=None):
    """(name, what she says, what "yes" does) or None"""
    now = now or time.time()
    t, used = datetime.fromtimestamp(now), today()["used"]
    with lock:
        items = list(data["items"])
        habits = {h: list(d) for h, d in data.get("habits", {}).items()}
        facts = [f["text"] for f in data.get("facts", [])]
    alarm = any(i["kind"] == "alarm" and 0 < i["at"] - now < 16 * 3600 for i in items)
    if "welcome" not in used and room["left"] and room["since"] - room["left"] > 2 * 3600 and now - room["since"] < 600:
        return "welcome", random.choice(("Hey Alex, there you are! How was it?", "Welcome back! How did it go?", "Hey, good to have you back. How was your day?")), None
    if "alarm" not in used and t.hour >= 20 and t.weekday() in (6, 0, 1, 2, 3) and not alarm:
        return "alarm", "Hey Alex, you don't have an alarm for tomorrow. What time do you want to wake up?", "ALARM"
    for h, days in habits.items():
        if "streak" not in used and t.hour >= 19 and pet_life.streak(days) >= 2 and date.today().isoformat() not in days:
            return "streak", f"Hey Alex, your {h} streak is at {pet_life.streak(days)} days. Did you do it today?", f"I did my {h} today"
    if "study" not in used and 16 <= t.hour < 20 and not any(i["kind"] == "study" for i in items):
        return "study", random.choice(("Hey Alex, feel like a study session? I'll do the lights and the timer.", "Alex, quick question. Want to study for a bit?")), "study session"
    if "drill" not in used and 10 <= t.hour < 20:
        return "drill", "Hey Alex, I'm a little bored. Up for a quick maths drill?", "maths drill"
    if "chat" not in used and 10 <= t.hour < 21 and facts:
        text = ask_ai("You are Luna, a warm voice companion. Start a conversation with your friend Alex: one short, friendly question about the thing below. At most 15 words. Say you, not he or she.", "Alex once said: " + random.choice(facts), 35)
        text = re.split(r"(?<=[?!.])\s", text)[0]
        if text.endswith("?") and 4 <= len(text.split()) <= 24:
            return "chat", "Hey Alex! " + re.sub(r"^(hey|hi|hello)[ ,]*(alex)?[,!. ]*", "", text, flags=re.I), None
    return None


# What each idea must still be about after her AI has put it in its own words
ABOUT = {"welcome": r"\b(back|day|how|home|go|went)\b", "alarm": r"\b(alarm|wake|up)\b", "study": r"\bstud(y|ying)\b", "drill": r"\b(maths?|drill)\b"}
GOAL = {"welcome": "Alex just came back after being away. Welcome Alex and ask how it went.", "alarm": "There is no alarm for tomorrow. Say so, and ask what time Alex wants to wake up.",
        "study": "Ask if Alex feels like a study session now.", "drill": "Ask if Alex wants a quick maths drill with you now."}
recent = lambda: ""  # the last things said, set by llm_server


def own_words(name, text):
    """Her AI says it its own way. There is no hurry: nobody is waiting. If it wanders off, the ready-made line is used."""
    goal = GOAL.get(name) or (f"Ask this: {text}" if name == "streak" else None)
    if not goal:
        return text
    try:
        new = ask_ai(f"You are Luna, a warm, witty companion on the desk of Alex. It is {datetime.now().strftime('%A, %I:%M %p')}. You start talking by yourself. Say one or two short sentences, at most 22 words, "
                     "ending with one question. Say you, never he or she. Never invent what Alex did." + always() + recent(), goal, 45)
    except requests.RequestException as e:
        print(f"[MIND ERROR] {e!r}", flush=True)
        return text
    new = re.sub(r"[^\x20-\x7e\u2019]", "", new).strip()
    must = ABOUT.get(name) or r"\b" + re.escape(text.split(" streak")[0].split("your ")[-1].split()[0][:5])
    ok = new.endswith("?") and 4 <= len(new.split()) <= 34 and re.search(must, new, re.I) and not re.search(r"\b(he|she|his|her|alex's|song|music)\b", new, re.I)
    if not ok:
        print(f"[HELLO] not used: {new!r}", flush=True)
    return new if ok else text


surprised = [0]


def whos_there(what, now=None):
    """Somebody is playing with the switches: ask right away. At most every 15 minutes, not at night, not over a song or the Quran."""
    now = now or time.time()
    t = datetime.fromtimestamp(now)
    if (not enabled("initiative") or today()["quiet"] or not (8, 0) <= (t.hour, t.minute) < (22, 0) or now - surprised[0] < 900 or now - last_talk() < 60
            or (data.get("sunrise") or {}).get("at", 0) > now or playing()):
        return False
    if data.get("guest_until", 0) > now:
        return False
    surprised[0] = now
    text = random.choice(("Alex, is that you? What's going on with the switches?", "Whoa, someone's busy with the buttons! Alex, is that you?", "Hey, who's playing with my lights? Alex, is that you?", "Um, hello? That's a lot of buttons. Is that you, Alex?"))
    offer.update(yes=None, at=now, text=text)
    said_first(text, f"(Somebody just used the wall switches by hand: {', '.join(what)}. You don't know who it is. You ask. If it isn't Alex, be friendly and ask who it is.)")
    pet_skills.add_item("hello", now, text)
    print(f"[HELLO] switches: {what}", flush=True)
    return True


def may_speak(now=None):
    """Not at night, not while something is going on, at least an hour apart and at most 5 times a day"""
    now = now or time.time()
    if data.get("guest_until", 0) > now:
        return False  # guest mode
    d, t = today(), datetime.fromtimestamp(now)
    with lock:
        soon = any(-60 < i["at"] - now < 900 or i["kind"] == "study" for i in data["items"])
    return (enabled("initiative") and not d["quiet"] and (8, 0) <= (t.hour, t.minute) < (21, 30) and d["count"] < 5 and now - d["last"] > 3600
            and now - last_talk() > 300 and not soon and (data.get("sunrise") or {}).get("at", 0) < now and not busy())


def speak_up():
    if not may_speak() or not look() or playing():
        return False
    found = idea()
    if not found or not may_speak():
        return False
    name, text, yes = found
    text = own_words(name, text)
    if not may_speak():  # that took a few seconds
        return False
    d = today()
    d["used"].append(name)
    d.update(count=d["count"] + 1, last=time.time())
    offer.update(yes=yes, at=time.time(), text=re.sub(r"^(Hey )?Alex, (quick question\. )?", "", text))
    if yes == "ALARM":
        pet_skills.asked.update(gentle=True, at=time.time() + 20, again=0, replace=None)
    said_first(text)
    pet_skills.add_item("hello", time.time(), text)
    print(f"[HELLO] {name}: {text}", flush=True)
    import pet_journal
    pet_journal.write(f'you started talking by yourself: "{text[:90]}"')
    return True


def handle(message):
    """Answers to what she started, "be quiet", and questions about her memory. "yes" returns a command that is then carried out: ("DO", command)"""
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    if later["yes"] and 0 <= time.time() - later["at"] < 150:
        offer.update(later)
        later["yes"] = None
    low = re.sub(r"^(i said|i mean|luna|um+|uh+|well)\W+", "", low)
    if time.time() - offer["at"] < 120 and offer["yes"] == "ALARM" and re.match(r"(no|nope|nah|not|later|i don'?t)\b", low) and not re.search(r"\d", low):
        pet_skills.asked["at"] = 0  # no alarm wanted; what to say back is up to her AI
        offer["yes"] = None
        return None
    if time.time() - offer["at"] < 120 and offer["yes"] and offer["yes"] != "ALARM":
        yes = offer["yes"]
        if re.match(r"(yes|yeah|yep|yup|sure|okay|ok|alright|let's (go|do it)|why not|of course|i did)\b", low) and len(low.split()) <= 6:
            offer["yes"] = None
            return "DO", yes
        seconds, _ = pet_skills.duration(pet_skills.digits(low))
        if seconds and 60 <= seconds <= 3 * 3600 and len(low.split()) <= 12 and not re.search(r"\b(timer|alarm|remind|light|fan)\b", low):
            pet_skills.add_item("hello", time.time() + seconds, f"Hey Alex, it's been {pet_skills.spoken_duration(seconds)}. {offer['text']}")
            later.update(yes=yes, at=time.time() + seconds, text=offer["text"])
            offer["yes"] = None
            return f"Okay, I'll ask you again in {pet_skills.spoken_duration(seconds)}."
        # anything else ("not right now", "in ten minutes"): her AI knows what she asked and answers
    if re.search(r"\b(don'?t|do not|stop) (talk|talking|speak|speaking|bother|bothering|disturb|disturbing|interrupt|interrupting)( to)?( me)?\b|\bleave me alone\b|\b(be|stay) quiet (today|for today|until tomorrow)\b", low):
        today()["quiet"] = True
        pet_skills.save()
        return "Okay, I won't start talking by myself today. Call me if you need me."
    if re.search(r"\byou can (talk|speak)( to me)?( again)?\b", low):
        today()["quiet"] = False
        pet_skills.save()
        return "Yay! I'll say hi now and then."
    if re.search(r"\bhow (full|big) is your memory\b|\bhow much (memory|space) (do you have|is left)\b|\bis your memory full\b", low):
        with lock:
            n = len(data.get("facts", []))
        got, space = pet_archive.count()
        return (f"I know {n} thing{'' if n == 1 else 's'} about you, and I remember {got.get('chat', 0)} chats and {got.get('event', 0)} events. "
                f"That's {space / 1e6:.1f} megabytes of my 5 gigabytes, so there's plenty of room.")
    if re.search(r"\b(am i|do you know if i'?m|can you (see|tell) (if|that) i'?m) (here|in the room|home)\b", low):
        look()
        return random.choice(("Yes, I can hear you!", "Yep, you're talking to me.")) + (" I also notice when you use your lights or the fan." if room["signal"] else "")
    if re.search(r"\b(that'?s|this is) (very |really )?important\b", low) and data.get("facts"):
        with lock:
            newest = max(data["facts"], key=lambda f: f["at"])
            newest["important"] = True
            pet_skills.save()
        return "Got it, I'll never drop that one."
    return None


def watch():
    while True:
        time.sleep(30)
        try:
            pet_archive.prune()
            look()
            tidy()
            if pending and time.time() - last_talk() > 240 and not busy():
                write_diary()
            speak_up()
        except Exception as e:
            print(f"[MIND ERROR] {e!r}", flush=True)
