"""Plays real Quran recitations (Mishary Alafasy, from mp3quran.net) through the music server.

It only plays recordings. The surah has to match clearly, otherwise it asks instead of guessing.
"""
import re
from difflib import SequenceMatcher

import requests

MUSIC_URL = "http://192.168.1.201:5006"
NAMES = """Al-Fatihah|Al-Baqarah|Aal Imran|An-Nisa|Al-Ma'idah|Al-An'am|Al-A'raf|Al-Anfal|At-Taubah|Yunus|Hud|Yusuf|Ar-Ra'd|Ibrahim|Al-Hijr|An-Nahl|Al-Isra|Al-Kahf|Maryam|Ta-Ha|Al-Anbiya|Al-Hajj|Al-Mu'minun|An-Nur|Al-Furqan|Ash-Shu'ara|An-Naml|Al-Qasas|Al-Ankabut|Ar-Rum|Luqman|As-Sajdah|Al-Ahzab|Saba|Fatir|Ya-Sin|As-Saffat|Sad|Az-Zumar|Ghafir|Fussilat|Ash-Shura|Az-Zukhruf|Ad-Dukhan|Al-Jathiya|Al-Ahqaf|Muhammad|Al-Fath|Al-Hujurat|Qaf|Az-Zariyat|At-Tur|An-Najm|Al-Qamar|Ar-Rahman|Al-Waqi'ah|Al-Hadid|Al-Mujadilah|Al-Hashr|Al-Mumtahinah|As-Saff|Al-Jumu'ah|Al-Munafiqun|At-Taghabun|At-Talaq|At-Tahrim|Al-Mulk|Al-Qalam|Al-Haqqah|Al-Ma'arij|Nuh|Al-Jinn|Al-Muzzammil|Al-Muddaththir|Al-Qiyamah|Al-Insan|Al-Mursalat|An-Naba|An-Nazi'at|Abasa|At-Takwir|Al-Infitar|Al-Mutaffifin|Al-Inshiqaq|Al-Buruj|At-Tariq|Al-A'la|Al-Ghashiyah|Al-Fajr|Al-Balad|Ash-Shams|Al-Lail|Ad-Duha|Ash-Sharh|At-Tin|Al-Alaq|Al-Qadr|Al-Bayyinah|Az-Zalzalah|Al-Adiyat|Al-Qari'ah|At-Takathur|Al-Asr|Al-Humazah|Al-Fil|Quraish|Al-Ma'un|Al-Kauthar|Al-Kafirun|An-Nasr|Al-Masad|Al-Ikhlas|Al-Falaq|An-Nas""".split("|")
ALSO = {"yaseen": 36, "yasin": 36, "yasseen": 36, "yacine": 36, "fatiha": 1, "bakara": 2, "baqara": 2, "imran": 3, "ali imran": 3,
        "rehman": 55, "rahman": 55, "rahmaan": 55, "waqia": 56, "wakia": 56, "vakia": 56, "mulk": 67, "muluk": 67, "milk": 67, "kahf": 18, "kahaf": 18, "cahf": 18,
        "juma": 62, "jumma": 62, "sajda": 32, "bani israel": 17, "tauba": 9, "tawbah": 9, "room": 30, "noor": 24, "muzammil": 73,
        "mudassir": 74, "dahr": 76, "naziat": 79, "zilzal": 99, "kausar": 108, "kawthar": 108, "kafiroon": 109, "lahab": 111,
        "layl": 92, "inshirah": 94, "alam nashrah": 94, "asar": 103, "momin": 40, "alex": 20, "naas": 114, "nas": 114, "falak": 113}


def plain(text):
    text = re.sub(r"[^a-z ]", "", text.lower().replace("-", " "))
    words = text.split()
    if len(words) > 1 and re.fullmatch(r"a[ltnrszd]h?|ash|adh|ath", words[0]):
        words = words[1:]
    return "".join(words)


KNOWN = {plain(n): i for i, n in enumerate(NAMES, 1)}
KNOWN.update({plain(k): v for k, v in ALSO.items()})


def find(name):
    """The surah's number, or None unless one clearly fits best"""
    m = re.search(r"\b(\d{1,3})\b", name)
    if m:
        return int(m.group(1)) if 1 <= int(m.group(1)) <= 114 else None
    key = plain(name)
    if key in KNOWN:
        return KNOWN[key]
    best = {}
    for k, n in KNOWN.items():
        best[n] = max(best.get(n, 0), SequenceMatcher(None, key, k).ratio())
    (first, a), (_, b) = sorted(best.items(), key=lambda x: -x[1])[:2]
    return first if a >= 0.8 and a - b >= 0.08 else None


def handle(message):
    low = message.lower()
    if re.search(r"\b(stop|turn off|s?turn off?|switch off|shut off|pause|end|cancel)\b.*\b(surahs?|surat|sura|soorah|quran|qur'?an|koran|recitation|ayat\w*|tilawat)\b", low):
        requests.post(f"{MUSIC_URL}/stop", timeout=4).raise_for_status()
        return "Okay, stopped the surah."
    kursi = re.search(r"\ba+yat\w*[\s-]*(?:(?:ul|al|el)[\s-]*)?[kcq]h?o?ur+s[iy]\w*|\ba+yatul\w*", low)
    surah = re.search(r"\b(?:surah|surat|sura|soorah|surrah|soora)\b[\s,.:]*(.*)", low)
    if not kursi and not surah:
        words = re.findall(r"[a-z']+", low)
        if 0 < len(words) <= 4 and (words[0] in ALSO or (len(words) > 1 and words[0] in ("play", "recite") and words[1] in ALSO)):
            surah = re.search(r"(.*)", " ".join(w for w in words if w in ALSO))
        else:
            return None
    if not re.search(r"\b(play|put on|recite|start|read|listen)\b", low) and not (surah and (re.match(r"\W*(surah|surat|sura|soorah)", low) or re.match(r"\W*[a-z']+", low).group(0).strip() in ALSO)):
        return None
    if kursi:
        number = "kursi"
    else:
        name = re.sub(r"\b(please|for me|now|by .*)\b", "", surah.group(1)).strip(" .,!?")
        if not name:
            return "Which surah would you like?"
        number = find(name)
        if not number:
            return "I'm not sure which surah you mean. Can you say the name again, or its number?"
    r = requests.post(f"{MUSIC_URL}/recite", params={"n": number}, timeout=6)
    r.raise_for_status()
    return f"Okay, playing {'Ayat al-Kursi' if number == 'kursi' else 'Surah ' + NAMES[number - 1]}."
