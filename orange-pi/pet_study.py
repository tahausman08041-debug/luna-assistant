"""Study sessions with a Pomodoro timer and lights.

"Study session": 4 rounds of 25 minutes with 5 minute breaks. "Study for 25 minutes" or "study for 2 hours" also
work. The bulbs are bright cool white while studying (easiest to focus in), warm and softer in the breaks, and go
back to how they were at the end. "How long is left in my study session", "stop studying", "how much did I study today"."""
import re
import threading
import time
from datetime import datetime

import pet_disco
import pet_routines as room
import pet_skills as s

FOCUS, REST, ROUNDS = 25 * 60, 5 * 60, 4
FOCUS_LIGHT = {"color_temp_kelvin": 6000, "brightness_pct": 100}
REST_LIGHT = {"color_temp_kelvin": 2700, "brightness_pct": 50}
before = {}  # how the lights were when the session started
lights_on = lambda: True
quiet_phone = lambda: True  # panel switch "focus_dnd"


def phone(on):
    if quiet_phone():
        import pet_phone
        pet_phone.dnd(on)


def light(data):
    """Runs in the background, the bulbs can take a while to wake up"""
    def work():
        room.latest[0] += 1
        had_power = room.power_up()
        room.set_bulbs(pet_disco.BULBS, data, had_power, room.latest[0])
    if lights_on():
        threading.Thread(target=work, daemon=True).start()


def lights_start():
    if not lights_on():
        return
    try:
        before.clear()
        before["switch"] = room.state(room.LIGHT[4])["state"]
        before["bulbs"] = {b: room.state(b) for b in pet_disco.BULBS}
        before["strip"] = room.state(room.STRIP)["state"]
        seen = [s for s in before["bulbs"].values() if s["state"] in ("on", "off")]
        for b, s in before["bulbs"].items():
            if s["state"] not in ("on", "off") and seen and before["switch"] == "on":
                before["bulbs"][b] = seen[0]  # still waking up: it should look like the other one
    except Exception as e:
        print(f"[STUDY ERROR] {e!r}", flush=True)
    room.stop_disco()
    light(FOCUS_LIGHT)
    if before.get("strip") == "on":
        strip("off", "for the study session")


def strip(state, why):
    import pet_guard
    pet_guard.reverting[room.STRIP] = (time.time(), state, why)  # Luna's own, not a person at the switches
    threading.Thread(target=room.attempt, args=(room.switch, room.STRIP, "turn_" + state), daemon=True).start()


def lights_back():
    """The bulbs as they were; whatever was off goes off again"""
    if not lights_on() or not before:
        return
    old = dict(before)
    before.clear()
    room.latest[0] += 1
    def work():
        for b, was in old.get("bulbs", {}).items():
            if was["state"] == "on":
                room.attempt(room.bulb, b, pet_disco.as_before(was))
            elif was["state"] == "off":
                room.attempt(room.switch, b, "turn_off")
        if old.get("switch") == "off":
            room.attempt(room.switch, room.LIGHT[4], "turn_off")
            room.attempt(room.switch, room.OWN_POWER, "turn_off")
        if old.get("strip") == "on":
            strip("on", "because the study session was over")
    threading.Thread(target=work, daemon=True).start()


def bell(answer):
    """answer = what /due tells the pet. Changes the lights when a study bell rings."""
    _, kind, text = answer.split("|", 2)
    if kind == "study":
        if text.startswith("Break time"):
            light(REST_LIGHT)
        elif text.startswith("Break's over"):
            light(FOCUS_LIGHT)
        else:
            lights_back()
            phone(False)


def log():
    return s.data.setdefault("study", {"blocks": []})  # [start, end] of every focus block


def studied(day):
    now = time.time()
    return sum(max(0, min(end, now) - start) for start, end in log()["blocks"] if datetime.fromtimestamp(start).date() == day)


