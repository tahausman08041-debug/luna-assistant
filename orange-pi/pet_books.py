"""Answers study questions with the words of Alex's own class 10 books (~/books/books.json), with the page.

Nothing is made up: it reads out the sentences that fit best. It also knows which topics are cut from the 2027
exam (PECTAA's revised smart syllabus of 20 November 2026)."""
import json
import math
import os
import random
import re
import time

data = json.load(open(os.path.expanduser("~/books/books.json"), encoding="utf-8"))
P = data["p"]
JUNK = re.compile(r"\b(fill in the blank|choose the correct|tick the|learning outcomes|students will|students? [AB]\b|the following (sentence|questions?|passage|words)|your partner|in pairs|ask the students)|[~^_{}<>]|[A-Za-z]\d[A-Za-z]|\d[+*/]", re.I)
MATHS = re.compile(r"\b(example|solution|given that|find the|solve|verify|prove that|required|hence|therefore)\b|[+/±√]|\(\w{1,3}\)", re.I)


def tidy(p):
    """Whole sentences only: no questions, no halves"""
    out, missing = [], False
    p["gap"] = set()  # sentences with something left out just before them
    for x in p["s"]:
        n = len(out)
        x = re.sub(r"\bAl\b", "AI", x) if p["b"] == "computer" else x
        x = re.sub(r"\b(of|by|in)(the|a|an|Pakistan)\b(?<!\binan)", r"\1 \2", x)
        x = re.sub(r"^((?:[A-Z][\w-]*\s+(?:of |and |the )?){1,5})(?=\1)", "", x, flags=re.I).strip()  # a heading read twice
        if x.lower().startswith(p["h"].lower() + " ") and x[len(p["h"]) + 1:len(p["h"]) + 2].isupper():
            x = x[len(p["h"]) + 1:]
        x = re.sub(r"^(?:[A-D]\)?|[ivx]+\.|O|0|\?) (?=[A-Z])", "", x)
        x = re.sub(r"^(UNIT \d+ )(?:%s )?" % "|".join(re.escape(n) for n in data["c"][p["b"]].values()), "", x)
        if JUNK.search(x) or p["b"] == "maths" and (MATHS.search(x) or len(re.findall(r"\b[b-hj-zB-HJ-Z]\b", x)) > 2):
            missing = True
            continue
        if re.match(r"[A-Z]", x) and re.search(r"[.!]\W?$", x) and not re.search(r"\.{3}|[=\\|]|\d&", x) and x.count("(") == x.count(")"):
            out.append(x)
            if missing:
                p["gap"].add(n)
        missing = len(out) == n
    return out


for p_ in P:
    p_["s"] = tidy(p_)
P[:] = [p_ for p_ in P if p_["s"]]
data["c"] = {b: dict(sorted(c.items(), key=lambda kv: int(kv[0]))) for b, c in data["c"].items()}
TITLES = {"physics": "Physics", "computer": "Computer Science", "maths": "Maths", "english": "English", "pakstudies": "Pakistan Studies", "chemistry": "Chemistry"}
STOP = set("""a an the is are was were be been of in on at to for from by with and or not it its this that these those what whats which who why how when where
does do did can could would should will i me my you your tell explain define definition state describe give meaning mean means please about book according some any
there their between difference differentiate example examples two class chapter physics chemistry computer science maths english pakistan studies luna hey called known write short note""".split())
last = {"at": 0, "i": None, "next": 0}
quiz = {"at": 0, "q": None, "left": [], "n": 0}


def stem(w):
    for end in ("isation", "ization", "ations", "ation", "ically", "ical", "ing", "ies", "ed", "es", "s", "ic", "y", "e"):
        if w.endswith(end) and len(w) - len(end) >= 4:
            return w[:-len(end)]
    return w


def words(text):
    return [stem(w) for w in re.findall(r"[a-z]{2,}|\d+", text.lower()) if w not in STOP]


DOCS, DF = [], {}
for p in P:
    c = {}
    for w in words(" ".join(p["s"])):
        c[w] = c.get(w, 0) + 1
    for w in words(p["h"]):
        c[w] = c.get(w, 0) + 3
    DOCS.append(c)
    for w in c:
        DF[w] = DF.get(w, 0) + 1
