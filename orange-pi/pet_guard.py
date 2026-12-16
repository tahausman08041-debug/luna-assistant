"""Luna looks after the room while Alex is away: one switch is enough for "Alex, is that you?". If it is Alex: welcome back and a
report. If not: friendly, takes a message, and tells Alex's phone. Also "undo that" for the lights."""
import random
import re
import threading
import time
from datetime import datetime

import pet_archive
import pet_code
import pet_life
import pet_mind
import pet_phone
import pet_routines
import pet_skills
from pet_skills import data, lock, save, spoken_duration

GRACE = 2       # seconds; after "I'm leaving" Luna only switches things off, so whatever goes on is a person (pet_journal)
who = {"stage": None, "at": 0, "what": "", "tries": 0, "name": "", "command": ""}  # stage: asked / code / message / recording
wanted = {}     # what was pressed: Alex gets that as soon as the code is right
lock_ = {"until": 0, "undone": 0, "warned": 0, "rest": 0}  # after a wrong code: switches go back to how they were, commands are refused
first = {}      # how every switch was before the visitor touched it
reverting = {}  # entity -> (when, "on"/"off") that Luna put back herself
guest = {"until": 0}  # someone who knew the code
changes = []    # (when, entity, state before), for "undo that"
last = {"from": 0, "to": 0}  # the last time away, for "give me a report"

ME = re.compile(r"\b(it'?s|it is|this is|that'?s|that is|i'?m|i am|just|only|yes|yeah|yep) (just |only )?(me|ta+ha+r?|tah?a|toha|tiha|tif|daha|taher)\b|^(yes|yeah|yep|yup|of course|correct|right|me|ta+ha+)\b|\bi'?m (back|home)\b|\bi am (back|home)\b", re.I)
NOT = re.compile(r"\b(no|nope|not (me|alex|him))\b", re.I)
NAME = re.compile(r"\b(?:it'?s|it is|this is|i'?m|i am|my name is|name'?s)\s+(?:not alex[, ]+)?(?:(?:it'?s|i'?m)\s+)?((?:his|alex'?s|your) \w+|[a-z]{3,15})\b", re.I)
NO_NAME = set("not back home just here only the looking going coming sorry nobody nothing fine okay good cleaning leaving taking getting".split())


def away():
    a = data.get("away")
    return a if a and time.time() - a["at"] < 5 * 86400 else None


def now_text(at):
    return datetime.fromtimestamp(at).strftime("%I:%M %p").lstrip("0")


def say(text, why):
    """Speaks up and listens for the answer"""
    ask_lock["at"] = 0  # the next "no" is an answer to this
    pet_mind.offer.update(yes=None, at=time.time(), text=text)
    pet_mind.said_first(text, why)
    pet_skills.add_item("hello", time.time(), text)
    print(f"[GUARD] {text}", flush=True)


ask_lock = {"at": 0}  # "Should I lock the room?" was asked


def set_lock(yes):
    """Alex's answer. Without an answer the room is locked, as that is the safe choice."""
    ask_lock["at"] = 0
    with lock:
        if data.get("away"):
            data["away"].update(lock=yes, at=time.time())  # the seconds for walking out start now
            save()


def things_by_name(e):
    import pet_journal
    return pet_journal.things().get(e, "it")


def stay_on(low):
    """"... but leave light 1 and 2 on" -> the switches that stay on (or go on)"""
    text = pet_skills.digits(low)
    m = re.search(r"\b(leave|keep|switch|turn|put|with|except|but not)\b(?! (?:it|the room|my room) (?:open|unlocked)\b)(.*)", text)
    if not m or not re.search(r"\b(light|lights|switch|switches|fan|strip|bed|bulb|bulbs)\b", m.group(2) + " " + (m.group(1) if m.group(1) == "switch" else "")):
        return []
    part, light = m.group(2), pet_routines.LIGHT
    part = re.sub(r"\bbulbs? (number )?\d", "", part)
    found = [light[int(n)] for n in re.findall(r"\b([1-4])\b", part)] if re.search(r"\b(lights?|switch(es)?)\b", text) else []
    if re.search(r"\b(all|every|the) (the |my )?lights\b", part) and not found:
        found = list(light.values())
    if re.search(r"\bfan\b", part):
        found.append(pet_life.FAN)
    if re.search(r"\bstrip\b|\b(bed|under ?bed) lights?\b", part):
        found.append(pet_routines.STRIP)
    if re.search(r"\bbulb", m.group(2)):
        found.append(pet_routines.OWN_POWER)
    return list(dict.fromkeys(found))


