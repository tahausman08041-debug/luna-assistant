"""Keeps Luna's scripts and her AI in step: what "it", "again" and "I said ..." are about, and what is going on right now."""
import re
import time
from datetime import datetime

import pet_skills

last = {"thing": None, "at": 0, "command": "", "command_at": 0, "method": None}
OFF = {"song": "stop the music", "surah": "stop the music", "sounds": "stop the music", "disco": "stop disco", "fan": "turn off the fan", "strip": None}
ON = {"fan": "turn on the fan", "disco": "disco mode"}
LASTS = {"song": 5400, "surah": 5400, "sounds": 5400, "disco": 1800}  # seconds; the others 3 minutes


def thing():
    return last["thing"] if last["thing"] and time.time() - last["at"] < LASTS.get(last["thing"], 180) else None


def once(message):
    """"Cozy mode. Cozy mode." is said once"""
    parts = [p.strip() for p in re.findall(r"[^.!?]+[.!?]*", message) if p.strip(" .!?")]
    seen, keep = set(), []
    for p in parts:
        key = re.sub(r"\W+", " ", p.lower()).strip()
        if key not in seen:
            seen.add(key)
            keep.append(p)
    return " ".join(keep) if len(keep) < len(parts) else message


NAME = re.compile(r"\b[A-Z][\w'.-]*(?:\s+(?:of |the |al-|bin |ibn )?[A-Z][\w'.-]*)*")
NOT_NAMES = set("Who What When Where Which Why How Is Are Was Were Do Does Did Can The A An It He She They I In On At As And But Hey Okay Tell So Yes No Luna Alex".split())
asked = {"question": "", "person": "", "topic": "", "at": 0}


def names(text):
    """Names in a sentence: "Who is the prime minister of Japan?" -> ["Japan"]"""
    found = []
    for n in NAME.findall(text):
        words = n.strip(" .'").split()
        while words and words[0] in NOT_NAMES:
            words = words[1:]
        if words:
            found.append(" ".join(words))
    return found


def about_what(question, answer):
    """Remembers who and what a looked up question was about, for "how old is she?" and "what about India?" """
    q, a = names(question), names(answer)
    who = re.search(r"\bwho\b", question, re.I)
    asked.update(question=question, at=time.time(), topic=q[-1] if q else a[0] if a else "",
                 person=(q[-1] if who and re.match(r"\W*who(?:'s| is| was)\s+[A-Z]", question) and q else a[0] if who and a else q[-1] if q else ""))


def full_question(message):
    """"How old is she?" -> "How old is Sanae Takaichi?". Only within 3 minutes of the question before."""
    if time.time() - asked["at"] > 180 or len(message.split()) > 10:
        return message
    m = re.match(r"\W*(?:and |so |okay )?(?:what|how) about (?:in |the )?(.+?)\W*$", message, re.I)
    old = names(asked["question"])
    if m and old and not re.match(r"(you|me|it|that|this|now|today|tomorrow|him|her)\b", m.group(1), re.I):
        return asked["question"].replace(old[-1], m.group(1))
    if not re.match(r"\W*(?:and |so |okay )?(who|what|when|where|which|how|is|was|did|does|are|were|has)\b", message, re.I) or names(message):
        return message
    if asked["person"] and re.search(r"\b(he|she|him|her|his|hers)\b", message, re.I):
        new = re.sub(r"\b(?:his|her)\b(?=\s+\w)", asked["person"] + "'s", message, count=1, flags=re.I)
        return new if new != message else re.sub(r"\b(?:he|she|him|her)\b", asked["person"], message, count=1, flags=re.I)
    if asked["topic"] and not re.search(r"\b(is it (raining|cold|hot|sunny|late)|time is it|day is it|(turn|switch) it)\b", message, re.I):
        new = re.sub(r"\bits\b(?=\s+\w)", asked["topic"] + "'s", message, count=1, flags=re.I)
        return new if new != message else re.sub(r"\b(?:it|there)\b", asked["topic"], message, count=1, flags=re.I)
    return message


