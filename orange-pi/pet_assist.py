"""Seven assistant features Alex asked for on 2026-12-15 (panel switches in brackets):
1 weekly study report, Sunday 20:00, also to the phone ("weekly_report")
2 prayer-aware: 10 minutes before Dhuhr, Asr, Maghrib and Isha a reminder; at the prayer time a study session pauses
  for 15 minutes ("I'm back" carries on earlier) ("prayer_study")
3 care while studying: eyes break every 20 minutes of focus, water every hour ("care")
4 laptop by voice: open YouTube/Classroom/..., mute, lock, battery ("laptop_voice")
5 laptop bedtime: at bedtime a warning, 15 minutes later the laptop locks (again if used, until 4 AM);
  "5 more minutes", "I need my laptop tonight" ("laptop_bedtime")
6 lights follow the day: bulbs that are on get cooler in the morning and warmer in the evening, unless somebody set them
  in the last 2 hours ("day_light")
7 guest mode: "guest mode" keeps Alex's personal things private and she doesn't start conversations ("guest")"""
import random
import re
import threading
import time
from datetime import datetime, timedelta

import pet_skills
from pet_skills import data, lock

enabled = lambda name: True
st = {"warned_prayer": None, "paused": None, "eyes": 0, "water": 0, "bed_warned": None, "bed_locked": 0, "light": 0}
PAUSE = 15 * 60
SITES = {"youtube": "https://www.youtube.com", "classroom": "https://classroom.google.com", "google classroom": "https://classroom.google.com",
         "google": "https://www.google.com", "gmail": "https://mail.google.com", "whatsapp": "https://web.whatsapp.com",
         "maps": "https://maps.google.com", "my luna panel": "http://192.168.1.202:5005/panel", "luna panel": "http://192.168.1.202:5005/panel",
         "the panel": "http://192.168.1.202:5005/panel", "song page": "http://192.168.1.201:5006", "my songs": "http://192.168.1.201:5006"}


def say(text):
    pet_skills.add_item("news", time.time(), text)


def clock(t):
    return datetime.fromtimestamp(t).strftime("%I:%M %p").lstrip("0")