def leaving(low):
    """"I'm leaving", also with "lock the room" or "don't lock it" in the same breath"""
    import pet_laptop
    pet_laptop.lock_now()  # Windows locks too
    no = re.search(r"\b(don'?t|do not|no need to|without) lock(ing)?\b|\b(leave|keep) (it|the room|my room) (open|unlocked)\b|\bunlocked\b", low)
    yes = not no and re.search(r"\block\b", low)
    plain = re.split(r"\s*(?:[,.]|\b(?:but|and|so|please|just|keep|lock|don'?t|do not|leave|with|switch|turn|except)\b)", low)[0].strip()
    keep = stay_on(low)
    who.update(stage=None, at=0, tries=0, name="", command="", since=0, unsure=0)  # a fresh start
    lock_.update(until=0, undone=0, rest=0)
    guest["until"] = 0
    first.clear()
    wanted.clear()
    pet_life.keep_on = keep
    for e in keep:  # these may go on although Alex is away
        reverting[e] = (time.time() + 20, "on", "because Alex wants it on while away")
    import pet_journal
    pet_journal.command.update(at=time.time(), text="I'm leaving")  # what goes off now is Luna's work
    reply = pet_life.away(plain)
    if not reply:
        pet_life.keep_on = []
        return None
    if keep:
        names = [things_by_name(e) for e in keep]
        reply = random.choice(("See you, Alex!", "Bye, Alex!", "Take care!")) + f" I'll leave {' and '.join([', '.join(names[:-1]), names[-1]] if len(names) > 1 else names)} on, and switch the rest off."
    for _ in range(30):  # the routine writes down what was on, then the answer can be added
        a = data.get("away")
        if a and time.time() - a["at"] < 8:
            break
        time.sleep(.1)
    if no or yes:
        set_lock(bool(yes))
        return reply + (" The room is locked." if yes else " I'll leave the room unlocked.")
    ask_lock["at"] = time.time()
    return reply + " Should I lock the room?"


def locked():
    return time.time() < lock_["until"] and away()


def put_back(entities):
    """The room is locked: what a visitor changed goes back"""
    def work(ticket):
        for e in entities:
            action = "turn_on" if first.get(e, "off").startswith("on") else "turn_off"
            reverting[e] = (time.time(), action[5:], "because the room is locked")
            pet_routines.attempt(pet_routines.switch, e, action)
            import pet_journal
            for _ in range(10):  # as soon as it is back, the logbook knows, so that a quick second press is noticed
                if pet_life.is_on(e) == (action == "turn_on"):
                    if pet_journal.seen.get(e, "").split(" ")[0] != action[5:]:
                        pet_journal.seen[e] = first.get(e, action[5:])
                        pet_journal.write(f"{pet_journal.things().get(e, e)} was turned {action[5:]} by you, Luna, because the room is locked")
                    break
                time.sleep(.4)
        if pet_routines.LIGHT[3] in entities:  # Tuya's own routine for switch 3 lights bulb 2 and the bed strip
            time.sleep(3)
            for e in (pet_routines.OWN_POWER, pet_routines.STRIP):
                if away() and time.time() > guest["until"] and pet_life.is_on(e):
                    pet_routines.attempt(pet_routines.switch, e, "turn_off")
    if entities:
        threading.Thread(target=work, args=(0,), daemon=True).start()


def lock_room(why):
    lock_.update(until=time.time() + 1800, warned=time.time())
    print(f"[GUARD] locked: {why}", flush=True)
    tell(f"{why} The switches go back to how they were.")
    put_back([e for e, before in first.items() if not before.startswith("offline") and pet_life.is_on(e) != before.startswith("on")])


def unlock():
    """The code was right (or it is an emergency): the switches that were pressed are carried out after all"""
    lock_.update(until=0, undone=0, rest=0)
    press = {e: s.split(" ")[0] for e, s in wanted.items() if s.split(" ")[0] in ("on", "off")}
    first.clear()
    wanted.clear()

    def work():
        for e, s in press.items():
            reverting[e] = (time.time(), s, "because the code was right")
            if pet_life.is_on(e) != (s == "on"):
                pet_routines.attempt(pet_routines.switch, e, "turn_" + s)
    if press:
        threading.Thread(target=work, daemon=True).start()


