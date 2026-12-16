"""Disco mode: the two smart bulbs change colour in time with the song that is playing.

The bulbs get their power from room light 4, so that is switched on first. Afterwards everything
goes back to how it was. The bulbs are controlled directly over WiFi (LocalTuya), which takes about 0.2 s,
so every change is sent lead() seconds early (Alex can shift it in the panel or by voice): the ESP32 says in /due how far into the song it is, and the song is already on Dany.
"""
import array
import math
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

import pet_skills

MUSIC_URL = "http://192.168.1.201:5006"
SWITCH = "switch.alex_s_fan_room_light_4"
BULBS = ("light.the_light_1_2", "light.the_light_2_2")  # the LocalTuya ones; without _2 they go through the internet
FIRST_LEAD = 0.7   # seconds between sending a colour and seeing it (0.3 to arrive, then the bulb fades)
# Colours that look good together (hues). Without a name it goes through all of them.
PALETTES = {"neon": (320, 185, 275, 130), "sunset": (8, 35, 330, 285), "ocean": (190, 225, 165, 250),
            "fire": (0, 20, 38, 350), "forest": (120, 150, 85, 175), "candy": (330, 200, 290, 48)}
GAP = 0.9          # never change faster than this: easy on the eyes, and only the clearer notes
STEP = 0.05        # the song's loudness is measured in pieces of this many seconds
BYTES = 22050 * 2  # of song per second

ha = {}            # set by setup()
other = None       # other(entity, "turn_on"/"turn_off"), set by llm_server
OTHERS = ("switch.alex_s_fan_room_light_3", "switch.alex_s_fan_alex_room_switches_1", "switch.alex_s_fan_room_light_2",
          "switch.homelab_fans_switch_1")  # light 3 first: its Tuya routine turns the bed strip on, so the strip goes last
play = {"v": None, "pos": 0, "at": 0, "moving": False, "starts": []}
disco = {"on": False, "thread": None, "palette": None}
led = {"v": None, "events": []}  # (byte of the song, hue, brightness %) for Luna's own light


def led_text(v):
    """For the ESP: "bytes hue brightness" per line, for the song it plays"""
    if not disco["on"] or str(v) != str(led["v"]):
        return ""
    return "\n".join(f"{at} {h} {b}" for at, h, b in led["events"])
song = {"v": None, "loud": [], "title": ""}


def setup(state, switch, bulb):
    """state(entity) -> dict, switch("turn_on"/"turn_off"), bulb(entity, data)"""
    ha.update(state=state, switch=switch, bulb=bulb)


sent = []  # how long the last changes took to send: the bulbs' lag changes with the WiFi


