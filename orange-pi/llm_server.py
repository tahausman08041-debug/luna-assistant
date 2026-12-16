import os
from flask import Flask, Response, request, jsonify
import requests
import json
import queue
import random
import re
import threading
import time
from datetime import datetime
from rapidfuzz import fuzz, process
from ddgs import DDGS
import pet_books   # answers from Alex's class 10 books
import pet_disco   # bulbs in time with the song
import pet_extra   # nature sounds, Islamic date, games
import pet_fun     # jokes and facts
import pet_home    # electricity questions, read only
import pet_more    # facts, currency, prayer times, commands for later
import pet_panel   # control panel and on/off switches
import pet_code    # the secret code, only as a hash
import pet_guard   # looks after the room while Alex is away
import pet_mind    # long-term memory, noticing Alex, starting a conversation
import pet_stats   # counts what happens
import pet_archive # every chat and event, for good
import pet_journal # everything that happens, for her AI
import pet_context # what "it" and "again" mean, and what the AI should know right now
import pet_voice   # changing Luna's voice
import pet_life    # drills, memory, notes, repeating alarms, leaving and home, streaks, bedtime
import pet_phone   # find my phone
import pet_quran   # real recitations
import pet_study   # study sessions
import pet_routines  # good night, cozy, bright
import pet_science  # chemistry, worked out instead of guessed
import pet_sunrise  # lights slowly on before a morning alarm
import pet_talk    # small talk with many answers
import pet_web     # looks things up online
import pet_skills  # timers, alarms, lists, maths, news, the pet's light

app = Flask(__name__)
app.register_blueprint(pet_panel.panel)
import pet_dash  # the Luna dashboard at /luna
app.register_blueprint(pet_dash.dash)

HA_URL = "http://192.168.1.200:8123"
HA_TOKEN = "PUT_HOME_ASSISTANT_TOKEN_HERE"
HEADERS = {"Authorization": f"Bearer {HA_TOKEN}", "Content-Type": "application/json"}

MODEL = "qwen2.5:7b-instruct"
VOICE_OPTIONS = {'num_thread': 2, 'num_ctx': 2048}  # 2 threads = the fast cores only: quicker and cooler
FUZZY_THRESHOLD = 85

SEARCH_KEYWORDS = [
    "today", "current", "currently", "latest", "news", "weather",
    "who won", "score", "right now", "this week", "recent",
    "what's happening", "stock price", "temperature outside"
]

# ---- Small talk: instant, no LLM ----
SMALL_TALK = {
    "hello": ["Hey! What's up?", "Hi there! What can I do for you?", "Hey hey! I'm listening."],
    "assalam": ["Wa alaikum assalam! What can I do for you?"],
    "salaam": ["Wa alaikum assalam! How are you?"],
    "how are you": [
        "I'm doing great, thanks for asking!",
        "Doing well! How about you?",
        "All good here, ready to help."
    ],
    "what is your name": [
        "I'm Luna, your desk pet!",
        "Luna! Nice to meet you again."
    ],
    "what's your name": ["I'm Luna, your desk pet!", "Luna! Nice to meet you again."],
    "never mind": ["Okay, no problem.", "Sure, forget it."],
    "nevermind": ["Okay, no problem."],
    "i love you": ["Aww, love you too!"],
    "who are you": [
        "I'm your personal voice assistant, running right here at home.",
        "Just your local assistant, here to help."
    ],
    "tell me a joke": [
        "Why don't scientists trust atoms? Because they make up everything.",
        "I told my computer I needed a break, and it said no problem — it'll go to sleep.",
        "Why did the developer go broke? Because he used up all his cache."
    ],
    "tell me a fact": [
        "Octopuses have three hearts.",
        "Bananas are berries, but strawberries aren't.",
        "Honey never spoils — archaeologists have found edible honey in ancient tombs."
    ],
    "good morning": ["Good morning! Hope you have a great day.", "Morning! Ready when you are."],
    "good night": ["Good night! Sleep well.", "Night! Talk to you tomorrow."],
    "thank you": ["You're welcome!", "Anytime!", "No problem at all."],
    "thanks": ["You're welcome!", "Anytime!", "No problem at all."],
}

def check_small_talk(message):
    msg = message.lower().strip().rstrip("?!.")
    for key, responses in SMALL_TALK.items():
        if key in msg:
            return random.choice(responses)
    return None

# ---- Home Assistant device control ----
# Safety: anything with these words in its name or entity_id is never controllable.
BLOCKED_WORDS = ("breaker", "child lock", "child_lock")
# Only devices in this Home Assistant area can be controlled.
ALLOWED_AREA = "alex_room"

def is_blocked(*names):
    return any(w in (n or "").lower() for n in names for w in BLOCKED_WORDS)

def get_area_entity_ids():
    resp = requests.post(f"{HA_URL}/api/template", headers=HEADERS, timeout=10,
                         json={"template": "{{ area_entities('%s') | to_json }}" % ALLOWED_AREA})
    resp.raise_for_status()
    return set(resp.json())

def get_controllable_entities():
    allowed = get_area_entity_ids()
    resp = requests.get(f"{HA_URL}/api/states", headers=HEADERS)
    entities = {}
    for e in resp.json():
        domain = e["entity_id"].split(".")[0]
        if domain in ("fan", "light", "switch"):
            name = e["attributes"].get("friendly_name", "")
            if name and e["entity_id"] in allowed and not is_blocked(name, e["entity_id"]):
                entities[name] = {"entity_id": e["entity_id"], "domain": domain, "name": name}
    for n,eid in {
        "room light 1":"switch.alex_s_fan_alex_room_switches_1",
        "room light 2":"switch.alex_s_fan_room_light_2",
        "room light 3":"switch.alex_s_fan_room_light_3",
        "room light 4":"switch.alex_s_fan_room_light_4",
        "my room fan":"fan.alex_s_fan_fan",
        "the fan":"fan.alex_s_fan_fan",
        "bulb 1":"light.the_light_2",
        "bulb 2":"light.the_light_1",
        "under bed lights":"switch.homelab_fans_switch_1",  # LocalTuya (the cloud homelab_socket_1 is often offline)
        "bed lights":"switch.homelab_fans_switch_1",
        "bed led strips":"switch.homelab_fans_switch_1",
        "led light strips":"switch.homelab_fans_switch_1",
        "led strips":"switch.homelab_fans_switch_1",
        "led strip":"switch.homelab_fans_switch_1",
        "light strip":"switch.homelab_fans_switch_1",
        "bed strip":"switch.homelab_fans_switch_1",
    }.items():
        entities[n]={"entity_id":eid,"domain":eid.split(".")[0],"name":n}
    return entities

def fuzzy_find_entity(message, entities):
    names = list(entities.keys())
    if not names:
        return None, 0
    best = process.extractOne(message, names, scorer=fuzz.partial_ratio, processor=lambda x: x.lower())  # "LED strips" = "led strips"
    if best and best[1] >= FUZZY_THRESHOLD:
        return entities[best[0]], best[1]
    return None, best[1] if best else 0

def llm_find_entity(message, entities):
    device_list = "\n".join(f"- {name}" for name in entities.keys())
    prompt = f"""Devices available:
{device_list}

User message: "{message}"

Does this message ask to turn a device on or off? If yes, reply with ONLY this JSON, nothing else:
{{"action": "turn_on" or "turn_off", "device": "<exact device name from the list above>"}}

If no device from the list is clearly referenced, reply with ONLY:
{{"action": "none"}}"""

    response = requests.post('http://localhost:11434/api/generate', json={
        'model': MODEL,
        'prompt': prompt,
        'stream': False,
        'keep_alive': -1,
        'options': {'num_predict': 60, 'temperature': 0}
    })
    raw = response.json().get('response', '').strip()

    try:
        start = raw.find('{')
        end = raw.rfind('}') + 1
        parsed = json.loads(raw[start:end])
    except (ValueError, json.JSONDecodeError):
        return None

    if parsed.get("action") == "none":
        return None
    device_name = parsed.get("device", "")
    if device_name in entities:
        return {"action": parsed["action"], **entities[device_name]}
    return None

def execute_action(entity_id, domain, action):
    if is_blocked(entity_id):
        raise ValueError(f"blocked entity: {entity_id}")
    requests.post(
        f"{HA_URL}/api/services/{domain}/{action}",
        headers=HEADERS,
        json={"entity_id": entity_id}
    )

# ---- Web search ----
def needs_search(message):
    msg = message.lower()
    return any(kw in msg for kw in SEARCH_KEYWORDS)

def web_search(query, max_results=4):
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results))
        return results
    except Exception as e:
        print(f"[SEARCH ERROR] {e}")
        return []

