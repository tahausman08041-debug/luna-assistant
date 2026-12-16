"""Agent mode (Alex picked "4", 2026-12-15): one request becomes a timed plan that Luna carries out herself.
"Get my room ready for studying at 8 and remind me 30 minutes before" ->
  7:30 PM remind me: study starts in 30 minutes ; 8:00 PM focus mode
Her AI writes the plan as "WHEN | COMMAND" lines (now, HH:MM or +minutes); only commands from the hands
whitelist (plus "good night" and "remind me: ...") are kept, at most 6 steps. Steps for later are kept in
pet_skills.data["plan"] and run on time, never while Alex is away or the room is locked.
Voice: "what's the plan", "cancel the plan". Panel switch "agent"."""
import re
import threading
import time
from datetime import datetime, timedelta

import requests

import pet_skills

enabled = run = allowed = model = options = None

PROMPT = """You plan for a voice assistant in Alex's room. It is now {now}. Turn the request into steps, one per line, as
WHEN | COMMAND
WHEN is now, a clock time HH:MM (24 hour), or +N (minutes from now). At most 6 steps, in time order. Use only these commands:
turn on light N / turn off light N / turn off all the lights / turn on the bed strip / turn off the bed strip / make bulb N COLOUR / set bulb N to N percent / turn on the fan / turn off the fan / set the fan to N percent / stop the music / play my playlist / play rain sounds / cozy mode / bright mode / focus mode / study session / good night / wake up alarm for TIME / remind me: TEXT
Alarms are set now (WHEN = now). Write nothing else.
Example (now 19:00): Get my room ready for studying at 8 and remind me 30 minutes before
19:30 | remind me: study starts in 30 minutes, get ready
20:00 | focus mode
Example (now 21:10): In 20 minutes make it cozy and turn the fan off, then good night at 11
+20 | cozy mode
+20 | turn off the fan
23:00 | good night
Example (now 22:00): Put on rain sounds now, lights off at 10:30 and wake me at 6:15
now | play rain sounds
22:30 | turn off all the lights
now | wake up alarm for 6:15 am"""

TIME = re.compile(r"\b(at|by|around|before|after|until|till)\s+\d{1,2}([:. ]\d{2})?\s*(a\.?m\.?|p\.?m\.?)?\b|\bin (\d+|an?|half an?) (min|minutes?|hours?)\b|\b(tonight|this evening|later|then|before bed)\b", re.I)
ACTS = re.compile(r"\b(turn|switch|play|remind|wake|put on|start|stop|focus|cozy|bright|dim|good ?night|lights?|fan|strip|bulbs?|alarm|study)\b", re.I)


def setup(is_enabled, run_, allowed_, model_, options_):
    """run_(command) -> reply text; allowed_ = the hands whitelist regex"""
    global enabled, run, allowed, model, options
    enabled, run, allowed, model, options = is_enabled, run_, allowed_, model_, options_
    threading.Thread(target=watch, daemon=True).start()


def wants_plan(message):
    low = message.lower()
    if re.search(r"\b(make|set up|plan|prepare|get) (a |my )?(plan|room ready|everything ready|schedule)\b|\bget (my room|everything) ready\b|\bprepare (my room|the room)\b", low):
        return True
    return len(low.split()) >= 7 and bool(TIME.search(low)) and len(set(m.lower() for m in ACTS.findall(low))) >= 2 and re.search(r"\b(and|then|also|after that|plus)\b", low) is not None


def ok_command(c):
    return bool(re.match(r"good ?night$|remind me: .{2,80}$", c, re.I) or (allowed.search(c) and len(c.split()) <= 12 and not re.search(r"\b(un ?lock|lock|delete|cancel)\b", c, re.I)))


def when_of(text, now):
    text = text.strip().lower()
    if text in ("now", "0", "+0"):
        return now
    m = re.match(r"\+\s*(\d{1,4})\s*(m|min\w*|h|hours?)?$", text)
    if m:
        return now + int(m.group(1)) * (3600 if (m.group(2) or "").startswith("h") else 60)
    m = re.match(r"(\d{1,2})[:.](\d{2})$", text)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        t = datetime.fromtimestamp(now).replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        if t.timestamp() < now - 60:
            t += timedelta(days=1)
        return t.timestamp()
    return None