def touched(entity, name, before, new):
    """pet_journal: somebody used a switch by hand"""
    changes.append((time.time(), entity, before))
    del changes[:-30]
    a = away()
    if not a or time.time() - a["at"] < GRACE or not pet_mind.enabled("guard") or time.time() < guest["until"]:
        return
    if a.get("lock") is False:  # not locked: everything works, she only asks who it is
        if not who["stage"] and time.time() - who["at"] > 600:
            who.update(stage="asked", at=time.time(), since=time.time(), what=f"{name} {new}", tries=0, name="", command="")
            say("Hey, is that you, Alex?", f"(Alex left the room unlocked. Somebody just switched {name} {new}. You ask who it is.)")
        return
    first.setdefault(entity, before)
    wanted[entity] = new
    # no code, no light: whatever is touched goes back at once, also while she is still asking
    if time.time() < lock_["rest"]:
        return
    lock_["undone"] += 1
    if lock_["undone"] > 40:  # spare the switches: a minute of rest, then the guard goes on
        lock_.update(undone=0, rest=time.time() + 60)
        tell("Somebody keeps using your switches.")
        return
    put_back([entity])
    if locked():
        if time.time() - lock_["warned"] > 40:
            lock_["warned"] = time.time()
            say("Please leave the switches alone. Alex has been told. Do you know the code?", "(The room is locked, somebody is still using the switches.)")
            who.update(stage="code", at=time.time())
        return
    if who["stage"] and time.time() - who["at"] < 120:
        return
    who.update(stage="asked", at=time.time(), since=time.time(), what=f"{name} {new}", tries=0, name="", command="")
    say(random.choice(("Hello? Who's there? Alex, is that you?", "Oh, someone's here! Alex, is that you?", "Hey, I noticed the switch. Is that you, Alex?")),
        f"(Alex left the room earlier. Somebody just switched {name} {new} by hand. You ask who it is.)")
    threading.Thread(target=no_answer, args=(who["at"],), daemon=True).start()


def no_answer(ticket):
    """Nobody says anything: once more, then the room is locked and Alex's phone is told"""
    time.sleep(40)
    if who["stage"] != "asked" or who["at"] != ticket or not away():
        return
    who["tries"] = 1
    say("Hello? I'm looking after the room for Alex. Who is it?", "(Nobody answered. You ask once more.)")
    time.sleep(40)
    if who["stage"] == "asked" and who["tries"] == 1 and away():
        who["stage"] = None
        lock_room(f"Somebody is in your room and didn't answer me ({who['what']}, {now_text(ticket)}).")


def tell(text):
    """Into the memory, and to Alex's phone"""
    import pet_journal
    pet_journal.write("visitor while Alex was away: " + text)
    pet_phone.push("Luna, room alert", text)


def report(since=None, until=None, quiet_until=None):
    """What happened while Alex was away, worked out from the logbook, so it is always right"""
    a = away()
    since = since or (a["at"] if a else last["from"])
    until = until or (time.time() if a else last["to"] or time.time())
    if not since:
        return "I don't have anything to report. Tell me when you're leaving, and I'll keep watch."
    rows = [(at, text) for at, _, text in pet_archive.search("", ["event"], 400, (since + GRACE, until))]
    # what Alex did on coming back doesn't count
    parts = [f"You were gone for {spoken_duration(max(60, (until - since) // 60 * 60))}."]
    cut = [at for at, t in rows if "electricity of the house went out" in t]
    if cut:
        back = [at for at, t in rows if "electricity of the house came back" in t and at > cut[-1]]
        parts.append(f"The power went out at {now_text(cut[-1])}" + (f" and came back at {now_text(back[-1])}." if back else " and it's still out."))
    visitors = [t.split("away: ", 1)[1] for _, t in rows if t.startswith("visitor while Alex was away: ")]
    hands = [(at, t) for at, t in rows if "by a person" in t and at < (quiet_until or until) - 5]
    if visitors:
        was = " ".join(visitors[-3:])
        for a_, b_ in ((" is in your room and doesn't", " was in your room and didn't"), (" is in your room and didn't", " was in your room and didn't"), (" is in your room (", " was in your room ("), ("says hello", "said hello"), ("The switches go back to how they were.", "I put the switches back."), ("keeps using", "kept using")):
            was = was.replace(a_, b_)
        parts.append(was)
    elif hands:
        parts.append(f"Someone used the switches {len(hands)} time{'s' if len(hands) > 1 else ''}, the first time at {now_text(hands[0][0])}.")
    else:
        parts.append("Nobody touched your switches.")
    rang = sum(t.startswith("your ") and " rang " in t for _, t in rows)
    if rang:
        parts.append(f"{rang} reminder{'s' if rang > 1 else ''} or alarm{'s' if rang > 1 else ''} rang.")
    with lock:
        todo = [i for i in data["items"] if i["kind"] == "reminder" and 0 < i["at"] - time.time() < 43200]
    if todo:
        parts.append(f"Next you wanted to {todo[0]['text']} at {pet_skills.spoken_time(todo[0]['at'])}.")
    return " ".join(parts)


