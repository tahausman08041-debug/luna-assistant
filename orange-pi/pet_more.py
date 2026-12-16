"""More desk pet skills: facts, dictionary, currency, world clocks, prayer times,
delayed commands, a morning briefing and a small game. None of them use the AI.

llm_server calls setup() once with the functions these skills need from it.
"""
import math
import random
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, available_timezones

import requests

import pet_skills

WEB = {"User-Agent": "desk-pet/1.0 (home voice assistant)"}
run_command = weather = location = enabled = None
last_reply = {"text": ""}


def setup(run, weather_now, where, is_enabled):
    """run(command) -> reply, weather_now() -> text, where() -> (lat, lon), is_enabled(feature) -> bool"""
    global run_command, weather, location, enabled
    run_command, weather, location, enabled = run, weather_now, where, is_enabled
    threading.Thread(target=every_few_seconds, daemon=True).start()


def get_json(url, **params):
    r = requests.get(url, params=params, headers=WEB, timeout=8)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json()


# ---- Facts ----
def sentences(text, limit=260):
    text = re.sub(r"\s*\([^()]*\)", "", text)  # brackets are tedious to listen to
    out = ""
    for s in re.split(r"(?<=[a-z0-9\"')][.!?])\s+(?=[A-Z])", text):
        if out and len(out) + len(s) > limit:
            break
        out = (out + " " + s).strip()
    return out


def facts(message):
    m = re.match(r"\s*(?:(?:can you |please )?tell me (?:about|who|what)|who(?:'s| is| was| were)|what(?:'s| is| are| was))\s+(?:is |was |are )?(.+?)[?.!\s]*$", message, re.I)
    if not m:
        return None
    topic = re.sub(r"^(the|a|an)\s+", "", m.group(1), flags=re.I)
    # personal, opinion and "how/why" style questions are for the AI
    if len(topic.split()) > 5 or re.search(r"\b(you|your|my|me|i|we|this|that|it|up|best|better|favou?rite|between|difference|new|today|now|happening|if|should|going|wrong)\b", topic, re.I):
        return None
    found = get_json("https://en.wikipedia.org/w/api.php", action="query", format="json", generator="search", gsrsearch=topic,
                     gsrlimit=1, prop="extracts|pageprops", exintro=1, explaintext=1, exsentences=3, redirects=1)
    pages = list(((found or {}).get("query") or {}).get("pages", {}).values())
    if not pages or "disambiguation" in pages[0].get("pageprops", {}):
        return None
    title_words = set(re.findall(r"\w+", pages[0]["title"].lower()))
    asked = {w for w in re.findall(r"\w+", topic.lower()) if len(w) > 2 and w not in ("the", "and", "for")}
    if not asked or len(title_words & asked) * 2 < len(asked):
        return None  # it found something else
    text = pages[0].get("extract", "").lower()
    if any(w not in title_words and w not in text for w in asked):
        return None  # page is about something else (density of water -> "Water"): let her AI answer
    return sentences(pages[0].get("extract", "")) or None


def dictionary(message):
    m = re.search(r"\bspell (?:the word )?([a-z'-]+)\W*$", message, re.I) or re.search(r"\bhow do you spell ([a-z'-]+)", message, re.I)
    if m:
        return f"{m.group(1)}: {', '.join(m.group(1).upper())}."
    m = (re.search(r"\b(?:define|definition of|meaning of)\s+(?:the word )?([a-z-]+)\W*$", message, re.I)
         or re.search(r"\bwhat does (?:the word )?([a-z-]+) mean\b", message, re.I))
    if not m or m.group(1).lower() in ("that", "it", "this"):
        return None
    found = get_json("https://api.dictionaryapi.dev/api/v2/entries/en/" + m.group(1).lower())
    if not found:
        return f"I couldn't find {m.group(1)} in the dictionary."
    meaning = found[0]["meanings"][0]
    return f"{m.group(1).capitalize()}, {meaning['partOfSpeech']}: {meaning['definitions'][0]['definition']}"


MONEY = {"dollar": "USD", "usd": "USD", "rupee": "PKR", "pkr": "PKR", "euro": "EUR", "pound": "GBP", "riyal": "SAR", "dirham": "AED",
         "yen": "JPY", "yuan": "CNY", "lira": "TRY", "taka": "BDT"}
