"""The desk pet's control panel: http://192.168.1.202:5005/panel

Every optional feature is listed in FEATURES with an on/off switch, stored with the other
skill data. enabled("name") tells the rest of the code whether a feature is on.
"""
import os
import subprocess
import threading
import time
from datetime import datetime

import requests
from flask import Blueprint, jsonify, request

import pet_disco
import pet_skills

FEATURES = {  # name: (on at first, title, what it does)
    "wake": (False, "Hey Luna (no button)", "Say \"Hey Luna\" instead of holding BOOT. The mic then listens all the time, "
                                              "only inside your home network, and nothing is saved. Doesn't work while something is playing."),
    "skills": (True, "Timers, alarms, lists, maths, news", "The Google Assistant style extras."),
    "more": (True, "Facts, dictionary, currency, prayer times, later commands", "Quick answers without the AI, and things like \"turn off the fan in 30 minutes\"."),
    "hanafi_asr": (True, "Hanafi time for Asr", "Switch off for the earlier (Shafi'i, Maliki, Hanbali) Asr time."),
    "prayer_reminders": (False, "Prayer reminders", "Chimes and says it's time for each of the five prayers."),
    "routines": (True, "Good night, cozy and bright mode", "\"Good night\": song and lights off, bed strip on. \"Cozy mode\": switch 4 on, warm lights and bed strip. \"Bright mode\": switch 4 on, cool lights, strip off."),
    "power_back": (True, "Room back after a power cut", "When the electricity returns, things come back how they were before the cut (bulb 2 switches itself on, for example). While you are away: off, except what you asked to leave on."),
    "presence_guard": (True, "Sensor sees a visitor", "While you are away the presence sensor is enough: somebody walks in and she asks \"Alex, is that you?\" at once (locked room: your phone is told too; at night only the phone)."),
    "auto_off": (True, "Lights off in an empty room", "Nobody seen for 10 minutes (7 AM to 11 PM, not while studying or after good night): the lights go off. Somebody comes back within 2 hours: they come on again."),
    "guard": (True, "Look after my room", "After \"I'm leaving\" one switch is enough for \"Alex, is that you?\". You get a welcome and a report; anyone else can leave a message, and your phone is told. \"Give me a report\", \"undo that\"."),
    "initiative": (True, "Luna starts talking by herself", "When you're around: welcome back, no alarm set, streaks, a study session or just a question. At most 5 times a day, an hour apart, 8 AM to 9:30 PM, never over a song, the Quran or a study session. Say \"don't talk to me today\" to stop it."),
    "journal": (True, "Logbook for her AI", "Her AI knows everything that happens: lights and fan (also by hand), songs, alarms, every command. \"Who turned off the light?\", \"what happened while I was away?\""),
    "learn": (True, "Learn about me", "Remembers things you say while chatting, like \"I like robots\" or \"my favourite subject is physics\". Stays on the Orange Pi. Ask \"what do you remember?\", and \"forget ...\" removes one."),
    "hands": (True, "Her AI may use the script", "Hints are enough: \"it is so dark in here\" turns on a light, \"the pizza needs 12 minutes\" sets a timer. It never deletes, cancels or unlocks anything."),
    "ai_talk": (True, "Her own AI for chatting", "Feelings, opinions and chatting go to her AI on the Orange Pi (about 7 seconds). Off: quick ready-made answers."),
    "wikidata": (True, "Exact facts from Wikidata", "Live ages, populations, heights and who leads a country. Her AI gets the fact and says it in her own words."),
    "drills": (True, "Maths drills", "\"Maths drill\" or \"hard maths drill\": 5 quick questions, you answer out loud."),
    "remember": (True, "Remember things", "\"Remember my charger is in the blue bag\", later \"where's my charger?\". \"Forget my charger\" removes it."),
    "notes": (True, "Voice notes", "\"Take a note\": it is saved and sent to your phone. \"Read my notes\", \"delete my last note\"."),
    "repeat": (True, "Repeating alarms", "\"Wake me up at 6 15 every day\", or \"Monday to Friday\". \"Cancel my repeating alarm\" stops it."),
    "away": (True, "I'm leaving and I'm home", "\"I'm leaving\": song, lights, strip and fan off. \"I'm home\": back how it was."),
    "streaks": (True, "Habit streaks", "\"I read today\" counts the days in a row. \"What are my streaks?\""),
    "bedtime": (True, "Bedtime reminder", "Tells you half an hour before you should be in bed for 8 hours of sleep before your morning alarm."),
    "books": (True, "Class 10 books (BISE your city)", "Answers from your own books with the page, says if a topic is cut from the 2027 exam, and \"quiz me on physics chapter 10\"."),
    "quran": (True, "Quran recitation", "\"Play Surah Yaseen\" or \"play Ayatul Kursi\". Real recordings by Mishary Alafasy."),
    "phone": (True, "Find my phone", "\"Where's my phone?\" makes your your phone talk loudly, even on silent. Say \"found it\" to stop."),
    "web": (True, "Look things up online", "Fact questions, and anything the AI isn't sure about, are looked up on the web."),
    "sunrise": (True, "Wake-up alarm", "\"Wake up alarm for 7\": your bulbs slowly get brighter like a sunrise for 30 minutes, birds sing louder and louder in the last 10, and the loud alarm only comes if you don't say anything. A \"regular alarm\" just rings. Try \"test the wake up alarm for 5 minutes\"."),
    "phone_alerts": (True, "Timers and reminders on my phone", "When a timer, alarm, reminder or study break rings, your phone gets a notification too. \"Send my shopping list to my phone\" always works."),
    "extra": (True, "Nature sounds, white noise, games, Islamic date", "\"play rain sounds for 30 minutes\", \"tell me a riddle\", \"rock paper scissors\", \"what's the Islamic date\"."),
    "disco": (True, "Disco mode", "\"Disco mode\" while a song plays: turns on light 4 and changes the smart bulbs with the song. \"Stop disco\" puts them back."),
    "study": (True, "Study sessions", "\"Study session\": a Pomodoro with 4 rounds of 25 minutes and 5 minute breaks. Or \"study for 2 hours\"."),
    "study_lights": (True, "Study lights", "Bright white while you study, warm in the breaks, then back to how they were."),
    "home": (True, "Electricity questions", "Is the power out, battery, solar, fridges. It only looks, it never switches them."),
    "weekly_report": (True, "Weekly study report", "Sunday 8 PM: how much you studied that week, your best day, and how it compares to last week. Also on your phone."),
    "prayer_study": (True, "Prayer reminders + study pause", "10 minutes before Dhuhr, Asr, Maghrib and Isha a reminder (when you're in the room). At prayer time a study session pauses 15 minutes; say I'm back to carry on."),
    "care": (True, "Eyes and water breaks", "While studying: look away for 20 seconds every 20 minutes of focus, and a water reminder every hour."),
    "laptop_voice": (True, "Laptop by voice", "Open YouTube / Classroom / Gmail / WhatsApp / Google / Maps on your laptop, mute or unmute it, lock it, its battery."),
    "laptop_bedtime": (True, "Laptop bedtime", "At bedtime (8 hours before your alarm, else 11:30 PM) a warning, 15 minutes later the laptop locks, again if used, until 4 AM. Five more minutes, or I need my laptop tonight."),
    "ha_push": (True, "Alerts through the Home Assistant app", "Off = Luna's alerts only come through the Luna app (home WiFi only). On = also through Home Assistant, which works anywhere."),
    "gym": (True, "Gym log", "\"I did chest today\", \"log bench press 40 kg 3 sets of 10\", \"I weigh 62 kg\", \"what should I train today\", \"when did I last train legs\"."),
    "diary": (True, "Daily diary", "Every night at 11:30 a short summary of your day. \"What did I do yesterday / last Tuesday?\", \"read my diary\"."),
    "tests": (True, "Test schedule", "Your school tests: what's tomorrow, when is physics, pre-boards; a reminder the evening before and she asks how it went."),
    "knock": (True, "Knock alerts", "Luna's mic notices knocking on your door: she tells you, or your phone when you're away."),
    "followups": (True, "Follow-ups", "You mention a test or appointment, she asks how it went afterwards."),
    "agent": (True, "Agent mode (plans)", "One request becomes a timed plan: \"get my room ready for studying at 8 and remind me 30 minutes before\". \"What's the plan\", \"cancel the plan\"."),
    "habits": (True, "Learns your habits", "Notices what you switch at the same time on 4+ days and offers to do it for you. Automations only run while you're home."),
    "day_light": (True, "Lights follow the day", "Bulbs that are on and white get cooler in the morning and warmer in the evening, unless somebody set them in the last 2 hours."),
    "guest": (True, "Guest mode", "Say guest mode: your personal things stay private and she doesn't start conversations, for 6 hours or until guest mode off."),
    "voice_id": (True, "Knows your voice", "Say \"learn my voice\" (after the room code) and answer 5 questions. \"Do you know my voice?\", \"forget my voice\". Runs on the Orange Pi only, keeps numbers, not recordings."),
    "voice_unlock": (True, "Your voice opens the room", "While the room is locked, \"it's me\" in your own voice works like the code. The code always works too."),
    "phone_watch": (True, "Knows your phone", "Tells you when your phone is at 15 percent, and \"how much battery does my phone have?\". (It does not lock the room when the phone leaves: your mum sometimes takes it.)"),
    "focus_dnd": (True, "Phone quiet while studying", "A study session or focus mode puts your phone on Do Not Disturb (priority only) and switches it back at the end."),
    "power_alerts": (True, "Power cut alerts", "Says when the electricity goes or comes back (and how long it was out), and when the inverter battery reaches 50 and 30 percent, with how long it should last. 8 AM to 10 PM."),
    "memory": (True, "Remember the conversation", "Understands follow-up questions. Forgets after 3 hours."),
    "night": (True, "Dim light at night", "Much dimmer light from 11 PM to 7 AM."),
}

