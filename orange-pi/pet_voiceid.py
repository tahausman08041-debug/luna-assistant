"""Luna knows Alex's voice (2026-12-15). stt_server asks ~/voiceid_server.py (127.0.0.1:5011) how much each recording
sounds like Alex and sends the score with the words to /say; note() keeps it here.
"Learn my voice": only after the room code (so nobody else can teach her their voice as Alex's), then 5 sentences.
"Forget my voice", "do you know my voice?" / "who am I?". The guard: "it's me" in Alex's voice opens the room
without the code (panel switch "voice_unlock"); the code always works too."""
import re
import time

import requests

URL = "http://127.0.0.1:5011"
SURE = 0.55          # computer voices: the same voice 0.84-0.92, others under 0.17; real mic recordings score lower
SENTENCES = ("Sentence one. Tell me, what did you have for breakfast today?",
             "Two. What's your favourite subject at school, and why?",
             "Three. Describe your room to me in a few words?",
             "Four. What are you going to do this weekend?",
             "Last one. Say: Hey Luna, it's me, I'm back home?")
last = {"score": None, "id": 0, "at": 0}
heard_ids = []  # (when, recording id) of the last recordings, for learn_from_code()
learning = {"step": None, "at": 0, "code": False}


def note(score, rec_id):
    """From /say: how much the last recording sounded like Alex"""
    try:
        s = None if score in (None, "none", "") else float(score)
    except (TypeError, ValueError):
        s = None
    last.update(score=s, id=int(rec_id or 0), at=time.time())
    if last["id"]:
        heard_ids.append((last["at"], last["id"]))
        del heard_ids[:-10]


def learn_from_code(seconds=60):
    """The right code was just said: the recordings of the last minute were Alex, so his voice learns them.
    (Only these: never from normal chatting, it could be somebody else in the room.)"""
    if last["score"] is None:
        return 0  # no voice learned yet: "learn my voice" first
    now, added = time.time(), 0
    for at, n in list(heard_ids):
        if now - at < seconds:
            try:
                requests.post(f"{URL}/enroll", params={"id": n}, timeout=5)
                added += 1
            except requests.RequestException:
                break
    heard_ids.clear()
    if added:
        print(f"[VOICE] learned {added} more recordings of Alex (the code was right)", flush=True)
    return added


def is_owner(now=None):
    return last["score"] is not None and last["score"] >= SURE and (now or time.time()) - last["at"] < 20


def known():
    return last["score"] is not None


def handle(message):
    import pet_code
    import pet_guard
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    now = time.time()
    if learning["step"] is not None and now - learning["at"] > 120:
        learning.update(step=None, code=False)
    if learning["step"] is None and re.search(r"\brecogni\w*", low) and re.search(r"\b(voice|someone|somebody|person|people|sister|brother|friend)\b", low):
        return "Right now I only know your voice, Alex. I don't learn anyone else's, so everybody else needs the code."

    if learning["step"] == "code":
        learning["at"] = now
        if pet_code.right(message):
            learning.update(step=0, code=True)
            return "Thanks. Now I'll learn your voice: answer five short questions, just talk normally. " + SENTENCES[0]
        learning.update(step=None)
        return "That's not the code, so I won't learn this voice."
    if isinstance(learning["step"], int):
        if re.search(r"\b(stop|cancel|never ?mind|forget it)\b", low):
            learning.update(step=None)
            return "Okay, stopped."
        learning["at"] = now
        if not last["id"] or now - last["at"] > 20:
            return "That was a bit short, say a longer sentence. " + SENTENCES[learning["step"]]
        try:
            n = requests.post(f"{URL}/enroll", params={"id": last["id"]}, timeout=5).text
        except requests.RequestException:
            learning.update(step=None)
            return "My voice memory isn't answering, try again in a minute."
        learning["step"] += 1
        if learning["step"] >= len(SENTENCES):
            learning.update(step=None)
            return f"Done! I know your voice now ({n} recordings). When you say it's me, I'll know it's really you."
        return random_ok() + SENTENCES[learning["step"]]
    if re.search(r"\b(learn|remember|save|train on|record) my voice\b|\bvoice (training|recognition) (setup|mode)\b", low):
        if pet_guard.away():
            return "Not while the room is locked."
        if pet_code.stored():
            learning.update(step="code", at=now)
            return "Sure. First, so it's really you: what's the room code?"
        learning.update(step=0, at=now)
        return "Okay! Answer five short questions, just talk normally. " + SENTENCES[0]
    if re.search(r"\bforget my voice\b|\b(delete|clear|reset) my voice\b", low):
        if pet_guard.away():
            return "Not while the room is locked."
        try:
            requests.post(f"{URL}/forget", timeout=5)
        except requests.RequestException:
            return "My voice memory isn't answering."
        return "Done, I forgot your voice. Say learn my voice to teach me again."
    if re.search(r"\b(know|recogni[sz]e|remember) my voice\b|\bwho am i\b|\bwhose voice is this\b|\bcan you tell (it'?s|that it'?s) me\b", low):
        if last["score"] is None:
            return "I don't know your voice yet. Say learn my voice and I'll learn it."
        s = last["score"]
        return ("That's you, Alex. I'd know that voice anywhere." if s >= SURE else
                "Hmm, you don't sound like Alex to me." if s < SURE - 0.2 else "You sound a bit like Alex, but I'm not sure.") + f" ({round(s * 100)} percent match.)"
    return None


def random_ok():
    import random
    return random.choice(("Got it. ", "Nice. ", "Okay. ", "Great. "))
