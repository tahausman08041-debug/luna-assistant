"""Your test schedule (fill in TESTS below).
"what's my test tomorrow", "when is my physics test", "next test", "tests this week", "when are the pre-boards",
"what's in my english test". Evening reminder the day before (7:30 PM), and she asks how it went (follow-ups).
Computer Science group: the Biology/Computer tests are Computer for Alex. Panel switch "tests"."""
import re
import threading
import time
from datetime import date, datetime, timedelta

import pet_skills

enabled = None

# date, test, subject, chapters / part
# YOUR test schedule goes here: (date, test, subject, chapters). This is a made-up example.
TESTS = [
    ("2027-01-11", "CT-1", "Physics", "10, 11"), ("2027-01-12", "CT-1", "Chemistry", "14"), ("2027-01-13", "CT-1", "Maths", "1"),
    ("2027-01-18", "CT-2", "Physics", "12"), ("2027-01-19", "CT-2", "English", ""), ("2027-02-20", "Pre-board", "Physics", "full book"),
]
OFF = {"2027-01-17": "a holiday"}  # dates without tests: "a holiday", "prep leave"...
ENGLISH = {"CT-2": "the units for that test"}  # what each English test covers (optional)
SUBJECTS = {"physics": "Physics", "chemistry": "Chemistry", "chem": "Chemistry", "maths": "Maths", "math": "Maths", "mathematics": "Maths",
            "english": "English", "urdu": "Urdu", "computer": "Computer", "cs": "Computer", "pak": "Pak Studies", "pakistan": "Pak Studies",
            "pak studies": "Pak Studies", "tq": "TQ", "tarjama": "TQ", "quran": "TQ", "biology": "Computer"}


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    threading.Thread(target=watch, daemon=True).start()


def tests_on(d):
    return [t for t in TESTS if t[0] == d.isoformat()]


def say(t, with_day=True):
    d = date.fromisoformat(t[0])
    when = ""
    if with_day:
        today = date.today()
        when = "today" if d == today else "tomorrow" if d == today + timedelta(days=1) else d.strftime("on %A %d %B").replace(" 0", " ")
    name = {"Pre-board": "the pre-board", "FLP-1": "the full paper FLP-1", "FLP-2": "the full paper FLP-2"}.get(t[1], t[1])
    part = (" chapter " if re.match(r"^\d+$", t[3]) else " chapters " if re.match(r"^\d", t[3]) else ", ") + t[3] if t[3] else ""
    part = re.sub(r", (\d+)$", r" and \1", part)
    return f"{name} {t[2]}{part}" + (f" {when}" if when else "")


def upcoming(n=5, after=None):
    if after is None:  # after 2 PM today's tests are done
        after = date.today() if datetime.now().hour < 14 else date.today() + timedelta(days=1)
    return [t for t in TESTS if date.fromisoformat(t[0]) >= after][:n]


def live():
    """For her AI's live facts"""
    today, tom = date.today(), date.today() + timedelta(days=1)
    bits = []
    for d, w in ((today, "today"), (tom, "tomorrow")):
        ts = tests_on(d)
        if ts:
            bits.append(f"test {w}: " + ", ".join(say(t, False) for t in ts))
        elif d.isoformat() in OFF:
            bits.append(f"{w} is {OFF[d.isoformat()]}, no test")
    return "; ".join(bits)