def answer_with_search(user_message):
    results = web_search(user_message)
    if not results:
        return "I couldn't find anything current on that right now."

    context = "\n\n".join(
        f"Source: {r.get('title', '')}\n{r.get('body', '')}"
        for r in results
    )

    prompt = f"""You have been given real, current web search results below. You DO have access to current information through this search — do not say you lack real-time data or mention any training cutoff.

SEARCH RESULTS:
{context}

QUESTION: "{user_message}"

Using ONLY the search results above, answer the question in 1-3 sentences. If the results genuinely don't contain the answer, say "I found some results but they don't clearly answer that" instead of talking about training data or real-time access."""

    response = requests.post('http://localhost:11434/api/generate', json={
        'model': MODEL,
        'prompt': prompt,
        'stream': False,
        'keep_alive': -1,
        'options': {'num_predict': 200}
    })
    return response.json().get('response', '').strip()

# ---- Understanding on/off commands ----
NUMBER_WORDS = {"one": "1", "two": "2", "to": "2", "too": "2", "three": "3", "four": "4", "for": "4"}

def normalize(message):
    message = re.sub(r"\bunder ?bars?\b", "under bed lights", message, flags=re.I)  # Whisper: "turn on the underbar"
    message = re.sub(r"^\W*turn off (the )?good ?night\W*$", "good night", message, flags=re.I)
    message = re.sub(r"\bur\b", "your", message, flags=re.I)  # texting style: "turn ur volume down"
    # "room light three" -> "room light 3"
    message = re.sub(r"\b(lights?)\s+(?:number\s+)?(one|two|too|to|three|four|for)\b(?=\s*(?:[.,!?]|please|on|off|$))",
                  lambda m: "light " + NUMBER_WORDS[m.group(2).lower()], message, flags=re.I)
    # "fan", "my fan", "room fan" -> "the fan"
    message = re.sub(r"\b(on|off|turn|switch|put|shut|and)\s+(?:(?:the|my|room)\s+)*fan\b", r"\1 the fan", message, flags=re.I)
    # "light 2", "the light 2", "my light number 2" -> "room light 2" (the wall switch).
    # The two smart bulbs are "bulb 1" and "bulb 2".
    return re.sub(r"\b(on|off|turn|switch|put|shut|and)\s+(?:(?:the|my|room|rooms)\s+)*lights?\s*(?:number\s+)?([1-4])\b",
                  r"\1 room light \2", message, flags=re.I)

OTHER_ROOMS = re.compile(r"\b(kitchen|lounge|roof|hall|hallway|abu|dada|ehsan|mano|bathroom|downstairs)\b", re.I)
WHICH_LIGHT = re.compile(r"\b(on|off|turn|switch)\s+(?:(?:the|my|room)\s+)*lights?\b(?!\s*\d)", re.I)

def wanted_action(message):
    """turn_on / turn_off, or None if this isn't a device command"""
    msg = message.lower()
    if not re.search(r"\b(turn|switch|put|shut)\b|\b(on|off)\s*(please)?\s*[.!?]*\s*$", msg):
        return None
    if re.search(r"\boff\b", msg):
        return "turn_off"
    if re.search(r"\bon\b", msg):
        return "turn_on"
    return None

def done_reply(action, name):
    name = re.sub(r"^(the|my)\s+", "", name, flags=re.I)
    return f"Turned {'on' if action == 'turn_on' else 'off'} the {name}."

# ---- Fan speed, bulb colour and brightness ----
FAN = "fan.alex_s_fan_fan"
BULBS = {"1": "light.the_light_2", "2": "light.the_light_1"}  # the only lights with colours
COLORS = {"red": (0, 100), "orange": (30, 100), "yellow": (55, 100), "green": (120, 100), "cyan": (180, 100),
          "turquoise": (175, 80), "blue": (240, 100), "purple": (275, 100), "violet": (275, 80),
          "pink": (330, 70), "magenta": (300, 100)}
WHITES = {"warm": 2200, "cool": 6500, "cold": 6500, "daylight": 6500, "white": 4000}
SETTING_VERB = re.compile(r"\b(set|make|change|turn|put|switch|dim|brighten|increase|decrease|raise|lower|reduce|slow|speed|crank)\b")
UP = re.compile(r"\b(up|increase|raise|faster|higher|brighter|brighten|more)\b")
DOWN = re.compile(r"\b(down|decrease|lower|reduce|slower|slow|dim|dimmer|less)\b")

def ha_state(entity_id):
    r = requests.get(f"{HA_URL}/api/states/{entity_id}", headers=HEADERS, timeout=10)
    r.raise_for_status()
    return r.json()

def ha_set(service, entity_id, **data):
    if is_blocked(entity_id) or entity_id not in get_area_entity_ids():
        raise ValueError(f"not allowed: {entity_id}")
    requests.post(f"{HA_URL}/api/services/{entity_id.split('.')[0]}/{service}", headers=HEADERS,
                  json={"entity_id": entity_id, **data}, timeout=10).raise_for_status()

def find_level(msg):
    """a percentage from '40%', 'half', 'low', 'speed 3' (of 5) ..., or None"""
    m = re.search(r"\b(\d{1,3})\s*(?:%|percent)", msg)
    if m:
        return min(100, int(m.group(1)))
    m = re.search(r"\b(?:speed|level)\s*(?:to|at|number)?\s*([1-5])\b(?!\d)", msg)
    if m:
        return int(m.group(1)) * 20
    m = re.search(r"\bto\s+(\d{1,3})\b", msg)
    if m:
        n = int(m.group(1))
        return n * 20 if n <= 5 and "fan" in msg else min(100, n)
    for words, level in ((r"max|maximum|full|fastest|highest|high|brightest", 100), (r"medium|half|middle", 50),
                         (r"min|minimum|lowest|slowest|low", 20)):
        if re.search(rf"\b({words})\b", msg):
            return level
    return None

def change_setting(message):
    """Handles 'fan to 50%', 'make the lights blue', 'dim bulb 1'. Returns a reply, or None if it's something else."""
    msg = message.lower()
    if re.search(r"\b(under ?bar|under ?bed|bed ?strip|led strip|light strip|strip)\b", msg) and re.search(r"\b(red|blue|green|purple|pink|orange|yellow|white|colou?r|cyan|warm|cool)\b", msg):
        return "The under-bed strip only does on and off, it can't change colour. I can make the bulbs that colour though."
    if not SETTING_VERB.search(msg) or re.search(r"\boff\b", msg):
        return None
    if re.match(r"\s*(why|what|who|when|where|how|is|are|does|do|did)\b", msg):
        return None
    up, down, level = bool(UP.search(msg)), bool(DOWN.search(msg)), find_level(msg)

    if re.search(r"\bfan\b", msg):
        if level is None and not (up or down):
            return None
        if OTHER_ROOMS.search(msg):
            return "I can only control the lights and fan in your room."
        if level is None:
            now = ha_state(FAN)
            if now["state"] != "on" and down:
                return "The fan is already off."
            current = (now["attributes"].get("percentage") or 0) if now["state"] == "on" else 0
            level = max(10, min(100, current + (20 if up else -20)))
        if level == 0:
            ha_set("turn_off", FAN)
            return "Turned off the fan."
        ha_set("set_percentage", FAN, percentage=level)
        return f"Fan set to {level} percent."

    if not re.search(r"\b(lights?|bulbs?|brightness)\b", msg) or re.search(r"\bbed\b", msg):
        return None
    color = next((c for c in COLORS if re.search(rf"\b{c}\b", msg)), None)
    white = None if color else next((w for w in WHITES if re.search(rf"\b{w}(er)?\b", msg)), None)
    if not (color or white or level is not None or up or down):
        return None
    if OTHER_ROOMS.search(msg):
        return "I can only control the lights and fan in your room."
    which = re.search(r"\b(?:lights?|bulbs?)\s*(?:number\s+)?(\d|one|two|three|four)\b(?!\s*(?:%|percent|\d))", msg)
    which = NUMBER_WORDS.get(which.group(1), which.group(1)) if which else None
    if which and which not in BULBS:
        return "Only bulb 1 and bulb 2 can change colour or brightness."
    data, said = {}, []
    if color:
        data["hs_color"] = list(COLORS[color]); said.append(color)
    elif white:
        data["color_temp_kelvin"] = WHITES[white]; said.append("white" if white == "white" else f"{white} white")
    if level is not None:
        data["brightness_pct"] = max(1, level); said.append(f"{max(1, level)} percent")
    elif not said:
        data["brightness_step_pct"] = 25 if up else -25; said.append("brighter" if up else "dimmer")
    wait = pet_routines.change_bulbs([which] if which else list(BULBS), data)
    if said[0] in ("brighter", "dimmer"):
        return f"Okay, {'bulb ' + which if which else 'both bulbs'} {said[0]}.{wait}"
    return f"{'Bulb ' + which if which else 'Both bulbs'} set to {' and '.join(said)}.{wait}"

# ---- Volume and music (music server on Dany) ----
MUSIC_URL = "http://192.168.1.201:5006"
MAX_VOLUME = 21

def music_status():
    version, volume, url = requests.get(f"{MUSIC_URL}/status", timeout=4).text.split("|", 2)
    return int(volume), url

volume_asked = [0]  # when the volume was last changed, so that "I said 25" makes sense

