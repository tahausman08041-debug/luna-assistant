"""Extra desk pet skills that need no AI: timers, alarms, reminders, lists, maths,
conversions, news, dice, and the pet's own light.

handle(message) returns a reply or None. The ESP32 calls due() about once a second
(through llm_server's /due) to learn its light colour and whether something should ring.
"""
import json
import os
import random
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

import requests

DATA_FILE = os.path.expanduser("~/.pet_skills.json")
NEWS_FEED = "https://feeds.bbci.co.uk/news/world/rss.xml"
LATE = 600  # seconds; something that should have rung longer ago than this is dropped

lock = threading.RLock()
data = {"items": [], "lists": {}, "light": {"hue": 190, "sat": 100, "mode": "breathe"}}
try:
    with open(DATA_FILE) as f:
        data.update(json.load(f))
except (OSError, ValueError):
    pass


def save():
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, DATA_FILE)


# ---- Understanding numbers, durations and clock times ----
UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}


def digits(text):
    """'twenty five minutes' -> '25 minutes'"""
    text = re.sub(rf"\b({'|'.join(TENS)})[\s-]+({'|'.join(list(UNITS)[1:10])})\b",
                  lambda m: str(TENS[m.group(1).lower()] + UNITS[m.group(2).lower()]), text, flags=re.I)
    return re.sub(rf"\b({'|'.join([*TENS, *UNITS])})\b",
                  lambda m: str({**TENS, **UNITS}[m.group(1).lower()]), text, flags=re.I)


SECONDS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}
DURATION = re.compile(r"(\d+(?:\.\d+)?|an?|half an?)[\s-]*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b(\s+and a half)?", re.I)


def duration(msg):
    """(seconds, text without the duration) or (None, text)"""
    total = 0
    for n, unit, half in DURATION.findall(msg):
        size = SECONDS[unit.lower().rstrip("s")]
        n = n.lower()
        total += (0.5 if n.startswith("half") else 1 if n in ("a", "an") else float(n)) * size + (size / 2 if half else 0)
    return (int(total) or None), DURATION.sub("", msg)


CLOCK = re.compile(r"\b(?:at|for|by)\s+(\d{1,2})(?:[:. ](\d{2}))?\s*(a\.?\s?m\b\.?|p\.?\s?m\b\.?|o'?clock)?(?:\s+in the (morning|afternoon|evening)|\s+(at night|tonight))?", re.I)


def clock_time(msg, now):
    """The next time the clock shows what was asked for, or None"""
    msg = re.sub(r"\b(at|for|by) noon\b", r"\1 12 pm", msg, flags=re.I)
    msg = re.sub(r"\b(at|for|by) midnight\b", r"\1 12 am", msg, flags=re.I)
    m = CLOCK.search(msg)
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if hour > 23 or minute > 59:
        return None
    half = re.sub(r"[^apm]", "", (m.group(3) or "").lower())
    if m.group(4):
        half = "am" if m.group(4).lower() == "morning" else "pm"
    elif m.group(5):
        half = "pm" if hour != 12 else "am"
    tomorrow = re.search(r"\btomorrow\b", msg, re.I)
    if hour > 12 or half in ("am", "pm"):
        if half == "pm" and hour < 12:
            hour += 12
        if half == "am" and hour == 12:
            hour = 0
        options = [hour]
    else:  # "at 7": whichever comes first, but tomorrow means morning
        options = [hour % 12] if tomorrow else [hour % 12, hour % 12 + 12]
    day = now.replace(second=0, microsecond=0) + timedelta(days=1 if tomorrow else 0)
    times = [day.replace(hour=h, minute=minute) for h in options]
    return min(t if t > now or tomorrow else t + timedelta(days=1) for t in times)


def spoken_duration(seconds):
    seconds = max(1, int(seconds + 0.5))
    parts = []
    for name, size in (("hour", 3600), ("minute", 60), ("second", 1)):
        n, seconds = divmod(seconds, size)
        if n:
            parts.append(f"{n} {name}{'s' if n > 1 else ''}")
    return " and ".join(parts[:2])


def spoken_time(ts):
    t = datetime.fromtimestamp(ts)
    text = t.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    days = (t.date() - datetime.now().date()).days
    return text + (" tomorrow" if days == 1 else t.strftime(" on %A") if days > 1 else "")