def next_step(low):
    """'how long till my break?', 'when does the session end?', 'how much time is left?' from the real timers"""
    if not re.search(r"\b(break|breaks|session|studying|study|pomodoro|focus|time left|how much longer|how long (left|more))\b", low) or not re.search(r"\b(when|how long|how much|time left|till|until|left|next|is it)\b", low):
        return None
    now = time.time()
    with s.lock:
        items = sorted((i for i in s.data["items"] if i["kind"] == "study" and i["at"] > now), key=lambda i: i["at"])
    if not items:
        return "There's no study session running right now. Say focus mode to start one." if re.search(r"\b(break|session|study|focus)\b", low) else None
    mins = lambda t: max(1, round((t - now) / 60))
    nxt = items[0]
    end = next((i for i in items if i["text"].startswith("Study session finished")), items[-1])
    if nxt["text"].startswith("Break's over"):
        return f"You're on a break right now. It ends in {mins(nxt['at'])} minute{'s' if mins(nxt['at']) != 1 else ''}."
    if nxt["text"].startswith("Break time"):
        return f"Your next break is in {mins(nxt['at'])} minute{'s' if mins(nxt['at']) != 1 else ''}. The whole session ends in {mins(end['at'])} minutes."
    return f"The session ends in {mins(nxt['at'])} minute{'s' if mins(nxt['at']) != 1 else ''}, no more breaks before that."


def handle(message):
    msg = s.digits(message)
    low = msg.lower()
    step = next_step(low)
    if step:
        return step
    if not re.search(r"\b(study|studying|studied|pomodoro|focus)\b", low):
        return None
    now = time.time()
    with s.lock:
        waiting = [i for i in s.data["items"] if i["kind"] == "study"]
        if re.search(r"\b(how (much|long)|how many)\b.*\b(did|have|had) i\b|\bstudied today\b", low):
            t = studied(datetime.now().date())
            return f"You've studied for {s.spoken_duration(t)} today. {'Nice work!' if t >= 1800 else 'Keep going!'}" if t >= 60 else "Nothing yet today. Want to start? Say: study for 25 minutes."
        if re.search(r"\b(left|remaining)\b", low):
            return f"{s.spoken_duration(waiting[0]['at'] - now)} until the next bell." if waiting else "You're not in a study session."
        if re.search(r"\b(stop|end|cancel|finish|done|quit)\b", low):
            if not waiting:
                return "You're not in a study session."
            s.data["items"] = [i for i in s.data["items"] if i["kind"] != "study"]
            log()["blocks"] = [[a, min(b, now)] for a, b in log()["blocks"] if a < now]
            s.save()
            lights_back()
            phone(False)
            return f"Okay, session over. You studied for {s.spoken_duration(max(1, studied(datetime.now().date())))} today."
        if not re.search(r"\b(start|begin|set|let's|lets|i want to|i need to|time to|going to|gonna|help me|turn on|switch on|enable|activate)\b", low) and not re.match(r"\W*(study|focus|pomodoro)\b", low):
            return None
        total, _ = s.duration(msg)
        if not total and re.search(r"\b(how|what|why|tips?|for my|chapter)\b", low):
            return None  # a question about studying, the AI can have it
        pomodoro = not total  # no time given: the classic four rounds
        total = total or ROUNDS * FOCUS + (ROUNDS - 1) * REST
        if total < 60 or total > 6 * 3600:
            return "Pick something between one minute and six hours."
        s.data["items"] = [i for i in s.data["items"] if i["kind"] != "study"]
        log()["blocks"] = [b for b in log()["blocks"] if b[0] > now - 400 * 86400 and b[0] < now]
        log()["blocks"] = [[a, min(b, now)] for a, b in log()["blocks"]]
        at, end, split = now, now + total, total > 45 * 60
        while at < end - 1:
            stop = min(end, at + FOCUS) if split else end
            if end - stop < REST + 300:  # don't leave a tiny last round
                stop = end
            log()["blocks"].append([at, stop])
            if stop >= end - 1:
                s.add_item("study", stop, "Study session finished. Great work, go stretch a little!")
                break
            s.add_item("study", stop, "Break time! Five minutes off.")
            s.add_item("study", stop + REST, "Break's over. Back to it, you've got this!")
            at = stop + REST
        s.save()
    lights_start()
    phone(True)
    dnd = " Your phone is on do not disturb." if quiet_phone() else ""
    if pomodoro:
        return "Focus mode on. Study lights, four rounds of 25 minutes with five minute breaks, and I'll stay quiet." + dnd + " Good luck!"
    if split:
        return f"Okay, {s.spoken_duration(total)} of studying, with a five minute break every 25 minutes. Good luck!"
    return f"Okay, {s.spoken_duration(total)} of studying starts now. I'll tell you when it's done. Good luck!"