def back(hello=None):
    """Alex is back: greeting, report, and the room as it was"""
    with lock:
        a = data.pop("away", None)
        save()
    who["stage"] = None
    pressed_now = dict(wanted)
    unlock()
    if not a:
        return None
    last.update({"from": a["at"], "to": time.time()})
    text = (hello or random.choice(("Welcome back, Alex!", "Hey Alex, welcome back!", "There you are, Alex! Welcome back."))) + " " + report(a["at"], time.time(), who.get("since") if who.get("since", 0) > a["at"] else None)
    who["since"] = 0
    off = []
    for e in a.get("on", []):
        if e not in pet_routines.MY_BULBS.values() and not pressed_now.get(e, "").startswith("on") and not pet_life.is_on(e):
            off.append(e)
    if off:
        restore.update(on=off, at=time.time())
        return text + " Want your room back how it was?"
    return text


restore = {"on": [], "at": 0}


def undo():
    """Every switch that changed in the last 5 minutes goes back to how it was before"""
    first = {}
    for at, e, before in changes:
        if time.time() - at < 300:
            first.setdefault(e, before)
    if not first:
        return "Nothing changed in the last five minutes."
    changes.clear()

    def work(ticket):
        for e, before in first.items():
            pet_routines.attempt(pet_routines.switch, e, "turn_on" if before.startswith("on") else "turn_off")
        pet_routines.insist({e: "turn_on" if b.startswith("on") else "turn_off" for e, b in first.items()}, ticket, 2)
    pet_routines.start(work)
    return "Okay, putting the switches back how they were."


LEAVING = re.compile(r"(i'?m|i am|we'?re) (leaving|going|heading|off)\b|(leaving|away) (mode|routine|now)")
HELP = re.compile(r"\b(emergency|fire|ambulance|help me|i need help|i'?m hurt)\b")