# ---- Timers, alarms and reminders ----
def add_item(kind, at, text=""):
    with lock:
        data["items"].append({"kind": kind, "at": at, "text": text, "set": time.time()})
        data["items"].sort(key=lambda i: i["at"])
        save()


def to_you(text):
    """'call my mom' -> 'call your mom'"""
    swap = {"my": "your", "me": "you", "i": "you", "i'm": "you're", "mine": "yours", "myself": "yourself"}
    return " ".join(swap.get(w.lower(), w) for w in text.split())


# Alex's names: "wake up alarm" = sunrise and birds (pet_sunrise), "regular alarm" = it just rings. "Gentle" works too.
GENTLE = re.compile(r"^(?!.*\b(regular|normal|simple|plain)\b).*(\b(gentl\w*|gental|gentile|general alarm|sunrise|sun rise)\b|\bwake ?-?(me )?up\b|\bwakeup\b|\b(a ?way|wake|way|make) ?-?cup alarm\b)")


asked = {"gentle": False, "at": 0}  # set when we asked for the time of an alarm


def alarm_answer(message):
    """The answer to "What time do you want to wake up?": "7", "half past six", "6:30 am", "in 20 minutes" """
    if time.time() - asked["at"] > 120:
        return None
    low = digits(message).lower()
    if re.search(r"\b(needs?|takes?|cake|pizza|oven|love|hate)\b", low):
        return None  # about something else
    # "1:40 PM" is sometimes heard as "140 watt PM"
    low = re.sub(r"\b(\d{1,2})([0-5]\d)\b(?!\s*(minutes?|seconds?|hours?))", lambda t: f"{t.group(1)}:{t.group(2)}" if int(t.group(1)) < 24 else t.group(0), low)
    low = re.sub(r"(\d:\d\d)\s+\w+\s+([ap]\.? ?m\b)", r"\1 \2", low)
    if re.search(r"\b(never ?mind|cancel|forget it|no alarms?|nothing|don'?t want|stop)\b|^\W*no\b", low):
        asked["at"] = 0
        return "Okay, no alarm."
    low = re.sub(r"\bhalf past (\d{1,2})\b", r"\1:30", low)
    low = re.sub(r"\bquarter past (\d{1,2})\b", r"\1:15", low)
    low = re.sub(r"\bquarter to (\d{1,2})\b", lambda m: f"{(int(m.group(1)) - 2) % 12 + 1}:45", low)
    if len(low.split()) > 9 or re.search(r"\b(timer|light|fan|volume|song|play|surah|chapter|degrees|percent)\b", low):
        return None
    seconds, _ = duration(low)
    m = re.search(r"\b(\d{1,2})(?:[:. ](\d{2}))?\b", low)
    if not seconds and not m:
        # not a time: ask once or twice more, unless it is clearly something else
        if asked.get("again", 0) < 2 and len(low.split()) <= 6 and not re.search(r"\b(alarm|what|who|how|why|where|tell|turn|set|stop|open|make|good|mode|quiz|write|rock)\b", low):
            asked.update(again=asked.get("again", 0) + 1, at=time.time())
            return "Sorry, what time? Say it like: 6 30 AM."
        return None
    now = datetime.now()
    if seconds:
        at = now.timestamp() + seconds
    else:
        # people wake up in the morning: "7" means 7 AM unless told otherwise
        ap = re.search(r"\b(?:\d|\s)([ap])\.? ?m\b|\d ?([ap])\.? ?m\b", low)
        half = (ap.group(1) or ap.group(2)) + "m" if ap else "am" if "morning" in low else "pm" if re.search(r"\b(afternoon|evening|night|tonight)\b", low) else "am" if 4 <= int(m.group(1)) <= 11 else ""
        clock = f"{m.group(1)}:{m.group(2) or '00'}"
        when = clock_time(f"at {clock} {half}".strip() + (" tomorrow" if "tomorrow" in low else ""), now)
        if not when:
            return "I didn't get the time. Say it like: 6 30 AM."
        at = when.timestamp()
    asked["at"] = 0
    gone = asked.pop("replace", None)  # changing an alarm: the old one goes
    if gone:
        with lock:
            data["items"] = [i for i in data["items"] if not (i["kind"] == "alarm" and i["at"] == gone)]
    add_item("alarm", at, "gentle" if asked["gentle"] else "")
    if asked["gentle"]:
        return f"Wake-up alarm set for {spoken_time(at)}. {sunrise_note(at)}"
    return f"Regular alarm set for {spoken_time(at)}."