AVG = sum(sum(c.values()) for c in DOCS) / max(1, len(DOCS))


def idf(w):
    return math.log(1 + (len(DOCS) - DF.get(w, 0) + 0.5) / (DF.get(w, 0) + 0.5))


DEFINES = re.compile(r"\b(is|are) (called|known as|defined as|termed|said to be)\b|\bis the\b|\bis an?\b|\brefers to\b|\bstates that\b", re.I)


def search(question, book=None):
    """(passage number, sentence number, how much of the question it covers), best first, or None"""
    ask = list(dict.fromkeys(words(question)))
    if not ask:
        return None
    total, best = sum(idf(w) for w in ask), None
    phrase = " ".join(ask)
    for i, c in enumerate(DOCS):
        if book and P[i]["b"] != book:
            continue
        hit = [w for w in ask if w in c]
        if not hit:
            continue
        size = sum(c.values())
        score = sum(idf(w) * c[w] * 2.2 / (c[w] + 1.2 * (0.25 + 0.75 * size / AVG)) for w in hit)
        cover = sum(idf(w) for w in hit) / total
        if phrase == " ".join(words(P[i]["h"])):
            score *= 1.5
        n, s_best = 0, 0
        for k, s in enumerate(P[i]["s"]):
            sw = words(s)
            v = sum(idf(w) for w in ask if w in sw) / total
            if v and DEFINES.search(s):
                v += 0.45
                if sw[:len(ask)] == ask or re.search(r"(called|known as|termed)\s+(the |an? )?\W*" + re.escape(re.sub(r"^\W+", "", question.split()[-1]).rstrip("?.!")[:5]), s, re.I):
                    v += 0.5
            if v > s_best:
                n, s_best = k, v
        score *= 0.4 + cover + 0.6 * s_best
        if not best or score > best[0]:
            best = (score, i, n, cover)
    return best and best[1:]


TERM = re.compile(r"^\W*(?:please )?(?:what(?:'s| is| are| was| were| do you mean by)|who(?:'s| is| was)|define|state|give the definition of|meaning of|tell me about|explain)\s+(?:the (?:meaning|definition) of\s+)?(?:the |an? )?(.+?)(?: in physics| in chemistry| in writing| in (?:my |the )?pak(?:istan)? studies(?: book)?| in (?:my|the) book| in (?:computer science|computer|maths|english))?\W*$", re.I)


