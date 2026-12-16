"""Looks questions up on the web, and has the small AI answer only from what was found.

Fact questions come here first, because a small AI doesn't notice when it is wrong. Other questions come here
when the AI says it isn't sure.
"""
import json
import re
import threading
import time

import requests

import pet_facts

search = model = None   # search(query, max_results) -> [{"title", "body"}], model() -> name
options = {}
wikidata = lambda: True  # the switch in the panel
FACT = re.compile(r"^\W*(?:(?:hey|ok|okay|so|and|please|can you tell me|could you tell me|tell me|do you know)\W+)*(?:who|whose|when|where|which|what(?:'s| is| are| was| were| year| country| city| time does)?|how (?:tall|old|many|much|far|big|long|fast|high|deep|heavy|hot|cold|large|rich|expensive)|is it true|did|does|has|is|are|was|were)\b", re.I)
WEB = re.compile(r"\b(search|google|look up|look it up|on the (web|internet)|online)\b", re.I)
FRESH = re.compile(r"\b(latest|newest|current(ly)?|right now|this (week|month|year)|recent(ly)?|price|cost|release date|who won|score|20[2-3]\d)\b", re.I)
PERSONAL = re.compile(r"\b(you|your|yours|i|me|my|we|us|our|he|she|him|her|it|they|them|that|this|there|these|those)\b", re.I)
UNSURE = re.compile(r"\b(not (entirely |quite |really |completely )?sure|don'?t (really )?know|no idea|can'?t (say|tell|find|access|look)|cannot (say|access)|not certain|don'?t have (access|information|real|that)|my (knowledge|training)|up to date|unsure|couldn'?t find)\b", re.I)


def setup(search_, model_, options_):
    global search, model
    search, model = search_, model_
    options.update(options_)


WIKI = "https://en.wikipedia.org/w/api.php"
ALSO = {"tall": "height metres", "high": "height metres", "old": "born age founded", "big": "area size", "large": "area", "long": "length kilometres", "far": "distance kilometres", "deep": "depth", "heavy": "mass weight",
        "won": "champion champions winner winners defeated title", "win": "champion winner", "built": "constructed construction completed founded", "made": "founded created", "price": "cost rupees", "richest": "wealthiest worth billion", "fast": "speed",
        "current": "incumbent since", "many": "population number total", "died": "death", "invented": "inventor invention", "capital": "capital"}


ROLE = re.compile(r"\b(president|prime minister|chief minister|minister|ceo|captain|king|queen|governor|mayor|coach|head|owner)\b", re.I)


def wiki(query):
    """Wikipedia's own search: it never blocks us, and it is kept up to date"""
    words = " ".join(w for w in re.findall(r"[\w'-]+", re.sub(r"'s\b", "", query)) if w.lower() not in SMALL | {"is", "are", "the", "of", "in", "a", "an", "it", "last", "current", "now", "tall", "old", "long", "big", "high", "today", "to"})
    r = requests.get(WIKI, timeout=8, headers={"User-Agent": "desk-pet/1.0 (home project)"}, params={"action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrsearch": words or query, "gsrlimit": 3,
                     "prop": "extracts", "exintro": 1, "explaintext": 1, "exlimit": 3})
    r.raise_for_status()
    pages = sorted(r.json().get("query", {}).get("pages", []), key=lambda p: p.get("index", 9))
    return [{"title": p["title"], "body": p.get("extract", "")[:3500]} for p in pages if p.get("extract")]


def look(query):
    """Wikipedia and the search engines at the same time. Those sometimes refuse us, then Wikipedia is enough."""
    got = {}
    def run(name, f):
        try:
            got[name] = f()
        except Exception as e:
            print(f"[WEB] {name}: {e!r}"[:160], flush=True)
    both = [threading.Thread(target=run, args=a, daemon=True) for a in (("wikipedia", lambda: wiki(query)), ("search", lambda: search(query, 4)), ("duckduckgo", lambda: pet_facts.duckduckgo(query)))]
    for t in both:
        t.start()
    until = time.time() + 6
    for t in both:
        t.join(max(0.1, until - time.time()))
    return (got.get("search") or []) + (got.get("duckduckgo") or []) + (got.get("wikipedia") or [])


def wants_web(message):
    words = message.split()
    if WEB.search(message):
        return len(words) > 2
    if not 3 <= len(words) <= 22:
        return False
    return bool((FACT.search(message) or (FRESH.search(message) and message.strip().endswith("?"))) and not PERSONAL.search(message))


def numbers(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text.replace(",", "")))


SMALL = set("the and for who whose what when where which how did does was were are has had have with from that this tell about many much".split())