lights_lit = lambda: False  # set by pet_sunrise


def sunrise_note(at):
    left = at - time.time()
    if left < 1800 and lights_lit():
        return "Say good night, and the sunrise starts."
    if left >= 1800:
        return f"Your sunrise starts at {spoken_time(at - 1800)}. Good night!" if datetime.now().hour >= 20 or datetime.now().hour < 4 else f"Your sunrise starts at {spoken_time(at - 1800)}."
    return "The sunrise starts now."


def change_alarm(message):
    """"Change it to 6 15", "move my alarm to 7", "no, I said 6:15" """
    low = digits(message).lower()
    with lock:
        alarms = [i for i in data["items"] if i["kind"] == "alarm" and i["text"] != "again"]
    if not alarms:
        return None
    recent = [i for i in alarms if time.time() - i.get("set", 0) < 240]
    direct = re.search(r"\b(change|move|switch|edit|update|make)\b.*\balarm\b", low)
    follow = recent and re.match(r"\W*(no+\b\W*)*(change|move|make|set|switch) (it|that)\b|\W*no+\b.*\d|\W*(no+\W+)*(i said|i meant|not \d)", low)
    if not direct and not follow:
        return None
    if re.search(r"\b(volume|light|lights|fan|timer)\b", low):
        return None
    times = re.findall(r"(?:half past |quarter past |quarter to )?\d{1,2}(?:[:. ]?\d{2})?(?: ?[ap]\.? ?m\b)?(?: in the \w+)?", low)
    old = max(recent or alarms, key=lambda i: i.get("set", 0))
    if not times:
        asked.update(gentle=old["text"].startswith("gentle"), at=time.time(), again=0, replace=old["at"])
        return "To what time?"
    asked.update(gentle=old["text"].startswith("gentle"), at=time.time(), again=2, replace=old["at"])
    return alarm_answer(times[-1])


def timers(message):
    msg = digits(message)
    low = msg.lower()
    kinds = [k for k in ("timer", "alarm", "reminder") if k in low]
    now = datetime.now()
    if not kinds and re.fullmatch(r"\W*how (long|much( time)?) (is |do i have |have i got )?(left|remaining)\W*", low):
        kinds = ["timer"]

    if kinds and re.search(r"\b(cancel|stop|delete|remove|clear|turn off|cansel|council|consul|gan[sc]\w*|can ?s\w*l+\w*|don'?t want)\b", low):
        with lock:
            gone = [i for i in data["items"] if i["kind"] in kinds]
            data["items"] = [i for i in data["items"] if i["kind"] not in kinds]
            save()
        return f"Okay, cancelled your {kinds[0]}{'s' if len(gone) > 1 else ''}." if gone else f"You don't have any {kinds[0]}s."

    if kinds and re.search(r"\b(how (long|much)|what|when|which|any|show|list|left|check|do i have)\b", low) and not re.search(r"\bset\b", low):
        with lock:
            mine = [i for i in data["items"] if i["kind"] in kinds]
        if not mine:
            return f"You don't have any {kinds[0]}s."
        said = []
        for i in mine[:4]:
            if i["kind"] == "timer":
                said.append(f"{spoken_duration(i['at'] - time.time())} left on your {i['text'] + ' ' if i['text'] else ''}timer")
            else:
                said.append(("to " + i["text"] + " at " if i["text"] and i["kind"] != "alarm" else "a wake-up alarm at " if i["text"] else "an alarm at ") + spoken_time(i["at"]))
        return "You have " + ", and ".join(said) + "."

    m = re.search(r"\bremind me\b(.*)", msg, re.I)
    if m or re.search(r"\bset (a |an )?reminder\b", low):
        rest = m.group(1) if m else re.sub(r".*?\breminder\b", "", msg, flags=re.I)
        seconds, without = duration(rest)
        at = time.time() + seconds if seconds else None
        if not at:
            when = clock_time(rest, now)
            at = when.timestamp() if when else None
            without = CLOCK.sub("", rest)
        what = re.sub(r"\b(tomorrow|tonight|today|in|after)\b\s*(?=$|[.,!]|to\b|about\b)", "", without.strip(" .,!"), flags=re.I)
        what = re.sub(r"^\W*(?:(?:in|after|at|tomorrow|today)\s+)*(?:to|about|that|for)\s+", "", what, flags=re.I).strip(" .,!")
        if not at:
            return "When should I remind you? Say it like: remind me to drink water in 20 minutes."
        add_item("reminder", at, to_you(what))
        return f"Okay, I'll remind you{' to ' + to_you(what) if what else ''} {'in ' + spoken_duration(seconds) if seconds else 'at ' + spoken_time(at)}."

    if "alarm" in low or re.search(r"\bwake me( up)?\b|\bgentle (wake|sunrise)|\bsunrise (at|for)\b", low):
        seconds, _ = duration(msg)
        when = None if seconds else clock_time(msg, now)
        if not seconds and not when and re.search(r"\b(test|try|demo)\b", low):
            return None  # pet_sunrise shows it
        if not seconds and not when:
            asked.update(gentle=bool(GENTLE.search(low)), at=time.time(), again=0, replace=None)
            return "What time do you want to wake up?" if asked["gentle"] else "What time should I set it for?"
        told = re.search(r"\b(?:\d|\s)?[ap]\.? ?m\b|\d ?[ap]\.? ?m\b|\b(morning|afternoon|evening|night|tonight|noon)\b", low)
        if when and GENTLE.search(low) and not told and 16 <= when.hour <= 23:
            c = CLOCK.search(msg)
            if c and 4 <= int(c.group(1)) <= 11:  # waking up at "6:15" means the morning
                when = clock_time(f"at {int(c.group(1))}:{c.group(2) or '00'} am", now)
        at = time.time() + seconds if seconds else when.timestamp()
        # "gentle alarm" / "wake me up gently": the lights slowly come on first (pet_sunrise). Any other alarm just rings.
        if GENTLE.search(low):
            add_item("alarm", at, "gentle")
            return f"Wake-up alarm set for {spoken_time(at)}. {sunrise_note(at)}"
        add_item("alarm", at)
        return f"Regular alarm set for {spoken_time(at)}."

    if "timer" in low or re.match(r"\s*(set|start)\b.*\b(minutes?|seconds?|hours?)\b", low):
        seconds, without = duration(msg)
        if not seconds:
            return "How long should the timer be?"
        name = re.search(r"\b(\w+) timer\b", without, re.I)
        name = name.group(1).lower() if name and name.group(1).lower() not in ("a", "an", "the", "set", "start", "my", "another", "new", "me") else ""
        add_item("timer", time.time() + seconds, name)
        return f"Okay, {spoken_duration(seconds)}, starting now."
    return None