def handle(message):
    if not enabled or not enabled("tests"):
        return None
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    if not re.search(r"\b(tests?|exams?|papers?|ct|flp|pre.?boards?|schedule|date ?sheet|syllabus)\b", low):
        return None
    if re.search(r"\b(i have|i've got|my .* is on)\b", low) and not re.search(r"\b(what|when|which)\b", low):
        return None  # "I have a test tomorrow" is for follow-ups
    today = date.today()
    subj = next((v for k, v in sorted(SUBJECTS.items(), key=lambda x: -len(x[0])) if re.search(rf"\b{k}\b", low)), None)
    if re.search(r"\bpre.?boards?\b", low):
        pre = [t for t in TESTS if t[1] == "Pre-board"]
        days = (date.fromisoformat(pre[0][0]) - today).days
        fd, ld = date.fromisoformat(pre[0][0]), date.fromisoformat(pre[-1][0])
        return (f"The pre-board exams run from {fd.strftime('%d %B').lstrip('0')} to {ld.strftime('%d %B %Y').lstrip('0')}, that's {days} days away. First paper: {pre[0][2]} on {fd.strftime('%A %d %B').replace(' 0', ' ')}."
                if days > 0 else "The pre-boards are on now. " + ", ".join(say(t) for t in upcoming(2)) + ".")
    if re.search(r"\b(syllabus|what'?s in|what is in|cover|covers|prepare|learn for)\b", low) and subj == "English":
        t = next((t for t in upcoming(30) if t[2] == "English"), None)
        if t:
            return f"Your next English test is {say(t)}. It covers {ENGLISH.get(t[1], 'the units for that test')}."
    if subj:
        t = next((t for t in upcoming(60) if t[2] == subj), None)
        if not t:
            return f"No more {subj} tests on your schedule."
        return f"Your next {subj} test is {say(t)}."
    if re.search(r"\btoday\b", low):
        ts = tests_on(today)
        return ("Today you have " + " and ".join(say(t, False) for t in ts) + ".") if ts else (f"No test today, it's {OFF[today.isoformat()]}." if today.isoformat() in OFF else "No test today.")
    if re.search(r"\b(tomorrow|tmrw)\b", low):
        tom = today + timedelta(days=1)
        ts = tests_on(tom)
        if ts:
            return "Tomorrow you have " + " and ".join(say(t, False) for t in ts) + ". Want to revise? Say quiz me on " + ts[0][2].lower() + (" chapter " + re.findall(r"\d+", ts[0][3])[0] if re.findall(r"\d+", ts[0][3]) else "") + "."
        return f"No test tomorrow, it's {OFF[tom.isoformat()]}." if tom.isoformat() in OFF else "No test tomorrow."
    if re.search(r"\b(this week|week|coming|upcoming|schedule|next few|list)\b", low):
        end = today + timedelta(days=7)
        ts = [t for t in TESTS if today <= date.fromisoformat(t[0]) <= end]
        return ("This week: " + "; ".join(say(t) for t in ts) + ".") if ts else "No tests in the next 7 days."
    if re.search(r"\b(next|when)\b", low):
        t = upcoming(1)
        return f"Your next test is {say(t[0])}." if t else "Your test schedule is finished. Best of luck!"
    return None


def evening(now=None):
    """7:30 PM the day before a test: a reminder, and a follow-up for after it"""
    now = now or datetime.now()
    tom = now.date() + timedelta(days=1)
    ts = tests_on(tom)
    stamp = tom.isoformat()
    if not ts or pet_skills.data.get("tests_told") == stamp:
        return False
    pet_skills.data["tests_told"] = stamp
    t = ts[0]
    pet_skills.add_item("news", time.time(), f"Heads up: tomorrow you have {say(t, False)}. Want to revise tonight?")
    ask = datetime.combine(tom, datetime.min.time()).replace(hour=15, minute=30).timestamp()
    fs = pet_skills.data.setdefault("followups", [])
    what = f"{t[2]} test" if t[1] != "Pre-board" else f"{t[2]} pre-board"
    if not any(f["what"] == what and f["day"] == stamp for f in fs):
        fs.append({"what": what, "day": stamp, "hour": None, "ask_at": ask, "made": time.time()})
    pet_skills.save()
    print(f"[TESTS] reminded: {t}", flush=True)
    return True


def watch():
    while True:
        time.sleep(60)
        try:
            n = datetime.now()
            if enabled and enabled("tests") and (n.hour, n.minute) >= (19, 30) and n.hour < 22:
                evening(n)
        except Exception as e:
            print(f"[TESTS ERROR] {e!r}", flush=True)