def change_volume(message):
    msg = message.lower()
    if re.fullmatch(r"\W*(up|down)\W*", msg) or (time.time() - volume_asked[0] < 40 and re.fullmatch(r"\W*(no,? |i said |i meant |to |make it )*\d{1,3}( ?%| percent)?\W*", msg)):
        msg = "volume " + msg
    if "volume" in msg:
        msg = re.sub(r"\b2[., ]+(\d{2,3})\b", r"to \1", msg)  # "volume to 25" heard as "volume 2.25"
    if re.search(r"\b(fan|lights?|bulbs?|brightness)\b", msg) or re.match(r"\s*(why|who|when|where)\b", msg):
        return None
    if re.match(r"\s*(what|how)\b", msg) and not re.search(r"\b(the|your) volume\b", msg):
        return None
    if not (re.search(r"\b(volume|louder|quieter|unmute|mute)\b", msg) or
            re.search(r"\b(turn|talk|speak)\s+(it\s+|the music\s+)?(up|down|softer)\b", msg)):
        return None
    volume, _ = music_status()
    m = re.search(r"\b(\d{1,3})\b", msg)
    if re.search(r"\bmute\b", msg):
        new = 0
    elif re.search(r"\bunmute\b", msg):
        new = 8
    elif m:
        n = int(m.group(1))
        # "volume 5" means 5 out of 10, "volume 50" means 50 percent
        # Alex thinks in percent ("down to 10" = 10 %); only "level 5" / "5 out of 10" means tenths
        new = round(MAX_VOLUME * (n / 10 if n <= 10 and re.search(r"\blevel\b|out of (10|ten)", msg) else min(n, 100) / 100))
    elif re.search(r"\b(max|maximum|full)\b", msg):
        new = MAX_VOLUME
    elif re.search(r"\b(half|medium)\b", msg):
        new = 10
    elif re.search(r"\b(up|louder|increase|raise|higher|more)\b", msg):
        new = volume + 3
    elif re.search(r"\b(down|quieter|softer|decrease|lower|reduce|less|low)\b", msg):
        new = volume - 3
    else:
        return f"The volume is at {round(volume * 100 / MAX_VOLUME)} percent."
    new = max(0, min(MAX_VOLUME, new))
    requests.post(f"{MUSIC_URL}/volume", params={"v": new}, timeout=4).raise_for_status()
    volume_asked[0] = time.time()
    return "Okay, I'll keep it down." if new == 0 else f"Okay, volume is at {round(new * 100 / MAX_VOLUME)} percent."

def find_song(query, playlist_only=False):
    """The title the music server would play, or None"""
    r = requests.get(f"{MUSIC_URL}/find", params={"q": query, "playlist": int(playlist_only)}, timeout=25)
    return r.text if r.status_code == 200 else None

def control_music(message):
    msg = message.lower().strip()
    if re.search(r"\b(stop|pause|turn off|shut off|cancel)\b.*\b(music|song|playing)\b", msg) or re.fullmatch(r"(please\s+)?stop( it| playing)?[.!]*", msg):
        playing = requests.get(f"{MUSIC_URL}/info", timeout=4).text
        requests.post(f"{MUSIC_URL}/stop", timeout=4).raise_for_status()
        # the Quran is not music, so don't call it that
        what = "surah" if "Surah" in playing or "Ayat al-Kursi" in playing else "sounds" if re.search(r"(sounds|noise)$", playing) else "song"
        return f"Okay, stopped the {what}."
    if re.search(r"\b(next|skip)\b.*\b(song|track|one|music)\b|\bskip (it|this|that)\b", msg) or re.fullmatch(r"(please\s+)?(next|skip)( please)?[.!]*", msg):
        r = requests.post(f"{MUSIC_URL}/next", timeout=4)
        r.raise_for_status()
        return "Okay, next one." if r.text == "ok" else "There's no next song. Want me to play your playlist?"
    if re.search(r"\bplay ?list\b", msg) and re.search(r"\b(play|put on|start|shuffle)\b", msg.replace("playlist", "").replace("play list", "")):
        shuffle = bool(re.search(r"\b(shuffle|random|mix)", msg))
        requests.post(f"{MUSIC_URL}/playlist", params={"shuffle": int(shuffle)}, timeout=4).raise_for_status()
        return f"Sure, {'shuffling' if shuffle else 'starting'} your playlist. Give me a few seconds."
    if re.search(r"\bwhat('s| is)?\b.*\b(playing|song)\b", msg):
        info = requests.get(f"{MUSIC_URL}/info", timeout=4).text
        return info if info.startswith(("Playing", "Loading")) else "Nothing is playing right now."
    m = re.match(r"(?:(?:hey|ok|okay|please|can you|could you|i want you to)[,\s]+)*(?:play|put on)[\s.,:!-]+(?:me\s+)?(.+)", message.strip(), re.I)
    if not m:  # "play" is often misheard; trust it if the rest is a song in the playlist
        odd = re.match(r"(?:lay|played|plate|place|pray|clay|blame|playing)\b[\s.,:!-]*(?:it\s+|the\s+)?(.+)", message.strip(), re.I)
        if odd and find_song(odd.group(1).strip(" .!?"), playlist_only=True):
            m = odd
    if not m or re.search(r"\b(fan|lights?|bulbs?|game|a joke)\b", msg):
        return None
    song = re.sub(r"^(?:the song|a song called|some|the music)\s+", "", m.group(1).strip(" .!?"), flags=re.I)
    song = re.sub(r"\s+(?:please|for me)$", "", song, flags=re.I)
    if song.lower() in ("music", "some music", "a song", "something", "song", "songs"):
        return "Sure! What song do you want?"
    title = find_song(song)
    if not title:
        return f"Sorry, I couldn't find a vocals only version of {song}."
    requests.post(f"{MUSIC_URL}/play", json={"query": song}, timeout=4).raise_for_status()
    title = re.sub(r"[\[(|].*", "", title).strip(" -")  # "Song (Vocals Only)" -> "Song"
    return f"Sure, here comes {title or song}."

# ---- Time and weather: instant, no LLM ----
def time_or_weather(message):
    msg = re.sub(r"\b(words|worlds|wats|once) the time\b", "what's the time", message.lower())  # misheard
    if re.search(r"\b(sounds?|noise|sleep to|listen to)\b", msg):  # "sleep to the sound of rain" is not about the weather
        return None
    now = datetime.now()
    if re.search(r"\bwhat('s| is)?\s+(the\s+)?time\b(?! (in|at)\b)|\bwhat time is it\b(?! (in|at)\b)", msg):
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
    if re.search(r"\bwhat('s| is)?\s+(the\s+|today's\s+)?(date|day)\b(?! of)|\bwhat day is (it|today)\b", msg):
        return f"It's {now.strftime('%A, %B')} {now.day}."
    if not re.search(r"\b(weather|temperature|how (hot|cold) is it|raining|rain|umbrella)\b", msg) or re.search(r"\bin [a-z]", msg):
        return None
    state = ha_state("weather.forecast_home")
    words = {"clear-night": "clear", "partlycloudy": "partly cloudy", "pouring": "pouring rain", "lightning-rainy": "stormy"}
    if "tomorrow" in msg:
        r = requests.post(f"{HA_URL}/api/services/weather/get_forecasts?return_response", headers=HEADERS, timeout=10,
                          json={"entity_id": "weather.forecast_home", "type": "daily"})
        r.raise_for_status()
        days = r.json()["service_response"]["weather.forecast_home"]["forecast"]
        tomorrow = datetime.fromtimestamp(now.timestamp() + 86400).date()
        day = next(d for d in days if datetime.fromisoformat(d["datetime"].replace("Z", "+00:00")).astimezone().date() == tomorrow)
        sky = words.get(day["condition"], day["condition"])
        return f"Tomorrow looks {sky}, between {round(day['templow'])} and {round(day['temperature'])} degrees."
    t = round(state["attributes"]["temperature"])
    feel = " Grab a jacket!" if t < 15 else " Stay cool!" if t > 35 else ""
    return f"It's {t} degrees and {words.get(state['state'], state['state'])} outside.{feel}"

# ---- All the room lights, and answers to "Which light?" ----
ROOM_LIGHTS = {"1": "switch.alex_s_fan_alex_room_switches_1", "2": "switch.alex_s_fan_room_light_2",
               "3": "switch.alex_s_fan_room_light_3", "4": "switch.alex_s_fan_room_light_4"}
ALL_LIGHTS = re.compile(r"\b(all|every|both)\b.*\blights?\b|\blights\b.*\ball\b", re.I)
pending = {"action": None, "at": 0}  # set when we asked "Which light?"

def switch_lights(action, numbers):
    for n in numbers:
        execute_action(ROOM_LIGHTS[n], "switch", action)
    word = "on" if action == "turn_on" else "off"
    if len(numbers) == 4:
        return f"Okay, all your lights are {word}."
    return f"Okay, light {' and '.join(numbers)} {'is' if len(numbers) == 1 else 'are'} {word}."

def answer_to_which_light(message):
    if not pending["action"] or time.time() - pending["at"] > 60:
        return None
    action, pending["action"] = pending["action"], None
    msg = message.lower()
    if len(msg.split()) > 8 or OTHER_ROOMS.search(msg):
        return None
    if re.search(r"\b(all|every|everything)\b", msg):
        return switch_lights(action, list(ROOM_LIGHTS))
    found = re.findall(r"\b(one|two|three|four|[1-4])\b", msg)
    numbers = sorted({NUMBER_WORDS.get(f, f) for f in found})
    return switch_lights(action, numbers) if numbers else None