rates = {"at": 0, "usd": {}}


def currency(message):
    low = pet_skills.digits(message).lower().replace(",", "")
    names = "|".join(MONEY)
    m = re.search(rf"(\d+(?:\.\d+)?)\s*(thousand|million)?\s*(?:us |american |pakistani |saudi |british |turkish )?({names})s?\s+(?:to|in|into)\s+(?:us |american |pakistani |saudi |british |turkish )?({names})s?\b", low)
    if not m:
        m2 = re.search(rf"\b(?:how much is|what(?:'s| is)) (?:a|the|one)\s+({names})\b(?:.*?\b(?:to|in)\s+(?:\w+ )?({names})s?\b)?", low)
        if not m2 or (m2.group(1) == "pound" and not m2.group(2)):
            return None
        amount, a, b = 1.0, m2.group(1), m2.group(2) or "rupee"
    else:
        amount = float(m.group(1)) * {"thousand": 1e3, "million": 1e6}.get(m.group(2), 1)
        a, b = m.group(3), m.group(4)
    if MONEY[a] == MONEY[b]:
        return None
    if time.time() - rates["at"] > 6 * 3600:
        rates["usd"] = get_json("https://open.er-api.com/v6/latest/USD")["rates"]
        rates["at"] = time.time()
    value = amount / rates["usd"][MONEY[a]] * rates["usd"][MONEY[b]]
    plural = lambda n, w: w if n == 1 or w in ("yen", "yuan", "taka", "usd", "pkr") else w + "s"
    return f"{pet_skills.number(amount)} {plural(amount, a)} is about {pet_skills.number(round(value, 2 if value < 100 else 0))} {plural(value, b)}."


CITIES = {z.split("/")[-1].replace("_", " ").lower(): z for z in sorted(available_timezones()) if "/" in z and not z.startswith(("Etc", "SystemV"))}
CITIES.update({"mecca": "Asia/Riyadh", "makkah": "Asia/Riyadh", "medina": "Asia/Riyadh", "madinah": "Asia/Riyadh", "islamabad": "Asia/Karachi", "lahore": "Asia/Karachi",
               "new york": "America/New_York", "california": "America/Los_Angeles", "america": "America/New_York", "england": "Europe/London", "uk": "Europe/London",
               "japan": "Asia/Tokyo", "china": "Asia/Shanghai", "india": "Asia/Kolkata", "saudi arabia": "Asia/Riyadh", "germany": "Europe/Berlin", "turkey": "Europe/Istanbul",
               "australia": "Australia/Sydney", "canada": "America/Toronto", "france": "Europe/Paris"})


def world_clock(message):
    m = re.search(r"\btime\b.*?\bin\s+([a-z .]+?)\W*$", message, re.I)
    zone = m and CITIES.get(re.sub(r"\s*\b(right now|now)$", "", m.group(1).lower()).strip())
    if not zone:
        return None
    there = datetime.now(ZoneInfo(zone))
    place = re.sub(r"\s*\b(right now|now)$", "", m.group(1).strip(), flags=re.I).title()
    return f"It's {there.strftime('%I:%M %p').lstrip('0')} on {there.strftime('%A')} in {place}."


# ---- Distances and weather elsewhere ----
def place(name):
    """(name, lat, lon) of the best known place called that"""
    name = re.sub(r"^(the|my|our)\s+|\s+(city|by road|by car|right now|now|today|please)\b", "", name.strip(" .?!"), flags=re.I).strip()
    if not re.fullmatch(r"[a-z][a-z .'-]{1,40}", name, re.I) or name.lower() in ("here", "home", "there", "room", "house"):
        return None
    hits = (get_json("https://geocoding-api.open-meteo.com/v1/search", name=name, count=10) or {}).get("results") or []
    if not hits:
        return None
    best = max(hits, key=lambda h: h.get("population") or 0)
    return best["name"], best["latitude"], best["longitude"]


