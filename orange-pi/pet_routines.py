"""Good night, cozy mode and bright mode.

Alex's own Tuya routine: switch 3 off = bulbs warm and the bed strip on, switch 3 on = bulbs cool and the
strip off. Cozy and bright do the same, and also work when switch 3 was already that way.
"""
import random
import re
import threading
import time

import requests

import pet_disco
import pet_skills

MUSIC_URL = "http://192.168.1.201:5006"
LIGHT = {n: "switch.alex_s_fan_" + e for n, e in {1: "alex_room_switches_1", 2: "room_light_2", 3: "room_light_3", 4: "room_light_4"}.items()}
STRIP = "switch.homelab_fans_switch_1"  # under the bed, directly through LocalTuya
switch = bulb = state = None  # switch(entity, "turn_on"/"turn_off"), bulb(entity, data), state(entity)
# As Alex calls them. In the Tuya app the numbers are the other way round.
MY_BULBS = {"1": "light.the_light_2_2", "2": "light.the_light_1_2"}
OWN_POWER = MY_BULBS["2"]  # stays lit when switch 4 goes off
slept = {"at": 0}  # when the last "good night" had finished switching the lights off
latest = [0]  # goes up with every routine, so an old one stops retrying


def setup(switch_, bulb_, state_):
    global switch, bulb, state
    switch, bulb, state = switch_, bulb_, state_


def strip_offline():
    try:
        return state(STRIP)["state"] == "unavailable"
    except Exception:
        return False


def set_strip(action, ticket):
    """The strip's plug sometimes drops off the WiFi: keep trying for 10 minutes"""
    until = time.time() + 600
    while strip_offline() and time.time() < until:
        time.sleep(10)
        if ticket != latest[0]:
            return
    attempt(switch, STRIP, action)


def attempt(what, *args):
    """One light that doesn't answer shouldn't stop the rest"""
    for last in (False, True):
        try:
            return what(*args)
        except requests.ConnectionError:
            if not last:
                time.sleep(1)  # Home Assistant sometimes drops a connection, the second try works
                continue
            print(f"[ROUTINE ERROR] {args}: no connection", flush=True)
        except Exception as e:
            print(f"[ROUTINE ERROR] {args}: {e!r}", flush=True)
            return


def insist(wanted, ticket, minutes=10):
    """The wall panel drops off the WiFi now and then, and then a command is simply lost. Checks what the switches
    really did and sends it again until they did it. wanted = {entity: "turn_on"/"turn_off"}"""
    def work():
        left, until = dict(wanted), time.time() + minutes * 60
        while left and time.time() < until and ticket == latest[0]:
            time.sleep(6)
            for e, action in list(left.items()):
                try:
                    now = state(e)["state"]
                except Exception:
                    continue
                if now == action[5:]:
                    del left[e]
                elif now != "unavailable" and ticket == latest[0]:
                    attempt(switch, e, action)
        if left and ticket == latest[0]:
            print("[ROUTINE] gave up on", list(left), flush=True)
    threading.Thread(target=work, daemon=True).start()


def stop_disco():
    pet_disco.disco["on"] = False
    thread = pet_disco.disco["thread"]
    if thread and thread.is_alive():
        thread.join(15)  # it puts the lights back first


def dim_bulb_1():
    """Before switch 4 cuts its power: bulb 1 remembers how it was, so it comes back as a faint red glow and can
    take part in the sunrise from the start (tested 2026-12-13). Needs about 6 seconds."""
    b = MY_BULBS["1"]
    pet_skills.data["bulb_1_dim"] = False
    try:
        if state(LIGHT[4])["state"] != "on" or state(b)["state"] == "unavailable":
            return
        time.sleep(3)  # Tuya's routine for switch 3 changes the bulbs too, let it finish
        bulb(b, {"hs_color": [4, 100], "brightness_pct": 1})
        time.sleep(3)
        pet_skills.data["bulb_1_dim"] = (state(b)["attributes"].get("brightness") or 255) <= 10
        with pet_skills.lock:
            pet_skills.save()
    except Exception as e:
        print(f"[ROUTINE ERROR] {b}: {e!r}", flush=True)


def good_night(ticket):
    attempt(lambda: requests.post(f"{MUSIC_URL}/stop", timeout=4).raise_for_status())
    stop_disco()
    attempt(switch, OWN_POWER, "turn_off")
    for n in (3, 1, 2):
        attempt(switch, LIGHT[n], "turn_off")
    with pet_skills.lock:
        wake_up = any(i["kind"] == "alarm" and i["text"].startswith("gentle") for i in pet_skills.data["items"])
    if wake_up:
        dim_bulb_1()
    else:
        pet_skills.data["bulb_1_dim"] = False
    attempt(switch, LIGHT[4], "turn_off")
    insist({LIGHT[n]: "turn_off" for n in LIGHT}, ticket)
    attempt(switch, OWN_POWER, "turn_off")  # again: Tuya's routine for switch 3 may have lit it
    threading.Thread(target=bulbs_off, args=(ticket,), daemon=True).start()
    time.sleep(4)  # until Home Assistant knows
    slept["at"] = time.time()
    set_strip("turn_on", ticket)


