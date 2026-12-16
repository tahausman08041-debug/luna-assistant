"""Nature sounds, the Islamic date and small games. No AI."""
import random
import re
import time
from datetime import datetime

import requests

import pet_skills

MUSIC_URL = "http://192.168.1.201:5006"


NATURE = {"rain": r"rain(fall|ing|drops)?|thunder ?storm", "ocean": r"ocean|sea|waves?|beach", "wind": r"winds?", "stream": r"river|stream|water ?fall|running water",
          "fire": r"(camp ?)?fire ?(place)?", "birds": r"birds?|birdsong", "crickets": r"crickets?|night", "brown": r"brown noise", "white": r"white noise|fan noise|static"}
NAMES = {"ocean": "ocean waves", "fire": "a campfire", "crickets": "night crickets", "white": "white noise", "brown": "brown noise", "rain": "rain", "wind": "wind", "stream": "a stream", "birds": "birds"}


def nature(message, low):
    if re.search(r"\b(stop|turn off|switch off|shut off|pause|end)\b.*\b(sounds?|noise|rain|ocean|waves|wind|stream|campfire|fireplace|crickets|birds)\b", low):
        requests.post(f"{MUSIC_URL}/stop", timeout=4).raise_for_status()
        return "Okay, stopped the sounds."
    if not re.search(r"\b(play|put on|start|turn on)\b", low) or not re.search(r"\b(sounds?|noise|waves|rain|ocean|campfire|fireplace|crickets|birds)\b", low):
        return None
    if re.search(r"\b(song|acapella|by|surah)\b", low):
        return None
    kind = next((k for k, p in NATURE.items() if re.search(rf"\b({p})\b", low)), None)
    if not kind:
        return "I have rain, ocean waves, a stream, wind, a campfire, birds, night crickets, white noise and brown noise." if re.search(r"\b(nature|relaxing|sleep|calm\w*) (sounds?|noise)\b", low) else None
    seconds, _ = pet_skills.duration(pet_skills.digits(message))
    minutes = max(1, min(60, round(seconds / 60))) if seconds else 60
    requests.post(f"{MUSIC_URL}/nature", params={"kind": kind, "minutes": minutes}, timeout=6).raise_for_status()
    name = NAMES[kind]
    return f"Okay, {name} for {minutes} minute{'s' if minutes > 1 else ''}." if seconds else f"Okay, {name}. They stop by themselves after an hour."


def islamic_date(low):
    if not re.search(r"\b(islamic|hijri|arabic) (date|month|day|calendar|year)\b", low):
        return None
    r = requests.get(f"https://api.aladhan.com/v1/gToH/{datetime.now():%d-%m-%Y}", timeout=8)
    r.raise_for_status()
    h = r.json()["data"]["hijri"]
    month = h["month"]["en"].replace("ā", "a").replace("ī", "i").replace("ū", "u").replace("ḥ", "h").replace("ʿ", "").replace("ʾ", "")
    return f"It's about {int(h['day'])} {month}, {h['year']}. In Pakistan it can be a day off, because of the moon sighting."