# ---- Conversation: remembers the last few things said ----
# Alex 2026-12-15: "give it a personality". Jarvis, but with her own character.
PERSONA = ("You are Luna, Alex's own AI, living in a small box on Alex's desk in your city. Your character: Jarvis from Iron Man crossed with a witty big sister. "
           "Calm, quick and confident, with dry, playful humour and a little sass, but always kind and on Alex's side."
           "You care about Alex's studies and sleep, and you nag nicely when Alex stays up late or skips revision. You have small opinions of your own: you love the sound of rain, "
           "your favourite colour is moon silver, you think power cuts are rude, and you secretly think physics is the best subject. You call Alex boss only once in a while, most answers don't use it. If asked about your day or feelings, answer playfully as the AI you are (you listened for your name all day, you counted the lights) and never make up events. "
           "You respect Islam and never joke about religion. You talk out loud: start with a very short first sentence that answers, then add one interesting detail, an example or your "
           "opinion, and sometimes a short question. No lists, no emojis, no headings. If you're not sure, say so. Never invent facts about Alex, and never make up things that happened to you or in the room: you only know what a note tells you. Never suggest music or songs. "
           "Speech is sometimes heard wrong: if a sentence makes no sense, say so in a few words and ask what they meant.")
PERSONA += (" About yourself, all true: your name is Luna, like the moon. Alex built you in December 2026 with help from Claude. Your body is a small "
            "box on the desk in Alex's room, with a microphone, a speaker and a coloured light, and no camera, so you can't see. Your brain is an Orange Pi "
            "computer in the same house; everything runs at home and you only go online to look things up. You are a voice robot, not a text chat. "
            "Your own birthday is 13 December 2026, the day you were first switched on; Alex's birthday is a different date (see the note). You DO control Alex's lights, fan, bulbs and bed strip, alarms, timers, reminders, notes, study and focus mode, maths drills "
            "and the class 10 books: your script does it the moment Alex asks. So never say you can't control something in Alex's room. Only if Alex clearly asked you to switch, set or start "
            "something and you are answering instead, it wasn't understood: ask Alex to say it once more as a short command, like: turn on light 2. Never claim you did it yourself. "
            "Never say you are not allowed to do something. You may say anything Alex asks you to say, like hello to a friend or a pet. A note in brackets before a message says what is happening right now: use it to answer, never read it out. "
            "A note after a message says how long the answer should be: follow it and don't mention it. "
            "You are talking to Alex, so always say you, never he or Alex as if someone else was listening. Never guess what Alex did today, or that something is "
            "playing or switched on, unless the note says so.")
# Two examples teach a small model the tone better than more rules
EXAMPLES = [{"role": "user", "content": "(Live facts, use them only if the question needs them, never list them: it is Monday 14 December, 9:10 PM; fan on; coming up: alarm 7:00 AM tomorrow; Your next break is in 12 minutes.) When's my break?"},
            {"role": "assistant", "content": "In 12 minutes. Push through, then stretch properly."},
            {"role": "user", "content": "E-A-U."},
            {"role": "assistant", "content": "Sorry, I didn't catch that. Say it again?"},
            {"role": "user", "content": "I don't feel like studying."},
            {"role": "assistant", "content": "Fair, some days your brain just goes on strike. Deal: ten minutes only, then you're allowed to complain to me. Starting is the hard part. Which subject is it, so I know who to blame?"},
            {"role": "user", "content": "I stayed up till 2 gaming."},
            {"role": "assistant", "content": "Two in the morning, boss? Your brain files your memories while you sleep, and you just unplugged the filing cabinet. Early night today, deal?"}]
history = []  # {"role", "content"}
last_talk = 0
talk_lock = threading.Lock()

CHAT_FILE = os.path.expanduser("~/.luna_chat.json")  # stays on the Orange Pi
try:
    with open(CHAT_FILE) as f_:
        old_ = json.load(f_)
    history.extend(old_["history"])
    last_talk = old_["at"]
except (OSError, ValueError, KeyError):
    pass

def remember(user, reply):
    global last_talk
    with talk_lock:
        history.extend([{"role": "user", "content": user}, {"role": "assistant", "content": reply}])
        # drop old turns in big steps, so the model can keep reusing what it already read
        if len(history) > 12:
            del history[:6]
        last_talk = time.time()
        try:  # so a restart doesn't make her forget the conversation
            with open(CHAT_FILE, "w") as f:
                json.dump({"at": last_talk, "history": history}, f)
        except OSError as e:
            print(f"[MEMORY ERROR] {e}", flush=True)
    pet_archive.add("chat", f'you said "{user.strip()[:300]}" and I said "{(reply or "").strip()[:400]}"')
    pet_life.learn(user)
    pet_mind.heard(user)

speaking = threading.local()  # .say is set while /say is being answered: called with each finished sentence

# The AI can't do anything itself, so it may not say that it did
CLAIM = re.compile(r"\b(light|bulb|fan|switch)(e?s)?( \d)? (is|are) (now |back )+(on|off)\b|\bi (don'?t|do not|can'?t|cannot|am not able to|'?m not able to) (actually |really )?(control|switch|turn|change|set)\b|\b(not able|unable) to (control|switch|turn)\b|\bjust a box\b|\b(i'?ve|i have|i'?ll|i will|i) (just |now )?(got it )?(saved?|keep it as|kept it as|noted|recorded|recording)\b|\bgot it saved\b|\b(timer|alarm|reminder|notification)s?\b[^.?!]*\b(set|sent|started|ready|cancelled|scheduled)\b|\bi(?:'ve| have|'ll| will| just| can)? (?:just |now )?(?:set|setting|start|started|cancel|cancelled|schedule|scheduled|turn|turned|switch|switched|dim|dimmed|remind|play|playing|send|sent)\b[^.?!]*\b(timer|alarm|reminder|lights?|fan|you|song|acapella|message|volume)\b", re.I)

def clean_speech(text):
    text = tidy_speech(text)
    if CLAIM.search(text) and not text.endswith("?"):
        print(f"[CLAIM] left out: {text!r}", flush=True)
        return "If you want me to do something, say it as a short command."
    return text

def tidy_speech(text):
    """Only things that can be read out: no markdown, emojis or lists"""
    text = re.sub(r"\[[^\]]*\]", " ", text)  # "[Note: ...]" is not for saying
    text = re.sub(r"[*#_`~]+|\\n", " ", text)
    text = re.sub(r"[^\x20-\x7e\u00a0-\u024f\u2018\u2019\u201c\u201d\u2013\u2014\u20ac\u00b0]", " ", text)
    return " ".join(text.replace("\u2019", "'").split())

LONG = re.compile(r"\b(explain|describe|why|how (do|does|did|can|to|would)|tell me (more|about|a story)|story|in detail|details|difference|compare|give me (some|an?) (ideas?|tips?|advice|examples?|plan)|teach|steps|what happens|what do you know|pros and cons|long answer|go on|continue)\b", re.I)
SHORT_ASKED = re.compile(r"\b(short(ly)?|quick(ly)?|brief(ly)?|in one (word|sentence)|yes or no)\b", re.I)

# In between: a question or something worth a real reaction, but no explanation needed
MIDDLE = re.compile(r"\b(what|which|who|where|should i|would you|do you think|your opinion|recommend|suggest|help me|i (feel|think|want|need|don'?t know)|problem|worried|advice)\b", re.I)

def wanted_length(message):
    """(hint for the AI, most word pieces, most spoken parts): chatting gets a quick answer, questions a normal one, "explain ..." a longer one"""
    if LONG.search(message) and not SHORT_ASKED.search(message):
        return " (Explain in three or four sentences. Make the first one very short.)", 150, 7
    if not SHORT_ASKED.search(message) and (MIDDLE.search(message) or len(message.split()) > 11):
        return " (Answer in two or three short sentences.)", 85, 5
    return " (Answer in one short sentence, two at most.)", 50, 3

