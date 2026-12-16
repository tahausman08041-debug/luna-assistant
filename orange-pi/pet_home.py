"""Desk pet: questions about the house's electricity. It only ever READS sensors.

"Is the power out?", "How much battery is left?", "How much solar are we getting?",
"How much electricity are we using?", "Is the fridge on?", "What's offline?"
Optional: says when the grid goes off or comes back, and when the battery runs low.
"""
import re
import threading
import time
from datetime import datetime

import requests

import pet_skills

GRID = "sensor.grid_voltage"
MODE = "sensor.solar_inverter_mode"        # "Line" when it passes the grid through
BATTERY = "sensor.solar_battery_capacity"
CHARGING, DISCHARGING = "sensor.battery_charging_amp", "sensor.battery_discharging"
SOLAR = "sensor.solar_pv_power"
METER = "sensor.ground_floor_main_breaker_phase_a_power"
FRIDGES = {"national": ("National fridge", "sensor.haier_refrigerator_power"), "haier": ("Haier fridge", "sensor.smart_plug_power")}
LOW_BATTERY = 30

read = all_states = enabled = None
grid = {"on": None, "since": None}  # since = when it last changed while we were watching


def setup(read_state, read_all, is_enabled):
    global read, all_states, enabled
    read, all_states, enabled = read_state, read_all, is_enabled
    threading.Thread(target=watch, daemon=True).start()


def value(entity):
    """A sensor's number, or None if it can't be read right now"""
    try:
        return float(read(entity)["state"])
    except (ValueError, KeyError, requests.RequestException):
        return None


def grid_on():
    volts = value(GRID)
    return None if volts is None else volts > 100


def watts(w):
    return f"{w / 1000:.1f} kilowatts" if w >= 1000 else f"{round(w)} watts"


def electricity(message):
    low = message.lower()
    if re.search(r"\bfridges?\b|\brefrigerators?\b", low) and re.search(r"\b(is|are|on|off|running|working|status|check|how)\b", low) and not re.search(r"\b(turn|switch|shut)\b", low):
        said = []
        for key, (name, entity) in FRIDGES.items():
            if any(k in low for k in FRIDGES) and key not in low:
                continue
            w = value(entity)
            if w is None:
                said.append(f"I can't reach the {name}'s plug, so please check that one yourself")
            else:
                said.append(f"the {name} has power and is using {watts(w)}" if w > 1 else f"the {name} is using no power right now")
        text = ", and ".join(said) + "."
        return text[0].upper() + text[1:]

    if re.search(r"\b(power|electricity|bijli|current|grid|load ?shedding)\b.*\b(out|off|gone|back|cut|there|on|come|here)\b|\b(power cut|power outage|outage|load ?shedding)\b", low) \
            and re.search(r"^\W*(is|was|has|did|do|are|when|how long|what)\b", low) and not re.search(r"\broom\b|\blight \d", low):
        on = grid_on()
        if on is None:
            return "I can't reach the inverter right now, so I'm not sure."
        ago = f" for {pet_skills.spoken_duration((time.time() - grid['since']) // 60 * 60 or 60)}" if grid["since"] else ""
        if on:
            return f"The electricity is on{' and has been back' + ago if ago else ''}."
        left = value(BATTERY)
        return f"The power is out{', it has been' + ago if ago else ''}. {'The battery is at ' + str(round(left)) + ' percent.' if left is not None else ''}".strip()

    if not re.search(r"\bwhat is a\b", low) and re.search(r"\b(inverter|solar|house|home|ups)?\s*battery\b", low) and re.search(r"\b(how|what|level|left|percent|charg|status|battery)\b", low) and not re.search(r"\b(phone|laptop|your|mobile|car)\b", low):
        left = value(BATTERY)
        if left is None:
            return "I can't reach the inverter right now."
        charge, drain = value(CHARGING) or 0, value(DISCHARGING) or 0
        return f"The house battery is at {round(left)} percent{', and charging' if charge > 0.5 else ', and being used right now' if drain > 0.5 else ''}."

    if re.search(r"\bsolar\b", low) and re.search(r"\b(how|what|much|power|making|getting|producing|working)\b", low):
        w = value(SOLAR)
        if w is None:
            return "I can't reach the inverter right now."
        return f"The solar panels are making {watts(w)}." if w > 5 else "The solar panels aren't making anything right now" + (", it's dark!" if not 7 <= datetime.now().hour < 17 else ".")

    if re.search(r"\b(how much|what)\b.*\b(power|electricity|watts|units?)\b.*\b(using|use|usage|consum\w+|drawing)\b", low):
        w = value(METER)
        return f"The main meter is showing {watts(w)} right now." if w is not None else "I can't reach the main meter right now."

    if re.search(r"\bwhat('s| is| are)?\b.*\b(offline|unavailable|not responding|disconnected)\b", low):
        names = sorted({re.sub(r"\s+(switch|socket|child lock|backlight|power|total energy|voltage|current).*$", "", s["attributes"].get("friendly_name", ""), flags=re.I).strip()
                        for s in all_states() if s["state"] == "unavailable" and s["entity_id"].split(".")[0] in ("light", "switch", "fan", "climate")})
        names = [n for n in names if n]
        if not names:
            return "Everything is online."
        return f"{len(names)} things are offline: {', '.join(names[:5])}{', and more' if len(names) > 5 else ''}."
    return None


