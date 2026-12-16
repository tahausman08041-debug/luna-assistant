"""Quizzes from Alex's class 10 books, made and marked by Luna's own AI.

The AI gets one piece of the book and writes a question and its short answer; afterwards it marks what Alex
said. Both are checked against the book here, because a small AI makes mistakes. Questions he got wrong come
back first in a later quiz (~/.pet_quiz.json). Nothing is written in advance.
"""
import json
import os
import random
import re
import threading
import time
from difflib import SequenceMatcher

import requests

import pet_books as books
import pet_skills

FILE = os.path.expanduser("~/.pet_quiz.json")
AI_URL = "http://127.0.0.1:11434/api/chat"
model, options = (lambda: "llama3.2:3b"), {"num_thread": 2, "num_ctx": 2048}
lock = threading.RLock()
quiz = {}              # the running quiz, empty when there is none
asked_subject = {"at": 0, "count": 5}
worker = {"stop": None, "thread": None}
try:
    with open(FILE) as f:
        history = json.load(f)
except (OSError, ValueError):
    history = {}


def setup(model_, options_):
    global model
    model = model_
    options.update(options_)


def save():
    tmp = FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(history, f)
    os.replace(tmp, FILE)


# ---- The AI ----
timing = {}  # of the last answer, for the tests


class Cancelled(Exception):
    pass


