"""Luna counts: a real table of everything that happens (luna_memory.db, table acts), and questions like "how long was the fan on
today?", "how many times did I turn on light 2 this week?", "when do I usually sleep?". The database does the maths, not the AI."""
import random
import re
import sqlite3
import time
from datetime import datetime, timedelta

import pet_archive
import pet_skills

THINGS = ["light 1", "light 2", "light 3", "light 4", "the fan", "the bed strip", "bulb 1", "bulb 2"]
LINE = re.compile(r"^(light \d|bulb \d|the fan|the bed strip) (?:was turned|went|came back online and is) (on|off)(?: at (\d+) percent)?(.*)$")
GONE = re.compile(r"^(light \d|bulb \d|the fan|the bed strip) (?:lost its power|went offline)")
TOLD = re.compile(r'^(?:Alex|Somebody) (?:told you|said) "(.*?)"')


def db():
    c = pet_archive.db()
    c.execute("create table if not exists acts(id integer primary key, at real, thing text, action text, value real, who text, note text, unique(at, thing, action))")
    c.execute("create index if not exists acts_at on acts(thing, at)")
    return c


def understand(text):
    """A logbook sentence as (thing, action, value, who, note)"""
    m = LINE.match(text)
    if m:
        rest = m.group(4)
        who = "power" if "online" in text else "Luna" if "by you, Luna" in rest else "person"
        return m.group(1), m.group(2), float(m.group(3)) if m.group(3) else None, who, rest.strip()[:120]
    m = GONE.match(text)
    if m:
        return m.group(1), "offline", None, "power", ""
    if "electricity of the house went out" in text:
        return "power", "out", None, "power", ""
    if "electricity of the house came back" in text:
        return "power", "back", None, "power", ""
    if text.startswith("the speaker started playing"):
        what = text.split(":", 1)[-1].strip()
        kind = "sounds" if re.search(r"(sounds|noise)$", what, re.I) else "quran" if re.search(r"\bsurah\b|ayat", what, re.I) else "song"
        return kind, "start", None, "Luna", what[:120]
    if text.startswith("the speaker stopped"):
        return "speaker", "stop", None, "Luna", ""
    m = re.match(r"^your (\w+) rang", text)
    if m:
        return m.group(1), "rang", None, "Luna", ""
    if text.startswith("visitor while Alex was away"):
        return "visitor", "came", None, "person", text.split(": ", 1)[-1][:120]
    m = TOLD.match(text)
    if m:
        said = m.group(1).lower()
        kind = "sleep" if re.search(r"\bgood ?night\b", said) else "wake" if re.search(r"\bi'?m awake\b|\bi am awake\b", said) else "leave" if re.search(r"\bi'?m leaving\b|\bi am leaving\b", said) else "command"
        return kind, "said", None, "Alex", m.group(1)[:120]
    return None


def add(text, at):
    row = understand(text)
    if not row:
        return
    try:
        with pet_archive.lock:
            c = db()
            with c:
                # the same power cut is written again after a restart
                if row[0] == "power" and (c.execute("select action from acts where thing='power' order by at desc limit 1").fetchone() or [""])[0] == row[1]:
                    pass
                else:
                    c.execute("insert or ignore into acts(at, thing, action, value, who, note) values(?,?,?,?,?,?)", (at, *row))
            c.close()
    except sqlite3.Error as e:
        print(f"[STATS ERROR] {e}", flush=True)


def fill():
    """Once: everything the logbook already knew"""
    c = db()
    if c.execute("select count(*) from acts").fetchone()[0]:
        c.close()
        return 0
    rows = c.execute("select at, text from mem where kind='event' order by at").fetchall()
    c.close()
    for at, text in rows:
        add(text, at)
    return len(rows)


def ask(sql, *args):
    with pet_archive.lock:
        c = db()
        rows = c.execute(sql, args).fetchall()
        c.close()
    return rows


# ---- Questions ----
def span(low, now=None):
    """(from, to, how to say it)"""
    now = now or datetime.now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    t = lambda a, b, s: (a.timestamp(), b.timestamp(), s)
    if "this week" in low:
        return t(day - timedelta(days=day.weekday()), now, "this week")
    if re.search(r"\bthis month\b", low):
        return t(day.replace(day=1), now, "this month")
    if re.search(r"\b(ever|in total|all time|so far|since you)\b", low):
        return t(datetime(2026, 12, 1), now, "since I started counting")
    m = re.search(r"\blast (\d+|two|three|seven|ten) days\b", low)
    if m:
        n = {"two": 2, "three": 3, "seven": 7, "ten": 10}.get(m.group(1)) or int(m.group(1))
        return t(now - timedelta(days=n), now, f"in the last {n} days")
    got = pet_archive.when(low, now)
    if got:
        said = re.search(r"yesterday( morning| evening| afternoon| night)?|last night|this morning|today|tonight|(\w+ )?(days?|weeks?) ago|last week|(on|last) (mon|tues|wednes|thurs|fri|satur|sun)day", low)
        return got[0], got[1], said.group(0) if said else "then"
    return t(day, now, "today")