def visitor(message, low):
    """Alex is away, so nobody gets anything done without the code. Safety first: in an emergency the lights are free."""
    if LEAVING.match(low):
        return None
    if HELP.search(low):
        unlock()
        guest["until"] = time.time() + 1800
        tell(f'EMERGENCY? Somebody in your room said: "{message.strip()[:120]}"')
        return "The lights are yours, use everything you need. I'm telling Alex right now. If it's an emergency, call 1122."
    fresh = time.time() - who["at"] < 240
    if (away() or {}).get("lock") is False:
        if who["stage"] == "asked" and fresh:
            if ME.search(low) and not NOT.search(low):
                return back()
            m = NAME.search(low)
            name = m.group(1).capitalize() if m and m.group(1).lower() not in NO_NAME else ""
            if name or NOT.search(low):
                who.update(stage="message", at=time.time(), name=name)
                tell(f"{name or 'Somebody else'} is in your room ({now_text(time.time())}).")
                return f"Oh, hi{' ' + name if name else ''}! Alex isn't here right now. Do you want to leave a message?"
        if ME.search(low) and not re.match(r"(yes|yeah|yep|me)$", low):
            return back()
        with lock:  # a normal command: somebody who may be here
            a = data.pop("away", None)
            save()
        last.update({"from": a["at"], "to": time.time()})
        who["stage"] = None
        return None
    if not pet_code.stored():  # no code set up: "it's me" is enough
        if ME.search(low) and not NOT.search(low):
            return back()
    import pet_voiceid
    heard = pet_voiceid.last["score"] if pet_mind.enabled("voice_unlock") and time.time() - pet_voiceid.last["at"] < 20 else None
    by_voice = heard is not None and heard >= pet_voiceid.SURE and not NOT.search(low)  # his voice is enough, whatever he says
    if by_voice:
        print(f"[GUARD] Alex's voice ({heard:.2f})", flush=True)
    elif heard is not None and heard >= 0.3 and who.get("unsure", 0) < 2 and len(pet_code.digits(low)) < 3 and not pet_code.right(message):
        who["unsure"] = who.get("unsure", 0) + 1  # short words are hard to tell: one longer sentence, then the code
        who.update(stage="code", at=time.time())  # somebody answered, so no "Hello? Who is it?" (no_answer)
        print(f"[GUARD] not sure about the voice ({heard:.2f})", flush=True)
        return "I can't quite tell from that. Say a full sentence for me, so I can check it's your voice. Or tell me the code."
    if pet_code.right(message) or by_voice:
        if pet_code.right(message) and not who["name"]:
            threading.Thread(target=pet_voiceid.learn_from_code, daemon=True).start()
        name, command = who["name"], who["command"]
        who.update(stage=None, command="")
        if name and not ME.search(low):
            unlock()
            guest["until"] = time.time() + 3600
            tell(f"{name} came in at {now_text(time.time())} with the code.")
            return f"That's right! Come in, {name}. Alex isn't here, but make yourself at home."
        hello = back()
        return (hello.replace(" Want your room back how it was?", "") + " ", command) if command else hello
    attempt = len(pet_code.digits(low)) >= 3
    if who["stage"] == "message" and fresh and attempt:
        who["at"] = time.time()
        tell(f"Somebody tried a wrong code in your room ({now_text(time.time())}).")
        return "That's not the code, so the room stays locked. Do you want to leave a message for Alex?"
    if who["stage"] == "code" and fresh:
        if attempt:
            who.update(tries=who["tries"] + 1, at=time.time())
            if who["tries"] < 3:
                return random.choice(("That's not it. Try again, what's the code?", "Nope, wrong code. What's the code?"))
        elif not re.search(r"\b(no|nope|don'?t|dont|forgot|not sure|what code|why|message|tell alex)\b", low) and who["tries"] < 3:
            who.update(tries=who["tries"] + 1, at=time.time())
            return "I need the secret code first. What is it?"
        who.update(stage="message", at=time.time())
        lock_room(f"{who['name'] or 'Somebody'} is in your room and doesn't know the code ({now_text(time.time())}).")
        return "Sorry, without the code I can't let you do anything here. Do you want to leave a message for Alex?"
    m = NAME.search(low)
    name = m.group(1) if m and m.group(1).lower() not in NO_NAME and not ME.search(low) else ""
    name = re.sub(r"^(his|your) ", "Alex's ", name).strip()
    name = name if name.startswith("Alex's") else name.capitalize()
    asked = who["stage"] == "asked" and fresh
    command = "" if asked or ME.search(low) or name or re.match(r"(yes|yeah|no|nope|hello|hi|hey)\b", low) else message
    if re.search(r"\b(un ?lock|lock|open|let me in)\b", low):
        command = who.get("command", "")  # keep what was asked before, if anything
    who.update(stage="code", at=time.time(), tries=0, name=name, command=command)
    if name:
        tell(f"{name} says hello in your room ({now_text(time.time())}).")
        return f"Hi{' ' + name if not name.startswith('Alex') else ''}! I'm Luna, I look after the room. What's the secret code?"
    if NOT.search(low) and asked:
        return "Okay, then who are you? And what's the secret code?"
    return random.choice(("Nice try! What's the secret code?", "If that's really you, what's the secret code?", "Sounds like Alex. But what's the secret code?")) if ME.search(low) else "Alex is away, so I need the secret code first. What is it?"