def distance(message):
    low = message.lower()
    m = (re.search(r"\bhow far (?:away )?is (?:it )?(?:from )?(.+?) (?:from|to) (.+)", low) or re.search(r"\b(?:distance|far is it|drive) (?:between|from) (.+?) (?:and|to) (.+)", low)
         or re.search(r"\bhow long (?:does it take|is the drive).*?\bfrom (.+?) to (.+)", low))
    if not m:
        return None
    a, b = place(m.group(1)), place(m.group(2))
    if not a or not b:
        return None
    la1, lo1, la2, lo2 = map(math.radians, (a[1], a[2], b[1], b[2]))
    km = 6371 * 2 * math.asin(math.sqrt(math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2))
    try:
        road = get_json(f"https://router.project-osrm.org/route/v1/driving/{a[2]},{a[1]};{b[2]},{b[1]}", overview="false")["routes"][0]
        if road["distance"] > km * 950:  # shorter than a straight line = there is no road, e.g. over an ocean
            return f"{a[0]} to {b[0]} is about {round(road['distance'] / 1000)} kilometers by road, around {pet_skills.spoken_duration(round(road['duration'] / 600) * 600 or 600)} of driving."
    except (requests.RequestException, KeyError, IndexError, TypeError):
        pass
    return f"{a[0]} to {b[0]} is about {round(km)} kilometers in a straight line."


SKY = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "cloudy", 45: "foggy", 48: "foggy", 51: "drizzling", 53: "drizzling", 55: "drizzling", 61: "rainy", 63: "rainy",
       65: "raining hard", 71: "snowing", 73: "snowing", 75: "snowing hard", 80: "showery", 81: "showery", 82: "raining hard", 95: "stormy", 96: "stormy", 99: "stormy"}


def weather_elsewhere(message):
    m = re.search(r"\b(?:weather|temperature|raining|hot|cold)\b.*?\bin (.+)", message, re.I)
    where = m and place(m.group(1))
    if not where:
        return None
    now = get_json("https://api.open-meteo.com/v1/forecast", latitude=where[1], longitude=where[2], current="temperature_2m,weather_code")["current"]
    return f"In {where[0]} it's {round(now['temperature_2m'])} degrees and {SKY.get(now['weather_code'], 'a bit grey')}."


# ---- Prayer times, worked out here (University of Karachi method) ----
PRAYERS = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")