def named(low):
    """The things a question is about"""
    low = pet_skills.digits(low)
    found = [f"{w} {n}" for w, n in re.findall(r"\b(light|bulb)s? (?:number )?(\d)", low) if f"{w} {n}" in THINGS]
    if not found and re.search(r"\b(the|my|any|all)? ?lights?\b", low):
        found = THINGS[:4]
    if re.search(r"\bfan\b", low):
        found.append("the fan")
    if re.search(r"\bstrip\b|\bbed lights?\b", low):
        found.append("the bed strip")
    return found


def on_time(thing, a, b):
    """Seconds that something was on between a and b. Without power it is not on."""
    before = ask("select action from acts where thing=? and at<? order by at desc limit 1", thing, a)
    on, since, total = bool(before) and before[0][0] == "on", a, 0
    for at, action in ask("select at, action from acts where thing=? and at between ? and ? order by at", thing, a, b):
        if on and action != "on":
            total += at - since
        if not on and action == "on":
            since = at
        on = action == "on"
    return total + (b - since if on else 0)


def length(seconds):
    return "less than a minute" if seconds < 60 else pet_skills.spoken_duration(int(seconds) // 60 * 60)


def times(n):
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def clock(at):
    t = datetime.fromtimestamp(at)
    days = (datetime.now().date() - t.date()).days
    return t.strftime("%I:%M %p").lstrip("0") + ("" if days == 0 else " yesterday" if days == 1 else t.strftime(" on %A") if days < 7 else t.strftime(" on %d %B"))


def usual(rows, around):
    """The average time of day, once per day; around = hour where a day starts, so that 23:50 and 00:10 average to midnight"""
    per_day = {}
    for at, in rows:
        t = datetime.fromtimestamp(at - around * 3600)
        per_day[t.date()] = t.hour * 60 + t.minute
    if not per_day:
        return None, 0
    m = (sum(per_day.values()) // len(per_day) + around * 60) % 1440
    return datetime(2026, 1, 1, m // 60, m % 60).strftime("%I:%M %p").lstrip("0"), len(per_day)


def first_day():
    got = ask("select min(at) from acts")
    return got[0][0] or time.time()


AI = ("chat", "hands", "logbook", "web")


def answered(method):
    """Who answered: her AI or a script"""
    if method in ("guard", "noise", "error", "timeout"):
        return
    try:
        with pet_archive.lock:
            c = db()
            with c:
                c.execute("insert or ignore into acts(at, thing, action, who, note) values(?,?,?,?,?)", (time.time(), "answer", "ai" if method in AI else "script", "Luna", method))
            c.close()
    except sqlite3.Error as e:
        print(f"[STATS ERROR] {e}", flush=True)


def asleep(now=None):
    """(when Alex went to sleep, sure?) before this morning: "good night", or else the last sign of life"""
    now = now or time.time()
    night = ask("select max(at) from acts where thing='sleep' and at between ? and ?", now - 14 * 3600, now - 2 * 3600)[0][0]
    life = ask("select max(at) from acts where who in ('person','Alex') and at between ? and ?", now - 12 * 3600, now - 2 * 3600)[0][0]
    if night and (not life or life - night < 900):
        return night, True
    if life and (datetime.fromtimestamp(life).hour >= 20 or datetime.fromtimestamp(life).hour < 5):
        return life, False
    return None, False


def morning(weather, now=None):
    """The report for "I'm awake": worked out from what really happened, no AI"""
    now = now or datetime.now()
    t = now.timestamp()
    say = random.Random(now.toordinal())  # other words every day
    day, clock_now = now.strftime("%A"), now.strftime("%I:%M %p").lstrip("0")
    parts = [say.choice((f"Good morning, Alex! It's {day}, {clock_now}.", f"Morning, boss. {clock_now} on a {day}.", f"Rise and shine, Alex! It's {day}, {clock_now}.", f"Welcome back to the world, Alex. It's {clock_now}, {day}.", f"Good morning! {day}, {clock_now}, and all systems are running."))]
    with pet_skills.lock:
        facts = [f["text"].lower() for f in pet_skills.data.get("facts", [])]
        items = [i for i in pet_skills.data["items"] if i["kind"] == "reminder" and 0 < i["at"] - t < 16 * 3600]
        lists = {n: list(x) for n, x in pet_skills.data["lists"].items()}
        habits = {h: list(d) for h, d in pet_skills.data.get("habits", {}).items()}
    if any("my birthday" in f and re.search(rf"\b{now.day}\b.*{now.strftime('%B').lower()}|{now.strftime('%B').lower()}.*\b{now.day}\b", f) for f in facts):
        parts.append("And happy birthday!")
    if weather:
        parts.append(weather)
    slept, sure = asleep(t)
    if slept:
        h = (t - slept) / 3600
        parts.append(f"You slept {'' if sure else 'about '}{length(t - slept)}" + (say.choice((", that's short. Try an early night today.", ". Even I need more than that.", ", so go easy on yourself today.")) if h < 6.5 else say.choice((", nice!", ". Fully charged!", ", perfect.")) if h >= 7.5 else "."))
    since = slept or t - 8 * 3600
    cuts = ask("select at from acts where thing='power' and action='out' and at between ? and ? order by at", since, t)
    if cuts:
        back = ask("select at from acts where thing='power' and action='back' and at>? order by at limit 1", cuts[-1][0])
        parts.append(f"The power went out at {clock(cuts[-1][0])}" + (f" for {length(back[0][0] - cuts[-1][0])}." if back else ", and it's still out."))
    guests = ask("select count(*) from acts where thing='visitor' and at between ? and ?", since, t)[0][0]
    if guests:
        parts.append("Someone was at your switches in the night. Ask me for a report.")
    if items:
        parts.append("Today you wanted to " + ", and ".join(f"{i['text']} at {pet_skills.spoken_time(i['at'])}" for i in items[:3]) + ".")
    if lists.get("to-do"):
        parts.append(f"On your to-do list: {', '.join(lists['to-do'][:3])}.")
    if lists.get("shopping"):
        parts.append(f"And you need {', '.join(lists['shopping'][:4])}.")
    import pet_life
    best = max(((pet_life.streak(d), h) for h, d in habits.items()), default=(0, ""))
    if best[0] >= 2:
        parts.append(f"Your {best[1]} streak is at {best[0]} days, keep it going.")
    if len(parts) < 6:  # something new every day
        import pet_fun
        extra = say.choice(pet_fun.FACTS)
        parts.append(say.choice(("Something to impress people with: ", "Fact of the day: ", "Did you know? ")) + extra)
    school = now.weekday() < 5 and now.hour < 9
    parts.append(say.choice(("Have a great day at school!", "Now go, school won't attend itself.", "I'll look after the room while you're at school.", "Go show them how it's done.")) if school else say.choice(("Have a great day!", "The day is yours.", "I'm here if you need me.")))
    return " ".join(parts)


def night(now=None):
    """Said after "good night": today in short, tomorrow's alarm and how much sleep that gives"""
    now = now or datetime.now()
    t = now.timestamp()
    say = random.Random(now.toordinal() * 7)
    parts = []
    start = datetime(now.year, now.month, now.day).timestamp() if now.hour >= 5 else t - 20 * 3600
    try:
        import pet_study
        studied = sum(max(0, min(e, t) - s) for s, e in pet_study.log()["blocks"] if s >= start)
    except Exception:
        studied = 0
    if studied >= 600:
        parts.append(f"You studied {length(studied)} today" + say.choice((", well done.", ". Solid.", ", proud of you.")))
    with pet_skills.lock:
        alarms = sorted(i["at"] for i in pet_skills.data["items"] if i["kind"] == "alarm" and t < i["at"] < t + 20 * 3600 and i.get("text") != "again")
        todo = list(pet_skills.data["lists"].get("to-do", []))
        habits = {h: list(x) for h, x in pet_skills.data.get("habits", {}).items()}
    today = now.date().isoformat()
    done = [h for h, x in habits.items() if today in x]
    if done:
        parts.append(f"You kept your {' and '.join(done[:2])} streak going.")
    if todo:
        parts.append(f"{len(todo)} thing{'s' if len(todo) != 1 else ''} still on your to-do list.")
    if alarms:
        sleep = alarms[0] - t
        parts.append(f"Your alarm is at {pet_skills.spoken_time(alarms[0])}, that's {length(sleep)} of sleep"
                     + (". Go to sleep now, boss." if sleep < 6.5 * 3600 else "."))
    elif (now + timedelta(hours=8)).weekday() < 5:
        parts.append("You don't have an alarm for tomorrow. Say wake me up at 6 15 if you need one.")
    parts.append(say.choice(("I'll keep an eye on the room.", "Systems going quiet. Sleep well.", "I've got the room. Good night.", "See you in the morning.")))
    return " ".join(parts)


# rough power of each thing in watts and the price of one unit (kWh) in rupees: estimates, change them here
WATTS = {"light 1": 18, "light 2": 18, "light 3": 18, "light 4": 18, "the fan": 75, "the bed strip": 8, "bulb 1": 9, "bulb 2": 9}
RS_PER_UNIT = 60


def energy(low, a, b, said):
    """'how much electricity did my room use today / this week', 'what did my room cost'"""
    used = {t: on_time(t, a, b) for t in THINGS}
    units = sum(sec / 3600 * WATTS[t] / 1000 for t, sec in used.items())
    if not any(used.values()):
        return f"Nothing in your room was on {said}, so no electricity used."
    top = sorted(((t, sec) for t, sec in used.items() if sec > 60), key=lambda x: -x[1] * WATTS[x[0]])[:3]
    rest = ", ".join(f"{t} {length(sec)}" for t, sec in top)
    units_txt = f"{units:.2f}" if units < 1 else f"{units:.1f}"
    return (f"{said[0].upper() + said[1:]} your room used about {units_txt} units of electricity, roughly {max(1, round(units * RS_PER_UNIT))} rupees. "
            f"The biggest users: {rest}. That's an estimate from how long things were on.")


def handle(message):
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    if len(low.split()) > 18:
        return None
    a, b, said = span(low)
    if re.search(r"\b(electricity|energy|units?|kwh|kilowatt|watts?|power (use|usage|used|bill)|bill|cost|rupees)\b", low) and re.search(r"\b(room|i|my|we|use|used|using|spend|spent|cost|much|bill)\b", low) and not re.search(r"\b(power cut|power'?s? (out|back)|load ?shedding|grid|inverter|solar)\b", low):
        return energy(low, a, b, said)
    things = named(low)
    note = "" if a >= first_day() - 60 or said == "since I started counting" else " I only started counting on " + datetime.fromtimestamp(first_day()).strftime("%d %B").lstrip("0") + "."

    if re.search(r"\b(when|what time) do i (usually|normally|mostly) (go to )?(sleep|bed)\b|\bmy usual bed ?time\b", low):
        at, n = usual(ask("select at from acts where thing='sleep' and at>? order by at", time.time() - 30 * 86400), 12)
        return f"You usually say good night around {at}. That's from {n} night{'s' if n > 1 else ''}." if at else "I don't know yet. Say good night to me every evening, and I'll work it out."
    if re.search(r"\b(when|what time) do i (usually|normally|mostly) (wake|get) up\b", low):
        at, n = usual(ask("select at from acts where thing='wake' and at>? order by at", time.time() - 30 * 86400), 2)
        return f"You're usually awake around {at}. That's from {n} morning{'s' if n > 1 else ''}." if at else "I don't know yet. Say I'm awake in the morning, and I'll work it out."

    if re.search(r"\bhow (much|long|many hours) (did|have|do) i stud(y|ied)\b", low) and said != "today":
        blocks = (pet_skills.data.get("study") or {}).get("blocks", [])
        total = sum(max(0, min(e or time.time(), b) - max(s, a)) for s, e in blocks)
        return f"You studied for {length(total)} {said}." + note if total >= 60 else f"I didn't count any study sessions {said}."

    if things and re.search(r"\bhow (long|much time|many (hours|minutes))\b", low) and re.search(r"\b(on|run(ning)?|used?)\b", low):
        got = [(t, on_time(t, a, b)) for t in things]
        if len(got) == 1:
            t, s = got[0]
            return (f"{t[0].upper() + t[1:]} was on for {length(s)} {said}." if s else f"{t[0].upper() + t[1:]} wasn't on {said}.") + note
        on = [(t, s) for t, s in got if s >= 60]
        return (", ".join(f"{t} for {length(s)}" for t, s in on).capitalize() + f" {said}." if on else f"None of them were on {said}.") + note

    if re.search(r"\b(what|which) (do|did|have) i use(d)? (the )?most\b|\b(what|which) (light|thing|one) (do|did) i use (the )?most\b|\bwhich light was on (the )?(most|longest)\b", low):
        pool = THINGS[:4] if "light" in low else THINGS[:6]
        got = sorted(((on_time(t, a, b), t) for t in pool), reverse=True)
        return f"{got[0][1].capitalize() if got[0][1][0] == 'l' else 'T' + got[0][1][1:]}, with {length(got[0][0])} {said}." + note if got[0][0] >= 60 else f"Nothing was on {said}."

    if re.search(r"\b(am i|was i|who am i|do i) (mostly |mainly )?(talk(ing)?|speak(ing)?) (to|with) (you|your|the|a)\b.*\b(ai|llm|script)\b|\bhow (much|many|often)\b.*\b(ai|llm|script)\b.*\b(answer|talk)", low):
        got = dict(ask("select action, count(*) from acts where thing='answer' and at between ? and ? group by action", a, b))
        n = sum(got.values())
        return f"Out of {n} answers {said}, {got.get('ai', 0)} came from my AI and {got.get('script', 0)} from my scripts." if n else f"I haven't counted any answers {said} yet."

    count = re.search(r"\bhow (many times|often|many)\b", low)
    if count:
        if re.search(r"\b(power|electricity|light) (go|went|gone|cut|cuts|outage)s?\b(?! on)", low) and not re.search(r"\blight \d", low):
            n = ask("select count(*) from acts where thing='power' and action='out' and at between ? and ?", a, b)[0][0]
            return (f"The power went out {times(n)} {said}." if n else f"No power cuts {said}.") + note
        if re.search(r"\b(songs?|acapellas?)\b", low):
            n = ask("select count(*) from acts where thing='song' and action='start' and at between ? and ?", a, b)[0][0]
            return (f"You played {n} song{'s' if n > 1 else ''} {said}." if n else f"You didn't play any songs {said}.") + note
        if re.search(r"\b(talk(ed)?|spoke|speak|chat(ted)?) (to|with) you\b|\bconversations?\b", low):
            n = ask("select count(*) from mem where kind='chat' and at between ? and ?", a, b)[0][0]
            return f"We talked {times(n)} {said}."
        if re.search(r"\b(visitors?|guests?|intruders?)\b|\b(people|someone|anyone|somebody)\b.*\b(came|come|visit(ed)?|enter(ed)?|my room)\b", low) and not things:
            n = ask("select count(*) from acts where thing='visitor' and at between ? and ?", a, b)[0][0]
            return f"My guard went off {times(n)} {said}." if n else f"No visitors {said}."
        if re.search(r"\b(leave|left|go out|went out)\b", low) and not things:
            n = ask("select count(*) from acts where thing='leave' and at between ? and ?", a, b)[0][0]
            return f"You told me you were leaving {times(n)} {said}." if n else f"You didn't tell me you were leaving {said}."
        if things:
            off = re.search(r"\b(off)\b", low)
            me = re.search(r"\b(did|have) i\b", low)
            who = " and who!='power'" + (" and not (who='Luna' and note not like '%because Alex said%')" if me else "")
            q = ",".join("?" * len(things))
            n = ask(f"select count(*) from acts where thing in ({q}) and action=? and at between ? and ?{who}", *things, "off" if off else "on", a, b)[0][0]
            name = "your lights" if len(things) > 1 else things[0]
            verb = "off" if off else "on"
            return (f"You turned {name} {verb} {times(n)} {said}." if me else f"{name[0].upper() + name[1:]} went {verb} {times(n)} {said}.") + note if n else f"Not once {said}." + note

    if re.search(r"\bwhen (did|was|were)\b.*\blast\b|\bwhen (was|is) the last (time|power)\b|\blast power cut\b", low):
        if re.search(r"\b(power|electricity)\b", low):
            got = ask("select at from acts where thing='power' and action='out' order by at desc limit 1")
            if not got:
                return "No power cut since I started counting."
            back = ask("select at from acts where thing='power' and action='back' and at>? order by at limit 1", got[0][0])
            return f"The last power cut started at {clock(got[0][0])}" + (f" and lasted {length(back[0][0] - got[0][0])}." if back else ". It's still going on.")
        if len(things) == 1:
            verb = "off" if re.search(r"\boff\b", low) else "on"
            got = ask("select at, who from acts where thing=? and action=? and who!='power' order by at desc limit 1", things[0], verb)
            t = things[0][0].upper() + things[0][1:]
            return f"{t} was last turned {verb} at {clock(got[0][0])}, {'by me' if got[0][1] == 'Luna' else 'by hand'}." if got else f"I haven't seen {things[0]} go {verb} yet."
    return None