def set_bulbs(bulbs, data, had_power, ticket=None):
    """Sets each bulb as soon as it is online. One of them only has power while switch 4 is on."""
    if not had_power:
        time.sleep(6)  # starting up; until then Home Assistant may still show the old state
    until, waiting = time.time() + 75, list(bulbs)
    while waiting and time.time() < until and (ticket is None or ticket == latest[0]):
        for b in list(waiting):
            try:
                if state(b)["state"] != "unavailable":
                    bulb(b, data)
                    if b == MY_BULBS["1"]:
                        pet_skills.data["bulb_1_dim"] = False
                    waiting.remove(b)
            except Exception as e:
                print(f"[ROUTINE ERROR] {b}: {e!r}", flush=True)
        if waiting:
            time.sleep(1)
    if waiting:
        print("[ROUTINE] these bulbs didn't come online:", waiting, flush=True)


def power_up():
    """Switch 4 on. Returns whether it already was."""
    try:
        now = state(LIGHT[4])["state"]
        if now == "unavailable":
            return True  # the wall panel is offline: switch 4 is then left on by hand, use the bulbs as they are
        had_power = now == "on"
    except Exception:
        had_power = False
    if not had_power:
        attempt(switch, LIGHT[4], "turn_on")
    return had_power


def change_bulbs(numbers, data):
    """For voice commands like "make the lights blue". Returns what to add to the reply."""
    bulbs = [MY_BULBS[n] for n in numbers]
    had_power = power_up()
    threading.Thread(target=set_bulbs, args=(bulbs, data, had_power), daemon=True).start()
    return "" if had_power else " Give them a few seconds to wake up."


def bulbs_off(ticket):
    """A last check, in case a bulb still has power 30 seconds after switch 4 went off"""
    time.sleep(30)
    for b in pet_disco.BULBS:
        if ticket == latest[0] and state(LIGHT[4])["state"] != "on" and state(b)["state"] == "on":
            attempt(switch, b, "turn_off")


def mood(cozy, ticket):
    stop_disco()
    had_power = power_up()
    attempt(switch, LIGHT[3], "turn_off" if cozy else "turn_on")
    insist({LIGHT[4]: "turn_on", LIGHT[3]: "turn_off" if cozy else "turn_on"}, ticket)
    def colour():
        time.sleep(2)  # Tuya's own routine goes first
        set_bulbs(pet_disco.BULBS, {"color_temp_kelvin": 2700 if cozy else 6500, "brightness_pct": 100}, had_power, ticket)
    threading.Thread(target=colour, daemon=True).start()
    set_strip("turn_on" if cozy else "turn_off", ticket)


def start(routine, *args):
    """Runs it in the background. Returns what to add to the reply if the strip can't be reached."""
    latest[0] += 1
    threading.Thread(target=routine, args=(*args, latest[0]), daemon=True).start()
    return " But the bed strip's plug is offline. I'll keep trying for ten minutes." if strip_offline() else ""


def handle(message):
    low = re.sub(r"^\W+|\W+$", "", message.lower())
    if re.match(r"(what|why|who|how|when|where|does|is)\b", low):
        return None
    if re.fullmatch(r"(okay |ok |alright |hey )*([a-z]+[.,!] )?(good ?night|night night)( luna| everyone)?|.*\b(good ?night|sleep|bed ?time) (mode|routine)|(i'?m|i am) (going|gonna go|off) to (sleep|bed)( now)?", low):
        offline = start(good_night)
        with pet_skills.lock:
            alarms = [i for i in pet_skills.data["items"] if i["kind"] == "alarm" and i["at"] > time.time()]
        alarm = f" Your alarm is set for {pet_skills.spoken_time(alarms[0]['at'])}." if alarms else ""
        try:
            import pet_stats
            alarm = " " + pet_stats.night()
        except Exception as e:
            print(f"[NIGHT ERROR] {e!r}", flush=True)
        return random.choice(("Good night, Alex! Lights are going off.", "Sleep well! Lights out.")) + offline + alarm
    if re.search(r"\b(co[sz]y|relax(ing)?|chill|warm) (mode|mood|mod)\b|\bco[sz]y (board|blood|bode|mold|boat)\b", low):
        return "Okay, cozy mode." + start(mood, True)
    if re.search(r"\b(bright|brite|bride|cool|work) (mode|mood|mod)\b", low):
        return "Okay, bright mode." + start(mood, False)
    return None
