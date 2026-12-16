"""Alex's laptop (alex-laptop) talks to Luna: C:\\Users\\YOU\\luna-laptop.ps1 asks GET /laptop?idle=seconds every 3 s.
- Luna knows if somebody is using it (idle < 2 min = somebody at the desk), used as one more sign of presence.
- "I'm leaving" (and the room locking by itself) locks Windows: the answer to the next ask is "lock".
- Away and somebody types on the laptop: "Somebody is using your laptop" to the phone, and it locks again."""
import time

import pet_guard

st = {"seen": 0, "idle": None, "lock": 0, "told": 0}  # lock = when Luna wanted it locked (valid 5 minutes)


queue = []  # "open https://...", "mute", "unmute" for the helper


def send(command):
    queue.append((time.time(), command))


def report(idle, battery=None, charging=None):
    """From the laptop script. Returns what the laptop should do: "lock", "open ...", "mute", "unmute" or ""."""
    now = time.time()
    st.update(seen=now, idle=idle)
    if battery is not None:
        st.update(battery=battery, charging=bool(charging))
    a = pet_guard.away()
    if a and idle < 5 and now - a["at"] > 60 and now > pet_guard.guest["until"]:
        st["lock"] = now
        if now - st["told"] > 600:
            st["told"] = now
            pet_guard.tell("Somebody is using your laptop. I locked it.")
    if st["lock"]:
        wanted, st["lock"] = st["lock"], 0
        if now - wanted < 300:  # not hours later, when the laptop wakes up
            return "lock"
    while queue:
        at, command = queue.pop(0)
        if now - at < 60:
            return command
    return ""


def lock_now():
    st["lock"] = time.time()


def idle_for(now=None):
    """Seconds since somebody used the laptop; huge if the laptop isn't talking to Luna (off, asleep, away)"""
    now = now or time.time()
    if now - st["seen"] > 15 or st["idle"] is None:
        return 1e9
    return st["idle"] + (now - st["seen"])


def in_use(now=None):
    return idle_for(now) < 120
