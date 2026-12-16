"""Wake-up alarm (first called gentle alarm): the bulbs slowly get brighter before it rings, like a sunrise. Only for alarms set with the
word "gentle"; a normal alarm just rings. "Test the gentle alarm" shows it in one minute.

Bulb 2 always has power, so it can start very dim. Bulb 1 comes on the way it was when switch 4 cut its
power: after "good night" (or the test) that is a faint red glow and it joins from the start, otherwise it only
joins at the end. It does nothing if the lights are already on, and stops if
the alarm is cancelled or Alex changes the lights in between.
"""
import re
import threading
import time

import requests

import pet_routines as room
import pet_skills

LOUDNESS = 10  # of the birds at the end, on the pet's own scale: 10 is its loudest (Alex wants 100%)
BIRDS = 10    # minutes before the alarm that the birds start, very softly
MUSIC_URL = "http://192.168.1.201:5006"
MINUTES = 30  # what the studies on waking up with light used (dawn simulation, 0 to about 250-300 lux)
enabled = lambda: False
done = {}  # alarm -> when its sunrise was started or skipped


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    def lit():
        try:
            return room.state(room.LIGHT[4])["state"] == "on" or room.state(room.MY_BULBS["2"])["state"] == "on"
        except Exception:
            return False
    pet_skills.lights_lit = lit
    threading.Thread(target=watch, daemon=True).start()


def alarms():
    with pet_skills.lock:
        return [i["at"] for i in pet_skills.data["items"] if i["kind"] == "alarm" and i["text"].startswith("gentle")]


def look(part):
    """part 0..1 of the way, like the real sun: deep red, orange, warm white, then bright daylight.
    Eyes notice small steps in the dark much more, so it starts very slowly."""
    bright = max(1, round(100 * part ** 2.2))
    if part < 0.4:
        p = part / 0.4
        return {"brightness_pct": bright, "hs_color": [round(4 + 26 * p), round(100 - 18 * p)]}
    p = (part - 0.4) / 0.6
    return {"brightness_pct": bright, "color_temp_kelvin": round(2700 + 2300 * p)}


def birds(seconds, hold):
    """Birdsong that grows from a whisper until the alarm and stays a while. Returns whether it started."""
    try:
        if requests.get(f"{MUSIC_URL}/info", timeout=4).text.startswith(("Playing", "Loading")):
            return False  # something else is on (maybe a surah): leave it
        requests.post(f"{MUSIC_URL}/nature", params={"kind": "birds", "rise": int(seconds), "hold": hold, "level": LOUDNESS}, timeout=6).raise_for_status()
        return True
    except requests.RequestException as e:
        print(f"[SUNRISE ERROR] {e!r}", flush=True)
        return False


def birds_off():
    try:
        if "Birds" in requests.get(f"{MUSIC_URL}/info", timeout=4).text:
            requests.post(f"{MUSIC_URL}/stop", timeout=4)
    except requests.RequestException:
        pass


def make_sure(bulbs, ticket):
    """The bulbs sometimes lose the WiFi for half a minute: keep trying until both are really bright"""
    until = time.time() + 150
    while time.time() < until and ticket == room.latest[0]:
        time.sleep(6)
        left = []
        for b in bulbs:
            try:
                now = room.state(b)
                if now["state"] == "off":
                    return  # Alex switched it off
                if now["state"] != "on" or (now["attributes"].get("brightness") or 0) < 245:
                    left.append(b)
                    if now["state"] == "on":
                        room.bulb(b, look(1))
            except Exception:
                left.append(b)
        if not left:
            return
        bulbs = left


