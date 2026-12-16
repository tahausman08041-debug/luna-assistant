"""Changing Luna's voice: "next voice", "use Amy's voice", "voice 2", "go back to your old voice". tts_server does the speaking."""
import re
import time

import requests

import pet_skills

TTS = "http://127.0.0.1:5007/voice"
VOICES = [("lessac", "my first voice", r"first|old|original|normal|default|less?ac"), ("hfc_female", "Hannah", r"hann?ah?"),
          ("amy", "Amy", r"amy|aimee|amie|emmy"), ("jenny_dioco", "Jenny", r"jenn?(y|ie)|british"), ("kristin", "Kristin", r"[kc]h?rist[ie]?[nae]+")]
trying = {"at": 0}


def now():
    name = requests.get(TTS, timeout=5).json()["voice"]
    return next((i for i, v in enumerate(VOICES) if v[0] == name), 0)


def use(i):
    i %= len(VOICES)
    requests.post(TTS, params={"name": VOICES[i][0]}, timeout=30).raise_for_status()
    trying["at"] = time.time()
    return f"This is voice {i + 1}, {VOICES[i][1]}. Should I keep it, or try the next one?"


def handle(message):
    low = re.sub(r"^\W+|\W+$", "", pet_skills.digits(message.lower()).replace("\u2019", "'"))
    try:
        if time.time() - trying["at"] < 60 and len(low.split()) <= 7:
            if re.search(r"\b(next|another|other|no|nope|nah|different|change)\b", low) and not re.search(r"\b(song|light|playlist)\b", low):
                return use(now() + 1)
            if re.search(r"\b(keep|yes|yeah|yep|like|love|good|nice|perfect|this one|stay)\b", low):
                trying["at"] = 0
                return "Okay, I'll keep this voice."
        if not re.search(r"\b(voices?|sound like|accent)\b", low) or re.search(r"\b(note|message|the voice|recogni[sz]\w*|my voice)\b", low) or len(low.split()) > 14:
            return None
        if re.search(r"\b(which|what|how many)\b.*\bvoices?\b", low):
            return f"I have {len(VOICES)} voices: my first one, Hannah, Amy, Jenny and Kristin. This is voice {now() + 1}."
        for i, (_, _, names) in enumerate(VOICES):
            if re.search(rf"\b({names})\b(?:'s)?", low) or re.search(rf"\bvoice (?:number )?{i + 1}\b", low):
                return use(i)
        if re.search(r"\b(next|another|different|new|other|change|switch|try)\b", low):
            return use(now() + 1)
    except requests.RequestException as e:
        print(f"[VOICE ERROR] {e!r}", flush=True)
        return "Sorry, I couldn't change my voice."
    return None
