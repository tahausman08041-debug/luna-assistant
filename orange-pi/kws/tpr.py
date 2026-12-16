import sys, os
sys.path.insert(0, os.getcwd())
os.environ["HOME"] = os.getcwd()
from datetime import datetime
import pet_presence as p, pet_routines as room, pet_guard, pet_mind, pet_skills

S, calls, said, told = {}, [], [], []
room.state = lambda e: {"state": S.get(e, "unavailable")}
room.switch = lambda e, a: calls.append((e, a))
p.put_strip = lambda s: calls.append(("strip", s))
pet_guard.say = lambda t, w: said.append(t)
pet_guard.tell = lambda t: told.append(t)
pet_guard.no_answer = lambda t: None
pet_mind.enabled = lambda n: True
pet_mind.last_talk = lambda: 0
pet_mind.room["signal"] = 0
room.slept["at"] = 0
pet_skills.data["items"] = []
away = [None]
pet_guard.away = lambda: away[0]
p.SOUND = os.path.join(os.getcwd(), "snd")
wrote = []
import pet_journal
pet_journal.write = lambda t, *a: wrote.append(t)
def sound(t):
    open(p.SOUND, "w").write(str(t))
sound(0)

def check(name, cond):
    print("ok  " if cond else "BAD ", name)

def at(h, m=0):
    return datetime(2026, 12, 15, h, m).timestamp()

SEN = p.SENSOR
L1, L2, B2 = room.LIGHT[1], room.LIGHT[2], room.MY_BULBS["2"]
for e in p.lights(): S[e] = "off"
S[L1] = S[B2] = "on"; S[room.STRIP] = "off"

# auto off in the day
S[SEN] = "on"; p.tick(at(10))
S[SEN] = "off"; p.tick(at(10, 1))
check("not yet after 5 min", (p.tick(at(10, 6)) or not calls))
p.tick(at(10, 12))
check("off after 10 min", sorted(c for c in calls if c[0] != "strip") == sorted([(L1, "turn_off"), (B2, "turn_off")]))
check("off_for counts", 600 < p.off_for(at(10, 12)) < 700)
calls.clear(); S[L1] = S[B2] = "off"
S[SEN] = "on"; p.tick(at(10, 40))
check("back on when seen again", sorted(c for c in calls if c[0] != "strip") == sorted([(L1, "turn_on"), (B2, "turn_on")]))
check("off_for 0 when there", p.off_for(at(10, 41)) == 0)

# not at night, not studying, not after talking
calls.clear(); S[L1] = "on"
S[SEN] = "off"; p.tick(at(23, 10)); p.tick(at(23, 30))
check("nothing at night", not calls)
S[SEN] = "on"; p.tick(at(15)); S[SEN] = "off"; p.tick(at(15, 1))
pet_skills.data["items"] = [{"kind": "study"}]; p.tick(at(15, 20))
check("nothing while studying", not calls)
pet_skills.data["items"] = []
pet_mind.last_talk = lambda: at(15, 15); p.tick(at(15, 20))
check("nothing right after talking", not calls)
pet_mind.last_talk = lambda: 0

# away + locked: somebody walks in
S[SEN] = "on"; p.tick(at(11))
away[0] = {"at": at(11), "lock": True}
S[SEN] = "off"; p.tick(at(12, 5)); calls.clear(); said.clear(); told.clear()
S[SEN] = "on"; p.tick(at(12, 10))
check("asks at once", said and "Alex" in said[-1] and pet_guard.who["stage"] == "asked")
check("phone told (locked)", told and "locked" in told[-1])
check("no lights while away", not calls)
n = len(said)
S[SEN] = "off"; p.tick(at(12, 11)); S[SEN] = "on"; p.tick(at(12, 12))
check("not again within 10 min", len(said) == n)
# just left
pet_guard.who["stage"] = None; p.st["alerted"] = 0
away[0] = {"at": at(13), "lock": True}
S[SEN] = "off"; p.tick(at(13, 0) + 20); S[SEN] = "on"; p.tick(at(13, 0) + 50)
check("not while walking out", len(said) == n)
# night: phone only when the mic agrees
away[0] = {"at": at(1), "lock": True}; told.clear(); p.st["alerted"] = 0
S[SEN] = "off"; p.tick(at(2)); S[SEN] = "on"; p.tick(at(2, 5))
check("night: no push yet without sound", not told and len(said) == n)
sound(at(2, 5) + 20); p.tick(at(2, 5) + 21)
check("night: sensor + mic = push", told and "mic" in told[-1] and len(said) == n)
told.clear(); p.st["alerted"] = 0; sound(0)
S[SEN] = "off"; p.tick(at(3)); S[SEN] = "on"; p.tick(at(3, 5)); p.tick(at(3, 5) + 100)
check("night: sensor alone = logbook only", not told and wrote and "heard nothing" in wrote[-1])
# unlocked: asks, no push
away[0] = {"at": at(16), "lock": False}; told.clear(); p.st["alerted"] = 0; pet_guard.who["stage"] = None
S[SEN] = "off"; p.tick(at(16, 5)); S[SEN] = "on"; p.tick(at(16, 10))
check("unlocked: asks, no push", len(said) == n + 1 and not told)
# sensor offline
away[0] = None; calls.clear(); S[L1] = "on"; S[SEN] = "unavailable"; p.tick(at(17)); p.tick(at(17, 30))
check("offline sensor: nothing", not calls and p.off_for(at(17, 30)) == 0)

# mic keeps the lights on at home
away[0] = None; calls.clear(); S[L1] = "on"; S[SEN] = "on"; p.tick(at(18)); S[SEN] = "off"; p.tick(at(18, 1))
sound(at(18, 8)); p.tick(at(18, 12))
check("mic heard you 4 min ago: lights stay", not calls)
p.tick(at(18, 19))
check("10 min of neither: lights off", (L1, "turn_off") in calls)
p.st["off"] = None
# sound while away, sensor off: logbook
away[0] = {"at": at(19), "lock": True}; wrote.clear(); sound(at(19, 30)); p.tick(at(19, 30) + 2)
check("away, mic only: logbook", wrote and "mic heard" in wrote[-1])