def definition(question, book=None):
    """The sentence that says what the thing is, as (passage, sentence)"""
    m = TERM.match(question)
    if not m or len(m.group(1).split()) > 5:
        return None
    term = r"\W+".join(re.escape(re.sub(r"(?<=[a-z]{3})s$", "", w)) + r"(?:s|es)?" for w in re.findall(r"[a-z0-9]+", m.group(1).lower().replace("'s ", " ")) if w not in ("the", "of", "a", "an"))
    term = term.replace(r"\W+", r"(?:'s)?\W+(?:of |the |an? ){0,2}")
    # at the start, after a heading that got stuck to it ("Amplitude The amplitude of a wave is"), or after "What is X?"
    begin = r"(?:^|(?<=[).:?] )|(?<=[a-z] )(?<!\bof )(?<!\bthe )(?<!\band )(?<!\bin )(?<!\bto )(?=(?-i:The|An?) |(?-i:[A-Z])))(?:the |an? |in \w+,? )?"
    starts = re.compile(rf"{begin}{term}(?: \([^)]*\))?,? (?:(?:of|in|for|or|also|usually|simply|basically)\b[^.]{{0,45}}? )?(?:is|are|states?|refers|means|occurs?|involves|helps|allows|can be defined|may be defined)\b", re.I)
    exact = re.compile(rf"{begin}{term}(?: \([^)]*\))? (?:is|are|was|were|states?|refers|means|implies)\b|\({term}\) (?:is|was) |(?:^|(?<=[.:] )){term}: (?=[A-Z])", re.I)
    called = re.compile(rf"\b(?:called|known as|termed(?: as)?|according to)(?: the| an?| its)? \W?{term}\b", re.I)
    heading = re.compile(rf"^(?:the )?{term}(?: \d{{4}}| in python|:.*)?$", re.I)
    weak = re.compile(rf"(?:by|in|through|during|from) (?:the |a )?\w*\s?(?:process|method|reaction)?,? ?(?:known as|called|termed) {term}\b|{term}(?: \([^)]*\))? (?:is|are|was|were) (?:important|essential|called|really|very|also|not|always|often|the most|useful|powerful|used|known|being|central|done|appointed|as follows|presented|provided|found|made|given|taken)\b|{term} of [^.]*?(?:is|are) (?:called|known)|{term} of (?-i:[A-Z])\w+ (?:is|was)\b", re.I)
    best = None
    for i, p in enumerate(P):
        if book and p["b"] != book:
            continue
        here = 1.5 if heading.match(p["h"]) else 0
        here += 0.5 if here and (not i or P[i - 1]["h"] != p["h"]) else 0
        for k, x in enumerate(p["s"]):
            v = here * (1 if k == 0 else 0.3) + (3 if exact.search(x) else 2.7 if starts.search(x) else 2.6 if called.search(x) and len(x.split()) > 7 else 0)
            v += 0.4 if v and DEFINES.search(x) else 0
            if v and weak.search(x):
                v -= 2
            if p["b"] == "english" and not re.search(r"grammar|writing|oral|phrases|figur", p["h"], re.I) and book != "english":
                v -= 2.2
            if v > 1.4 and (not best or v > best[0]):
                best = (v, i, k)
    if not best:
        return None
    _, i, k = best
    found = exact.search(P[i]["s"][k]) or starts.search(P[i]["s"][k])
    if found and found.start() and not found.group(0).startswith("("):  # leave out the heading in front
        P[i]["s"][k] = P[i]["s"][k][found.start():]
    return i, k


def cut_topic(p):
    if p["c"] in data["whole"].get(p["b"], []):
        return data["c"][p["b"]][str(p["c"])]
    return next((t for t, a, b in data["cut"].get(p["b"]) or [] if p["p"] and a <= p["p"] <= b and set(words(t)) & (set(words(p["h"])) | set(words(p["s"][0])))), None)


def read(i, n, count=3, most=85):
    s = P[i]["s"]
    out = [s[n]]
    if n and n not in P[i]["gap"] and re.match(r"(This|These|Such|It|They|The different)\b", s[n]) and len((s[n - 1] + s[n]).split()) < 65 and last["i"] != i:
        out.insert(0, s[n - 1])  # "This is called ..." needs the sentence before it
    for k, x in enumerate(s[n + 1:n + count], n + 1):
        if k in P[i]["gap"] or sum(len(y.split()) for y in out) + len(x.split()) > most:
            break
        out.append(x)
    last.update(at=time.time(), i=i, next=n + len(out) - (out[0] != s[n]))
    return " ".join(out)


def which_book(low):
    for b, pat in (("physics", r"\bphysics\b"), ("chemistry", r"\bchemistry\b(?! lab)"), ("computer", r"\bcomputer\b(?! virus)|\bpython\b"), ("maths", r"\bmath"), ("english", r"\benglish\b"), ("pakstudies", r"\bpak(istan)? stud")):
        if re.search(pat, low) and b in data["c"]:
            return b
    return None


def where(p):
    return f"{TITLES[p['b']]}, page {p['p']}"