def clock_times(message, now):
    """'at 8' -> 'at 20:00' (the next 8 o'clock coming up), so the AI never guesses AM or PM"""
    def fix(m):
        h, mi, half = int(m.group(2)), int(m.group(3) or 0), (m.group(4) or "").replace(".", "").replace(" ", "").lower()
        if h > 23 or mi > 59:
            return m.group(0)
        if half == "pm" and h < 12:
            h += 12
        elif half == "am" and h == 12:
            h = 0
        elif not half and 1 <= h <= 12:
            t = datetime.fromtimestamp(now)
            choices = [t.replace(hour=hh % 24, minute=mi, second=0) for hh in (h % 12, h % 12 + 12)]
            choices = [c if c.timestamp() > now - 60 else c + timedelta(days=1) for c in choices]
            h = min(choices, key=lambda c: c.timestamp()).hour
        return f"{m.group(1)} {h:02d}:{mi:02d}"
    return re.sub(r"\b(at|by|around|until|till|for)\s+(\d{1,2})(?:[:. ](\d{2}))?(?:\s*(a\.?\s?m\.?|p\.?\s?m\.?))?(?![\d%])(?!\s*(?:min|minutes?|hours?|percent))", fix, message, flags=re.I)


NOUNS = [(r"\blight ?(\d)", lambda m, msg: re.search(rf"\blights? ?{m.group(1)}\b|\blights? (one|two|three|four)\b", msg, re.I)),
         (r"percent", lambda m, msg: re.search(r"%|percent|bright|dim|half", msg, re.I)),
         (r"\bfan\b", lambda m, msg: re.search(r"\bfan\b|hot|cold|warm", msg, re.I)),
         (r"\bbulb", lambda m, msg: re.search(r"\bbulb|purple|blue|red|green|colou?r|pink", msg, re.I)),
         (r"\b(strip)", lambda m, msg: re.search(r"strip|bed light|under ?bed", msg, re.I)),
         (r"\b(rain|playlist)", lambda m, msg: re.search(r"rain|playlist|music|songs?|acapella|sounds?", msg, re.I)),
         (r"\balarm\b", lambda m, msg: re.search(r"alarm|wake", msg, re.I)),
         (r"\b(focus|study session)", lambda m, msg: re.search(r"focus|study", msg, re.I)),
         (r"\b(cozy|bright) mode", lambda m, msg: re.search(rf"\b{m.group(1)}\b|warm|cool", msg, re.I)),
         (r"good ?night", lambda m, msg: re.search(r"good ?night|sleep|bed", msg, re.I))]


def asked_for(command, message):
    """Every step must come from something Alex actually said"""
    for pat, test in NOUNS:
        m = re.search(pat, command, re.I)
        if m and not test(m, message):
            return False
    return not re.match(r"make bulb", command, re.I) or bool(re.match(r"make bulb [12] (red|orange|yellow|green|cyan|blue|purple|violet|pink|magenta|white|warm white|cool white)$", command, re.I))


def make_plan(message, now=None):
    now = now or time.time()
    original = message
    message = clock_times(message, now)
    r = requests.post("http://localhost:11434/api/chat", timeout=45, json={
        "model": model(), "stream": False, "keep_alive": -1, "options": {**options, "num_predict": 120, "temperature": 0},
        "messages": [{"role": "system", "content": PROMPT.format(now=datetime.fromtimestamp(now).strftime("%H:%M"))},
                     {"role": "user", "content": message.strip()}]})
    r.raise_for_status()
    steps = []
    raw = r.json()["message"]["content"]
    print(f"[AGENT] plan from her AI: {raw!r}", flush=True)
    for line in raw.splitlines():
        if "|" not in line:
            continue
        when, command = (x.strip(" -*.\t") for x in line.split("|", 1))
        at = when_of(when, now)
        if re.search(r"\b(alarm|wake)\b", command, re.I):
            at = now  # alarms are set right away, they ring by themselves
        command = re.sub(r"\s+", " ", command)
        b = re.match(r"make bulb (\d)\b.*?\b(red|orange|yellow|green|cyan|blue|purple|violet|pink|magenta|white)\b", command, re.I)
        if b:
            command = f"make bulb {b.group(1)} {b.group(2).lower()}"
        if at is not None and command and ok_command(command) and asked_for(command, original) and at - now < 26 * 3600 and command not in [x["command"] for x in steps if x["at"] == at]:
            steps.append({"at": at, "command": command})
    # times must come from what Alex said: his clock times, "in N minutes", or now
    said = [when_of(f"{h}:{mi}", now) for h, mi in re.findall(r"\b(\d{2}):(\d{2})\b", message)]
    said += [now + int(n) * (3600 if u.startswith("h") else 60) for n, u in re.findall(r"\bin (\d+) (min|minutes?|hours?)\b", message, re.I)]
    said += [now]
    for x in steps:
        near = min(said, key=lambda t: abs(t - x["at"]))
        if abs(near - x["at"]) > 120:
            clocks = [t for t in said if t != now]
            x["at"] = clocks[0] if len(clocks) == 1 else near
    seen = set()
    steps = [x for x in sorted(steps, key=lambda s: s["at"]) if not (x["command"] in seen or seen.add(x["command"]))]
    # "remind me N minutes before": done by rule, the small AI often forgets it
    m = re.search(r"remind me (\d+|half an?|an?) (min\w*|hours?) before", original, re.I)
    timed = [x for x in steps if x["at"] > now + 60 and not x["command"].lower().startswith("remind me:")]
    if m and timed and not any(x["command"].lower().startswith("remind me:") for x in steps):
        n = {"half a": 30, "half an": 30, "a": 60 if m.group(2).startswith("h") else 1, "an": 60}.get(m.group(1).lower())
        n = n if n else int(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)
        first = timed[0]
        steps.append({"at": max(now + 30, first["at"] - n * 60), "command": f"remind me: {first['command']} in {n} minutes, get ready"})
        steps.sort(key=lambda s: s["at"])
    return steps[:6]


