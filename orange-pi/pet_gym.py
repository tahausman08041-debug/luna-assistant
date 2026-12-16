"""Gym (Alex, 2026-12-16: "add smt about gym"). Luna keeps a gym log by voice or app chat.
"I did chest and triceps today", "I went to the gym", "log bench press 40 kg 3 sets of 10", "I weigh 62 kg",
"when did I last train legs", "what did I do at the gym last time", "how many times did I go this week/month",
"what should I train today", "what's my best bench press", "how much do I weigh", "gym streak". Panel switch "gym"."""
import re
import time
from datetime import date, datetime, timedelta

import pet_skills

enabled = None
PARTS = {"chest": "chest", "back": "back", "legs": "legs", "leg": "legs", "shoulders": "shoulders", "shoulder": "shoulders",
         "arms": "arms", "biceps": "biceps", "bicep": "biceps", "triceps": "triceps", "tricep": "triceps", "abs": "abs", "core": "abs",
         "cardio": "cardio", "running": "cardio", "treadmill": "cardio", "push": "push", "pull": "pull", "full body": "full body", "glutes": "legs"}
ROTATION = ["push", "pull", "legs"]  # what to suggest: the group trained longest ago
GROUP = {"chest": "push", "shoulders": "push", "triceps": "push", "push": "push", "back": "pull", "biceps": "pull", "pull": "pull",
         "legs": "legs", "arms": "push", "full body": "push"}
LIFTS = ["bench press", "incline press", "squat", "deadlift", "overhead press", "shoulder press", "lat pulldown", "barbell row", "row",
         "bicep curl", "curl", "leg press", "pull up", "push up", "dumbbell press", "chest fly", "tricep pushdown", "dips", "plank"]


def setup(is_enabled):
    global enabled
    enabled = is_enabled


def data():
    g = pet_skills.data.setdefault("gym", {})
    g.setdefault("sessions", [])
    g.setdefault("weight", [])
    return g


def today_session(g, now):
    d = datetime.fromtimestamp(now).date().isoformat()
    s = next((s for s in g["sessions"] if s["day"] == d), None)
    if not s:
        s = {"day": d, "at": now, "parts": [], "lifts": []}
        g["sessions"].append(s)
        del g["sessions"][:-500]
    return s


def ago(day_iso):
    n = (date.today() - date.fromisoformat(day_iso)).days
    return "today" if n == 0 else "yesterday" if n == 1 else f"{n} days ago"


def nums(low):
    return low.replace(" kgs", " kg").replace("kilos", "kg").replace("kilograms", "kg")