# ---- Lists ----
def lists(message):
    m = re.search(r"\b(?:my |the )?(shopping|grocery|groceries|to[- ]?do|task) list\b", message, re.I)
    if not m:
        return None
    name = "shopping" if m.group(1).lower().startswith(("shop", "groc")) else "to-do"
    low = message.lower()
    with lock:
        items = data["lists"].setdefault(name, [])
        add = re.search(r"\b(?:add|put)\s+(.+?)\s+(?:to|on|in|into)\s+(?:my |the )?(?:shopping|grocery|groceries|to[- ]?do|task) list", message, re.I)
        if add:
            new = [w.strip() for w in re.split(r",\s*(?:and\s+)?|\s+and\s+", add.group(1)) if w.strip()]
            items.extend(new)
            save()
            return f"Added {' and '.join(new)} to your {name} list."
        if re.search(r"\b(clear|empty|delete everything)\b", low):
            items.clear()
            save()
            return f"Your {name} list is empty now."
        out = re.search(r"\b(?:remove|delete|take|cross)\s+(.+?)\s+(?:from|off)\b", message, re.I)
        if out:
            gone = [i for i in items if i.lower() == out.group(1).lower()] or [i for i in items if out.group(1).lower() in i.lower()][:1]
            for i in gone:
                items.remove(i)
            save()
            return f"Removed {gone[0]}." if gone else f"{out.group(1)} isn't on your {name} list."
        return f"On your {name} list: {', '.join(items)}." if items else f"Your {name} list is empty."


# ---- Maths and conversions ----
def number(x):
    return f"{x:,.0f}" if abs(x - round(x)) < 1e-9 else f"{x:,.2f}".rstrip("0").rstrip(".")