def syllabus(low):
    if not re.search(r"\bsyllabus\b|\b(in|for|from) (the|my|our) (board )?(exams?|papers?)\b|\b(cut|excluded|deleted|removed)\b.*\b(exams?|papers?|chapter|unit|from (physics|chemistry|computer|maths?|english|pak\w*))\b|^\W*(is|are)\b.*\b(cut|excluded|deleted|removed)\W*$", low):
        return None
    book = which_book(low)
    ask = set(words(re.sub(r"\b(smart|syllabus|cut|excluded|deleted|removed|coming|come|comes|included?|exams?|paper|board|2027|topics?|from|still|part)\b", " ", low))) - {"physic", "comput"}
    if book and data["cut"].get(book) is None:
        return f"There's no smart syllabus for {TITLES[book]}, so study the whole book."
    if not ask:
        if book and data["cut"].get(book):
            m = re.search(r"\b(?:chapter|unit) (\d+)", low)
            cuts = data["cut"][book]
            if m:
                return chapter_cuts(book, int(m.group(1)))
            if len(cuts) < 5:
                return f"From {TITLES[book]}, these are cut: {'; '.join(t for t, _, _ in cuts)}."
            return f"In {TITLES[book]}, {len(cuts)} topics are cut. Ask me about one chapter, like: what's cut from chapter {min(map(int, data['c'][book]))}?"
        return None
    m = re.search(r"\b(?:chapter|unit) (\d+)", low)
    if m and book:
        return chapter_cuts(book, int(m.group(1)))
    for b, cuts in data["cut"].items():
        if book and b != book:
            continue
        for t, a, z in cuts or []:
            if ask and ask <= set(words(t)):
                chapter = next((n for n in data["c"][b].values() if ask <= set(words(n))), None)
                if chapter and "whole unit" not in t:
                    return f"Only part of it is cut from your 2027 {TITLES[b]} exam, like {t}. Study the rest, or ask what's cut from that chapter."
                return f"Yes, {t} is cut from your 2027 {TITLES[b]} exam. That's page {a}{' to ' + str(z) if z != a else ''}, in the smart syllabus from November."
    found = search(" ".join(ask), book)
    if found and found[2] > 0.8 and data["cut"].get(P[found[0]]["b"]) is None:
        return f"That's in {where(P[found[0]])}, and there's no smart syllabus for that subject, so study it."
    if found and found[2] > 0.8 and P[found[0]]["c"] in data["whole"].get(P[found[0]]["b"], []):
        return f"Yes, it's cut. All of unit {P[found[0]]['c']} in {TITLES[P[found[0]]['b']]} is cut from your 2027 exam."
    if found and found[2] > 0.8:
        return f"I don't see that on the cut list, so study it. It's in {where(P[found[0]])}."
    return "I can't find that topic in the books I have."


def chapter_cuts(book, n):
    ch = data["c"][book].get(str(n))
    if not ch:
        return None
    if data["cut"].get(book) is None:
        return f"There's no smart syllabus for {TITLES[book]}, so study the whole book."
    if n in data["whole"].get(book, []):
        return f"All of unit {n}, {ch}, is cut from your 2027 exam."
    first = data["start"][book][str(n)]
    final = data["start"][book].get(str(n + 1), data["end"][book] + 1) - 1
    cuts = [t for t, a, z in data["cut"][book] if first <= a <= final]
    return f"From chapter {n}, {ch}, these are cut: {', '.join(cuts)}." if cuts else f"No topics are cut from chapter {n}, {ch}."


def questions(book, n):
    out = []
    for q in data["q"]:
        if q["b"] == book and q["c"] not in data["whole"].get(book, []) and (n is None or q["c"] == n) and q["k"].startswith(("short", "long", "comprehensive")):
            for t in q["t"].split("|"):
                t = re.sub(r"\s+", " ", re.sub(r"(?:^| )\(?[ivxl]{1,4}[.)] ", " ", t)).strip()
                for one in re.findall(r"(?:(?:What|Why|How|When|Who|Which)\b[^?|]{8,130}\?|(?:Define|State|Differentiate|Describe|Explain|Write|List|Name)\b[^?.|]{8,130}[.?])", t):
                    found = search(one, book)
                    if found and found[2] > 0.6 and not re.search(r"\((e|i)\.$|\|", one) and not cut_topic(P[found[0]]):
                        out.append(re.sub(r"\bAl\b", "AI", one.strip()) if book == "computer" else one.strip())
    return list(dict.fromkeys(out))


def next_question():
    if not quiz["left"]:
        quiz["q"] = None
        return "That's all the questions! Nice work."
    quiz.update(q=quiz["left"].pop(), at=time.time())
    quiz["n"] += 1
    return quiz["q"]