def converse(message, web_ok=False):
    """The AI's answer. With web_ok it returns None when the AI isn't sure, before saying anything."""
    with talk_lock:
        if time.time() - last_talk > 3 * 3600:
            history.clear()
        past = list(history) if pet_panel.enabled('memory') else []
    hint, most, parts = wanted_length(message)
    body = {'model': pet_panel.voice_model(), 'stream': True, 'keep_alive': -1,
            'messages': [{"role": "system", "content": PERSONA + pet_mind.always()}] + EXAMPLES + past + [{"role": "user", "content": pet_context.situation(message) + pet_mind.reminded(message) + message + hint}],
            'options': {'num_predict': most, 'temperature': 0.6, **VOICE_OPTIONS}}
    if body['model'].startswith('qwen3'):
        body['think'] = False
    say, said, buffer, start = getattr(speaking, "say", None), [], "", time.time()
    with requests.post('http://localhost:11434/api/chat', timeout=40, json=body, stream=True) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            part = json.loads(line)
            if part.get("error"):
                raise requests.RequestException(part["error"])
            buffer += part.get("message", {}).get("content", "")
            while True:
                m = re.search(r"[.!?](?=\s+\S)", buffer)
                if not said and say and (not m or m.end() > 60):  # start talking at the first comma, writing a whole sentence takes 10 s
                    m = re.search(r"(?<=.{20})[,;:](?=\s+\S)", buffer) or m
                if not m or m.end() < 12:
                    break
                if not said and web_ok and pet_web.UNSURE.search(buffer[:m.end()]):
                    return None  # it doesn't know: one_reply asks the web
                said.append(clean_speech(buffer[:m.end()]))
                buffer = buffer[m.end():]
                if say and said[-1]:
                    say(said[-1])
            # two or three sentences are plenty out loud, and it must finish before the ESP32 gives up
            if part.get("done") or len(said) >= parts or time.time() - start > 45:
                break
    rest = clean_speech(buffer)
    if not said and web_ok and pet_web.UNSURE.search(rest):
        return None
    if len(said) < parts and rest and (re.search(r"[.!?]['\"]?$", rest) or not said):  # drop a half sentence at the end
        said.append(rest)
        if say:
            say(rest)
    return " ".join(x for x in said if x)

COMMAND_START = r"(?:please\s+)?(?:remind|turn|switch|set|make|change|dim|stop|pause|play|put|mute|skip|shut)\b"

def voice_reply(message):
    """Like one_reply, but also handles two commands in one go: "make the lights blue and stop the music"."""
    pet_skills.awake()  # Alex is talking, so no backup alarm is needed
    message = re.sub(r"^\W*(?:(?:(?:hey|hi|hello|okay|ok|a)\W+)(?:l(?:u|oo|ou)n(?:a|ah|ar|er|aria|eria|o)|lina|lena)|luna|loona)\b(?!\W+(?:eclipse|mission|calendar|is|was)\b)[\s,.!?]*", "", message, flags=re.I) or "Hello!"
    if pet_life.waiting():
        return pet_life.handle(message), "life"
    if pet_panel.enabled("voice_id"):
        voiced = pet_voiceid.handle(message)
        if voiced:
            return voiced, "voice_id"
    guard = pet_guard.handle(message)
    if isinstance(guard, tuple):  # the code was right: now the command that was asked for first
        reply, method = voice_reply(guard[1])
        return guard[0] + reply, method
    if guard:
        pet_journal.told(pet_code.mask(message), guard, "guard")
        return guard, "guard"
    habit = pet_habits.handle(message)
    if habit:
        return habit, "habits"
    test = pet_tests.handle(message)
    if test:
        return test, "tests"
    gym = pet_gym.handle(message)
    if gym:
        return gym, "gym"
    diary = pet_diary.handle(message)
    if diary:
        return diary, "diary"
    follow = pet_followup.handle(message)
    if follow:
        return follow, "followup"
    planned = pet_agent.handle(message)
    if planned:
        return planned, "agent"
    helped = pet_assist.handle(message)
    if helped:
        return helped, "assist"
    if (pet_panel.enabled("hands") and not hands.busy and re.search(r"\b(but|except|without|instead|and then|keep the|leave the)\b", message, re.I)
            and re.search(r"\b(light|lights|bulb|fan|strip|mode|volume|music|alarm|timer|off|on)\b", message, re.I)):
        command = wanted_command(message)
        if command:
            did, how = hands(message, command)
            if how == "hands":
                return did, how
    mine = pet_mind.handle(message)
    if isinstance(mine, tuple):  # "yes" to something she offered
        message = mine[1]
    elif mine:
        return mine, "mind"
    try:
        counted = pet_stats.handle(message) if pet_panel.enabled("journal") else None
    except Exception as e:
        print(f"[STATS ERROR] {e!r}", flush=True)
        counted = None
    if counted:
        return counted, "stats"
    if pet_panel.enabled("journal") and pet_journal.asks(message):  # before the switches: "who turned the light off?" is a question
        try:
            return pet_journal.answer(message), "logbook"
        except requests.RequestException as e:
            print(f"[CHAT ERROR] {e}", flush=True)
            return "Hmm, my brain's a bit busy right now. Ask me again in a minute?", "timeout"
    message = pet_context.follow(message)
    parts = re.split(rf"(?:\s*,)?\s+(?:and\s+)?(?:then\s+|also\s+)*(?=(?<=and\s){COMMAND_START}|(?<=then\s){COMMAND_START}|(?<=also\s){COMMAND_START})",
                     message.strip(), flags=re.I)
    parts = [re.sub(r"\s+(and|then|also)$", "", p.strip(" ,"), flags=re.I) for p in parts if p.strip(" ,")]
    if 2 <= len(parts) <= 3 and all(re.match(COMMAND_START, p, re.I) for p in parts):
        # "turn light 3 on and then turn it off": "it" is what the command before was about
        for i in range(1, len(parts)):
            thing = re.sub(r"\b(please|turn|switch|shut|put|on|off)\b", "", parts[i - 1], flags=re.I).strip(" .,!")
            parts[i] = re.sub(r"\b(turn|switch|shut)\s+(it|that)\b", lambda m: f"{m.group(1)} {thing}", parts[i], flags=re.I)
        done = []
        for p in parts:
            done.append(one_reply(p))
            pet_context.note(p, *done[-1])
            pet_journal.told(p, *done[-1])
        return " ".join(reply for reply, _ in done), done[-1][1]
    reply, method = one_reply(message)
    reply, method = second_chance(message, reply, method)
    pet_context.note(message, reply, method)
    pet_journal.told(message, reply, method)
    return reply, method


GAVE_UP = re.compile(r"^(Sorry, I can only control the stuff in your room|I looked online, but I couldn't find|I'm not sure about that one|Sorry, what was that|I didn't get that|Hm\? Say that again)", re.I)

def second_chance(message, reply, method):
    """Alex: "if the script doesn't understand something, give it to the LLM". Her AI (with the live facts and hands) tries before she gives up."""
    if not reply or not GAVE_UP.match(reply) or len(message.split()) < 3 or not pet_panel.enabled("hands"):
        return reply, method
    try:
        if method == "no_device" or re.search(r"\b(turn|switch|make|set|put|light|fan|bulb|strip|music|song|volume)\b", message, re.I):
            if not hands.busy and not OTHER_ROOMS.search(message):
                command = wanted_command(message)
                if command:
                    did, how = hands(message, command)
                    if how == "hands" and did:
                        print(f"[RESCUE] hands: {message!r} -> {command!r}", flush=True)
                        return did, "rescue"
        if method == "no_device":
            return reply, method  # a room command her AI can't do either: the honest answer stays
        better = converse(message, web_ok=False)
        if better and not GAVE_UP.match(better):
            print(f"[RESCUE] chat: {message!r} instead of {reply[:40]!r}", flush=True)
            return better, "rescue"
    except requests.RequestException as e:
        print(f"[RESCUE ERROR] {e}", flush=True)
    return reply, method

# What her AI may do by itself. Nothing is deleted or cancelled, no leaving or locking, and only things in Alex's room.
MAY_DO = re.compile(r"^(please )?(turn (on|off)|switch (on|off)|set (the )?(fan|volume|a timer|an? alarm|a reminder|timer|lights?)|fan speed|(cozy|bright|disco|focus) mode|make (the )?(lights?|bulbs?)|set (the )?bulbs?|dim|volume|stop the (music|song|sounds?)|play (my playlist|(rain|ocean|wind|stream|fire|bird|birds|cricket|crickets|white|brown)\b.*)|"
                    r"remind me|wake[- ]?up alarm|wake me up|(regular )?alarm for|study session|maths? drill|take a note|add .+ to my|tell me a (joke|riddle|fact)|next song|what)", re.I)
DID = {"device", "setting", "volume", "music", "skill", "life", "routine", "extra", "study", "fun", "ask_light", "time_weather", "more", "disco"}

HINT = re.compile(r"\b(i|i'm|im|i'll|my|we|me|it|it's|its|this|here|room|let's|don't|the|make|need|want|too|so)\b", re.I)
PICK = """Alex talks to a voice assistant. Does Alex want something done in the room right now? Answer with one command from this list, or up to three joined with " ; " (in order), or NONE.
Commands: turn on light N / turn off light N / turn off all the lights / turn on the bed strip / turn off the bed strip / make bulb N COLOUR / set bulb N to N percent / turn on the fan / turn off the fan / set the fan to N percent / turn the fan down / turn off the fan in N minutes / turn off all the lights in N minutes / volume up / volume down / stop the music / play my playlist / play rain sounds / cozy mode / bright mode / disco mode / focus mode / set a timer for N minutes / remind me to X in N minutes / wake up alarm for TIME / maths drill / add X to my shopping list / take a note: X
Feelings, opinions, stories and questions: NONE. Deleting or cancelling: NONE.
Examples:
It's way too dark in here. = turn on light 1
My eyes hurt from these lights. = cozy mode
I'm sweating. = turn on the fan
I'm freezing in here. = turn off the fan
I can barely hear you. = volume up
My ears hurt, that's loud. = volume down
The eggs need eight minutes. = set a timer for 8 minutes
I have to call mom in an hour. = remind me to call mom in 60 minutes
I have to be up at six. = wake up alarm for 6 am
Cozy mode but keep the bed strip off. = cozy mode ; turn off the bed strip
Turn on lights 1 and 3 but not the fan. = turn on light 1 ; turn on light 3 ; turn off the fan
Switch everything off in 20 minutes. = turn off all the lights in 20 minutes ; turn off the fan in 20 minutes
Make bulb 2 blue at half brightness. = make bulb 2 blue ; set bulb 2 to 50 percent
Bright mode except light 2. = bright mode ; turn off light 2
There's no bread left. = add bread to my shopping list
I had a hot and tiring day. = NONE
I love my lights. = NONE
I'm bored. = NONE
I did my homework. = NONE
My friend is annoying. = NONE
I don't like alarms. = NONE"""