def handle(message):
    low = re.sub(r"^\W+|\W+$", "", message.lower().replace("’", "'"))
    low = re.sub(r"^(okay|ok|hey|hi|hello|oh|well|um+|uh+)\W+", "", low)
    low = re.sub(r"^(do you know|you know|did you know|so|listen)( that)?,? ", "", low)
    if not pet_mind.enabled("guard"):
        return None
    if time.time() - ask_lock["at"] < 40 and away():
        if re.match(r"(no|nope|nah|not|don'?t|leave it|unlocked|open|never ?mind)\b", low):
            set_lock(False)
            return "Okay, the room stays unlocked. See you!"
        if re.match(r"(yes|yeah|yep|yup|sure|please|of course|lock|do it|ok|okay)\b", low) or re.search(r"\b(lock|log) (the |my )?(room|it|everything)\b", low):
            set_lock(True)
            return "Locked. You'll need the code when you come back. See you!"
    if LEAVING.match(low):
        a = away()
        if a and a.get("lock") is not False and time.time() - a["at"] > GRACE and time.time() > guest["until"]:
            who["stage"] = None
            return "Bye! The room stays locked."  # a visitor must not be able to unlock it like this
        return leaving(low)
    if (re.fullmatch(r"(please )?lock (the |my )?(room|switches|lights)( please| now)?|lock (it|everything)( down)?", low) or re.search(r"\block (the |my )(room|switches)\b", low)) and not away():
        with lock:
            data["away"] = {"at": time.time(), "on": [], "lock": True}
            save()
        return "The room is locked. From now on I need the code."
    if time.time() - restore["at"] < 180 and restore["on"]:
        back_words = re.search(r"\b(put|turn|set|bring|get|make)\b.*\b(it|room|everything|lights?|things)\b.*\bback\b|\bback (to )?(how|the way) it (was|feels|were)\b|\b(my )?room back\b", low)
        if re.match(r"(yes|yeah|yep|sure|ok|okay|please|do it|of course)\b", low) or back_words:
            on, restore["on"] = restore["on"], []
            pet_routines.start(pet_life.come_home, on)
            return "Okay, putting it back how it was."
        if re.match(r"(no|nope|nah|not|leave|it'?s (fine|okay))\b", low):
            restore["on"] = []
            return "Okay, I'll leave it like this."
    if who["stage"] == "recording" and time.time() - who["at"] < 90:
        who["stage"] = None
        text = message.strip()
        with lock:
            data.setdefault("notes", []).append({"text": f"Message from {who['name'] or 'a visitor'}: {text}", "at": time.time()})
            save()
        tell(f"{who['name'] or 'A visitor'} left you a message: {text}")
        return "Thanks! I'll give Alex the message."
    if who["stage"] == "message" and time.time() - who["at"] < 90:
        who["at"] = time.time()
        if re.match(r"(yes|yeah|yep|sure|ok|okay|please)\b", low):
            who["stage"] = "recording"
            return "Go ahead, I'm recording."
        who["stage"] = None
        return "Alright. Please leave everything how it was. Have a nice day!"
    a = away()
    if a and time.time() - a["at"] > GRACE and time.time() > guest["until"]:
        return visitor(message, low)
    if re.fullmatch(r"(give me |tell me )?(a |the |my |your )?(full |quick |status |room )?report( please)?|what did i miss|did (anyone|anybody|someone) (come|enter|go)( in| into)?( to)?( my| the)?( room)?( while i was (gone|away|out))?|was (anyone|anybody|someone) (here|in my room)( while i was (gone|away|out))?", low):
        return report()
    if re.search(r"\b(undo (that|it)|(put|set|change|reverse|turn) (it|them|that|everything|the (lights|settings|switches)|all)( the settings)? back( (to )?(how|as|like|the way) .*)?$|reverse (that|it|the settings?)\b)", low):
        return undo()
    if re.fullmatch(r"(i'?m|i am) (gonna|going to|going for|about to)? ?(go )?(and )?(take|taking|have|having|for|to)? ?(a |the |my )?(shower|bath|walk|prayer|pray|eat|lunch|dinner|breakfast)( now)?|(i'?ll )?be right back|brb|(watch|guard|look after|keep an eye on) (my |the )?room|guard mode", low):
        with lock:
            data["away"] = {"at": time.time(), "on": [], "short": True}
            save()
        return "Okay, I'll keep an eye on the room. See you soon!"
    return None