def prayer_times(day, lat, lon, offset, hanafi=True):
    """{name: datetime} for a date. offset = hours ahead of UTC."""
    rad, deg = math.radians, math.degrees
    d = day.toordinal() - datetime(2000, 1, 1).toordinal() - lon / 360
    g, q = rad((357.529 + 0.98560028 * d) % 360), (280.459 + 0.98564736 * d) % 360
    l = rad((q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360)
    tilt = rad(23.439 - 0.00000036 * d)
    ra = deg(math.atan2(math.cos(tilt) * math.sin(l), math.cos(l))) / 15 % 24
    decl = math.asin(math.sin(tilt) * math.sin(l))
    eqt = (q / 15 - ra + 12) % 24 - 12
    noon = 12 + offset - lon / 15 - eqt

    def hours(angle):  # between noon and the sun being this far above the horizon
        return deg(math.acos((math.sin(rad(angle)) - math.sin(rad(lat)) * math.sin(decl)) / (math.cos(rad(lat)) * math.cos(decl)))) / 15

    shadow = deg(math.atan(1 / ((2 if hanafi else 1) + math.tan(abs(rad(lat) - decl)))))
    at = {"Fajr": noon - hours(-18), "Dhuhr": noon + 1 / 60, "Asr": noon + hours(shadow), "Maghrib": noon + hours(-0.833), "Isha": noon + hours(-18)}
    start = datetime(day.year, day.month, day.day)
    return {k: (start + timedelta(hours=v, seconds=30)).replace(second=0, microsecond=0) for k, v in at.items()}


def prayers_on(day):
    lat, lon = location()
    offset = datetime.now().astimezone().utcoffset().total_seconds() / 3600
    return prayer_times(day, lat, lon, offset, enabled("hanafi_asr"))


def prayers(message):
    low = message.lower()
    names = {"fajr": "Fajr", "fajar": "Fajr", "zuhr": "Dhuhr", "dhuhr": "Dhuhr", "zohar": "Dhuhr", "duhr": "Dhuhr", "asr": "Asr", "asar": "Asr",
             "maghrib": "Maghrib", "magrib": "Maghrib", "isha": "Isha", "esha": "Isha"}
    asked = next((names[w] for w in re.findall(r"[a-z]+", low) if w in names), None)
    if not asked and not re.search(r"\b(prayer|namaz|salah|salat|azan|adhan)\b", low):
        return None
    if not re.search(r"\b(when|what|time|times|next|timings?)\b", low):
        return None
    now = datetime.now()
    day = now + timedelta(days=1) if "tomorrow" in low else now
    times = prayers_on(day)
    say = lambda t: t.strftime("%I:%M %p").lstrip("0")
    if asked:
        return f"{asked} is at {say(times[asked])}{' tomorrow' if 'tomorrow' in low else ''}."
    if "times" in low or "timing" in low or "tomorrow" in low:
        return ", ".join(f"{n} {say(times[n])}" for n in PRAYERS) + "."
    for n in PRAYERS:
        if times[n] > now:
            return f"The next prayer is {n}, at {say(times[n])}, in {pet_skills.spoken_duration((times[n] - now).total_seconds() // 60 * 60 or 60)}."
    return f"The next prayer is Fajr, at {say(prayers_on(now + timedelta(days=1))['Fajr'])} tomorrow."


# ---- "Turn off the fan in 30 minutes" ----
def later(message):
    if not re.match(r"\s*(?:please\s+)?(?:turn|switch|set|make|dim|stop|play|shuffle|put|shut|change)\b", message, re.I) or re.search(r"\b(timer|alarm|reminder)\b", message, re.I):
        return None
    m = re.search(r"\b(?:in|after)\s+(?=\d|an?\b|half\b)", pet_skills.digits(message), re.I)
    msg = pet_skills.digits(message)
    seconds = pet_skills.duration(msg[m.start():])[0] if m else None
    if seconds:
        command = msg[:m.start()] + pet_skills.duration(msg[m.start():])[1][m.end() - m.start():]
        at = time.time() + seconds
    else:
        clock = pet_skills.CLOCK.search(msg)
        when = pet_skills.clock_time(msg, datetime.now()) if clock and re.match(r"at\b", clock.group(0), re.I) and "%" not in clock.group(0) else None
        if not when:
            return None
        command, at = pet_skills.CLOCK.sub("", msg), when.timestamp()
    command = re.sub(r"\b(tomorrow|tonight)\b", "", command, flags=re.I).strip(" .,!")
    if not command or re.search(r"\b(volume|it|that)\b", command, re.I) and "music" not in command:
        return None
    pet_skills.add_item("do", at, command)
    return f"Okay, I'll {command[0].lower() + command[1:]} {'in ' + pet_skills.spoken_duration(seconds) if seconds else 'at ' + pet_skills.spoken_time(at)}."


def cancel_later(message):
    if not re.search(r"\b(cancel|forget|don't do)\b.*\b(that|scheduled|planned|command|it)\b", message, re.I):
        return None
    with pet_skills.lock:
        waiting = [i for i in pet_skills.data["items"] if i["kind"] == "do"]
        if not waiting:
            return None
        pet_skills.data["items"] = [i for i in pet_skills.data["items"] if i["kind"] != "do"]
        pet_skills.save()
    return f"Okay, I won't {waiting[0]['text'][0].lower() + waiting[0]['text'][1:]}." if len(waiting) == 1 else "Okay, cancelled those."


def every_few_seconds():
    """Runs delayed commands, and queues prayer reminders if they are switched on."""
    reminded = None
    while True:
        time.sleep(2)
        try:
            now = time.time()
            with pet_skills.lock:
                ready = [i for i in pet_skills.data["items"] if i["kind"] == "do" and i["at"] <= now]
                if ready:
                    pet_skills.data["items"] = [i for i in pet_skills.data["items"] if i not in ready]
                    pet_skills.save()
            for i in ready:
                if now - i["at"] < 120:  # never do it much later, for example after a power cut
                    print("doing now:", i["text"], "->", run_command(i["text"]), flush=True)
            if enabled("prayer_reminders"):
                for name, at in prayers_on(datetime.now()).items():
                    if 0 <= now - at.timestamp() < 60 and reminded != (name, at):
                        reminded = (name, at)
                        pet_skills.add_item("reminder", now, f"it's time for {name}")
        except Exception as e:
            print(f"[LATER ERROR] {e!r}", flush=True)


# ---- Briefing, repeat, game ----
def briefing(message):
    if not re.search(r"\b(good morning|(how('?s| is| does)|what('?s| is)|tell me about|plan) my day|morning briefing|brief me|daily briefing)\b", message, re.I):
        return None
    now = datetime.now()
    hello = "Good morning!" if now.hour < 12 else "Good afternoon!" if now.hour < 17 else "Good evening!"
    import pet_stats
    if 4 <= now.hour < 12 and pet_skills.data.get("morning_report") != now.date().isoformat():  # the long one, once a day
        pet_skills.data["morning_report"] = now.date().isoformat()
        with pet_skills.lock:
            pet_skills.save()
        try:
            outside = weather()
        except Exception as e:
            print(f"[BRIEFING ERROR] {e!r}", flush=True)
            outside = ""
        return pet_stats.morning(outside)
    parts = [hello, f"It's {now.strftime('%A')}, {now.strftime('%I:%M %p').lstrip('0')}."]
    try:
        parts.append(weather())
    except Exception as e:
        print(f"[BRIEFING ERROR] {e!r}", flush=True)
    midnight = now.replace(hour=23, minute=59).timestamp()
    with pet_skills.lock:
        today = [i for i in pet_skills.data["items"] if i["kind"] == "reminder" and time.time() < i["at"] < midnight]
        todo = list(pet_skills.data["lists"].get("to-do", []))
    if today:
        parts.append("Today you wanted to " + ", and ".join(f"{i['text']} at {pet_skills.spoken_time(i['at'])}" for i in today[:3]) + ".")
    if todo:
        parts.append(f"On your to-do list: {', '.join(todo[:4])}.")
    return " ".join(parts)


def repeat(message):
    if re.match(r"\s*(?:(?:can you |please )?(?:repeat that|say that again)|what did you say|come again)\b", message, re.I):
        return last_reply["text"] or "I haven't said anything yet."
    return None


game = {"number": None, "tries": 0, "at": 0}


def guessing(message):
    low = pet_skills.digits(message).lower()
    if re.search(r"\b(play|start)\b.*\b(guess|guessing|number) ?(game|the number)?\b", low) and "guess" in low:
        game.update(number=random.randint(1, 100), tries=0, at=time.time())
        return "Okay! I'm thinking of a number from 1 to 100. What's your guess?"
    if not game["number"] or time.time() - game["at"] > 180:
        return None
    if re.search(r"\b(give up|stop|quit)\b", low):
        n, game["number"] = game["number"], None
        return f"It was {n}! Good game."
    m = re.fullmatch(r"\W*(?:is it |i think |maybe |my guess is |i guess |it's )*(\d{1,3})\W*", low)
    if not m:
        return None
    game["tries"] += 1
    game["at"] = time.time()
    n = int(m.group(1))
    if n == game["number"]:
        game["number"] = None
        return f"Yes! It was {n}. You got it in {game['tries']} {'try' if game['tries'] == 1 else 'tries'}!"
    return random.choice(["Higher!", "Nope, go higher."]) if n < game["number"] else random.choice(["Lower!", "Nope, go lower."])


def handle(message):
    for name, skill in (("guessing", guessing), ("repeat", repeat), ("cancel_later", cancel_later), ("later", later), ("prayers", prayers),
                        ("briefing", briefing), ("world_clock", world_clock), ("distance", distance), ("weather_elsewhere", weather_elsewhere), ("currency", currency), ("dictionary", dictionary)):
        try:
            reply = skill(message)
        except (requests.RequestException, KeyError, IndexError, ValueError) as e:
            print(f"[{name} ERROR] {e!r}", flush=True)
            continue
        if reply:
            return reply
    return None


def quick_fact(message):
    """Tried last, just before the AI."""
    try:
        return facts(message)
    except (requests.RequestException, KeyError, ValueError) as e:
        print(f"[facts ERROR] {e!r}", flush=True)
        return None