def sunrise(at):
    sleeper = room.MY_BULBS["2"]
    # If Luna's server restarts in the middle of a sunrise, it carries on where it should be by now
    resumed = pet_skills.data.get("sunrise") or {}
    resumed = resumed if resumed.get("at") == at else None
    if not resumed and (room.state(room.LIGHT[4])["state"] == "on" or room.state(sleeper)["state"] == "on"):
        print("[SUNRISE] the lights are already on", flush=True)
        return
    room.latest[0] += 1
    ticket, both = room.latest[0], False
    sing = None  # None = not yet
    together = bool(pet_skills.data.get("bulb_1_dim")) or bool(resumed)  # "good night" left bulb 1 as a faint red glow
    if not together and room.state(room.LIGHT[4])["state"] == "unavailable" and room.state(room.MY_BULBS["1"])["state"] == "off":
        together = both = True  # the wall panel is offline but bulb 1 has power: it can start dim as well
    elif together:
        both = True
        room.attempt(room.switch, room.LIGHT[4], "turn_on")
        room.insist({room.LIGHT[4]: "turn_on"}, ticket, MINUTES + 5)
        pet_skills.data["bulb_1_dim"] = False
    length = resumed["length"] if resumed else min(MINUTES * 60, at - time.time())  # shorter if the alarm is close
    if not resumed:
        with pet_skills.lock:
            pet_skills.data["sunrise"] = {"at": at, "length": length}
            pet_skills.save()
    step = max(2, min(15, length / 40))
    print("[SUNRISE] carrying on after a restart" if resumed else "[SUNRISE] starting", flush=True)
    while True:
        now = time.time()
        if ticket != room.latest[0] or not enabled() or (at not in alarms() and now < at - 3):
            print("[SUNRISE] stopped early", flush=True)
            if sing:
                birds_off()
            return
        part = min(1, max(0, 1 - (at - now) / length))
        if now > at - length + 6 and not resumed and room.state(sleeper)["state"] == "off":
            print("[SUNRISE] somebody switched the light off", flush=True)
            if sing:
                birds_off()
            return
        resumed = None
        room.attempt(room.bulb, sleeper, look(part))
        if together and room.state(room.MY_BULBS["1"])["state"] != "unavailable":
            room.attempt(room.bulb, room.MY_BULBS["1"], look(part))
        if sing is None and at - now < min(BIRDS * 60, length * 0.75):
            sing = birds(max(15, at - now - 2), 240 if length > 90 else 15)
        if at - now < min(90, length * 0.45) and not both:
            both = True
            room.attempt(room.switch, room.LIGHT[4], "turn_on")
            room.insist({room.LIGHT[4]: "turn_on"}, ticket)
            threading.Thread(target=room.set_bulbs, args=([room.MY_BULBS["1"]], look(1), False, ticket), daemon=True).start()
        if part >= 1:
            threading.Thread(target=make_sure, args=([sleeper, room.MY_BULBS["1"]], ticket), daemon=True).start()
            return  # the birds sing on for a few minutes
        time.sleep(min(step, max(1, at - now)))


def watch():
    while True:
        try:
            now = time.time()
            for at in alarms():
                # after "good night" it may try again: the lights were still on the first time
                if 10 < at - now <= MINUTES * 60 and enabled() and (at not in done or room.slept["at"] > done[at]):
                    done[at] = now
                    sunrise(at)
        except Exception as e:
            print(f"[SUNRISE ERROR] {e!r}", flush=True)
        time.sleep(2)


def test(seconds=60):
    """Lights off, a short sunrise, then the soft good morning"""
    room.latest[0] += 1
    room.stop_disco()
    room.attempt(room.switch, room.OWN_POWER, "turn_off")
    room.dim_bulb_1()
    room.attempt(room.switch, room.LIGHT[4], "turn_off")
    time.sleep(12)
    pet_skills.add_item("alarm", time.time() + seconds + 2, "gentle test")


def handle(message):
    low = message.lower()
    if re.search(r"\b(i'?m|i am) (awake|up|getting up|a ?wink|a ?wake|a week)\b|\bi('m| am)? woke( up)?\b", low) and len(low.split()) <= 8:
        birds_off()
        return "BRIEFING"
    if pet_skills.GENTLE.search(low) and re.search(r"\b(test|try|demo|show me)\b", low):
        if not enabled():
            return "The wake-up alarm is switched off in the panel."
        seconds, _ = pet_skills.duration(pet_skills.digits(low))
        seconds = max(60, min(MINUTES * 60, seconds or 60))
        threading.Thread(target=test, args=(seconds,), daemon=True).start()
        return f"Okay! Lights off, then a {seconds // 60} minute sunrise with birds, and a soft good morning."
    return None