def ask_ai(system, user, fields, length, stop=None, temperature=0.0):
    """One JSON answer with exactly these text fields. stop = an Event that breaks it off (frees the AI)."""
    schema = {"type": "object", "properties": fields, "required": list(fields)}
    text = ""
    with requests.post(AI_URL, timeout=45, stream=True, json={
            "model": model(), "stream": True, "keep_alive": -1, "format": schema,
            "options": {**options, "num_predict": length, "temperature": temperature},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if stop is not None and stop.is_set():
                raise Cancelled
            part = json.loads(line)
            if part.get("error"):
                raise requests.RequestException(part["error"])
            text += part.get("message", {}).get("content", "")
            if part.get("done"):
                timing.update(read=part.get("prompt_eval_duration", 0) / 1e9, tokens=part.get("prompt_eval_count", 0), wrote=part.get("eval_duration", 0) / 1e9, words=part.get("eval_count", 0))
    return json.loads(text)


# ---- Making a question ----
BAD = re.compile(r"\b(passage|text|figure|fig|table|diagram|above|below|following|according to|author|paragraph|sentence|mentioned|given|this|these|those|it|they|example|chapter|book)\b", re.I)


def passages(book, chapter):
    out = []
    for i, p in enumerate(books.P):
        if p["b"] != book or (chapter and p["c"] != chapter) or p["c"] in books.data["whole"].get(book, []) or books.cut_topic(p):
            continue
        text = " ".join(s for s in p["s"] if not re.search(r"\b(Fig|Table)\b", s))
        if len(books.words(text)) >= 18 and len(text.split()) >= 25:
            out.append(i)
    return out


def excerpt(i):
    """The first ~65 words of a passage, whole sentences"""
    out = []
    for s in books.P[i]["s"]:
        if re.search(r"\b(Fig|Table)\b", s):
            continue
        if out and sum(len(x.split()) for x in out) + len(s.split()) > 65:
            break
        out.append(s)
    return " ".join(out)


def stems(text):
    return list(dict.fromkeys(books.words(pet_skills.digits(text))))


def near(w, others):
    return any(w == o or (len(w) > 3 and len(o) > 3 and SequenceMatcher(None, w, o).ratio() >= 0.8) for o in others)


def problem(q, a, text):
    """Why a question can't be used, or None"""
    qw, aw, tw = stems(q), stems(a), stems(text)
    if not q.endswith("?") or not 5 <= len(q.split()) <= 24:
        return "not a short question"
    if BAD.search(q):
        return "points at something Alex can't see"
    if not 1 <= len(a.split()) <= 16 or not aw:
        return "no short answer"
    if sum(near(w, tw) for w in aw) < 0.75 * len(aw):
        return "answer isn't in the book"
    if all(near(w, qw) for w in aw):
        return "gives the answer away"
    if sum(near(w, tw) for w in qw) < 0.4 * len(qw):
        return "not about the piece of the book"
    if not re.match(r"(what|which|why|how|when|where|who|name|in which|at what|by what|to what|for what)\b", q, re.I):
        return "odd question"
    return None


def make(i, stop=None):
    """A question about passage i, written by the AI, or None if it wasn't good enough"""
    text, p = excerpt(i), books.P[i]
    r = ask_ai("Write one short exam question about the main fact in the text. Name the thing it is about, the student can't see the text. "
               "The answer is a few words copied from the text.",
               f"Topic: {p['h']}\nText: {text}", {"question": {"type": "string"}, "answer": {"type": "string"}}, 60, stop, 0.2)
    q, a = re.sub(r"\s+", " ", r["question"]).strip(), re.sub(r"^(It|They|This|These) (is|are|has|have)? ?", "", re.sub(r"\s+", " ", r["answer"]).strip(" ."))
    why = problem(q, a, text)
    if why:
        print(f"[QUIZ] thrown away ({why}): {q!r} / {a!r}", flush=True)
        return None
    return {"q": q, "a": a, "text": text, "b": p["b"], "c": p["c"], "p": p["p"], "h": p["h"]}


DEFINITION = re.compile(r"^(?:The |An? )?([A-Z]?[a-z][\w' -]{2,40}?) (is|are) ((?:the|an?|defined as|called|known as)\b.{20,140})[.]$")


def definition(i):
    """Without the AI: a question made from a sentence in the book that says what something is"""
    p = books.P[i]
    for s in p["s"]:
        m = DEFINITION.match(s)
        if m and len(m.group(1).split()) <= 4 and not BAD.search(m.group(1)) and not re.match(r"(there|here|he|she|we|one|some|most|many|such)\b", m.group(1), re.I):
            return {"q": f"What {m.group(2)} {m.group(1)[0].lower() + m.group(1)[1:]}?", "a": m.group(3), "text": s, "b": p["b"], "c": p["c"], "p": p["p"], "h": p["h"]}
    return None


def new_question(stop=None):
    """The next question: first what he got wrong before, then new ones"""
    with lock:
        if not quiz:
            return None
        if quiz["again"]:
            return quiz["again"].pop(0)
        used = quiz["used"]
    for tries in range(5):
        with lock:
            if not quiz:
                return None
            left = [i for i in quiz["passages"] if i not in used]
            if not left:
                return None
            i = random.choice(left)
            used.add(i)
        item = None
        try:
            item = make(i, stop) if tries < 4 else None
        except Cancelled:
            used.discard(i)
            raise
        except (requests.RequestException, ValueError, KeyError) as e:
            print(f"[QUIZ ERROR] {e!r}", flush=True)
        item = item or (definition(i) if tries >= 1 else None)
        if item and item["q"].lower() not in quiz.get("said", set()):
            return item
    for i in random.sample(left, min(len(left), 200)):  # the AI had no luck: take a definition from the book
        item = definition(i)
        if item and item["q"].lower() not in quiz.get("said", set()):
            used.add(i)
            return item
    return None


# ---- Getting the next question ready while Alex is thinking ----
def prepare(wait=0.0):
    halt()
    stop = threading.Event()

    def work():
        if stop.wait(wait):
            return
        try:
            while not stop.is_set():
                with lock:
                    if not quiz or len(quiz["ready"]) >= 1 or quiz["n"] + len(quiz["ready"]) >= quiz["count"]:
                        return
                item = new_question(stop)
                if item is None:
                    return
                with lock:
                    if quiz:
                        quiz["ready"].append(item)
        except Cancelled:
            pass
        except Exception as e:
            print(f"[QUIZ ERROR] {e!r}", flush=True)
    worker.update(stop=stop, thread=threading.Thread(target=work, daemon=True))
    worker["thread"].start()


def halt():
    """Breaks off preparing, so that the AI is free"""
    if worker["stop"]:
        worker["stop"].set()


def get_next():
    """The next question to say, or None when the quiz is over"""
    with lock:
        if quiz["n"] >= quiz["count"]:
            return None
    thread = worker["thread"]
    if not quiz["ready"] and thread and thread.is_alive() and not worker["stop"].is_set():
        thread.join(25)
    with lock:
        item = quiz["ready"].pop(0) if quiz["ready"] else None
    item = item or new_question()
    if not item:
        return None
    with lock:
        quiz.update(item=item, at=time.time())
        quiz["n"] += 1
        quiz["said"].add(item["q"].lower())
    prepare(0.5)
    return item["q"]


# ---- Marking ----
OPPOSITES = [("increas", "decreas"), ("increase", "decrease"), ("positiv", "negativ"), ("attract", "repel"), ("high", "low"), ("higher", "lower"), ("more", "less"), ("gain", "los"), ("solid", "liquid"),
             ("hot", "cold"), ("fast", "slow"), ("input", "output"), ("north", "south"), ("east", "west"), ("acid", "bas"), ("expand", "contract"), ("large", "small"), ("maximum", "minimum"),
             ("oxidation", "reduction"), ("anode", "cathode"), ("concave", "convex"), ("parallel", "seri"), ("exothermic", "endothermic"), ("direct", "inverse"), ("directly", "inversely")]
SAME = [("increase", "up", "rise", "more", "grow", "bigger", "higher"), ("decrease", "down", "fall", "less", "drop", "reduce", "lower", "smaller"), ("heat", "hot", "warm", "thermal"), ("repel", "push"), ("attract", "pull"),
        ("expand", "bigger", "grow", "stretch"), ("contract", "shrink", "smaller"), ("fast", "quick", "speed", "rapid"), ("start", "begin"), ("opposition", "oppose", "resist"), ("stop", "prevent"), ("person", "people", "human", "user")]
NOPE = re.compile(r"^\W*(?:umm?|uh|sorry|luna|hey)?\W*(i (?:really )?(?:don'?t|do not|didn'?t) (?:know|remember)|no idea|i have no idea|not sure|i'?m not sure|dunno|pass|i give up|i forgot|idk|no clue)\b", re.I)


def opposite(said, right):
    raw_s, raw_r = set(re.findall(r"[a-z]+", said.lower())), set(re.findall(r"[a-z]+", right.lower()))
    has = lambda raw, w: any(x.startswith(w) for x in raw)
    for a, b in OPPOSITES:
        for x, y in ((a, b), (b, a)):
            if has(raw_r, x) and not has(raw_r, y) and has(raw_s, y) and not has(raw_s, x):
                return True
    no = r"\b(not|no|never|doesn'?t|don'?t|isn'?t|cannot|can'?t|without)\b"
    return bool(re.search(no, said, re.I)) != bool(re.search(no, right, re.I))


def covered(said, item):
    """How much of the right answer he said, 0..1, and how many of his words are in the book's text at all"""
    right, mine, question = stems(item["a"]), stems(said), stems(item["q"])
    need = [w for w in right if not near(w, question)] or right
    raw = set(re.findall(r"[a-z]+", said.lower()))

    def same(w):
        for group in SAME:
            g = [books.stem(x) for x in group]
            if w in g and any(books.stem(x) in g for x in raw):
                return True
        return False
    weight = {w: max(0.5, books.idf(w)) for w in need}
    hit = sum(v for w, v in weight.items() if near(w, mine) or same(w))
    text = stems(item["text"])
    known = sum(near(w, text) and not near(w, question) for w in mine)
    return hit / sum(weight.values()), known


def figures(text):
    return set(re.findall(r"\d+(?:\.\d+)?", pet_skills.digits(text).replace(",", "")))


def mark(said, item):
    """("correct" / "partly" / "wrong", the AI's explanation or "")"""
    if NOPE.match(said):
        return "wrong", ""
    share, known = covered(said, item)
    turned = opposite(said, item["a"])
    need, got = figures(item["a"]), figures(said)
    verdict, why = None, ""
    try:
        r = ask_ai("You mark a student's spoken answer. Compare it with the right answer. Same meaning in other words is correct. "
                   "Ignore spelling, small words and speech recognition mistakes. partly = something important is missing. "
                   "wrong = a different thing, the opposite, or not an answer. In why, tell the student the right fact in at most 12 words.",
                   f"Book: {item['text']}\nQuestion: {item['q']}\nRight answer: {item['a']}\nStudent said: {said}",
                   {"verdict": {"type": "string", "enum": ["correct", "partly", "wrong"]}, "why": {"type": "string"}}, 60)
        verdict, why = r["verdict"], re.sub(r"\s+", " ", r["why"]).strip()
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"[QUIZ ERROR] marking: {e!r}", flush=True)
    ai = verdict
    # What the book says counts more than the AI
    if need and got and not need & got:
        verdict = "wrong"
    elif turned and share < 0.95:
        verdict = "wrong"
    elif share >= 0.7:
        verdict = "correct"
    elif share >= 0.35:
        verdict = "correct" if ai == "correct" and share >= 0.5 else "partly"
    elif share > 0.12:
        verdict = "partly" if ai in ("correct", "partly") else "wrong"
    else:
        verdict = "partly" if ai == "correct" and known >= 2 else "wrong"
    fact = stems(why)
    if not fact or len(why.split()) > 22 or sum(near(w, stems(item["text"] + " " + item["q"])) for w in fact) < 0.8 * len(fact) or opposite(why, item["a"]) or re.search(r"\b(student|right answer|you)\b", why, re.I):
        why = ""  # the explanation says something that isn't in the book
    print(f"[QUIZ] {item['q']!r} right={item['a']!r} said={said!r} share={share:.2f} known={known} ai={ai} -> {verdict}", flush=True)
    return verdict, why


def from_book(item):
    """The book's sentence that holds the answer"""
    need = stems(item["a"])
    s = max(re.split(r"(?<=[.!])\s+(?=[A-Z])", item["text"]), key=lambda x: sum(near(w, stems(x)) for w in need))
    return s if len(s.split()) <= 45 else item["a"] + "."


def remember(item, verdict):
    old = history.get(item["q"], {"right": 0, "wrong": 0})
    old.update(item, at=time.time(), last=verdict)
    old["right" if verdict == "correct" else "wrong"] += 1
    history[item["q"]] = old
    for k in sorted(history, key=lambda k: history[k]["at"])[:-600]:
        del history[k]
    save()


# ---- The conversation ----
def numbered(n):
    return "half a point" if n == 0.5 else f"{int(n)}{' and a half' if n % 1 else ''}"


def finish(stopped=False):
    halt()
    with lock:
        marks, title = list(quiz["marks"]), books.TITLES[quiz["book"]]
        quiz.clear()
    if not marks:
        return "Okay, quiz over."
    score = sum({"correct": 1, "partly": 0.5}.get(v, 0) for v, _ in marks)
    weak = list(dict.fromkeys(f"{i['h']}, page {i['p']}" for v, i in marks if v != "correct"))[:3]
    cheer = "Amazing, full marks!" if score == len(marks) else "Nice work!" if score >= 0.7 * len(marks) else "Good try!" if score >= 0.4 * len(marks) else "Keep practising!"
    return (f"{'Okay, quiz over' if stopped else 'That was the last one'}. You got {numbered(score)} out of {len(marks)} in {title}. {cheer}"
            + (f" Revise {'; and '.join(weak)}." if weak else ""))


def start(book, chapter, count, wrong_only=False):
    halt()
    again = [h for h in history.values() if h.get("last") != "correct" and (not book or h["b"] == book) and (not chapter or h["c"] == chapter)]
    again = [{k: h[k] for k in ("q", "a", "text", "b", "c", "p", "h")} for h in sorted(again, key=lambda h: h["at"])]
    if wrong_only and not again:
        return None, "You have nothing wrong to repeat. Nice!"
    if book:
        chapters = {int(k): v for k, v in books.data["c"][book].items()}
        if chapter and chapter not in chapters:
            return None, f"Your {books.TITLES[book]} book has chapters {min(chapters)} to {max(chapters)}. Which one do you want?"
        if chapter and chapter in books.data["whole"].get(book, []):
            return None, f"All of chapter {chapter} is cut from your 2027 exam, so I'd skip it. Which chapter do you want instead?"
        pool = [] if wrong_only else passages(book, chapter)
        if not pool and not again:
            return None, f"I can't make questions about that in {books.TITLES[book]}. Which other chapter do you want?"
    else:
        pool, book = [], again[0]["b"]
    with lock:
        quiz.clear()
        quiz.update(book=book, chapter=chapter, count=min(count, len(again)) if wrong_only else count, n=0, marks=[], ready=[], used=set(), said=set(),
                    again=again if wrong_only else again[:max(1, count // 2)], passages=pool, item=None, at=time.time())
    where = f" chapter {chapter}, {chapters[chapter]}" if chapter else ""
    return (f"Okay, the ones you got wrong. {quiz['count']} question{'s' if quiz['count'] > 1 else ''}." if wrong_only
            else f"Okay, {books.TITLES[book]}{where}. {count} question{'s' if count > 1 else ''}."), None


START = re.compile(r"\b(quiz|test) me\b|\b(take|give me|do|start|have|want|make)\b.{0,12}\b(quiz|test)\b|\bask me\b.{0,20}\bquestions?\b|\bgive me\b.{0,20}\bquestions\b|^\W*quiz( time)?\W*$", re.I)
COMMAND = re.compile(r"^\W*(?:(?:please|hey luna|luna|can you|could you)\W+)*(?:(?:turn|switch|shut|dim|set|put|play|pause|skip the|mute|unmute|remind|add|cancel|wake|shuffle|open|call|find|make the|change)\b|volume\b|louder\b|quieter\b"
                     r"|(?:good ?night|good morning|cozy|cosy|bright|disco|bride)\b|stop the\b|(?:increase|decrease|raise|lower) the (?:volume|brightness|fan)\W*$|what(?:'s| is) the (?:time|weather|date)|what time\b|how (?:long|much time) is left|where'?s? (?:is )?my\b|test the gentle|gentle alarm|study\b|stop studying)", re.I)


def subject(low):
    book = books.which_book(low)
    if not book:
        book = next((b for b, p in (("chemistry", r"\bchem"), ("physics", r"\b(phys|fizz?ics)"), ("computer", r"\bcomp"), ("pakstudies", r"\bpak"), ("maths", r"\bmath"), ("english", r"\benglish")) if re.search(p, low)), None)
    return book


def tell(say, *parts):
    """Says the parts as they come (say) and returns all of it as one text"""
    parts = [p for p in parts if p]
    if say:
        for p in parts:
            say(p)
    return " ".join(parts)


def begin(book, chapter, count, wrong_only, say):
    hello, sorry = start(book, chapter, count, wrong_only)
    if sorry:
        if sorry.endswith("?"):
            asked_subject.update(at=time.time(), count=count, book=book)
        return tell(say, sorry)
    said = tell(say, hello)  # she talks while the AI writes the first question
    question = get_next()
    if not question:
        quiz.clear()
        return said + " " + tell(say, "Hmm, I couldn't come up with a question. Try another chapter.")
    return said + " " + tell(say, question)


def handle(message, say=None):
    """say(sentence) speaks right away; the return value is everything that was said, or None if it isn't for the quiz"""
    low = pet_skills.digits(message).lower()
    running = bool(quiz) and time.time() - quiz["at"] < 420
    if quiz and not running:
        halt()
        quiz.clear()
    if START.search(low) and not re.search(r"\b(gentle|speaker)\b", low):
        m = re.search(r"\b(?:chapter|unit|chap)\W*(\d+)", low)
        n = re.search(r"\b(\d{1,2}) (?:\w+ )?questions?\b|\bquestions? ?(?:of )?(\d{1,2})\b", low)
        count = max(1, min(20, int(n.group(1) or n.group(2)))) if n else 5
        wrong = bool(re.search(r"\b(got|did|had) wrong\b|\bmistakes?\b|\bwrong (ones|answers|questions)\b", low))
        book = subject(low)
        if not book and not wrong:
            asked_subject.update(at=time.time(), count=count, book=None)
            return tell(say, "Sure! Which subject: Physics, Chemistry, Computer Science, Pakistan Studies, Maths or English?")
        return begin(book, int(m.group(1)) if m else None, count, wrong, say)
    if not running and time.time() - asked_subject["at"] < 90 and len(low.split()) <= 9 and not COMMAND.search(low):
        m, book = re.search(r"\b(\d{1,2})\b", low), subject(low) or asked_subject.get("book")
        if re.search(r"\b(never ?mind|cancel|forget it|no)\b", low):
            asked_subject["at"] = 0
            return tell(say, "Okay, no quiz.")
        if subject(low) or (m and book):
            asked_subject["at"] = 0
            return begin(book, int(m.group(1)) if m else None, asked_subject["count"], False, say)
    if not running:
        if re.search(r"\bhow am i doing in\b|\bmy (quiz )?(score|results?)\b", low):
            book = subject(low)
            mine = [h for h in history.values() if not book or h["b"] == book]
            if not mine:
                return tell(say, "You haven't done a quiz" + (f" in {books.TITLES[book]}" if book else "") + " yet.")
            good = sum(h["last"] == "correct" for h in mine)
            return tell(say, f"{'In ' + books.TITLES[book] + ', you' if book else 'You'} know {good} of the {len(mine)} questions I've asked you.")
        return None

    quiz["at"] = time.time()
    short = len(low.split()) <= 7
    if short and re.search(r"^\W*stop\W*$|\b(stop|end|quit|finish|cancel|exit)\b.*\b(quiz|test|it|questions?)\b|\bno more questions\b", low):
        return tell(say, finish(stopped=True))
    if short and re.search(r"\b(repeat|again|pardon|come again)\b|\bwhat(?:'s| was| is) the question\b|\bsay (that|it) again\b", low):
        return tell(say, quiz["item"]["q"])
    if short and re.search(r"\b(my|the) score\b|\bhow am i doing\b", low):
        score = sum({"correct": 1, "partly": 0.5}.get(v, 0) for v, _ in quiz["marks"])
        return tell(say, f"You have {numbered(score)} out of {len(quiz['marks'])}. The question was: {quiz['item']['q']}")
    if COMMAND.search(low):
        halt()             # the AI may be needed for this
        prepare(25)
        return None
    item = quiz["item"]
    if short and re.search(r"^\W*(skip|next)\b", low):
        verdict, parts = "skipped", ["Okay, skipped."]
    else:
        if not quiz["ready"]:
            halt()         # marking comes first
        verdict, why = mark(message, item)
        if verdict == "correct":
            parts = [random.choice(("Correct!", "Yes, that's right!", "Well done, that's right!")), why]
        elif verdict == "partly":
            parts = ["Partly right.", f"The full answer is: {item['a']}."]
        else:
            first = "No problem." if NOPE.match(message) else "Not quite."
            parts = [first, f"Your book says: {from_book(item)} That's page {item['p']}."]
        quiz["marks"].append((verdict, item))
        remember(item, verdict)
    said = tell(say, *parts)
    question = get_next()
    if not question:
        return said + " " + tell(say, finish())
    last = quiz["n"] == quiz["count"] and quiz["count"] > 1
    return said + " " + tell(say, ("Last one. " if last else "Next. ") + question)