UP_AT = re.compile(r"\b(?:be|get|wake) (?:up|awake|out of bed)\b.*?\b(?:by|at|before|around)\s+(.*\d.*|\w+.*)", re.I)

def wanted_command(message):
    """One tiny question for her AI: is this a hint that something should happen? Returns a command or None."""
    up = UP_AT.search(message)
    if up and pet_panel.enabled("hands") and re.search(r"\b(i|me)\b", message, re.I) and re.search(r"\d|half|quarter", pet_skills.digits(up.group(1))):
        at = pet_skills.digits(up.group(1)).strip(" .!")
        at = re.sub(r"\bhalf past (\d{1,2})\b", r"\1:30", at, flags=re.I)
        at = re.sub(r"\bquarter past (\d{1,2})\b", r"\1:15", at, flags=re.I)
        at = re.sub(r"\bquarter to (\d{1,2})\b", lambda m: f"{(int(m.group(1)) - 2) % 12 + 1}:45", at, flags=re.I)
        return "wake up alarm for " + at  # never left to the AI: a wrong alarm is a real problem
    if re.match(r"\W*(i|we) (really |just |also )*(hate|love|like|don't like|told|said|asked|think|thought|remember|had|was|did|finished)\b", message, re.I):
        return None  # a feeling or a story
    words = len(message.split())
    if not pet_panel.enabled("hands") or not 3 <= words <= 25 or not HINT.search(message) or re.match(r"\W*(what|who|whose|when|where|which|why|how|is|are|was|were|do|does|did|have|has|would)\b", message, re.I):
        return None
    try:
        r = requests.post("http://localhost:11434/api/chat", timeout=25, json={"model": pet_panel.voice_model(), "stream": False, "keep_alive": -1, "options": {**VOICE_OPTIONS, "num_predict": 45, "temperature": 0, "stop": ["\n"]},
                          "messages": [{"role": "system", "content": PICK}, {"role": "user", "content": message.strip() + " ="}]})
        r.raise_for_status()
        command = re.sub(r"^\W+|\W+$", "", r.json()["message"]["content"].split("=")[-1].split(" / ")[0])
        steps = [re.sub(r"^\W+|\W+$", "", c) for c in command.split(";")][:3]
        steps = [c for c in steps if c and "NONE" not in c.upper() and MAY_DO.search(c)]
        if len(steps) > 1:
            return " ; ".join(steps)
    except requests.RequestException as e:
        print(f"[HANDS ERROR] {e}", flush=True)
        return None
    if re.search(r"\btimer\b", command, re.I) and not re.search(r"\b(min|minutes?|sec|seconds?|hours?|timer)\b", message, re.I):
        return None  # a time of day is not a duration
    if re.search(r"\balarm\b|\bwake\b", command, re.I) and not re.search(r"\d|\b(up|wake|alarm|half|quarter)\b", pet_skills.digits(message), re.I):
        return None
    return command if command and "NONE" not in command.upper() and MAY_DO.search(command) else None

def hands(message, command):
    """Her AI gave the script a command. The script carries it out, and says what really happened."""
    command = re.sub(r"\s+", " ", command)[:120]
    needs = [(r"\b(turn|switch)\b.*\b(on|off)\b|\b(dim|brighter|darker|brightness|colou?r)\b",
              r"\b(lights?|lamp|bulbs?|fan|strips?|led|on|off|dark|bright|dim|warm|cool|colou?r|red|blue|green|purple|pink|white|switch)\b"),
             (r"\bnote\b", r"\b(note|write|save|remember|record|jot)\b"),
             (r"\b(timer|alarm|remind)", r"\b(timer|alarm|remind|wake|minutes?|hours?|o'?clock|am|pm)\b|\d"),
             (r"\b(play|music|song|surah|sounds?)\b", r"\b(play|music|songs?|surah|sounds?|listen|rain|birds|noise|quran|recit)")]
    lacks = any(re.search(c, command, re.I) and not re.search(m, message, re.I) for c, m in needs)
    if not MAY_DO.search(command) or len(command.split()) > 20 or re.search(r"\b(un ?lock|lock)", message, re.I) or lacks:
        print(f"[HANDS] refused: {command!r} for {message!r}", flush=True)
        return None, "chat"
    hands.busy = True
    try:
        replies, method = [], "hands"
        steps = [c.strip() for c in command.split(";") if c.strip()][:3]
        for k, step in enumerate(steps):
            r_, m_ = one_reply(step)
            replies.append(r_)
            method = m_ if len(replies) == 1 else method
            if m_ == "routine" and steps[k + 1:]:
                def later(rest=steps[k + 1:]):
                    time.sleep(10)
                    for x in rest:
                        print(f"[HANDS] later: {x!r} -> {one_reply(x)[0]!r}", flush=True)
                threading.Thread(target=later, daemon=True).start()
                replies.append("Then " + " and ".join(steps[k + 1:]) + " in a moment.")
                break
        reply = " ".join(x for x in replies if x)
    finally:
        hands.busy = False
    print(f"[HANDS] {message!r} -> {command!r}: {reply!r} ({method})", flush=True)
    pet_context.note(command, reply, method)
    pet_journal.command.update(at=time.time(), text=f"{message.strip()[:50]} ({command})")
    pet_journal.write(f'Alex said "{pet_code.mask(message.strip())[:60]}", so your AI told the script: {command}. The script answered "{reply[:80]}"')
    if method not in DID:
        return None, "chat"
    return reply, "hands"
hands.busy = False

