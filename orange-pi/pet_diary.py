"""Daily diary (Alex picked "4", 2026-12-16): every night a short summary of the day is written and kept.
"what did I do today / yesterday / last Tuesday / on 14 December", "read my diary". Facts come from her own
counts (luna_memory.db acts, study log, test schedule, chat topics), her AI only phrases them. Panel switch "diary"."""
import json
import os
import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

import requests

import pet_skills

enabled = model = options = None
DB = os.path.expanduser("~/luna_memory.db")
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def setup(is_enabled, model_, options_):
    global enabled, model, options
    enabled, model, options = is_enabled, model_, options_
    threading.Thread(target=watch, daemon=True).start()


def store():
    return pet_skills.data.setdefault("days", {})


def facts(day):
    """What really happened that day, as short plain facts"""
    a = datetime.combine(day, datetime.min.time()).timestamp()
    b = a + 86400
    out = []
    try:
        import pet_study
        m = round(pet_study.studied(day) / 60)
        out.append(f"studied {m} minutes" if m else "didn't study")
    except Exception:
        pass
    try:
        import pet_tests
        ts = pet_tests.tests_on(day)
        if ts:
            out.append("had " + " and ".join(pet_tests.say(t, False) for t in ts))
    except Exception:
        pass
    try:
        c = sqlite3.connect(DB, timeout=5)
        q = lambda sql, *x: c.execute(sql, x).fetchall()
        songs = q("select count(*) from acts where thing='song' and action='start' and at between ? and ?", a, b)[0][0]
        if songs:
            out.append(f"played {songs} songs")
        talks = q("select count(*) from acts where thing='command' and at between ? and ?", a, b)[0][0]
        if talks:
            out.append(f"talked to me {talks} times")
        knocks = q("select count(*) from acts where thing='visitor' and at between ? and ?", a, b)[0][0]
        if knocks:
            out.append(f"had {knocks} visitor{'s' if knocks > 1 else ''} at your room")
        cuts = q("select count(*) from acts where thing='grid' and action in ('off','out') and at between ? and ?", a, b)[0][0]
        if cuts:
            out.append(f"had {cuts} power cut{'s' if cuts > 1 else ''}")
        sleep = q("select at from acts where thing='sleep' and at between ? and ? order by at desc limit 1", a + 18 * 3600, b + 5 * 3600)
        if sleep:
            out.append("said good night at " + datetime.fromtimestamp(sleep[0][0]).strftime("%I:%M %p").lstrip("0"))
        topics = [r[0] for r in q("select text from mem where kind='diary' and at between ? and ? order by at", a, b)][-4:]
        if topics:
            out.append("chatted about " + "; ".join(t.replace("Alex talked about ", "").strip(" .")[:90] for t in topics))
        c.close()
    except sqlite3.Error:
        pass
    return out


def write(day):
    """The diary entry for a day: her AI phrases the facts, the plain facts if the AI can't"""
    fs = facts(day)
    if not fs:
        return None
    plain = day.strftime("%A %d %B").replace(" 0", " ") + ": " + "; ".join(fs) + "."
    text = plain
    try:
        r = requests.post("http://localhost:11434/api/chat", timeout=120, json={
            "model": model(), "stream": False, "keep_alive": -1, "options": {**options, "num_predict": 90, "temperature": 0.4},
            "messages": [{"role": "system", "content": "Write Alex's diary entry for the day in 2 or 3 short, warm sentences, as Luna talking to Alex (say you). Use ONLY these facts, add nothing, no lists."},
                         {"role": "user", "content": "; ".join(fs)}]})
        got = re.sub(r"\s+", " ", r.json()["message"]["content"]).strip()
        if 20 < len(got) < 500:
            text = got
    except Exception as e:
        print(f"[DIARY] AI didn't answer: {e!r}"[:120], flush=True)
    with pet_skills.lock:
        store()[day.isoformat()] = {"text": text, "facts": fs}
        days = store()
        for k in sorted(days)[:-400]:
            del days[k]
        pet_skills.save()
    print(f"[DIARY] {day}: {text[:120]}", flush=True)
    return text


def watch():
    while True:
        time.sleep(120)
        try:
            n = datetime.now()
            if enabled and enabled("diary") and n.hour == 23 and n.minute >= 30 and date.today().isoformat() not in store():
                write(date.today())
        except Exception as e:
            print(f"[DIARY ERROR] {e!r}", flush=True)


def which_day(low):
    today = date.today()
    if re.search(r"\btoday\b|\bso far\b", low):
        return today
    if re.search(r"\byesterday\b", low):
        return today - timedelta(days=1)
    m = re.search(r"\b(\d+) days? ago\b", low)
    if m:
        return today - timedelta(days=int(m.group(1)))
    for k, name in enumerate(WEEKDAYS):
        if re.search(rf"\b{name}\b", low):
            back = (today.weekday() - k) % 7 or 7
            return today - timedelta(days=back)
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)? (january|february|march|april|may|june|july|august|september|october|november|december)\b", low)
    if m:
        try:
            d = datetime.strptime(f"{m.group(1)} {m.group(2).title()} {today.year}", "%d %B %Y").date()
            return d if d <= today else d.replace(year=today.year - 1)
        except ValueError:
            return None
    return None


def handle(message):
    if not enabled or not enabled("diary"):
        return None
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    if not re.search(r"\bwhat did i (do|get up to|study)\b|\bmy diary\b|\bdiary\b|\bhow was my (day|week)\b|\bwhat happened (today|yesterday|on|last)\b|\bsummar\w* (of )?my (day|week)\b", low):
        return None
    if re.search(r"\bweek\b", low):
        days = [date.today() - timedelta(days=i) for i in range(6, -1, -1)]
        lines = [store()[d.isoformat()]["text"] for d in days if d.isoformat() in store()]
        return (" ".join(lines[-3:])) if lines else "I don't have diary entries for this week yet. I write one every night at 11:30."
    day = which_day(low) or date.today()
    entry = store().get(day.isoformat())
    if entry and day != date.today():
        return entry["text"]
    fs = facts(day)  # today, or a day before the diary started: from her counts
    if not fs:
        return "I don't have anything for that day."
    when = "So far today" if day == date.today() else day.strftime("On %A %d %B").replace(" 0", " ")
    return when + " you " + ", ".join(fs) + "."