def handle(message):
    if not enabled or not enabled("gym"):
        return None
    low = re.sub(r"^\W+|\W+$", "", nums(pet_skills.digits(message.lower())).replace("’", "'"))
    now = time.time()
    g = data()
    gymish = re.search(r"\b(gym|workout|work out|worked out|train|trained|training|exercise|lift|lifted|reps?|sets?|bench|squat|deadlift|weigh|weight|kg)\b", low) or any(re.search(rf"\b{p}\b", low) for p in PARTS)
    if not gymish:
        return None
    # body weight
    m = re.search(r"\b(?:i weigh|my weight is|i'?m|weight)\s*(?:now\s*)?(\d{2,3}(?:\.\d)?)\s*kg\b", low)
    if m and not re.search(r"\b(lift|press|squat|bench|deadlift|curl|row)\b", low):
        kg = float(m.group(1))
        with pet_skills.lock:
            g["weight"].append({"day": date.today().isoformat(), "kg": kg})
            del g["weight"][:-400]
            pet_skills.save()
        first = g["weight"][0]
        diff = kg - first["kg"]
        change = "" if len(g["weight"]) < 2 or abs(diff) < 0.1 else f" That's {abs(diff):.1f} kg {'more' if diff > 0 else 'less'} than on {datetime.fromisoformat(first['day']).strftime('%d %B').lstrip('0')}."
        return f"Saved, {kg:g} kg.{change}"
    if re.search(r"\bhow much (do i weigh|did i weigh)\b|\bmy weight\b|\bweight (progress|change)\b|\bhow much weight (have i|did i) (lost|gained|lose|gain)\b", low):
        w = g["weight"]
        if not w:
            return "I don't know your weight yet. Tell me, like: I weigh 62 kg."
        last, first = w[-1], w[0]
        diff = last["kg"] - first["kg"]
        return f"You told me {last['kg']:g} kg {ago(last['day'])}." + ("" if len(w) < 2 else f" Since {datetime.fromisoformat(first['day']).strftime('%d %B').lstrip('0')} that's {abs(diff):.1f} kg {'up' if diff > 0 else 'down'}.")
    # a lift: "log bench press 40 kg 3 sets of 10", "I did squats 60 kg 5 by 5"
    lift = next((l for l in LIFTS if re.search(rf"\b{l}e?s?\b", low)), None)
    m = re.search(r"(\d{1,3}(?:\.\d)?)\s*kg", low)
    if lift and m and re.search(r"\b(log|did|i|today|lifted|hit|pressed|squatted)\b", low) and not re.search(r"\b(what|when|best|max|record|pr)\b", low):
        sets = re.search(r"(\d{1,2})\s*(?:sets?|x|by)\s*(?:of\s*)?(\d{1,3})", low)
        entry = {"ex": lift, "kg": float(m.group(1)), "sets": int(sets.group(1)) if sets else None, "reps": int(sets.group(2)) if sets else None}
        with pet_skills.lock:
            s = today_session(g, now)
            s["lifts"].append(entry)
            pet_skills.save()
        best = max((l["kg"] for ss in g["sessions"] for l in ss["lifts"] if l["ex"] == lift), default=entry["kg"])
        pr = " That's your best ever, nice!" if entry["kg"] >= best and sum(1 for ss in g["sessions"] for l in ss["lifts"] if l["ex"] == lift) > 1 else ""
        return f"Logged {lift}: {entry['kg']:g} kg" + (f", {entry['sets']} sets of {entry['reps']}" if entry["sets"] else "") + "." + pr
    if lift and re.search(r"\b(best|max|record|pr|heaviest|most)\b", low):
        all_ = [(l["kg"], ss["day"]) for ss in g["sessions"] for l in ss["lifts"] if l["ex"] == lift]
        if not all_:
            return f"No {lift} logged yet. Say: log {lift} 40 kg 3 sets of 10."
        kg, day = max(all_)
        return f"Your best {lift} is {kg:g} kg, {ago(day)}."
    # a session: "I did chest and triceps today", "I went to the gym", "trained legs"
    parts = sorted({v for k, v in PARTS.items() if re.search(rf"\b{k}\b", low)})
    did = re.search(r"\b(i did|did|i trained|trained|i hit|hit|worked out|i worked|went to the gym|been to the gym|back from the gym|gym done|finished (my )?workout|today was)\b", low)
    if did and not re.search(r"\b(when|what|how|should|did i)\b", low):
        with pet_skills.lock:
            s = today_session(g, now)
            s["parts"] = sorted(set(s["parts"]) | set(parts))
            pet_skills.save()
        week = sum(1 for ss in g["sessions"] if date.fromisoformat(ss["day"]) > date.today() - timedelta(days=7))
        what = " and ".join(parts) if parts else "a gym session"
        return f"Logged {what} for today. That's {week} gym day{'s' if week != 1 else ''} this week. Drink water and eat some protein, boss."
    if re.search(r"\bwhen did i (last )?(train|do|hit|work)\b|\blast time i (trained|did)\b", low):
        want = parts or ["any"]
        for p in want:
            hit = next((ss for ss in reversed(g["sessions"]) if p == "any" or p in ss["parts"] or GROUP.get(p) in [GROUP.get(x) for x in ss["parts"]]), None)
            if hit:
                return f"You last trained {p if p != 'any' else ''} {ago(hit['day'])}".replace("  ", " ") + (f": {', '.join(hit['parts'])}." if p == "any" and hit["parts"] else ".")
        return "I haven't logged that yet. Tell me after the gym, like: I did legs today."
    if re.search(r"\bwhat did i (do|train) (at|in) the gym\b|\blast (gym|workout|session)\b", low):
        if not g["sessions"]:
            return "No gym sessions logged yet. After the gym, tell me what you did."
        s = g["sessions"][-1]
        lifts = "; ".join(f"{l['ex']} {l['kg']:g} kg" + (f" {l['sets']}x{l['reps']}" if l["sets"] else "") for l in s["lifts"])
        return f"Your last gym day was {ago(s['day'])}: {', '.join(s['parts']) or 'a session'}" + (f". Lifts: {lifts}." if lifts else ".")
    if re.search(r"\bhow (many|often)\b.*\b(gym|workout|trained|times)\b|\bgym streak\b|\bgym days\b", low):
        days = 30 if re.search(r"\bmonth\b", low) else 7
        n = sum(1 for ss in g["sessions"] if date.fromisoformat(ss["day"]) > date.today() - timedelta(days=days))
        streak, d = 0, date.today()
        have = {ss["day"] for ss in g["sessions"]}
        if d.isoformat() not in have:
            d -= timedelta(days=1)
        while d.isoformat() in have:
            streak, d = streak + 1, d - timedelta(days=1)
        return f"{n} gym day{'s' if n != 1 else ''} in the last {days} days." + (f" You're on a {streak} day streak." if streak > 1 else "")
    if re.search(r"\bwhat should i (train|do|hit|work)\b|\bwhat'?s my (workout|split) today\b|\bwhich (muscle|day)\b", low):
        last = {}
        for ss in g["sessions"]:
            for p in ss["parts"]:
                if GROUP.get(p):
                    last[GROUP[p]] = ss["day"]
        pick = min(ROTATION, key=lambda r: last.get(r, "0000"))
        what = {"push": "push: chest, shoulders and triceps", "pull": "pull: back and biceps", "legs": "legs: squats, leg press and calves"}[pick]
        return f"Go for {what}." + (f" You last did {pick} {ago(last[pick])}." if pick in last else " You haven't logged that one yet.")
    return None


def live():
    g = data()
    if not g["sessions"]:
        return ""
    s = g["sessions"][-1]
    return f"last gym day {ago(s['day'])}" + (f" ({', '.join(s['parts'])})" if s["parts"] else "")