# AI models for open questions, with the average time to a full answer in the test on 2026-12-13
MODELS = {"llama3.2:3b-instruct-q4_0": "llama3.2 3B, built for this chip: reads a third faster (36 of 40 in the test)", "llama3.2:3b": "llama3.2 3B, the normal one (37 of 40)", "qwen2.5:7b-instruct": "qwen2.5 7B: the old one, slowest"}


def voice_model():
    m = pet_skills.data.get("model")
    return m if m in MODELS else "llama3.2:3b-instruct-q4_0"


warm = {"persona": "", "options": {}}


def warm_up():
    """Gets the chosen model into memory with the personality already read, so the first question isn't slow"""
    try:
        requests.post("http://127.0.0.1:11434/api/chat", timeout=900, json={
            "model": voice_model(), "stream": False, "keep_alive": -1, "options": {**warm["options"], "num_predict": 1},
            "messages": [{"role": "system", "content": warm["persona"]}] + warm.get("examples", []) + [{"role": "user", "content": "Hi"}]})
    except requests.RequestException as e:
        print(f"[WARM UP ERROR] {e}", flush=True)


panel = Blueprint("panel", __name__)
talks = []  # the last few things said: {"time", "heard", "reply"}


def enabled(name):
    return pet_skills.data.setdefault("features", {}).get(name, FEATURES[name][0])