def relevant(query, found, most=420):
    """Only the sentences that look like the answer: the small AI needs about a second for every 40 letters it reads"""
    ask = set(re.findall(r"[a-z0-9]{3,}", query.lower())) - SMALL
    also = {w for a in re.findall(r"[a-z]+", query.lower()) for w in ALSO.get(a, "").split()}
    if ROLE.search(query):
        also |= {"current", "incumbent", "since", "assumed"}
    count = re.search(r"\bhow (tall|old|many|much|far|big|long|fast|high|deep|heavy|large)\b|\bwhen\b|\bprice\b", query, re.I)
    lines = []
    for rank, r in enumerate(found):
        for s in re.split(r"(?<=[a-z\)\d][.!?])\s+|\s+\.\.\.\s*", re.sub(r"\s+", " ", r.get("body", ""))):
            these, title = set(re.findall(r"[a-z0-9]{3,}", s.lower())), set(re.findall(r"[a-z0-9]{3,}", r.get("title", "").lower()))
            have = len(ask & (these | title)) + 1.2 * min(2, len(also & these)) - 0.5 * min(rank, 4) + 0.5 * len(ask & title) / (len(title) or 1) + (1 if count and re.search(r"\d", s) else 0)
            if have and len(s) > 25:
                lines.append((-have, rank, (r.get("title", "")[:50] + ": " if not title & these else "") + s[:230].strip()))
    picked, size = [], 0
    for _, _, s in sorted(lines, key=lambda x: x[:2]):
        if s not in picked and (not picked or size + len(s) <= most):
            picked.append(s)
            size += len(s)
    return "\n".join("- " + s for s in picked) or "\n".join(f"- {r.get('title', '')[:70]}: {r.get('body', '')[:150]}" for r in found[:3])


known = {}  # question -> (when, answer): asking again within 2 hours needs no search


def answer(message, say=None):
    key = " ".join(re.findall(r"[a-z0-9]+", message.lower()))
    if key in known and time.time() - known[key][0] < 7200:
        return known[key][1]
    reply = look_up(message, say)
    if reply:
        known[key] = (time.time(), reply)
        while len(known) > 200:
            known.pop(next(iter(known)))
    return reply


def look_up(message, say=None):
    """A spoken answer, or None if the web had nothing useful. say() is used to fill the wait."""
    query = re.sub(r"^\W*(?:(?:please|can you|could you)\s+)*(?:search|google|look up)\s+(?:(?:the )?(?:web|internet|google|online)\s+)?(?:for |about )?", "", message, flags=re.I).strip(" ?.!") or message
    query = re.sub(r"\s+(?:on|in) (?:the )?(?:web|internet|google)$|\s+online$", "", query, flags=re.I)
    if say:
        say("Let me look that up.")
    t = time.time()
    exact = pet_facts.answer(message) if wikidata() else None
    found = [{"title": "", "body": exact}] if exact else look(query)
    if not found:
        return None
    facts = f"- {exact}" if exact else relevant(query, found)
    t2 = time.time()
    r = requests.post("http://localhost:11434/api/chat", timeout=40, json={
        "model": model(), "stream": False, "keep_alive": -1, "options": {**options, "num_predict": 75, "temperature": 0},
        "messages": [{"role": "system", "content": "You are Luna, talking out loud to your friend Alex. Answer in one or two short, natural sentences, using only the search results. Name who or what it is about. Today is " + time.strftime("%d %B %Y") + ". If the results don't answer it, say only: NOT FOUND"},
                     {"role": "user", "content": f"Search results:\n{facts}\n\nQuestion: {query}?"}]})
    r.raise_for_status()
    text = re.sub(r"\s+", " ", re.sub(r"[*_#\[\]]", "", r.json()["message"]["content"])).strip()
    text = re.sub(r"^(according to|based on) (the )?(search )?results,?\s*", "", text, flags=re.I)
    text = re.sub(r",?\s*(according to|based on) (the )?(search )?results(?=[.,!])", "", text, flags=re.I)
    sentences = re.findall(r"[^.!?]*(?:\.(?=\d)[^.!?]*)*[.!?]", text) or [text]
    text = "".join(sentences[:2]).strip()
    print(f"[WEB] {query!r}: search {t2 - t:.1f}s, reading {time.time() - t2:.1f}s: {text!r}", flush=True)
    if "NOT FOUND" in text.upper():  # it gives up too easily: once more, without offering that way out
        r = requests.post("http://localhost:11434/api/chat", timeout=40, json={
            "model": model(), "stream": False, "keep_alive": -1, "options": {**options, "num_predict": 55, "temperature": 0},
            "messages": [{"role": "system", "content": "Read the text. Answer the question in one short spoken sentence with what the text says. If the text is about something else, say: I don't know."},
                         {"role": "user", "content": f"Text:\n{facts}\n\nQuestion: {query}?"}]})
        text = re.sub(r"\s+", " ", re.sub(r"[*_#\[\]]", "", r.json()["message"]["content"])).strip() if r.ok else ""
        print(f"[WEB] second try: {text!r}", flush=True)
    if not text or "NOT FOUND" in text.upper() or UNSURE.search(text):
        return None
    if numbers(text) - numbers(facts + " " + query + time.strftime(" %Y %d")):
        # it made up a number: read the best result instead
        ask = set(re.findall(r"[a-z]{3,}", query.lower()))
        lines = [s.strip() for p in found for s in re.split(r"(?<=[a-z\)\d][.!?])\s+", p.get("body", "")) if 5 <= len(s.split()) <= 40 and s.strip()[-1:] in ".!"]
        best = max(lines, key=lambda s: len(ask & set(re.findall(r"[a-z]{3,}", s.lower()))), default=None)
        return best
    return text[:1].upper() + text[1:]
