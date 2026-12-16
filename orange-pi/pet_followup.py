"""Follow-ups (Alex picked "4", 2026-12-16): Luna remembers events Alex mentions and asks how they went.
"I have a physics test tomorrow" -> "Good luck with the physics test! I'll ask you how it went."
The next afternoon, when Alex is in the room and she may talk: "Hey Alex, how did the physics test go?"
Voice: "what will you ask me about", "don't ask me about the test". Panel switch "followups"."""
import re
import threading
import time
from datetime import datetime, timedelta

import pet_skills

enabled = None
EVENT = r"(test|exam|quiz|paper|presentation|interview|match|game|tournament|competition|appointment|dentist|doctor|trip|party|wedding|result|results|practical|viva|assignment|project|debate|speech|tuition|class test|admission|practice|training|session)"
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    threading.Thread(target=watch, daemon=True).start()


def store():
    return pet_skills.data.setdefault("followups", [])


def when_of(low, now):
    """(event day as a date, hour or None) from 'tomorrow', 'on friday', 'today at 5', 'next week', 'on the 20th'"""
    d = datetime.fromtimestamp(now)
    hour = None
    m = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", low)
    if m:
        hour = int(m.group(1)) % 12 + (12 if (m.group(3) or "").startswith("p") or (not m.group(3) and 1 <= int(m.group(1)) <= 7) else 0)
    if re.search(r"\b(today|tonight|this evening|this afternoon|later)\b", low):
        return d.date(), hour
    if re.search(r"\b(tomorrow|tmrw|tmr)\b", low):
        return (d + timedelta(days=1)).date(), hour
    if re.search(r"\bday after tomorrow\b", low):
        return (d + timedelta(days=2)).date(), hour
    for k, name in enumerate(DAYS):
        if re.search(rf"\b{name}\b", low):
            ahead = (k - d.weekday()) % 7 or (7 if re.search(r"\bnext\b", low) else 0)
            return (d + timedelta(days=ahead)).date(), hour
    m = re.search(r"\b(?:on )?the (\d{1,2})(?:st|nd|rd|th)\b", low)
    if m and 1 <= int(m.group(1)) <= 31:
        try:
            t = d.replace(day=int(m.group(1)))
            if t.date() < d.date():
                t = (t.replace(day=1) + timedelta(days=32)).replace(day=int(m.group(1)))
            return t.date(), hour
        except ValueError:
            return None, None
    if re.search(r"\bnext week\b", low):
        return (d + timedelta(days=7)).date(), hour
    return None, None


def ask_time(day, hour, now):
    """When to ask: 2 hours after a known time, else that afternoon at 3:30 PM; always 8 AM to 9:30 PM"""
    if hour is not None:
        t = datetime.combine(day, datetime.min.time()).replace(hour=hour) + timedelta(hours=2)
    else:
        t = datetime.combine(day, datetime.min.time()).replace(hour=15, minute=30)
    if t.hour >= 21:
        t = (t + timedelta(days=1)).replace(hour=15, minute=30)
    if t.hour < 8:
        t = t.replace(hour=15, minute=30)
    return max(t.timestamp(), now + 3600)


def noticed(message, now=None):
    """'I have a physics test tomorrow' -> the event, or None"""
    now = now or time.time()
    low = message.lower().strip()
    if re.match(r"\W*(what|when|where|who|why|how|is|are|do|does|did|can|could|will|should)\b", low) or "?" in low:
        return None
    if re.search(r"\b(remind|alarm|timer|wake me|note|remember that)\b", low):
        return None  # other skills do those
    m = re.search(rf"\b(?:i have|i've got|i got|i have got|i'?ve|there'?s|there is|my|we have|i'm going to|i am going to|going to|i'?ll have)\b\s+(?:a |an |the |my |our )?((?:[a-z]+ ){{0,3}}{EVENT})\b", low)
    if not m:
        return None
    day, hour = when_of(low, now)
    if not day:
        return None
    what = re.sub(r"^(a|an|the|my|our)\s+", "", m.group(1)).strip()
    if datetime.combine(day, datetime.min.time()).timestamp() < now - 86400:
        return None
    return {"what": what, "day": day.isoformat(), "hour": hour, "ask_at": ask_time(day, hour, now), "made": now}


def spoken_day(day_iso, now):
    d, today = datetime.fromisoformat(day_iso).date(), datetime.fromtimestamp(now).date()
    return "today" if d == today else "tomorrow" if d == today + timedelta(days=1) else "on " + d.strftime("%A")


def run_due(now=None):
    import pet_mind
    import pet_journal
    now = now or time.time()
    with pet_skills.lock:
        due = [f for f in store() if f["ask_at"] <= now]
    if not due:
        return False
    f = due[0]
    if now - f["ask_at"] > 3 * 86400:  # too old to ask
        with pet_skills.lock:
            store().remove(f)
            pet_skills.save()
        return False
    if not pet_mind.may_speak(now) or not pet_mind.look():
        return False
    text = f"Hey Alex, how did the {f['what']} go?"
    with pet_skills.lock:
        store().remove(f)
        d = pet_mind.today()
        d.update(count=d["count"] + 1, last=now)
        pet_skills.save()
    pet_skills.add_item("hello", now, text)
    pet_journal.write(f'you asked Alex how his {f["what"]} went (he had told you about it)')
    print(f"[FOLLOWUP] {text}", flush=True)
    return True


def watch():
    while True:
        time.sleep(60)
        try:
            if enabled and enabled("followups"):
                run_due()
        except Exception as e:
            print(f"[FOLLOWUP ERROR] {e!r}", flush=True)


def handle(message):
    if not enabled or not enabled("followups"):
        return None
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    now = time.time()
    if re.search(r"\bwhat (will|are) you (going to )?ask me about\b|\bwhat do you (still )?want to ask me\b|\bmy (upcoming|coming) (events|things)\b", low):
        fs = store()
        return ("I'll ask you about: " + "; ".join(f"the {f['what']} ({spoken_day(f['day'], now)})" for f in fs) + ".") if fs else "Nothing yet. Tell me when you've got a test or something coming up."
    m = re.search(r"\b(don'?t|do not|no need to|stop) ask(ing)? (me )?(about|how) (the |my )?(.+?)( went| goes)?$", low)
    if m:
        word = m.group(6).split()[-1] if m.group(6) else ""
        with pet_skills.lock:
            before = len(store())
            pet_skills.data["followups"] = [f for f in store() if word not in f["what"]]
            pet_skills.save()
        return "Okay, I won't ask." if len(store()) < before else None
    f = noticed(message, now)
    if not f:
        return None
    with pet_skills.lock:
        pet_skills.data["followups"] = [x for x in store() if not (x["what"] == f["what"] and x["day"] == f["day"])] + [f]
        del pet_skills.data["followups"][:-20]
        pet_skills.save()
    import pet_journal
    pet_journal.write(f'Alex told you he has a {f["what"]} {spoken_day(f["day"], now)}; you will ask how it went')
    luck = "Good luck with the" if f["what"] not in ("result", "results") else "Fingers crossed for the"
    return f"{luck} {f['what']} {spoken_day(f['day'], now)}! I'll ask you how it went."
