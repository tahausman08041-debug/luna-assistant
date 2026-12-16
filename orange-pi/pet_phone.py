"""Find my phone: makes Alex's your phone ring through the Home Assistant app, even when it is on silent."""
import re
import threading
import time

import pet_skills

PHONE = "mobile_app_your_phone"  # only this one, the other two belong to other people
notify = None  # notify(service, data), set by setup()
state = {"ringing": 0}


def setup(notify_):
    global notify
    notify = notify_


def push(title, text):
    # only Alex's own phone, see PHONE
    """A normal notification on Alex's phone, sent in the background"""
    def send():
        try:
            notify(PHONE, {"title": title, "message": text, "data": {"channel": "Luna", "importance": "high", "ttl": 0, "priority": "high"}})
        except Exception as e:
            print(f"[PHONE ERROR] {e!r}", flush=True)
    threading.Thread(target=send, daemon=True).start()


def dnd(on):
    """Do Not Disturb on Alex's phone (the HA app needs the "Do Not Disturb access" permission once)"""
    def send():
        try:
            notify(PHONE, {"message": "command_dnd", "data": {"command": "priority_only" if on else "off"}})
            print(f"[PHONE] do not disturb {'on' if on else 'off'}", flush=True)
        except Exception as e:
            print(f"[PHONE ERROR] {e!r}", flush=True)
    threading.Thread(target=send, daemon=True).start()


def rang(answer):
    """answer = what /due tells the pet: "light|kind|text". Anything that rings there also goes to the phone."""
    _, kind, text = answer.split("|", 2)
    if kind:
        push({"timer": "Timer", "alarm": "Alarm", "gentle": "Good morning", "reminder": "Reminder", "study": "Study session", "bed": "Bedtime", "care": "Break"}.get(kind) or ("Electricity" if kind == "news" and re.search(r"\b(power|electricity|inverter|battery|grid)\b", text, re.I) else "Prayer" if kind == "news" and re.search(r"\b(fajr|dhuhr|asr|maghrib|isha|prayer|namaz)\b", text, re.I) else "Luna"), text.replace("Reminder: ", ""))


def ring(ticket):
    """Speaks on the alarm channel at full volume, up to 5 times"""
    state["rang"] = time.time()
    for _ in range(5):
        if state["ringing"] != ticket:
            return
        try:
            notify(PHONE, {"message": "TTS", "data": {"ttl": 0, "priority": "high", "media_stream": "alarm_stream_max",
                                                       "tts_text": "Hey Alex! I'm here! Your phone is over here! Come and find me!"}})
        except Exception as e:
            print(f"[PHONE ERROR] {e!r}", flush=True)
            return
        time.sleep(8)
    state["ringing"] = 0


def handle(message):
    low = message.lower()
    if state["ringing"] and re.search(r"\b(found|got) (it|my phone)\b|\bstop\b", low):
        state["ringing"] = 0
        return "Great, you found it!"
    if re.search(r"\b(i|i.ve|we) (just |finally )?(found|got) (it|my (phone|mobile))\b", low) and time.time() - state.get("rang", 0) < 900 and len(low.split()) < 9:
        state["rang"] = 0
        return "Great, glad you found it!"
    if not re.search(r"\b(my|the) (phone|mobile|cell ?phone)\b", low):
        return None
    m = re.search(r"\b(?:send|text|put|push)\b.*?\b(shopping|to-?do|to do|grocery)\b.*\blist\b", low)
    if m:
        name = "to-do" if "do" in m.group(1) else "shopping"
        with pet_skills.lock:
            items = list(pet_skills.data["lists"].get(name, []))
        if not items:
            return f"Your {name} list is empty."
        push(f"{name.title()} list", "\n".join(f"• {i}" for i in items))
        return f"Okay, I sent your {name} list to your phone."
    if not re.search(r"\b(find|where|where's|ring|lost|locate|can't find|cannot find|call)\b", low):
        return None
    state["ringing"] = time.time()
    threading.Thread(target=ring, args=(state["ringing"],), daemon=True).start()
    return "Okay, I'm making your phone shout. Say found it when you have it."