def follow(message):
    """The full command for a short follow-up, or the message as it was"""
    message = once(message)
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("\u2019", "'"))
    if last["method"] in ("life", "quiz") and time.time() - last["command_at"] < 90:
        return message  # an answer to a drill or quiz question
    message = full_question(message)
    now = thing()
    m = re.fullmatch(r"(?:no[, ]+)*(?:i said|i meant|i mean)[, ]+(.{4,})", low)
    if m and not re.fullmatch(r"[\d% ]+|(no|yes|nothing|it|that|stop)\b.*", m.group(1)):
        return m.group(1)
    if re.fullmatch(r"(please )?((turn|switch|shut|put) )?(it|that|this)( back)? off( please| now)?|(turn|switch|shut) off (it|that|this)|(stop|cancel|end) (it|that|this)( please| now)?", low):
        if now and now.startswith("light "):
            return f"turn off {now}"
        return OFF.get(now) or message
    if re.fullmatch(r"(please )?(turn|switch|put) (it|that|this)( back)? on( again| please| now)?|(turn|switch) (back )?on (it|that)( again)?", low):
        if now and now.startswith("light "):
            return f"turn on {now}"
        return ON.get(now) or message
    if now == "fan" and re.fullmatch(r"(a (bit|little) )?(faster|slower|more|less|higher|lower)( please)?", low):
        return "turn the fan " + ("up" if re.search(r"faster|more|higher", low) else "down")
    if now == "volume" and re.fullmatch(r"(a (bit|little) )?(more|louder|higher|less|quieter|lower|softer)( please)?", low):
        return "volume " + ("up" if re.search(r"more|louder|higher", low) else "down")
    if re.fullmatch(r"(do (it|that) again|same again|again please)", low) and last["command"] and time.time() - last["command_at"] < 180:
        return last["command"]
    return message


def note(message, reply, method):
    """After every answer: what was it about?"""
    low, said = message.lower(), (reply or "").lower()
    about = None
    light = re.search(r"\b(?:room )?light (\d)\b", low)
    if method == "quran" or "stopped the surah" in said:
        about = "surah"
    elif method == "extra" and re.search(r"\bstop by themselves\b|\bsounds?\b|\bnoise\b", said):
        about = "sounds"
    elif method == "disco":
        about = "disco"
    elif method == "music" and re.search(r"here comes|your playlist|next one", said):
        about = "song"
    elif method == "volume":
        about = "volume"
    elif re.search(r"\bfan\b", low) and method in ("device", "setting"):
        about = "fan"
    elif light and method in ("device", "setting"):
        about = f"light {light.group(1)}"
    if about:
        last.update(thing=about, at=time.time())
    elif method not in ("small_talk", "chat", "time_weather", "fact", "web"):
        if last["thing"] not in LASTS:
            last["thing"] = None
    last.update(command=message, command_at=time.time(), method=method)
    if method in ("fact", "web") and not re.search(r"couldn't find", said):
        about_what(message, reply)


def noise(message, talking):
    """A scrap that isn't aimed at her ("Blah.", "For you."). talking = she was chatting a moment ago, then short answers are normal"""
    words = re.findall(r"[a-z']+", message.lower())
    return not talking and len(words) <= 3 and "?" not in message and not re.search(r"\b(i|i'm|im|feel|sad|help|luna|why|what|who|how|when|where|tell|help|explain|define)\b", message.lower())


room = None  # set by llm_server: what is switched on
WHEN = re.compile(r"\b(time|day|date|today|tonight|tomorrow|morning|evening|weekend|school|late|early|sleep|bed|lunch|dinner|breakfast|eat|plans?|should i do|bored|study|exam)\b", re.I)
HERE = re.compile(r"\b(doing|happening|going on|room|lights?|fan|playing|status|running)\b", re.I)
ALARM = re.compile(r"\b(alarm|wake|sleep|bed|tomorrow)\b", re.I)