CONVERT = {  # unit -> (kind, size in the kind's base unit)
    "kilometer": ("length", 1000), "km": ("length", 1000), "meter": ("length", 1), "centimeter": ("length", .01), "cm": ("length", .01),
    "millimeter": ("length", .001), "mm": ("length", .001), "mile": ("length", 1609.344), "foot": ("length", .3048), "feet": ("length", .3048),
    "inch": ("length", .0254), "inche": ("length", .0254), "yard": ("length", .9144),
    "kilogram": ("weight", 1), "kilo": ("weight", 1), "kg": ("weight", 1), "gram": ("weight", .001), "pound": ("weight", .45359237),
    "ounce": ("weight", .028349523), "tola": ("weight", .0116638), "liter": ("volume", 1), "litre": ("volume", 1),
    "milliliter": ("volume", .001), "ml": ("volume", .001), "gallon": ("volume", 3.785411784), "cup": ("volume", .2365882365),
}


def unit(word):
    word = word.lower().replace("metre", "meter")
    return CONVERT.get(word) or CONVERT.get(word.rstrip("s"))


def maths(message):
    low = digits(message).lower().replace(",", "")
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:degrees?\s*)?(celsius|fahrenheit)\s+(?:to|in|into)\s+(celsius|fahrenheit)", low)
    if m and m.group(2) != m.group(3):
        x = float(m.group(1))
        y = x * 9 / 5 + 32 if m.group(2) == "celsius" else (x - 32) * 5 / 9
        return f"{number(x)} {m.group(2).capitalize()} is {number(round(y, 1))} {m.group(3).capitalize()}."
    m = re.search(r"(\d+(?:\.\d+)?)\s*([a-z]+)\s+(?:to|in|into)\s+([a-z]+)\b", low)
    n, a, b = (float(m.group(1)), m.group(2), m.group(3)) if m else (0, "", "")
    if not m:
        m = re.search(r"\bhow many\s+([a-z]+)\s+(?:are |is )?(?:there )?in\s+(?:(\d+(?:\.\d+)?)|an?)\s*([a-z]+)", low)
        if m:
            n, a, b = float(m.group(2) or 1), m.group(3), m.group(1)
    if m and unit(a) and unit(b) and unit(a)[0] == unit(b)[0]:
        return f"{number(n)} {a} is {number(n * unit(a)[1] / unit(b)[1])} {b}."
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d+(?:\.\d+)?)", low)
    if m:
        return f"That's {number(float(m.group(1)) * float(m.group(2)) / 100)}."
    m = re.search(r"\bsquare root of\s+(\d+(?:\.\d+)?)", low)
    if m:
        return f"That's {number(float(m.group(1)) ** 0.5)}."
    if not re.match(r"\s*(what('s| is)|how much is|calculate|work out|\d)", low):
        return None
    for pattern, op in ((r"\bmultiplied by\b|\btimes\b|\binto\b|(?<=\d)\s*[x×]\s*(?=\d)", "*"), (r"\bdivided by\b|\bover\b|÷", "/"), (r"\bplus\b", "+"), (r"\bminus\b", "-")):
        low = re.sub(pattern, op, low)
    m = re.search(r"\d+(?:\.\d+)?(?:\s*[-+*/]\s*\d+(?:\.\d+)?){1,6}(?=\s*(?:[=?.!]|equals?|$))", low)
    if not m:
        return None
    tokens = re.findall(r"\d+(?:\.\d+)?|[-+*/]", m.group(0))
    total, sign, term = 0.0, 1, float(tokens[0])
    for op, value in zip(tokens[1::2], map(float, tokens[2::2])):
        if op == "*":
            term *= value
        elif op == "/":
            if not value:
                return "You can't divide by zero, nice try!"
            term /= value
        else:
            total, sign, term = total + sign * term, (1 if op == "+" else -1), value
    return f"That's {number(total + sign * term)}."


# ---- Fun and news ----
def fun(message):
    low = message.lower()
    if re.search(r"\b(flip|toss) a coin\b|\bheads or tails\b", low):
        return f"It's {random.choice(['heads', 'tails'])}!"
    if re.search(r"\broll (a|the|some) dic?e\b", low):
        return f"You got a {random.randint(1, 6)}!"
    m = re.search(r"\b(?:random|pick a) number\b(?:.*?(\d+)\D+(\d+))?", digits(low))
    if m:
        a, b = sorted((int(m.group(1) or 1), int(m.group(2) or 100)))
        return f"{random.randint(a, b)}!"
    if re.search(r"\b(the|any|latest|today's) (news|headlines)\b", low) and len(low.split()) <= 8:
        try:
            r = requests.get(NEWS_FEED, timeout=8)
            r.raise_for_status()
            titles = [i.findtext("title", "").strip() for i in ET.fromstring(r.content).iter("item")][:3]
        except (requests.RequestException, ET.ParseError) as e:
            print(f"[NEWS ERROR] {e}", flush=True)
            return "Sorry, I can't get the news right now."
        return "Here's the news from the BBC. " + ". ".join(titles) + "."
    if re.search(r"\bwhat can you do\b|^help\W*$", low):
        return ("I can do your lights, fan and volume, play acapellas or a surah, do disco mode, time your studying, set timers, alarms and reminders, keep lists, "
                "do maths, tell the time, weather, news and prayer times, look things up, or just chat.")
    return None