def spoken(t):
    d = datetime.fromtimestamp(t)
    s = d.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    return s if d.date() == datetime.now().date() else "tomorrow " + s


def describe(step):
    c = step["command"]
    return ("remind you: " + c.split(":", 1)[1].strip()) if c.lower().startswith("remind me:") else c


def carry_out(steps, now=None):
    """Runs what is due now, books the rest. Returns the spoken summary."""
    now = now or time.time()
    said, later = [], []
    for s in steps:
        c = s["command"]
        if c.lower().startswith("remind me:"):
            pet_skills.add_item("reminder", max(s["at"], now + 5), c.split(":", 1)[1].strip())
            later.append(f"{spoken(s['at'])} I'll {describe(s)}")
        elif s["at"] <= now + 30:
            reply = run(c) or ""
            said.append(f"{c}: done" if not reply else reply)
        else:
            with pet_skills.lock:
                pet_skills.data.setdefault("plan", []).append({"at": s["at"], "command": c, "made": now})
                pet_skills.save()
            later.append(f"{spoken(s['at'])} {c}")
    parts = []
    if said:
        parts.append(" ".join(x if x.endswith((".", "!", "?")) else x + "." for x in said))
    if later:
        parts.append("The plan: " + "; ".join(later) + ".")
    return " ".join(parts) + (" Say cancel the plan if you change your mind." if later else "")


def run_due(now=None):
    import pet_guard
    import pet_journal
    now = now or time.time()
    with pet_skills.lock:
        plan = pet_skills.data.get("plan", [])
        due = [s for s in plan if s["at"] <= now]
        if not due:
            return
        pet_skills.data["plan"] = [s for s in plan if s["at"] > now]
        pet_skills.save()
    for s in due:
        if now - s["at"] > 15 * 60:
            pet_journal.write(f"you skipped a planned step ({s['command']}) because it was more than 15 minutes late")
            continue
        if pet_guard.away() or pet_guard.locked():
            pet_journal.write(f"you skipped a planned step ({s['command']}) because Alex was away")
            continue
        try:
            reply = run(s["command"])
            print(f"[AGENT] {s['command']!r} -> {reply!r}", flush=True)
            pet_journal.write(f"you carried out a step of Alex's plan: {s['command']}")
        except Exception as e:
            print(f"[AGENT ERROR] {s['command']}: {e!r}", flush=True)


def watch():
    while True:
        time.sleep(15)
        try:
            if enabled and enabled("agent"):
                run_due()
        except Exception as e:
            print(f"[AGENT ERROR] {e!r}", flush=True)


def handle(message):
    if not enabled or not enabled("agent"):
        return None
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    if re.search(r"\b(cancel|stop|forget|delete|clear) (the |my |that |this )?plan\b", low):
        with pet_skills.lock:
            n = len(pet_skills.data.get("plan", []))
            pet_skills.data["plan"] = []
            pet_skills.save()
        return f"Okay, I cancelled the plan ({n} step{'s' if n != 1 else ''}). Reminders you already have stay." if n else "There's no plan running."
    if re.search(r"\bwhat'?s (the|my) plan\b|\bwhat is (the|my) plan\b|\bwhat did you plan\b|\bwhat'?s planned\b", low):
        plan = pet_skills.data.get("plan", [])
        return ("The plan: " + "; ".join(f"{spoken(s['at'])} {s['command']}" for s in plan) + ".") if plan else "Nothing planned right now."
    if not wants_plan(message):
        return None
    try:
        steps = make_plan(message)
    except requests.RequestException as e:
        print(f"[AGENT ERROR] {e!r}", flush=True)
        return None
    print(f"[AGENT] {message!r} -> {steps}", flush=True)
    if len(steps) < 2:
        return None  # one simple thing: the normal script and hands do that better
    return carry_out(steps)