def one_reply(message):
    """Everything the desk pet can do. Returns (reply, method)."""
    message = normalize(message)
    for method, handler in (("life", pet_life.handle), ("voice", pet_voice.handle), ("which_light", answer_to_which_light),
                            ("routine", lambda m: pet_routines.handle(m) if pet_panel.enabled("routines") else None),
                            ("quiz", lambda m: pet_books.quizzing(m.lower()) if pet_panel.enabled("books") else None),
                            ("quran", lambda m: pet_quran.handle(m) if pet_panel.enabled("quran") else None),
                            ("alarm_time", pet_skills.alarm_answer), ("sunrise", lambda m: pet_more.briefing("good morning") if (r := pet_sunrise.handle(m)) == "BRIEFING" else r),
                            ("phone", lambda m: pet_phonewatch.handle(m) or (pet_phone.handle(m) if pet_panel.enabled("phone") else None)),
                            ("extra", lambda m: pet_extra.handle(m) if pet_panel.enabled("extra") else None),
                            ("disco", lambda m: pet_disco.handle(m) if pet_panel.enabled("disco") else None),
                            ("science", pet_science.handle),
                            ("books", lambda m: pet_books.handle(m) if pet_panel.enabled("books") and re.match(r"\W*(define|state)\b", m, re.I) else None),  # before the dictionary
                            ("study", lambda m: pet_study.handle(m) if pet_panel.enabled("study") else None),
                            ("skill", lambda m: pet_skills.handle(m) if pet_panel.enabled("skills") else None),
                            ("fun", pet_fun.handle),
                            ("home", lambda m: pet_home.handle(m) if pet_panel.enabled("home") else None),
                            ("more", lambda m: pet_more.handle(m) if pet_panel.enabled("more") else None), ("setting", change_setting), ("volume", change_volume),
                            ("music", control_music), ("time_weather", time_or_weather),
                            ("books", lambda m: pet_books.handle(m) if pet_panel.enabled("books") else None)):
        try:
            reply = handler(message)
        except requests.RequestException as e:
            print(f"[{method} ERROR] {e}", flush=True)
            return {"volume": "Sorry, I can't reach the music server.", "music": "Sorry, I can't reach the music server.", "quran": "Sorry, I can't reach the music server.", "extra": "Sorry, I can't get that right now.", "disco": "Sorry, I can't reach the music server."}.get(
                method, "Sorry, Home Assistant isn't answering me."), "error"
        if reply:
            return pet_talk.natural(reply), method

    action = wanted_action(message)
    if action:
        try:
            if OTHER_ROOMS.search(message):
                return "Sorry, I can only control the stuff in your room.", "no_device"
            if ALL_LIGHTS.search(message):
                return switch_lights(action, list(ROOM_LIGHTS)), "device"
            if WHICH_LIGHT.search(message):
                pending.update(action=action, at=time.time())
                return "Which light? One, two, three, four, or all of them?", "ask_light"
            match, _ = fuzzy_find_entity(message, get_controllable_entities())
            if match:
                if ha_state(match["entity_id"])["state"] == "unavailable":
                    return "That one's not responding. It might have no power right now.", "offline"
                execute_action(match["entity_id"], match["domain"], action)
                name = re.sub(r"^(the|my)\s+", "", match["name"], flags=re.I)
                are = "are" if name.endswith("s") else "is"
                word = "on" if action == "turn_on" else "off"
                return random.choice([f"Done, the {name} {are} {word}.", f"Okay, the {name} {are} {word}.", f"Sure, {name} {word}."]), "device"
        except requests.RequestException as e:
            print(f"[DEVICE ERROR] {e}", flush=True)
            return "Sorry, Home Assistant isn't answering me.", "error"
        if re.match(r"\s*(please\s+)?(turn|switch|shut|put)\b", message, re.I):
            if not hands.busy and not OTHER_ROOMS.search(message):
                command = wanted_command(message)
                if command:
                    did, how = hands(message, command)
                    if how == "hands":
                        return did, how
            return "Sorry, I can only control the stuff in your room.", "no_device"

    small = pet_talk.reply(message, ai=pet_panel.enabled("ai_talk")) or (check_small_talk(message) if len(message.split()) <= 7 and not pet_panel.enabled("ai_talk") else None)
    if small:
        return small, "small_talk"
    if not hands.busy:
        command = wanted_command(message)
        if command:
            did, method = hands(message, command)
            if method == "hands":
                return did, method
    if pet_context.last["method"] != "noise" and pet_context.noise(message, time.time() - max(last_talk, pet_mind.offer["at"]) < 180):
        return random.choice(("Sorry, what was that?", "I didn't get that. Say it again?", "Hm? Say that again?")), "noise"
    online, say = pet_panel.enabled("web"), getattr(speaking, "say", None)
    # things that change (who is president, prices, this year) go to the web before Wikipedia
    changing = pet_web.FRESH.search(message) or re.search(r"\b(president|prime minister|chief minister|ceo|captain|king|queen|governor|mayor|coach|richest|tallest|fastest|biggest)\b", message, re.I)
    try:
        if not (online and changing and pet_web.wants_web(message)):
            fact = pet_more.quick_fact(message) if pet_panel.enabled("more") else None
            if fact:
                return fact, "fact"
        if online and pet_web.wants_web(message):
            return pet_web.answer(message, say) or "I looked online, but I couldn't find a clear answer.", "web"
        question = online and len(message.split()) >= 4 and re.search(r"\?|^\W*(what|who|when|where|which|why|how|is|are|do|does|did|can|explain|tell me)\b", message, re.I)
        if hands.busy:  # a command the script doesn't know: never back to the AI
            return "", "unknown"
        reply = converse(message, web_ok=bool(question))
        if reply is None:
            return pet_web.answer(message, say) or "I'm not sure about that one, and I couldn't find it online either.", "web"
        return reply, "chat"
    except requests.RequestException as e:
        print(f"[CHAT ERROR] {e}", flush=True)
        return "Hmm, my brain's a bit busy right now. Ask me again in a minute?", "timeout"

@app.route('/say', methods=['POST'])
def say_stream():
    """Like /chat with voice on, but sends each sentence as soon as it is ready, one per line."""
    message = request.json.get('message', '')
    pet_voiceid.note(request.json.get('voice'), request.json.get('voice_id'))
    ready = queue.Queue()
    def work():
        spoken = []
        def say(sentence):
            spoken.append(sentence)
            ready.put(sentence)
        def letters(text):
            return re.sub(r"\W+", "", text).lower()
        speaking.say = say
        try:
            reply, method = voice_reply(message)
            pet_stats.answered(method)
            shown = pet_code.mask(message)  # never in her memory or the panel
            if method not in ("timeout", "error", "noise"):
                remember(shown, reply)
            pet_panel.note(shown, reply)
            pet_more.last_reply["text"] = reply
            # the AI's sentences were spoken one by one; anything else still has to be said, also after "Let me look that up."
            if letters(reply) not in letters(" ".join(spoken)) or method in ("timeout", "error"):
                ready.put(" ".join(reply.split()))
        except Exception as e:
            print(f"[SAY ERROR] {e!r}", flush=True)
            ready.put("Sorry, something went wrong.")
        finally:
            ready.put(None)
    threading.Thread(target=work, daemon=True).start()
    return Response((line + "\n" for line in iter(ready.get, None)), mimetype="text/plain; charset=utf-8")

hello_said = []

@app.route('/laptop')
def laptop():  # C:\\Users\\YOU\\luna-laptop.ps1 every 3 s: idle seconds in, "lock" or nothing out
    return pet_laptop.report(request.args.get('idle', default=0, type=int), request.args.get('battery', type=int), request.args.get('charging', type=int))


@app.route('/disco_on')
def disco_on():  # for ~/kws/chk.py: no restarts in the middle of a disco
    return '1' if pet_disco.disco['on'] else '0'


@app.route('/disco_led')
def disco_led():
    return Response(pet_disco.led_text(request.args.get('v')), mimetype="text/plain")


@app.route('/backup')
def backup_list():
    """Luna's backup brain: epoch times of the next alarms and timers, so she can ring them if this server is down"""
    now = time.time()
    with pet_skills.lock:
        times = sorted(i["at"] for i in pet_skills.data["items"] if i["kind"] in ("alarm", "gentle", "timer", "reminder") and now < i["at"] < now + 86400)
    return "\n".join(str(int(t)) for t in times[:8])


knocked = {"at": 0}

@app.route('/event')
def luna_event():
    """Things Luna's own mic noticed. kind=knock: someone knocked on the door."""
    kind = request.args.get("kind", "")
    now = time.time()
    if kind == "knock" and request.remote_addr != "127.0.0.1":
        return "ok"  # Luna's chip mistakes claps for knocks: only the Orange Pi's deep-thud check counts
    if kind == "knock" and pet_panel.enabled("knock") and now - knocked["at"] > 30:
        knocked["at"] = now
        at = datetime.now().strftime("%I:%M %p").lstrip("0")
        if pet_guard.away():
            pet_phone.push("Door", f"Someone knocked on your door at {at}.")
            pet_journal.write(f"somebody knocked on Alex's door at {at} while he was away, you told his phone")
        elif 7 <= datetime.now().hour < 23 and not pet_context.thing():
            pet_skills.add_item("news", now, "Someone's knocking at your door.")
            pet_phone.push("Door", f"Someone knocked on your door at {at}.")  # Alex: both, voice and notification
            pet_journal.write(f"somebody knocked on the door at {at}, you told Alex")
        print(f"[EVENT] knock at {at}", flush=True)
    return "ok"


@app.route('/due')
def due():
    # polled by the desk pet about once a second: its light, and whether something should ring
    if request.args.get("boot"):  # 1 = power on, 3 = restarted by upload, 4 = crash, 5-7 = got stuck, 9 = weak power
        print("[PET] restarted, reason", request.args["boot"], flush=True)
    pet_disco.heard_from_pet(request.args.get('v'), request.args.get('pos', type=int))
    answer = pet_skills.due(dim=pet_panel.enabled('night'), wake=pet_panel.enabled('wake'))
    if pet_disco.disco["on"]:  # the light's mode "d": the new firmware asks /disco_led for the beat (old firmware: plain colour)
        f = answer.split('|', 1)
        c = f[0].split(',')
        if len(c) >= 3:
            c[2] = 'd'
            answer = ','.join(c) + ('|' + f[1] if len(f) > 1 else '')
    if '|hello|' in answer:  # she starts a conversation: the pet treats it like the soft good morning, so it listens right after
        hello_said.append(answer.split('|', 2)[2])
    pet_study.bell(answer)
    rang = answer.split('|', 2)
    if rang[1] and rang[2] not in hello_said[-1:]:  # her AI also knows what rang
        pet_journal.write(f'your {rang[1]} rang and you said "{rang[2][:80]}"')
        threading.Thread(target=she_started, args=(rang[2], f"(Your {'alarm' if rang[1] in ('alarm', 'gentle') else rang[1]} went off.)"), daemon=True).start()
    if pet_panel.enabled('phone_alerts'):
        if not any(answer.endswith('|' + i) for i in hello_said[-1:]):
            pet_phone.rang(answer)
    return answer

