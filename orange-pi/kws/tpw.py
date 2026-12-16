import sys, os
sys.path.insert(0, os.getcwd())
os.environ["HOME"] = os.getcwd()
import pet_power as p, pet_routines as room, pet_journal, pet_guard, pet_life

S = {}
calls = []
room.state = lambda e: {"state": S.get(e, "unavailable")}
room.switch = lambda e, a: calls.append((e, a))
away = [None]
pet_guard.away = lambda: away[0]
L = p.things()
bulb2, fan = room.MY_BULBS["2"], pet_life.FAN

def check(name, cond):
    print("ok  " if cond else "BAD ", name)

# 1. at home: lights 1,2 on, fan on, bulb 2 off
pet_journal.seen["grid"] = "on"
for e in L: S[e] = "off"
S[room.LIGHT[1]] = S[room.LIGHT[2]] = S[fan] = "on"
p.tick(1000); p.tick(1004)
pet_journal.seen["grid"] = "out"
for e in L: S[e] = "unavailable"
p.tick(1010)
check("nothing done in the cut", not calls)
pet_journal.seen["grid"] = "on"
p.tick(2000)
S[bulb2] = "on"; S[room.LIGHT[1]] = "off"; S[room.LIGHT[2]] = "on"; S[fan] = "off"
p.tick(2004)
check("waits to settle", not calls)
p.tick(2020)
check("bulb 2 off, light 1 on, fan on", sorted(calls) == sorted([(bulb2, "turn_off"), (room.LIGHT[1], "turn_on"), (fan, "turn_on")]))
check("marked as Luna's own", pet_guard.reverting[bulb2][1] == "off")
calls.clear()
for e in (room.LIGHT[3], room.LIGHT[4], room.STRIP): S[e] = "off"
p.tick(2040); p.tick(2060)
check("late ones fine, nothing extra", not calls)
p.tick(2080)
check("window closed after all came back", p.st["until"] == 0)

# 2. away, light 2 kept on: everything else off
calls.clear()
away[0] = {"at": 1}
pet_life.keep_on = [room.LIGHT[2]]
pet_journal.seen["grid"] = "out"
for e in L: S[e] = "unavailable"
p.tick(3000)
pet_journal.seen["grid"] = "on"
p.tick(3001)
for e in L: S[e] = "on"
p.tick(3002); p.tick(3020)
check("away: all off except light 2", sorted(calls) == sorted([(e, "turn_off") for e in L if e != room.LIGHT[2]]))

# 3. switched off in the panel
calls.clear()
p.enabled = lambda: False
pet_journal.seen["grid"] = "out"; p.tick(4000)
pet_journal.seen["grid"] = "on"; p.tick(4001); p.tick(4020)
check("panel switch off = nothing", not calls)
# 4. a device that never comes back: no crash, window ends
p.enabled = lambda: True
pet_journal.seen["grid"] = "out"; p.tick(5000)
for e in L: S[e] = "unavailable"
pet_journal.seen["grid"] = "on"; p.tick(5001); p.tick(5001 + 1300)
check("no switching for dead devices", not calls)