def live(message=""):
    """Everything going on right now, short, for her AI with EVERY question (Alex: "the llm should know everything")"""
    import pet_guard
    n, now = datetime.now(), time.time()
    facts = [f"it is {n.strftime('%A %d %B, %I:%M %p').replace(' 0', ' ')}"]
    try:
        facts.append(room() if room else "")
    except Exception as e:
        print(f"[ROOM] {e!r}"[:120], flush=True)
    playing = {"song": "an acapella is playing", "surah": "Quran recitation is playing", "sounds": "nature sounds are playing", "disco": "disco mode is on"}.get(thing())
    facts.append(playing or "nothing is playing")
    with pet_skills.lock:
        items = sorted((i for i in pet_skills.data["items"] if i["at"] > now - 60), key=lambda i: i["at"])
        plan = list(pet_skills.data.get("plan", []))
        notes = [x["text"] for x in pet_skills.data.get("notes", [])[-2:]]
    names = {"alarm": "alarm", "gentle": "wake-up alarm", "timer": "timer", "reminder": "reminder"}
    coming = [f"{names[i['kind']]} {pet_skills.spoken_time(i['at'])}" + (f" ({i['text'][:30]})" if i.get("text") and i["text"] not in ("gentle", "again") and i["kind"] != "gentle" else "")
              for i in items if i["kind"] in names][:4]
    facts.append("coming up: " + ", ".join(coming) if coming else "no alarms, timers or reminders set")
    try:
        import pet_study
        facts.append((pet_study.next_step("how long until the break") or "").replace(" Say focus mode to start one.", "") or "Alex is NOT in a study session right now, so there is no break coming")
        facts.append(f"studied {round(pet_study.studied(n.date()) / 60)} minutes today")
    except Exception:
        pass
    try:
        import pet_gym
        gy = pet_gym.live()
        if gy and re.search(r"\b(gym|workout|train|exercise|weight|muscle|protein|lift)\b", message, re.I):
            facts.append(gy)
    except Exception:
        pass
    try:
        import pet_tests
        t = pet_tests.live()
        if t:
            facts.append(t)
    except Exception:
        pass
    if plan:
        facts.append("planned: " + ", ".join(f"{datetime.fromtimestamp(p['at']).strftime('%I:%M %p').lstrip('0')} {p['command']}" for p in plan[:3]))
    if pet_guard.locked():
        facts.append("Alex is away and the room is LOCKED")
    elif pet_guard.away():
        facts.append("Alex said he left (room unlocked)")
    try:
        import pet_stats
        a, b, said = pet_stats.span("today")
        used = sum(pet_stats.on_time(t, a, b) / 3600 * pet_stats.WATTS[t] / 1000 for t in pet_stats.THINGS)
        facts.append(f"room electricity today about {used:.2f} units, roughly {round(used * pet_stats.RS_PER_UNIT)} rupees")
    except Exception:
        pass
    if re.search(r"\bbirthday\b", message, re.I):  # she mixed up whose birthday and how far away it is
        import pet_skills as ps
        m = None
        for f in ps.data.get("facts", []):
            m = m or re.search(r"(\d{1,2})(?:st|nd|rd|th)? (january|february|march|april|may|june|july|august|september|october|november|december)", f.get("text", ""), re.I)
        if m:
            b = datetime.strptime(f"{m.group(1)} {m.group(2).title()} {n.year}", "%d %B %Y")
            if b.date() < n.date():
                b = b.replace(year=n.year + 1)
            days = (b.date() - n.date()).days
            facts.append(f"Alex's birthday is {b.strftime('%d %B').lstrip('0')}" + (", that's TODAY" if days == 0 else f", in {days} days"))
        facts.append("your own birthday is 13 December (you were switched on in 2026)")
    if notes and re.search(r"\b(note|notes|wrote|write|remember|message|messages)\b", message, re.I):  # cut-off notes confused her
        facts.append("latest notes: " + " | ".join(t[:40] for t in notes))
    try:
        if not re.search(r"\b(happen\w*|did|why|who|earlier|just now|last|before|changed|switched|turned)\b", message, re.I):
            raise ValueError("not asked")  # recent events only when the question is about them, else she rambles about them
        import json, os
        last = list(dict.fromkeys(e["text"][:70] for e in json.load(open(os.path.expanduser("~/.luna_events.json")))[-6:]))[-3:]
        if last:
            facts.append("just happened: " + " | ".join(last))
    except Exception:
        pass
    return "(Live facts, use them only if the question needs them, never list them: " + "; ".join(f for f in facts if f) + ".) "


def situation(message=""):
    """Her AI always gets the live facts (Alex: "the llm should know everything")"""
    return live(message)


def situation_old(message=""):
    """What the AI should know about this moment, but only when the question is about that: a small AI repeats everything it is given"""
    when, here, wake = WHEN.search(message), HERE.search(message), ALARM.search(message)
    studying = re.search(r"\b(study|studying|session|break|pomodoro|focus|time left|how long (left|more|until|till))\b", message, re.I)
    power = re.search(r"\b(electricity|energy|units?|watts?|bill|cost|how long .* on)\b", message, re.I)
    if not (when or here or wake or studying or power):
        return ""
    n = datetime.now()
    facts = [f"it is {n.strftime('%A')}, {n.strftime('%I:%M %p').lstrip('0')}"]
    with pet_skills.lock:
        items = list(pet_skills.data["items"])
    alarm = next((i for i in items if i["kind"] == "alarm"), None)
    if wake:
        facts.append("next alarm " + pet_skills.spoken_time(alarm["at"]) if alarm else "no alarm is set")
    if here:
        playing = {"song": "an acapella was playing", "surah": "Quran recitation was playing", "sounds": "nature sounds were playing", "disco": "disco lights were on"}.get(thing())
        facts.append(playing or "nothing is playing")
        facts.append("you are sitting on the desk, chatting with Alex")
        timers = sum(i["kind"] == "timer" for i in items)
        if timers:
            facts.append(f"{timers} timer running")
        if any(i["kind"] == "study" for i in items):
            facts.append("Alex is in a study session")
        if room:
            try:
                facts.append(room())
            except Exception as e:
                print(f"[ROOM] {e!r}"[:120], flush=True)
    if studying:  # the real study timer, so she never guesses break times
        try:
            import pet_study
            facts.append(pet_study.next_step("how long until the break") or "no study session is running")
        except Exception as e:
            print(f"[CONTEXT] {e!r}"[:120], flush=True)
    if power:
        try:
            import pet_stats
            a, b, said = pet_stats.span(message.lower())
            facts.append(pet_stats.energy(message.lower(), a, b, said))
        except Exception as e:
            print(f"[CONTEXT] {e!r}"[:120], flush=True)
    return "(Right now: " + "; ".join(facts) + ".) "