def handle(message):
    try:
        return electricity(message)
    except requests.RequestException as e:
        print(f"[home ERROR] {e!r}", flush=True)
        return None


def duration(seconds):
    m = int(seconds // 60)
    h, m = divmod(m, 60)
    return " and ".join(x for x in (f"{h} hour{'s' if h != 1 else ''}" if h else "", f"{m} minute{'s' if m != 1 else ''}" if m or not h else "") if x)


def hours_left(left):
    """From how fast the battery has dropped since the cut. None until it has dropped a few percent."""
    if not outage["at"] or outage["start"] is None or left is None or outage["start"] - left < 3:
        return None
    per_hour = (outage["start"] - left) / max(0.1, (time.time() - outage["at"]) / 3600)
    return max(0, (left - 10) / per_hour)


def lasts(left):
    h = hours_left(left)
    if h is None:
        return ""
    return f", about {duration(h * 3600)} left" if h >= 0.25 else ", almost empty"


def announce(text):
    if enabled("power_alerts") and 8 <= datetime.now().hour < 22:
        pet_skills.add_item("news", time.time(), text)  # "news" = said as it is, after the chimes


outage = {"at": 0, "start": None, "told": set()}


def watch():
    """Notices the grid going off and coming back. Two readings in a row must agree."""
    before, warned = None, False
    while True:
        time.sleep(20)
        try:
            on = grid_on()
            if on is not None and on == before and on != grid["on"]:
                if grid["on"] is not None:
                    grid["since"] = time.time()
                    print("grid is", "back" if on else "off", flush=True)
                    left = value(BATTERY)
                    if on:
                        gone = time.time() - outage["at"] if outage["at"] else 0
                        announce("Power's back" + (f", it was out for {duration(gone)}." if gone > 60 else "."))
                        outage.update(at=0, start=None, told=set())
                    else:
                        outage.update(at=time.time(), start=left, told=set())
                        announce("The power just went out." + (f" The inverter battery is at {round(left)} percent, you're on backup now." if left is not None else ""))
                grid["on"] = on
            before = on
            left = value(BATTERY)
            if left is not None:
                if on is False and left <= 50 and 50 not in outage["told"] and outage["at"]:
                    outage["told"].add(50)
                    announce(f"Heads up, the inverter battery is at {round(left)} percent{lasts(left)}.")
                if left < LOW_BATTERY and on is False and not warned:
                    warned = True
                    announce(f"The inverter battery is down to {round(left)} percent{lasts(left)}. Maybe switch off what you don't need.")
                elif left > LOW_BATTERY + 10:
                    warned = False
        except Exception as e:
            print(f"[WATCH ERROR] {e!r}", flush=True)
