"""After a power cut the room comes back how it was.
Things restart in their own way when the electricity returns (bulb 2 switches itself on, the panel
may forget), so Luna remembers how everything was just before the cut and puts it back.
While Alex is away it is simply how Alex left it: off, except what Alex wanted left on."""
import threading
import time

import pet_guard
import pet_journal
import pet_life
import pet_routines as room

enabled = lambda: True
WINDOW = 20 * 60   # devices that come back later than this are left alone
SETTLE = 10        # a device must be back this long before it is touched (its first state can be wrong)

before = {}        # entity -> "on"/"off" while the electricity was on
st = {"grid": None, "until": 0, "back": {}, "done": set()}


def things():
    # bulb 1 is left out: it gets its power from light 4 and remembers its own look
    return [room.LIGHT[n] for n in (1, 2, 3, 4)] + [pet_life.FAN, room.MY_BULBS["2"], room.STRIP]


def onoff(e):
    try:
        s = room.state(e)["state"]
    except Exception:
        return None
    return s if s in ("on", "off") else None


def wanted(e):
    if pet_guard.away():
        return "on" if e in pet_life.keep_on else "off"
    return before.get(e)


def tick(now=None):
    now = now or time.time()
    grid = pet_journal.seen.get("grid")
    if grid == "on" and st["grid"] == "out":
        st.update(until=now + WINDOW, back={}, done=set())
        print("[POWER] the electricity is back, putting the room back how it was", flush=True)
    if grid:
        st["grid"] = grid
    if grid == "out":
        return
    if now > st["until"]:
        for e in things():
            s = onoff(e)
            if s:
                before[e] = s
        return
    if not enabled():
        return
    for e in things():
        if e in st["done"]:
            continue
        s = onoff(e)
        if s is None:
            st["back"].pop(e, None)
            continue
        first = st["back"].setdefault(e, now)
        if now - first < SETTLE:
            continue
        st["done"].add(e)
        w = wanted(e)
        if w and s != w:
            pet_guard.reverting[e] = (time.time(), w, "because the power came back")
            room.attempt(room.switch, e, "turn_" + w)
            print(f"[POWER] {e} came back {s}, put it {w} again", flush=True)
    if len(st["done"]) == len(things()):
        st["until"] = 0


def watch():
    while True:
        try:
            tick()
        except Exception as e:
            print(f"[POWER ERROR] {e!r}", flush=True)
        time.sleep(4)


def setup(is_enabled):
    global enabled
    enabled = is_enabled
    threading.Thread(target=watch, daemon=True).start()