def quizzing(low):
    if re.search(r"\b(quiz|test) me\b|\b(take|give me|do) an? (quiz|test)\b|\bask me (some )?questions\b", low):
        book = which_book(low)
        if not book:
            return f"Which subject? I can quiz you on {', '.join(TITLES[b] for b in data['c'])}."
        m = re.search(r"\b(?:chapter|unit)\s*(\d+)", low)
        left = questions(book, int(m.group(1)) if m else None)
        if not left:
            return f"I don't have questions for that in {TITLES[book]}. Physics, Computer Science and Pakistan Studies work best."
        random.shuffle(left)
        quiz.update(left=left, n=0, book=book)
        return f"Okay, {TITLES[book]}{' chapter ' + m.group(1) if m else ''}! After you answer, I'll read what your book says. Say stop quiz to finish. {next_question()}"
    if not quiz["q"] or time.time() - quiz["at"] > 300:
        return None
    if re.search(r"\b(stop|end|quit|finish)\b", low) and len(low.split()) < 6:
        quiz["q"] = None
        return f"Okay, quiz over. You did {max(0, quiz['n'] - 1)}. Good job!"
    if re.search(r"\b(next|skip)\b", low) and len(low.split()) < 5:
        return next_question()
    if re.match(r"\W*(turn|switch|set|play|volume|what time|good night|cozy|bright|disco|stop the|remind|add|cancel|good night|what|who|when|how|can you)", low):
        return None
    i, n = definition(quiz["q"], quiz["book"]) or search(quiz["q"], quiz["book"])[:2]
    hits = set(words(low)) & set(words(" ".join(P[i]["s"])))
    book_says = f"{'Good, you got some key words. ' if len(hits) >= 3 else ''}Your book says: {read(i, n)}"
    return f"{book_says} That's page {P[i]['p']}. Next: {next_question()}"


QUESTION = re.compile(r"^\W*(what|define|state|explain|describe|why|how|differentiate|difference|tell me about|who|when|which|give|name|meaning of)\b", re.I)


def quiz_first(message):
    """Before everything else, so that an answer in a quiz isn't taken for a command"""
    return quizzing(message.lower())


def handle(message):
    low = message.lower()
    if last["i"] is not None and time.time() - last["at"] < 120 and re.fullmatch(r"\W*(tell me more|more|go on|continue|and then|keep going|read more|explain more|what else)\W*( please)?\W*", low):
        i, n = last["i"], last["next"]
        if n >= len(P[i]["s"]):
            i, n = i + 1, 0
            if i >= len(P) or P[i]["b"] != P[i - 1]["b"]:
                return "That's all on that page."
        return read(i, n, 3, 70)
    reply = syllabus(low)
    if reply:
        return reply
    m = re.search(r"\b(?:what (?:are|is)|list|name|tell me)\b.*\bchapters?\b", low)
    book = which_book(low)
    if m and book and not re.search(r"\bchapter \d", low):
        return f"{TITLES[book]} has: " + "; ".join(f"{k}, {v}" for k, v in data["c"][book].items()) + "."
    asked_book = bool(book) or bool(re.search(r"\b(my|the) (text)?book\b", low))
    if not QUESTION.match(message) and not asked_book:
        return None
    if re.search(r"\b(you|your|my name|time|date|weather|news|price|today|i|we)\b", low) and not asked_book:
        return None
    if not asked_book and re.match(r"\W*(who|when|where|how (long|far|many|much|old|do i|can i)|which|give|name)\b", low):
        return None  # better answered elsewhere
    exact = definition(message, book)
    found = (*exact, 1) if exact else None
    if not found and (asked_book or not TERM.match(message) or len(words(message)) > 3):
        found = search(message, book)
        if found and TERM.match(message) and not set(words(TERM.match(message).group(1))) <= set(words(P[found[0]]["s"][found[1]])):
            found = None  # no sentence that is really about it
    if not found:
        return "I can't find that in your books." if asked_book else None
    i, n, cover = found
    if cover < (0.6 if asked_book else 0.85) or (not asked_book and not exact and len(words(message)) < 2):
        return "I can't find that in your books." if asked_book else None
    p, cut = P[i], cut_topic(P[i])
    return f"{read(i, n)} That's {where(p)}." + (" By the way, that topic is cut from your 2027 exam." if cut else "")