def note(heard, reply):
    talks.append({"time": datetime.now().strftime("%H:%M"), "heard": heard, "reply": reply})
    del talks[:-30]


# ---- The wake word listener only runs while it is switched on ----
def keep_wake_server():
    process = None
    while True:
        running = process is not None and process.poll() is None
        if enabled("wake") and not running:
            home = os.path.expanduser("~")
            process = subprocess.Popen([home + "/wakeenv/bin/python", home + "/wake_server.py"])
        elif not enabled("wake") and running:
            process.terminate()
            process.wait()
            process = None
        time.sleep(3)


def keep_voice_server():
    """~/voiceid_server.py (Alex's voice) runs while "voice_id" is switched on"""
    process = None
    while True:
        running = process is not None and process.poll() is None
        if enabled("voice_id") and not running:
            home = os.path.expanduser("~")
            process = subprocess.Popen([home + "/wakeenv/bin/python", home + "/voiceid_server.py"])
        elif not enabled("voice_id") and running:
            process.terminate()
            process.wait()
            process = None
        time.sleep(3)


def start(persona, options):
    warm.update(persona=persona, options=options)
    threading.Thread(target=keep_wake_server, daemon=True).start()
    threading.Thread(target=keep_voice_server, daemon=True).start()
    threading.Thread(target=warm_up, daemon=True).start()