def lead():
    """Seconds early a colour is sent. FIRST_LEAD assumed 0.3 s to arrive; now the real recent sending time is used."""
    base = pet_skills.data.get("disco_lead", FIRST_LEAD)
    if len(sent) >= 5:
        recent = sorted(sent[-15:])
        return base - 0.3 + min(1.2, recent[len(recent) // 2])
    return base


def shift(seconds):
    """More = the colours are sent earlier"""
    with pet_skills.lock:
        pet_skills.data["disco_lead"] = round(max(-0.5, min(3.0, lead() + seconds)), 2)
        pet_skills.save()
    return lead()


def heard_from_pet(v, pos):
    """The ESP32 tells about once a second how many bytes of which song it has played"""
    now = time.time()
    if v is None or pos is None:
        play.update(moving=False)
        return
    # When the song would have started if it never paused. A report that was slow to arrive gives a later
    # time, so the earliest of the last few is right, unless two in a row are later: then it paused.
    start = now - int(pos) / BYTES
    starts = play["starts"] if v == play["v"] and int(pos) != play["pos"] else []  # same place = paused
    if len(starts) > 1 and min(start, starts[-1]) > min(starts[:-1]) + 0.12:
        starts = starts[-1:]
    play.update(moving=v == play["v"] and int(pos) > play["pos"], v=v, pos=int(pos), at=now, starts=(starts + [start])[-8:])


def measure(v):
    """Reads the song from Dany and keeps only how loud each moment is"""
    loud = []
    song.update(v=v, loud=loud)
    try:
        version, _, url = requests.get(f"{MUSIC_URL}/status", timeout=4).text.split("|", 2)
        if version != v or not url:
            return
        rest, size = b"", int(BYTES * STEP) // 2 * 2
        with requests.get(url, stream=True, timeout=30) as r:
            for part in r.iter_content(16384):
                if song["loud"] is not loud or not disco["on"]:
                    return
                rest += part
                while len(rest) >= size:
                    some = array.array("h", rest[:size])[::8]  # every 8th sample is plenty for loudness
                    loud.append(math.sqrt(sum(x * x for x in some) / len(some)))
                    rest = rest[size:]
    except (requests.RequestException, ValueError) as e:
        print(f"[DISCO] {e}", flush=True)


def moments(loud, start, end, last):
    """Where in pieces start..end the colour should change: the clearest start of a word or note around there"""
    def jump(i):
        return loud[i] - min(loud[i - 4:i])
    for i in range(max(start, 12), min(end, len(loud) - 5)):
        if (i - last) * STEP < GAP:
            continue
        usual = sum(loud[max(0, i - 200):i]) / min(i, 200) + 1
        if jump(i) > 0.6 * usual and loud[i] > 0.5 * usual and jump(i) >= max(jump(k) for k in range(i - 3, i + 5)):
            return i
        if (i - last) * STEP > 4 and loud[i] > 0.4 * usual:  # a long note: keep moving
            return i
    return None


def look(step, colors, power):
    """The (hue, brightness %) of both bulbs: the same colour on both (and on Luna's own light), loud parts brighter."""
    n = len(colors)
    bright = int(25 + 75 * min(1, power) ** 1.5)
    return [(colors[step % n], bright)] * 2
    pattern, k = step // 8 % 4, step
    if pattern == 0:    # two different colours that swap sides
        a, b = colors[k // 2 % n], colors[(k // 2 + 1) % n]
        return [(a, bright), (b, bright)] if k % 2 else [(b, bright), (a, bright)]
    if pattern == 1:    # ping-pong: one bright, the other almost off
        return [(colors[k % n], bright), (colors[(k + 1) % n], 8)][::1 if k % 2 else -1]
    if pattern == 2:    # both together
        return [(colors[k % n], bright)] * 2
    return [(colors[(k + i) % n], bright) for i in (0, 1)]  # colours walk from one bulb to the other


def wait_for_bulbs(seconds):
    until = time.time() + seconds
    while disco["on"] and time.time() < until:
        ready = [b for b in BULBS if ha["state"](b)["state"] != "unavailable"]
        if ready and (len(ready) == len(BULBS) or time.time() > until - seconds + 8):  # one bulb may be offline
            return ready
        time.sleep(1)
    return [b for b in BULBS if ha["state"](b)["state"] != "unavailable"]


def as_before(before):
    """What to send so that a bulb looks the way it did"""
    a = before["attributes"]
    if before["state"] in ("on", "off") and a.get("brightness"):
        data = {"brightness": a["brightness"]}
        if a.get("color_mode") == "hs" and a.get("hs_color"):
            data["hs_color"] = list(a["hs_color"])
        else:
            data["color_temp_kelvin"] = a.get("color_temp_kelvin") or 4000
        return data
    return {"color_temp_kelvin": 4000, "brightness_pct": 100}


def run():
    before, was_on, ready, darkened = {}, True, [], []
    pool = ThreadPoolExecutor(len(BULBS))
    try:
        was_on = ha["state"](SWITCH)["state"] == "on"
        before = {b: ha["state"](b) for b in BULBS}
        if not was_on:
            ha["switch"]("turn_on")
        dark(darkened)
        ready = wait_for_bulbs(40)
        if not ready:
            print("[DISCO] the bulbs didn't come online", flush=True)
            return
        last, seen, quiet, busy, took, step = -999, None, time.time(), {}, [], 0
        order = random.sample(list(PALETTES), len(PALETTES))
        while disco["on"]:
            time.sleep(0.05)
            now = time.time()
            if play["moving"] and now - play["at"] < 15:  # WiFi can stall, the song plays on
                quiet = now
            elif now - quiet > 25:
                print("[DISCO] the song is over", flush=True)
                return
            else:
                continue
            if play["v"] != song["v"]:
                threading.Thread(target=measure, args=(play["v"],), daemon=True).start()
                last, seen = -999, None
                time.sleep(0.3)
                continue
            at = int((now - min(play["starts"]) + lead()) / STEP)
            if seen is None or at < seen - 40 or at > seen + 40:  # new, or the song jumped or paused
                seen = at - 1
                last = min(last, at)
            hit = moments(song["loud"], seen, at + 1, last)
            seen = max(seen, at)
            if hit is None:
                continue
            last = hit
            peak = max(song["loud"][max(0, hit - 400):hit + 1]) + 1
            colors = PALETTES[disco["palette"] or order[step // 32 % len(order)]]
            now_look = look(step, colors, song["loud"][hit] / peak)
            step += 1
            brightest = max(now_look, key=lambda x: x[1])
            led["events"] = ([e for e in led["events"] if led["v"] == play["v"]] + [(int(hit * STEP * BYTES), brightest[0], brightest[1])])[-24:]
            led["v"] = play["v"]
            for b in ready:
                if b in busy and not busy[b].done():
                    continue  # still busy with the last one: skip rather than queue up
                def send(b=b, look=now_look[BULBS.index(b)]):
                    t = time.time()
                    ha["bulb"](b, {"hs_color": [look[0], 100], "brightness_pct": look[1]})
                    took.append(time.time() - t)
                    sent.append(took[-1])
                    del sent[:-30]
                busy[b] = pool.submit(send)
            if len(took) >= 40:
                print(f"[DISCO] a change takes {sum(took) / len(took):.2f} s to send", flush=True)
                took.clear()
    except Exception as e:
        print(f"[DISCO ERROR] {e!r}", flush=True)
    finally:
        disco["on"] = False
        led.update(v=None, events=[])
        pool.shutdown(wait=True)
        song.update(v=None, loud=[])
        light_again(darkened)  # first: light 3's own routine changes the bulbs, as_before comes after
        for b in ready:
            try:
                import pet_guard  # Luna's own change: not "somebody is playing with the switches"
                pet_guard.reverting[b] = (time.time(), "on" if before[b]["state"] == "on" else "off", "because the disco was over")
                ha["bulb"](b, as_before(before[b]))
            except Exception as e:
                print(f"[DISCO ERROR] {e!r}", flush=True)
        if not was_on:
            time.sleep(1)
            ha["switch"]("turn_off")


def own(e, state, why):
    """Tell the logbook and the guard that Luna switched this herself"""
    import pet_guard
    pet_guard.reverting[e] = (time.time(), state, why)
    other(e, "turn_" + state)


def dark(darkened):
    """Everything but the coloured bulbs off; darkened gets what was on"""
    if not other:
        return
    for e in OTHERS:
        try:
            if ha["state"](e)["state"] == "on":
                darkened.append(e)
        except Exception:
            pass
    for e in darkened:
        if e == OTHERS[-1]:
            time.sleep(3)  # after light 3's routine has switched the strip on
        try:
            own(e, "off", "for disco mode")
        except Exception as e2:
            print(f"[DISCO ERROR] {e2!r}", flush=True)
    if OTHERS[0] in darkened and OTHERS[-1] not in darkened:  # the strip was off, but light 3's routine turns it on
        time.sleep(3)
        try:
            own(OTHERS[-1], "off", "for disco mode")
        except Exception:
            pass


def light_again(darkened):
    """After the disco: what was on goes on again (the strip last, because of light 3's routine)"""
    strip_was = OTHERS[-1] in darkened
    for e in darkened:
        if e != OTHERS[-1]:
            try:
                own(e, "on", "because the disco was over")
            except Exception as e2:
                print(f"[DISCO ERROR] {e2!r}", flush=True)
    if darkened:
        time.sleep(3)
        try:
            own(OTHERS[-1], "on" if strip_was else "off", "because the disco was over")
        except Exception:
            pass


def handle(message):
    low = message.lower()
    late = re.search(r"\b(lights?|colou?rs?|bulbs?|disco|you'?re|you are|it'?s|they'?re|they are)\b.*\b(too |still |a bit |a little )*(late|slow|behind|early|ahead)\b", low)
    if disco["on"] and late:
        was_late = late.group(3) in ("late", "slow", "behind")
        shift(0.2 if was_late else -0.2)
        return "Okay, I'll send the colours a bit " + ("earlier." if was_late else "later.")
    # "disco mode" is often heard as "Discomod", "this co mode", "this go mode"
    named = re.search(r"\bdis[ck]+o(?:s|e?mod\w*|\b)|\bparty (mode|lights?|time)\b|\bthis (co|go|call) ?mode\b", low)
    if not named or re.match(r"\s*(what|who|why|when|where|how)\b", low):
        return None
    palette = next((p for p in PALETTES if re.search(rf"\b{p}\b", low)), None)
    if re.search(r"\b(stop|off|end|no more|cancel|exit)\b", low):
        if not disco["on"]:
            return "Disco mode is already off."
        disco["on"] = False
        return "Okay, party's over."
    if disco["on"]:
        disco["palette"] = palette
        return f"Okay, {palette} colours." if palette else "Okay, a mix of all the colours."
    if disco["thread"] and disco["thread"].is_alive():
        return "One second, I'm still putting the lights back."
    info = requests.get(f"{MUSIC_URL}/info", timeout=4).text
    if "Surah" in info or "Ayat al-Kursi" in info:
        return "Not during the Quran. Play a song first."
    if not info.startswith(("Playing", "Loading")):
        return "Play a song first, then say disco mode."
    disco.update(on=True, palette=palette)
    disco["thread"] = threading.Thread(target=run, daemon=True)
    disco["thread"].start()
    return f"{palette.title() + ' disco' if palette else 'Disco mode'}! Give the bulbs a few seconds."