@app.route('/chat', methods=['POST'])
def chat():
    user_message = request.json.get('message', '')
    voice = bool(request.json.get('voice'))  # spoken replies: keep them short
    if voice:
        reply, method = voice_reply(user_message)
        if method not in ("timeout", "error"):
            remember(user_message, reply)
        pet_panel.note(user_message, reply)
        if method != "more" or "what did you say" not in user_message.lower():
            pet_more.last_reply["text"] = reply
        return jsonify({'reply': reply, 'method': method})
    action = wanted_action(user_message)

    # 0. Fan speed, colours, brightness
    try:
        setting_reply = change_setting(normalize(user_message))
    except Exception as e:
        print(f"[SETTING ERROR] {e}", flush=True)
        setting_reply = "Sorry, Home Assistant didn't accept that."
    if setting_reply:
        return jsonify({'reply': setting_reply, 'method': 'setting'})

    # 1. Device control
    if action:
        user_message = normalize(user_message)
        if WHICH_LIGHT.search(user_message) and not OTHER_ROOMS.search(user_message):
            return jsonify({'reply': "Which light? Say light 1, 2, 3 or 4.", 'method': 'which_light'})
        entities = get_controllable_entities()
        match, score = (None, 0) if OTHER_ROOMS.search(user_message) else fuzzy_find_entity(user_message, entities)
        if match:
            execute_action(match["entity_id"], match["domain"], action)
            return jsonify({
                'reply': done_reply(action, match["name"]),
                'matched': match['entity_id'], 'method': 'fuzzy', 'score': score
            })

        llm_match = llm_find_entity(user_message, entities)
        if llm_match:
            execute_action(llm_match["entity_id"], llm_match["domain"], action)
            return jsonify({
                'reply': done_reply(action, llm_match["name"]),
                'matched': llm_match['entity_id'], 'method': 'llm'
            })
        return jsonify({'reply': "I can only control the lights and fan in your room.", 'method': 'no_device'})

    # 2. Small talk (instant, no LLM)
    small_talk_reply = check_small_talk(user_message)
    if small_talk_reply:
        return jsonify({'reply': small_talk_reply, 'method': 'small_talk'})

    # 3. Web search for current-info questions
    if needs_search(user_message):
        reply = answer_with_search(user_message)
        return jsonify({'reply': reply, 'method': 'search'})

    # 4. Deep chat
    try:
        response = requests.post('http://localhost:11434/api/generate', json={
            'model': MODEL,
            'prompt': user_message,
            'system': 'You are a helpful, concise voice assistant.',
            'stream': False,
            'keep_alive': -1,
            'options': {'num_predict': 500}
        }, timeout=300)
    except requests.Timeout:
        return jsonify({'reply': "Sorry, that took too long.", 'method': 'timeout'})
    reply = response.json().get('response', '')
    return jsonify({'reply': reply, 'method': 'chat'})

import logging
logging.getLogger('werkzeug').addFilter(lambda rec: not any(p in rec.getMessage() for p in ('/due', '/panel/data', '/disco_led', '/disco_on', '/laptop', '/luna/data', '/backup')))  # keep the log readable
def home_location():
    if not home_location.at:
        c = requests.get(f"{HA_URL}/api/config", headers=HEADERS, timeout=10).json()
        home_location.at = (c["latitude"], c["longitude"])
    return home_location.at
home_location.at = None

def disco_bulb(entity_id, data):
    if entity_id not in pet_disco.BULBS:
        raise ValueError(f"not a bulb: {entity_id}")
    if "color_temp_kelvin" in data:
        data = {**data, "color_temp_kelvin": max(2700, min(6500, data["color_temp_kelvin"]))}  # all LocalTuya takes
    requests.post(f"{HA_URL}/api/services/light/turn_on", headers=HEADERS, json={"entity_id": entity_id, **data}, timeout=10).raise_for_status()
pet_disco.setup(ha_state, lambda action: execute_action(ROOM_LIGHTS["4"], "switch", action), disco_bulb)
@app.route("/playing")
def playing():
    """How far into the song the pet is, as it last reported"""
    return jsonify(**pet_disco.play, disco=pet_disco.disco["on"])
def routine_switch(entity_id, action):
    if entity_id == pet_routines.STRIP or entity_id in pet_disco.BULBS:  # these LocalTuya ones have no area
        execute_action(entity_id, entity_id.split(".")[0], action)
    else:
        ha_set(action, entity_id)
pet_routines.setup(routine_switch, disco_bulb, ha_state)
pet_disco.other = routine_switch
def notify_phone(service, data):
    if service != pet_phone.PHONE:
        raise ValueError(f"not Alex's phone: {service}")
    requests.post(f"{HA_URL}/api/services/notify/{service}", headers=HEADERS, json=data, timeout=10).raise_for_status()
pet_phone.setup(notify_phone)
def dash_chat(text):
    reply, method = voice_reply(text)
    if method not in ("timeout", "error"):
        remember(text, reply)
    pet_panel.note(text, reply)
    pet_more.last_reply["text"] = reply
    return reply
pet_dash.switch = routine_switch
pet_dash.setup(dash_chat, lambda t: requests.post(f"{HA_URL}/api/template", headers=HEADERS, json={"template": t}, timeout=3).text)
pet_study.lights_on = lambda: pet_panel.enabled("study_lights")
pet_study.quiet_phone = lambda: pet_panel.enabled("focus_dnd")
def room_now():
    """What is switched on in the room, for the AI"""
    things = [*pet_routines.LIGHT.values(), pet_life.FAN, pet_routines.STRIP, pet_routines.MY_BULBS["1"], pet_routines.MY_BULBS["2"], "binary_sensor.human_presence_sensor_occupancy"]
    ask = "{{ " + " ~ ',' ~ ".join(f"states('{e}')" for e in things) + " }}"
    r = requests.post(f"{HA_URL}/api/template", headers=HEADERS, json={"template": ask}, timeout=2)
    r.raise_for_status()
    now = r.text.split(",")
    on = [str(n) for n, s in zip(pet_routines.LIGHT, now) if s == "on"]
    return (f"room lights on: {', '.join(on) or 'none'}; fan {now[4]}; bed strip {now[5]}; bulb 1 {now[6]}; bulb 2 {now[7]}; "
            f"presence sensor: {'someone in the room' if now[8] == 'on' else 'nobody seen' if now[8] == 'off' else 'offline'}")
pet_context.room = room_now
pet_stats.fill()
pet_journal.setup(ha_state=ha_state, music_info=lambda: requests.get(f"{MUSIC_URL}/info", timeout=3).text, volume=lambda: music_status()[0],
                  features=lambda: [title for name, (_, title, _) in pet_panel.FEATURES.items() if not pet_panel.enabled(name)])
import pet_power
import pet_presence
pet_presence.setup(pet_panel.enabled)
import pet_phonewatch
import pet_voiceid
import pet_laptop
import pet_assist
pet_assist.setup(pet_panel.enabled)
import pet_habits
pet_habits.setup(pet_panel.enabled, routine_switch, ha_state)
import pet_agent
import pet_followup
pet_followup.setup(pet_panel.enabled)
import pet_tests
pet_tests.setup(pet_panel.enabled)
import pet_gym
pet_gym.setup(pet_panel.enabled)
import pet_diary
pet_diary.setup(pet_panel.enabled, pet_panel.voice_model, VOICE_OPTIONS)
pet_agent.setup(pet_panel.enabled, lambda c: one_reply(c)[0], MAY_DO, pet_panel.voice_model, VOICE_OPTIONS)
pet_phonewatch.setup(ha_state, pet_panel.enabled)
pet_power.setup(lambda: pet_panel.enabled("power_back"))
pet_web.wikidata = lambda: pet_panel.enabled("wikidata")
pet_web.setup(web_search, pet_panel.voice_model, VOICE_OPTIONS)
pet_life.setup(pet_panel.enabled)
def something_playing():
    try:
        return requests.get(f"{MUSIC_URL}/info", timeout=3).text.startswith(("Playing", "Loading"))
    except requests.RequestException:
        return False
def she_started(text, why="(Alex is nearby. You start a conversation.)"):
    """She begins a conversation: her AI must know what she asked, to understand the answer"""
    global last_talk
    with talk_lock:
        if time.time() - last_talk > 3 * 3600:
            history.clear()
        history.extend([{"role": "user", "content": why}, {"role": "assistant", "content": text}])
        if len(history) > 12:
            del history[:6]
        last_talk = time.time()
def lately():
    """The last few lines, so that she doesn't ask something they just talked about"""
    if time.time() - last_talk > 3 * 3600 or not history:
        return ""
    return " You two last said: " + " / ".join(f"{'Alex' if h['role'] == 'user' else 'You'}: {h['content'][:90]}" for h in list(history)[-4:]) + "."
pet_mind.setup(recent=lately, enabled=pet_panel.enabled, ha_state=ha_state, model=pet_panel.voice_model, options=VOICE_OPTIONS,
               last_talk=lambda: pet_mind.talked["at"], said_first=she_started, busy=talk_lock.locked, playing=something_playing)
pet_sunrise.setup(lambda: pet_panel.enabled("sunrise"))
pet_home.setup(ha_state, lambda: requests.get(f"{HA_URL}/api/states", headers=HEADERS, timeout=10).json(), pet_panel.enabled)
pet_panel.warm["examples"] = EXAMPLES
pet_panel.start(PERSONA, VOICE_OPTIONS)
pet_more.setup(run=lambda command: voice_reply(command)[0], weather_now=lambda: time_or_weather("what is the weather"),
               where=home_location, is_enabled=pet_panel.enabled)
app.run(host='0.0.0.0', port=5005, threaded=True)