# ---- The pet's own light ----
HUES = {"red": 0, "orange": 25, "yellow": 50, "green": 120, "cyan": 180, "turquoise": 170, "blue": 235, "purple": 275, "violet": 275, "pink": 325, "magenta": 300}


def own_light(message):
    low = message.lower()
    if not re.search(r"\b(your|pet'?s?) (own )?(light|led|colou?r|glow|rgb)\b|\brainbow mode\b", low) or low.startswith(("what", "why")):
        return None
    light = data["light"]
    if re.search(r"\b(rainbow|party|disco)\b", low):
        light["mode"] = "normal" if re.search(r"\b(stop|off)\b", low) else "rainbow"
        light["mode"] = "breathe" if light["mode"] == "normal" else light["mode"]
        reply = "Rainbow mode!" if light["mode"] == "rainbow" else "Okay, back to normal."
    elif re.search(r"\boff\b", low):
        light["mode"], reply = "off", "Okay, my light stays off when I'm resting."
    elif re.search(r"\bwhite\b", low):
        light.update(sat=0, mode="breathe")
        reply = "How do I look in white?"
    else:
        color = next((c for c in HUES if re.search(rf"\b{c}\b", low)), None)
        if not color and not re.search(r"\bon\b", low):
            return "What colour should I be?"
        light["mode"] = "breathe"
        if color:
            light.update(hue=HUES[color], sat=100)
        reply = f"Ooh, I like {color}!" if color else "My light is back on."
    with lock:
        save()
    return reply


def handle(message):
    for skill in (own_light, change_alarm, timers, lists, maths, fun):
        reply = skill(message)
        if reply:
            return reply
    return None


def awake():
    """Alex talked or used the panel: no more backup alarms. Returns whether there were any."""
    with lock:
        left = [i for i in data["items"] if not (i["kind"] == "alarm" and i["text"] == "again" and i["at"] - time.time() < 600)]
        gone = len(left) < len(data["items"])
        if gone:
            data["items"] = left
            save()
    return gone


def due(now=None, dim=True, wake=False):
    """'hue,saturation,mode,night,wake|kind|what to say' (the last two are empty when nothing rings)"""
    now = now or time.time()
    kind = text = ""
    with lock:
        # "do" items are commands for later, pet_more carries those out
        for item in [i for i in data["items"] if i["kind"] != "do" and i["at"] <= now]:
            data["items"].remove(item)
            save()
            if now - item["at"] > LATE:
                print("missed:", item, flush=True)
                continue
            kind = item["kind"]
            if kind == "alarm" and item["text"].startswith("gentle"):
                # three soft chimes while the birds sing on; the real alarm only follows if Alex says nothing
                kind = "gentle"
                text = f"Good morning Alex. It's {spoken_time(now)}. Say I'm awake, or the loud alarm comes in a minute." if item["text"] == "gentle" else "Good morning Alex. This was only a test."
                if item["text"] == "gentle":
                    add_item("alarm", item["at"] + 75, "again")
                    add_item("alarm", item["at"] + 300, "again")
            elif kind == "timer":
                text = f"Your {item['text'] + ' ' if item['text'] else ''}timer is done!"
            elif kind == "alarm":
                text = f"Good morning! It's {spoken_time(now)}." if 4 <= datetime.fromtimestamp(now).hour < 12 else f"Hey, it's {spoken_time(now)}."
            elif kind in ("study", "bed", "hello", "news", "care"):
                text = item["text"]
            else:
                text = "Reminder: " + (item["text"] or "you asked me to remind you") + "."
            break
        light = data["light"]
        hour = datetime.fromtimestamp(now).hour
        return f"{light['hue']},{light['sat']},{light['mode']},{int(dim and (hour >= 23 or hour < 7))},{int(wake)}|{kind}|{text}"
