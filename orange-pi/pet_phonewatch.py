"""Luna knows about Alex's phone (Home Assistant app on the your phone, only that one):
- battery: "Your phone is at 15 percent, plug it in" (once per discharge, when Alex is in the room, 8-22)
- at_home() tells from the phone's WiFi whether the phone is home. It does NOT lock the room any more:
  Alex's mum sometimes takes the phone with her (Alex, 2026-12-15)."""
import threading
import time
from datetime import datetime

import pet_guard
import pet_mind
import pet_phone
import pet_skills

BATTERY = "sensor.your_phone_battery_level"
CHARGING = "sensor.your_phone_battery_state"
WIFI = "sensor.your_phone_wi_fi_connection"  # the app calls it Wi-Fi connection (state e.g. MyWiFi)
WIFI_IP = "sensor.your_phone_wifi_ip_address"
HOME_WIFI = ("instep", "alex")
LOW = 15
OUT_FOR = 300
state = None     # state(entity) -> dict, set by setup()
enabled = lambda name: True
st = {"warned": False, "away_since": None, "locked_by_me": False}


def read(e):
    try:
        return state(e)
    except Exception:
        return None


def battery():
    """For questions: (percent, charging) or None"""
    b, c = read(BATTERY), read(CHARGING)
    try:
        return int(float(b["state"])), (c or {}).get("state") in ("charging", "full")
    except (TypeError, ValueError, KeyError):
        return None


def at_home():
    """True/False from the phone's WiFi, None if unknown (sensor off or the app silent).
    Either the "Wi-Fi connection" sensor (network name) or "Wi-Fi IP address" (192.168.1.x = home) will do."""
    w = read(WIFI)
    if w and w["state"] not in ("unavailable", "unknown", ""):
        return any(h in w["state"].lower() for h in HOME_WIFI)
    ip = read(WIFI_IP)
    if ip and ip["state"] not in ("unavailable", "unknown", ""):
        return ip["state"].startswith("192.168.1.")
    return None


def tick(now=None):
    now = now or time.time()
    b = battery()
    if b:
        pct, charging = b
        if charging or pct > LOW + 10:
            st["warned"] = False
        elif pct <= LOW and not st["warned"] and enabled("phone_watch") and 8 <= datetime.fromtimestamp(now).hour < 22 and pet_mind.room.get("there"):
            st["warned"] = True
            pet_skills.add_item("news", now, f"Your phone is at {pct} percent. Plug it in, boss.")
    # The room no longer locks when the phone leaves home: Alex's mum sometimes takes the phone (Alex, 2026-12-15)


def watch():
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[PHONEWATCH ERROR] {e!r}", flush=True)
        time.sleep(30)


def setup(state_, is_enabled):
    global state, enabled
    state, enabled = state_, is_enabled
    threading.Thread(target=watch, daemon=True).start()


def handle(message):
    """ "How much battery does my phone have?" """
    import re
    low = message.lower()
    if not re.search(r"\bphone'?s?\b.*\b(battery|charge|charged|percent)\b|\b(battery|charge)\b.*\bmy phone\b", low):
        return None
    b = battery()
    if not b:
        return "I can't see your phone's battery right now."
    pct, charging = b
    return f"Your phone is at {pct} percent" + (" and charging." if charging else "." + (" Plug it in soon." if pct <= 25 else ""))