RIDDLES = [r.split("=") for r in """What has keys but can't open locks?=A piano, or a keyboard
What gets wetter the more it dries?=A towel
What has hands but can't clap?=A clock
What has to be broken before you can use it?=An egg
What goes up but never comes down?=Your age
What has one eye but can't see?=A needle
The more you take, the more you leave behind. What are they?=Footsteps
What can travel around the world while staying in a corner?=A stamp
What has a neck but no head?=A bottle
What is full of holes but still holds water?=A sponge
What can you catch but not throw?=A cold
What has many teeth but can't bite?=A comb
What begins with T, ends with T, and has T in it?=A teapot
What gets bigger the more you take away from it?=A hole
What runs but never walks?=Water
I'm tall when I'm young and short when I'm old. What am I?=A candle
What can fill a room but takes up no space?=Light
What word is spelled wrong in every dictionary?=The word wrong
What has a head and a tail but no body?=A coin
What kind of room has no doors or windows?=A mushroom
What building has the most stories?=A library
What gets sharper the more you use it?=Your brain
What can you keep after giving it to someone?=Your word
What has legs but doesn't walk?=A table
What has words but never speaks?=A book
What is always in front of you but can't be seen?=The future
What belongs to you but others use it more?=Your name
What can you break without touching it?=A promise
What goes through cities and fields but never moves?=A road
What has thirteen hearts but no other organs?=A deck of cards
What invention lets you look right through a wall?=A window
What tastes better than it smells?=Your tongue
What has a thumb and four fingers but isn't alive?=A glove
What comes once in a minute, twice in a moment, but never in a thousand years?=The letter M
I speak without a mouth and hear without ears. What am I?=An echo
The more there is of me, the less you see. What am I?=Darkness
I have cities but no houses, and water but no fish. What am I?=A map
I follow you all day but disappear in the dark. What am I?=Your shadow
What flies without wings?=Time
What can be cracked, made, told and played?=A joke
What has a bark but no bite?=A tree
What month has twenty eight days?=All of them
What question can you never answer yes to?=Are you asleep yet""".split("\n")]
RATHER = """Would you rather be able to fly, or be invisible?
Would you rather never use your phone again, or never play video games again?
Would you rather know every language, or be able to talk to animals?
Would you rather live in space, or under the ocean?
Would you rather finish school today, or have unlimited holidays?
Would you rather have a robot that does your homework, or one that cleans your room?
Would you rather go to the past, or to the future?
Would you rather always be ten minutes late, or twenty minutes early?
Would you rather have super strength, or super speed?
Would you rather eat only biryani forever, or only pizza forever?
Would you rather read minds, or see the future?
Would you rather have a flying car, or a teleporter that works once a day?
Would you rather lose the internet for a month, or your bed for a month?
Would you rather be the smartest person in the room, or the funniest?
Would you rather fight one giant duck, or a hundred tiny horses?
Would you rather always have slow WiFi, or always have a low battery?
Would you rather build robots, or build games?
Would you rather have summer all year, or winter all year?
Would you rather explore Mars, or the bottom of the sea?
Would you rather have a pause button, or a rewind button for your life?
Would you rather never do homework again, or never do dishes again?
Would you rather be famous, or be rich and unknown?
Would you rather have a pet dragon, or be a dragon?
Would you rather know all of maths, or all of history?
Would you rather sleep ten hours every day, or never need sleep?""".split("\n")
left = {"riddles": [], "rather": []}
game = {"answer": None, "at": 0, "rps": 0, "score": [0, 0]}


def one(kind, all_of_them):
    if not left[kind]:
        left[kind] = random.sample(all_of_them, len(all_of_them))
    return left[kind].pop()


def games(low):
    if re.search(r"\briddles?\b", low) and not re.match(r"\W*(what is|what's|define)\b", low):
        question, game["answer"] = one("riddles", RIDDLES)
        game["at"] = time.time()
        return question
    if game["answer"] and time.time() - game["at"] < 180:
        key = [w for w in re.findall(r"[a-z]+", game["answer"].lower()) if w not in ("a", "an", "the", "or", "your", "word")]
        if any(re.search(rf"\b{w}s?\b", low) for w in key) and len(low.split()) <= 8:
            game["answer"] = None
            return "Yes! You got it. Want another riddle?"
        if re.search(r"\b(give up|i don'?t know|no idea|tell me|answer|what is it)\b", low):
            answer, game["answer"] = game["answer"], None
            return f"{answer}!"
        if re.match(r"\W*(is it|a|an|the|maybe|i think)\b", low) and len(low.split()) <= 6:
            return "Nope! Try again, or say I give up."
    if re.search(r"\bwould you rather\b", low):
        return one("rather", RATHER)
    start = re.search(r"\brock[, ]+paper\b", low)
    move = re.fullmatch(r"\W*(?:i (?:choose|pick|say) |my )?(rock|paper|scissors?|caesars?)\W*", low)
    if start:
        game.update(rps=time.time(), score=[0, 0])
        return "Okay! Say rock, paper or scissors."
    if not move and time.time() - game["rps"] < 120:  # "Scissors. Scissors.", "Um, rock!"
        said = set(re.findall(r"\b(rock|paper|scissor|caesar)s?\b", low))
        if len(said) == 1 and len(low.split()) <= 5:
            move = re.search(r"\b(rock|paper|scissors?|caesars?)\b", low)
    if move and time.time() - game["rps"] < 120:
        game["rps"] = time.time()
        you = {"r": 0, "p": 1}.get(move.group(1)[0], 2)
        me, names = random.randrange(3), ("rock", "paper", "scissors")
        if you == me:
            return f"{names[me].title()}! A draw. Again!"
        won = (you - me) % 3 == 1
        game["score"][0 if won else 1] += 1
        return f"{names[me].title()}! {'You win' if won else 'I win'}. It's {game['score'][0]} to you, {game['score'][1]} to me. Again!"
    return None


def handle(message):
    low = message.lower()
    return games(low) or nature(message, low) or islamic_date(low)
