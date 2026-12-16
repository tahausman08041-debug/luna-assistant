"""The presence sensor (Tuya ZG-205W), trusted since Alex fixed it on 2026-12-15.
- tells pet_mind how long nobody has been seen
- room locked/away and somebody walks in: "Alex, is that you?" at once (phone at night)
- nobody there for 10 minutes in the day: lights off; back within 2 hours: they come on again
The mic is a second witness: wake_server writes the time of the last sound in the room (not songs) to SOUND.
Heard = somebody may be there (no lights off); at night the phone is only told when sensor AND mic agree."""
import random
import threading
import time
from datetime import datetime

import pet_guard
import pet_mind
import pet_routines as room
import pet_skills

SENSOR = "binary_sensor.human_presence_sensor_occupancy"
SOUND = "/dev/shm/luna_sound"
EMPTY = 600          # seconds of nobody before the lights go off
WELCOME = 2 * 3600   # the lights come back if somebody is seen again within this
enabled = lambda name: True
st = {"state": None, "since": time.time(), "alerted": 0, "off": None, "night": 0, "noted": 0}  # off = {"at", "on": [...], "strip": "on"/"off"}


def off_for(now=None):
    """Seconds nobody has been seen; 0 if somebody is there or the sensor is offline"""
    return (now or time.time()) - st["since"] if st["state"] == "off" else 0


def heard_ago(now=None):
    """Seconds since Luna's mic last heard a sound in the room"""
    try:
        return (now or time.time()) - float(open(SOUND).read().split()[0])
    except (OSError, ValueError):
        return 1e9


def empty_for(now=None):
    """Seconds that neither the sensor saw nor the mic heard anybody"""
    import pet_laptop  # somebody typing on Alex's laptop is in the room too
    return min(off_for(now), heard_ago(now), pet_laptop.idle_for(now))


def onoff(e):
    try:
        s = room.state(e)["state"]
    except Exception:
        return None
    return s if s in ("on", "off") else None


def lights():
    return [room.LIGHT[n] for n in (3, 1, 2, 4)] + [room.MY_BULBS["2"]]  # 3 first: its Tuya routine turns the strip on


def day(now):
    return 7 <= datetime.fromtimestamp(now).hour < 23


def entered(now):
    a = pet_guard.away()
    if not a or not enabled("presence_guard") or not pet_mind.enabled("guard"):
        return
    if now - a["at"] < 90 or now < pet_guard.guest["until"] or now - st["alerted"] < 600:
        return  # still walking out, a guest, or already asked
    if pet_guard.who["stage"] and now - pet_guard.who["at"] < 90:
        return
    st["alerted"] = now
    at = datetime.fromtimestamp(now).strftime("%I:%M %p").lstrip("0")
    if not day(now):
        st["night"] = now  # the phone only if the mic agrees (see tick)
        return
    w = pet_guard.who
    w.update(stage="asked", at=now, since=now, what="walking into the room", tries=0, name="", command="")
    if a.get("lock") is False:
        pet_guard.say("Hey, is that you, Alex?", "(Alex left the room unlocked. The presence sensor just saw somebody come in. You ask who it is.)")
        return
    mic = " My mic heard them too." if heard_ago(now) < 60 else ""
    pet_guard.tell(f"Somebody walked into your locked room at {at}.{mic}")
    pet_guard.say(random.choice(("Hello? Who's there? Alex, is that you?", "Oh, someone's here! Alex, is that you?")),
                  "(Alex left the room locked. The presence sensor just saw somebody come in. You ask who it is.)")
    threading.Thread(target=pet_guard.no_answer, args=(w["at"],), daemon=True).start()


def studying():
    return any(i.get("kind") == "study" for i in pet_skills.data.get("items", []))


def maybe_off(now):
    if st["off"] or pet_guard.away() or not enabled("auto_off") or not day(now) or studying():
        return
    if empty_for(now) < EMPTY or now - pet_mind.last_talk() < EMPTY or now - pet_mind.room["signal"] < EMPTY:
        return
    if now - room.slept["at"] < 10 * 3600:
        return  # after "good night" the room is how Alex wanted it
    on = [e for e in lights() if onoff(e) == "on"]
    if not on:
        return
    strip = onoff(room.STRIP)
    st["off"] = {"at": now, "on": on, "strip": strip}
    print(f"[PRESENCE] nobody for {int(off_for(now) / 60)} min, lights off: {on}", flush=True)
    for e in on:
        pet_guard.reverting[e] = (time.time(), "off", "because nobody was in the room")
        room.attempt(room.switch, e, "turn_off")
    if strip:
        put_strip(strip)


def put_strip(state):
    def later():
        time.sleep(6)
        if onoff(room.STRIP) not in (None, state):
            pet_guard.reverting[room.STRIP] = (time.time(), state, "to keep it how it was")
            room.attempt(room.switch, room.STRIP, "turn_" + state)
    threading.Thread(target=later, daemon=True).start()


def welcome(now):
    o, st["off"] = st["off"], None
    if not o or now - o["at"] > WELCOME or pet_guard.away() or not enabled("auto_off"):
        return
    back = [e for e in o["on"] if onoff(e) == "off"]
    print(f"[PRESENCE] somebody is back, lights on again: {back}", flush=True)
    for e in back:
        pet_guard.reverting[e] = (time.time(), "on", "because somebody came back into the room")
        room.attempt(room.switch, e, "turn_on")
    if o["strip"]:
        put_strip(o["strip"])


def tick(now=None):
    now = now or time.time()
    try:
        s = room.state(SENSOR)["state"]
    except Exception:
        s = "unavailable"
    if s != st["state"]:
        was, st["state"], st["since"] = st["state"], s, now
        if s == "on" and was == "off":
            entered(now)
            welcome(now)
    if s == "off":
        maybe_off(now)
    if st["night"]:
        seen = st["night"]
        if heard_ago(now) < now - seen + 60:  # a sound from a minute before until now
            st["night"] = 0
            at = datetime.fromtimestamp(seen).strftime("%I:%M %p").lstrip("0")
            pet_guard.tell(f"Somebody walked into your room at {at}: the presence sensor saw them and my mic heard them.")
        elif now - seen > 90:
            st["night"] = 0
            import pet_journal
            pet_journal.write("the presence sensor saw somebody in Alex's room at night while Alex was away, but the mic heard nothing")
    if pet_guard.away() and s != "on" and heard_ago(now) < 5 and now - st["noted"] > 600 and day(now):
        st["noted"] = now
        import pet_journal
        pet_journal.write("Luna's mic heard sounds in Alex's room while Alex was away, the presence sensor saw nobody")


def watch():
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[PRESENCE ERROR] {e!r}", flush=True)
        time.sleep(3)


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    threading.Thread(target=watch, daemon=True).start()