def length(seconds):
    m = int(seconds // 60)
    h, m = divmod(m, 60)
    return " and ".join(x for x in (f"{h} hour{'s' if h != 1 else ''}" if h else "", f"{m} minute{'s' if m != 1 else ''}" if m or not h else "") if x)


# ---- 7 guest mode ----
def guest():
    g = data.get("guest_until", 0)
    return g > time.time()


PRIVATE = re.compile(r"\b(remember|memory|memories|logbook|diary|report|notes?|what did i|did i (say|do)|my (birthday|list|lists|alarms?|reminders?|streaks?|secret|code|voice)"
                     r"|how (long|many times|much) (did|have) i|when do i usually|what do you know about me|who('?s| is) alex)\b", re.I)


# ---- 1 weekly report ----
def studied_between(a, b):
    import pet_study
    return sum(max(0, min(e, b, time.time()) - max(s, a)) for s, e in pet_study.log()["blocks"] if e > a and s < b)


def weekly_text(now=None):
    now = now or datetime.now()
    end = datetime(now.year, now.month, now.day) + timedelta(days=1)
    days = [(end - timedelta(days=i + 1)) for i in range(7)][::-1]
    per = [studied_between(d.timestamp(), (d + timedelta(days=1)).timestamp()) for d in days]
    total = sum(per)
    before = studied_between((end - timedelta(days=14)).timestamp(), (end - timedelta(days=7)).timestamp())
    if total < 600:
        return "Weekly report: I barely counted any study sessions this week. Say focus mode next time you study, and I'll keep score."
    best = max(range(7), key=lambda i: per[i])
    text = f"Weekly report: you studied {length(total)} this week. Your best day was {days[best].strftime('%A')} with {length(per[best])}."
    if before >= 600:
        diff = total - before
        text += (f" That's {length(abs(diff))} more than last week, nice." if diff >= 900 else
                 f" That's {length(abs(diff))} less than last week. Let's fix that." if diff <= -900 else " About the same as last week.")
    return text


def weekly(now):
    t = datetime.fromtimestamp(now)
    week = t.strftime("%G-%V")
    if t.weekday() == 6 and t.hour == 20 and data.get("weekly_done") != week and enabled("weekly_report"):
        with lock:
            data["weekly_done"] = week
            pet_skills.save()
        text = weekly_text(t)
        say(text)
        import pet_phone
        pet_phone.push("Weekly study report", text.replace("Weekly report: ", ""))


# ---- 2 prayers ----
def prayers(now):
    if not enabled("prayer_study"):
        return
    import pet_more
    import pet_mind
    for name, at in pet_more.prayers_on(datetime.fromtimestamp(now)).items():
        if name == "Fajr":
            continue  # Alex is usually asleep, the sunrise alarm comes after it
        t = at.timestamp()
        key = (name, int(t))
        if 0 <= t - now <= 600 and st["warned_prayer"] != key and 8 <= datetime.fromtimestamp(now).hour < 22:
            st["warned_prayer"] = key
            if pet_mind.room.get("there") or studying():
                say(random.choice((f"{name} is in ten minutes.", f"Heads up, {name} in ten minutes.", f"Ten minutes until {name}, boss.")))
        if 0 <= now - t < 30 and studying() and not st["paused"]:
            pause(name, now)


def studying():
    return any(i["kind"] == "study" for i in data["items"])


def pause(name, now):
    """Study items move PAUSE later; the running focus block stops now and goes on after the pause"""
    import pet_study
    with lock:
        for i in data["items"]:
            if i["kind"] == "study":
                i["at"] += PAUSE
        blocks = pet_study.log()["blocks"]
        new = []
        for s, e in blocks:
            if s <= now < e:
                new += [[s, now], [now + PAUSE, e + PAUSE]]
            elif s >= now:
                new.append([s + PAUSE, e + PAUSE])
            else:
                new.append([s, e])
        pet_study.log()["blocks"] = new
        pet_skills.save()
    st["paused"] = {"at": now, "until": now + PAUSE}
    say(f"It's time for {name}. I've paused your study session for fifteen minutes. Say I'm back when you're done.")


def resume(now):
    """ "I'm back": the paused session goes on now instead of at the end of the pause"""
    import pet_study
    p, st["paused"] = st["paused"], None
    left = p["until"] - now
    if left <= 0:
        return "Welcome back. Your session is already running again."
    with lock:
        for i in data["items"]:
            if i["kind"] == "study":
                i["at"] -= left
        pet_study.log()["blocks"] = [[s - left, e - left] if s >= p["until"] - 1 else [s, e] for s, e in pet_study.log()["blocks"]]
        pet_skills.save()
    return random.choice(("Welcome back. Your session carries on now.", "Back to it then. The timer is running again."))


# ---- 3 care while studying ----
def care(now):
    if not enabled("care"):
        return
    import pet_study
    block = next(((s, e) for s, e in pet_study.log()["blocks"] if s <= now < e), None)
    if not block or not studying() or st["paused"]:
        return
    s, e = block
    if now - s >= 20 * 60 and e - now > 60 and st["eyes"] < s:
        st["eyes"] = now
        say(random.choice(("Eyes break: look at something far away for twenty seconds.", "Quick one: look out of the window for twenty seconds, your eyes will thank you.")))
    elif now - st["water"] > 3600 and studied_between(now - 3600, now) >= 50 * 60:
        st["water"] = now
        say(random.choice(("Have a sip of water, boss.", "Water break. One glass, then back to it.")))


# ---- 4 + 5 laptop ----
def laptop(low):
    import pet_laptop
    if not enabled("laptop_voice") or not re.search(r"\b(laptop|computer|pc|open)\b", low):
        return None
    online = pet_laptop.idle_for() < 1e8
    m = re.search(r"\bopen (up )?(the |my )?([a-z ]+?)( on my (laptop|computer|pc))?$", low)
    if m and m.group(3).strip() in SITES:
        if not online:
            return "Your laptop isn't talking to me right now, it might be asleep."
        pet_laptop.send("open " + SITES[m.group(3).strip()])
        return f"Opening {m.group(3).strip()} on your laptop."
    if not re.search(r"\b(laptop|computer|pc)\b", low):
        return None
    if re.search(r"\bunmute\b", low):
        if not online:
            return "Your laptop isn't talking to me right now."
        pet_laptop.send("unmute")
        return "Laptop sound is back on."
    if re.search(r"\b(mute|silence|quiet)\b", low):
        if not online:
            return "Your laptop isn't talking to me right now."
        pet_laptop.send("mute")
        return "Laptop muted."
    if re.search(r"\block\b", low):
        if not online:
            return "Your laptop isn't talking to me right now."
        pet_laptop.lock_now()
        return "Locking your laptop."
    if re.search(r"\b(battery|charge|charging|percent)\b", low):
        b = pet_laptop.st.get("battery")
        if not online or b is None:
            return "I can't see your laptop's battery right now."
        return f"Your laptop is at {b} percent" + (" and charging." if pet_laptop.st.get("charging") else ".")
    if re.search(r"\b(on|awake|using)\b", low):
        return ("Your laptop is on, and you used it " + ("just now." if pet_laptop.idle_for() < 60 else f"{length(pet_laptop.idle_for())} ago.")) if online else "Your laptop isn't talking to me, it's off or asleep."
    return None


def bedtime_at(now):
    import pet_life
    a = pet_life.morning_alarm(now)
    if a:
        return a - pet_life.SLEEP
    t = datetime.fromtimestamp(now)
    day = t if t.hour >= 12 else t - timedelta(days=1)
    return datetime(day.year, day.month, day.day, 23, 30).timestamp()


def bedtime(now):
    import pet_laptop
    if not enabled("laptop_bedtime") or pet_laptop.idle_for(now) > 1e8:
        return
    bed = bedtime_at(now) + data.get("bed_extra", {}).get(str(int(bedtime_at(now))), 0)
    if data.get("laptop_free") == datetime.fromtimestamp(bed).date().isoformat():
        return
    hour = datetime.fromtimestamp(now).hour
    if not (bed <= now and (hour >= 18 or hour < 4)):
        return
    if st["bed_warned"] != int(bed) and pet_laptop.in_use(now):
        st["bed_warned"] = int(bed)
        say("It's bedtime, boss. I'll lock your laptop in fifteen minutes. Say five more minutes if you really need it.")
        return
    if st["bed_warned"] == int(bed) and now - bed >= 15 * 60 and pet_laptop.idle_for(now) < 60 and now - st["bed_locked"] > 600:
        st["bed_locked"] = now
        pet_laptop.lock_now()
        print("[ASSIST] bedtime: laptop locked", flush=True)


def bed_words(low, now):
    if not enabled("laptop_bedtime"):
        return None
    bed = bedtime_at(now)
    if re.search(r"\b(five|5) more minutes\b", low) and st["bed_warned"] == int(bed):
        with lock:
            extra = data.setdefault("bed_extra", {})
            extra[str(int(bed))] = extra.get(str(int(bed)), 0) + 300
            pet_skills.save()
        return "Fine, five more minutes. I'm counting."
    if re.search(r"\b(need|keep|using) (my |the )?laptop tonight\b|\bdon'?t lock my laptop( tonight)?\b", low):
        with lock:
            data["laptop_free"] = datetime.fromtimestamp(bed).date().isoformat()
            pet_skills.save()
        return "Okay, I won't lock your laptop tonight. Don't stay up too late."
    return None


# ---- 6 lights follow the day ----
def kelvin_for(hour):
    return 6000 if 6 <= hour < 11 else 5000 if hour < 16 else 4000 if hour < 19 else 3000 if hour < 23 else 2700


def touched_lately(name, now):
    import pet_journal
    for e in reversed(pet_journal.events[-200:]):
        if now - e["at"] > 2 * 3600:
            return False
        if e["text"].startswith(name + " ") and "time of day" not in e["text"] and "came back online" not in e["text"] and "lost its power" not in e["text"]:
            return True
    return False


def day_light(now):
    if not enabled("day_light") or now - st["light"] < 300:
        return
    st["light"] = now
    import pet_disco
    import pet_guard
    if pet_disco.disco["on"] or studying() or (data.get("sunrise") or {}).get("at", 0) > now - 1800 or pet_guard.away():
        return
    want = kelvin_for(datetime.fromtimestamp(now).hour)
    for number, e in room().MY_BULBS.items():
        try:
            s = room().state(e)
        except Exception:
            continue
        a = s.get("attributes") or {}
        if s["state"] != "on" or a.get("color_mode") != "color_temp" or touched_lately(f"bulb {number}", now):
            continue  # off, a colour on purpose, or set by somebody lately
        if abs((a.get("color_temp_kelvin") or want) - want) >= 400:
            pet_guard.reverting[e] = (time.time(), "on", "to match the time of day")
            room().attempt(room().bulb, e, {"color_temp_kelvin": want})
            print(f"[ASSIST] bulb {number} to {want} K for the time of day", flush=True)


def room():
    import pet_routines
    return pet_routines


# ---- voice ----
def handle(message):
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    now = time.time()
    if re.search(r"\b(turn on|start|switch on|enable)?\s*guest mode( on)?\b", low) and not re.search(r"\b(off|stop|end|disable|exit)\b", low):
        if enabled("guest"):
            with lock:
                data["guest_until"] = now + 6 * 3600
                pet_skills.save()
            return "Guest mode on. Alex's personal stuff stays private, and I won't start conversations. Say guest mode off when they're gone."
    if re.search(r"\bguest mode\b", low) and re.search(r"\b(off|stop|end|disable|exit)\b", low):
        with lock:
            data["guest_until"] = 0
            pet_skills.save()
        return "Guest mode off. Back to normal."
    if guest() and PRIVATE.search(low):
        return "I'm in guest mode, so I keep Alex's personal things private."
    if st["paused"] and re.search(r"\b(i'?m|i am) (back|done)\b|\bdone praying\b|\bfinished praying\b|\bcarry on\b", low):
        return resume(now)
    if re.search(r"\b(weekly|week'?s) (study )?report\b|\bhow much did i study this week\b", low):
        return weekly_text()
    return bed_words(low, now) or laptop(low)


def watch():
    while True:
        now = time.time()
        for part in (weekly, prayers, care, bedtime, day_light):
            try:
                part(now)
            except Exception as e:
                print(f"[ASSIST ERROR] {part.__name__}: {e!r}", flush=True)
        time.sleep(20)


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    threading.Thread(target=watch, daemon=True).start()