# ---- Page ----
@panel.route("/panel/data")
def panel_data():
    now = time.time()
    with pet_skills.lock:
        items = [{"id": f"{i['kind']}|{i['at']}", "kind": i["kind"], "text": i["text"], "when": pet_skills.spoken_time(i["at"])}
                 for i in pet_skills.data["items"] if i["at"] > now]
        lists = {k: list(v) for k, v in pet_skills.data["lists"].items()}
    features = [{"name": n, "title": t, "about": a, "on": enabled(n)} for n, (_, t, a) in FEATURES.items()]
    return jsonify(lead=pet_disco.lead(), model=voice_model(), models=MODELS, features=features, items=items, lists=lists, talks=talks[::-1])


@panel.route("/panel/feature", methods=["POST"])
def panel_feature():
    body = request.get_json(force=True)
    if body.get("name") not in FEATURES:
        return jsonify(error="unknown feature"), 400
    with pet_skills.lock:
        pet_skills.data.setdefault("features", {})[body["name"]] = bool(body.get("on"))
        pet_skills.save()
    return jsonify(ok=True)


@panel.route("/panel/model", methods=["POST"])
def panel_model():
    name = request.get_json(force=True).get("model")
    if name not in MODELS:
        return jsonify(error="unknown model"), 400
    with pet_skills.lock:
        pet_skills.data["model"] = name
        pet_skills.save()
    threading.Thread(target=warm_up, daemon=True).start()
    return jsonify(ok=True)


@panel.route("/panel/disco", methods=["POST"])
def panel_disco():
    """The lights were this many seconds late (or early, if negative)"""
    by = float(request.get_json(force=True).get("late", 0))
    return jsonify(lead=pet_disco.shift(max(-0.5, min(0.5, by))))


@panel.route("/panel/disco_mode", methods=["GET", "POST"])
def panel_disco_mode():
    """For the button on the song page. POST {"on": true, "colors": "ocean" or ""}"""
    reply = ""
    if request.method == "POST":
        if not enabled("disco"):
            return jsonify(on=False, colors="", reply="Disco mode is switched off in the panel.")
        body = request.get_json(silent=True) or {}
        colors = body.get("colors") if body.get("colors") in pet_disco.PALETTES else ""
        reply = pet_disco.handle(f"{colors} disco mode" if body.get("on") else "stop disco mode")
    return jsonify(on=pet_disco.disco["on"], colors=pet_disco.disco["palette"] or "", reply=reply, choices=list(pet_disco.PALETTES))


@panel.route("/panel/cancel", methods=["POST"])
def panel_cancel():
    wanted = request.get_json(force=True).get("id")
    with pet_skills.lock:
        pet_skills.data["items"] = [i for i in pet_skills.data["items"] if f"{i['kind']}|{i['at']}" != wanted]
        pet_skills.save()
    return jsonify(ok=True)


@panel.route("/panel")
def panel_page():
    return PAGE


PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Desk Pet</title><style>
:root{--bg:#f4f5f2;--card:#fff;--ink:#1d2321;--soft:#66706b;--line:#dfe3de;--on:#0b7f76}
@media(prefers-color-scheme:dark){:root{--bg:#121615;--card:#1b211f;--ink:#e8edea;--soft:#95a19b;--line:#2c3431;--on:#37b8ac}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:24px 16px 60px}h1{font-size:26px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}
.sub{color:var(--soft);margin:0}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
.row{display:flex;gap:14px;align-items:center;justify-content:space-between;padding:12px 14px;border-top:1px solid var(--line)}.row:first-child{border-top:0}
.row div{min-width:0;overflow-wrap:anywhere}small{color:var(--soft);display:block}
input[type=checkbox]{appearance:none;flex:none;width:46px;height:28px;border-radius:14px;background:var(--line);position:relative;cursor:pointer;margin:0}
input[type=checkbox]::after{content:"";position:absolute;width:22px;height:22px;left:3px;top:3px;border-radius:50%;background:#fff;transition:left .15s}
input[type=checkbox]:checked{background:var(--on)}input[type=checkbox]:checked::after{left:21px}
:focus-visible{outline:3px solid var(--on);outline-offset:2px}
select{width:100%;margin-bottom:6px}button,select{font:inherit;padding:10px 16px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);cursor:pointer}
form{display:flex;gap:8px}form input{flex:1;min-width:0;font:inherit;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink)}
</style></head><body><main>
<h1>Desk Pet</h1><p class="sub" id="state">Loading...</p>
<h2>Type to it</h2><form id="say"><input id="text" aria-label="Message" placeholder="turn on light 2" autocomplete="off"><button>Send</button></form><p class="sub" id="answer" role="status"></p>
<h2>Features</h2><div class="card" id="features"></div>
<h2>Disco timing</h2><div style="display:flex;gap:8px"><button id="late" style="flex:1">Lights are late</button><button id="early" style="flex:1">Lights are early</button></div><p class="sub" id="lead" role="status">Tap while disco mode is on until the colours match the singing.</p>
<h2>AI model</h2><select id="model" aria-label="AI model"></select><p class="sub">After a change it needs a few minutes to load.</p>
<h2>Timers, alarms and reminders</h2><div class="card" id="items"></div>
<h2>Lists</h2><div class="card" id="lists"></div>
<h2>Recent talks</h2><div class="card" id="talks"></div>
<h2>Acapellas</h2><p class="sub"><a style="color:var(--on)" href="http://192.168.1.201:5006">Open the player</a></p>
</main><script>
const $=id=>document.getElementById(id);
const post=(u,b)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});
function row(title,small,extra){const r=document.createElement('div');r.className='row';const d=document.createElement('div');d.textContent=title;
 if(small){const s=document.createElement('small');s.textContent=small;d.append(s)}r.append(d);if(extra)r.append(extra);return r}
function fill(id,rows,empty){$(id).replaceChildren(...(rows.length?rows:[row(empty)]))}
let shown='';
async function load(){try{const t=await(await fetch('/panel/data')).text();$('state').textContent='Connected';if(t===shown)return;shown=t;const d=JSON.parse(t);
 fill('features',d.features.map(f=>{const c=document.createElement('input');c.type='checkbox';c.checked=f.on;c.setAttribute('aria-label',f.title);
  c.onchange=async()=>{await post('/panel/feature',{name:f.name,on:c.checked});load()};return row(f.title,f.about,c)}),'');
 $('model').replaceChildren(...Object.entries(d.models).map(([k,v])=>new Option(v,k,false,k===d.model)));
 fill('items',d.items.map(i=>{const b=document.createElement('button');b.textContent='Cancel';b.onclick=async()=>{await post('/panel/cancel',{id:i.id});load()};
  return row((i.text||i.kind),i.kind+', '+i.when,b)}),'Nothing set');
 fill('lists',Object.entries(d.lists).filter(([,v])=>v.length).map(([k,v])=>row(v.join(', '),k+' list')),'Nothing on your lists');
 fill('talks',d.talks.map(t=>row(t.heard,t.time+'  '+t.reply)),'Nothing yet');
}catch(e){$('state').textContent="Can't reach the Orange Pi"}}
$('say').onsubmit=async e=>{e.preventDefault();const t=$('text').value.trim();if(!t)return;$('answer').textContent='Thinking...';$('text').value='';
 try{$('answer').textContent=(await(await post('/chat',{message:t,voice:true})).json()).reply}catch(e){$('answer').textContent="It didn't answer"}load()};
for(const[id,s]of[['late',.1],['early',-.1]])$(id).onclick=async()=>{const d=await(await post('/panel/disco',{late:s})).json();$('lead').textContent='Colours are sent '+d.lead.toFixed(1)+' seconds ahead. Wait a few changes, then tap again if needed.'};
$('model').onchange=async e=>{await post('/panel/model',{model:e.target.value});load()};
load();setInterval(load,4000);
</script></body></html>"""
