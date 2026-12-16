"""Exact facts straight from Wikidata (live, free, no key): who leads a country, capitals, populations, heights, ages...
No AI involved, so nothing is made up. answer() returns None when the question isn't one of these."""
import re
import time
from datetime import date

import requests

API = "https://www.wikidata.org/w/api.php"
AGENT = {"User-Agent": "desk-pet/1.0 (home project)"}
known = {}  # question -> (when, answer)
X = r"(?:the )?(.+?)"
END = r"(?: right now| now| today| currently)?\W*$"
BE = r"(?:'s| is| are| was)"
ASK = [(re.compile(p + END, re.I), kind) for p, kind in (
    (rf"\bwho{BE} (?:the )?(?:current )?(?:prime minister|pm|head of government) of {X}", "leader P6"),
    (rf"\bwho{BE} (?:the )?(?:current )?(?:president|king|queen|head of state|emperor) of {X}", "leader P35"),
    (rf"\bwho{BE} (?:the )?(?:current )?mayor of {X}", "leader P6"),
    (rf"\bwho{BE} (?:the )?(?:current )?ceo of {X}", "leader P169"),
    (rf"\bwho (?:founded|started|created) {X}", "founder P112"),
    (rf"\bwhat{BE} (?:the )?capital(?: city)? of {X}", "capital P36"),
    (rf"\bwhat{BE} (?:the )?currency of {X}", "currency P38"),
    (rf"\bwhat{BE} (?:the )?population of {X}", "people P1082"), (r"\bhow many people (?:live in|are in|are there in) (?:the )?(.+?)", "people P1082"),
    (rf"\bhow (?:tall|high){BE} {X}", "tall P2048"), (rf"\bwhat{BE} (?:the )?height of {X}", "tall P2048"),
    (rf"\bhow long{BE} {X}", "long P2043"), (rf"\bhow (?:big|large){BE} {X}", "area P2046"), (rf"\bwhat{BE} (?:the )?area of {X}", "area P2046"),
    (rf"\bhow old{BE} {X}", "age P569"), (r"\bwhen (?:was|is) (.+?)(?:'s birthday| born)", "born P569"), (r"\bwhen did (.+?) die", "died P570"),
    (r"\bwhen was (?:the )?(.+?) (?:founded|established)", "since P571"))]
METRES = {"Q11573": 1, "Q174728": .01, "Q828224": 1000, "Q3710": .3048, "Q253276": 1609.344}
KM2 = {"Q712226": 1, "Q25343": 1e-6, "Q35852": .01, "Q232291": 2.58999}
ROLE = {"P6": "head of government (prime minister, president or mayor)", "P35": "head of state (president, king or queen)", "P169": "CEO"}
MONTHS = "January February March April May June July August September October November December".split()


def get(**params):
    r = requests.get(API, params={"format": "json", **params}, headers=AGENT, timeout=6)
    r.raise_for_status()
    return r.json()


def values(claims, prop):
    """What counts now: the preferred ones, otherwise the ones that haven't ended"""
    good = [c for c in claims.get(prop, []) if c["rank"] != "deprecated" and c["mainsnak"].get("datavalue")]
    best = [c for c in good if c["rank"] == "preferred"] or [c for c in good if "P582" not in c.get("qualifiers", {})]
    return [c["mainsnak"]["datavalue"]["value"] for c in best]


def label(item):
    return get(action="wbgetentities", ids=item, props="labels", languages="en")["entities"][item]["labels"].get("en", {}).get("value")


def day(value):
    """(text, date or None) of a Wikidata time"""
    y, m, d = int(value["time"][1:5]), int(value["time"][6:8]), int(value["time"][9:11])
    if value["time"][0] == "-" or value["precision"] < 9:
        return None, None
    if value["precision"] >= 11:
        return f"{d} {MONTHS[m - 1]} {y}", date(y, m, d)
    return (f"{MONTHS[m - 1]} {y}" if value["precision"] == 10 else str(y)), None


def big(n):
    if n >= 1e9:
        return f"{n / 1e9:.2f}".rstrip("0").rstrip(".") + " billion"
    if n >= 1e6:
        return f"{n / 1e6:.1f}".rstrip("0").rstrip(".") + " million"
    return f"{round(n, -3 if n > 20000 else 0):,.0f}"


def amount(value, units):
    size = units.get(value["unit"].rsplit("/", 1)[-1])
    return float(value["amount"]) * size if size else None


def find(kind, prop, name):
    hits = get(action="wbsearchentities", search=name, language="en", limit=3).get("search", [])
    for hit in hits:
        if hit.get("match", {}).get("type") == "alias" and hit is not hits[0]:
            continue
        claims = get(action="wbgetentities", ids=hit["id"], props="claims")["entities"][hit["id"]].get("claims", {})
        title = hit.get("label") or name
        the = "The " + title if re.match(r"(United|Eiffel|Nile|Moon|Great|Netherlands|Philippines)\b", title) else title
        if kind == "tall" and not claims.get(prop):
            prop_, word = "P2044", "above sea level"
        else:
            prop_, word = prop, "tall"
        got = values(claims, prop_)
        if not got:
            continue
        v = got[0]
        if kind in ("leader", "capital", "currency", "founder"):
            who = [w for w in (label(x["id"]) for x in got[:3 if kind == "founder" else 1]) if w]
            if not who:
                return None
            return {"leader": f"{who[0]} is the {ROLE[prop]} of {the.replace('The ', 'the ')} now.", "capital": f"{who[0]} is the capital of {the.replace('The ', 'the ')}.", "currency": f"It's the {who[0]}.", "founder": f"{the} was founded by {' and '.join(who)}."}[kind]
        if kind == "people":
            return f"{the} has about {big(float(v['amount']))} people."
        if kind in ("tall", "long"):
            m = amount(v, METRES)
            if not m:
                return None
            if "Q5" in [x.get("id") for x in values(claims, "P31")]:
                inches = round(m / .0254)
                return f"{title} is {round(m * 100)} centimetres tall, about {inches // 12} foot {inches % 12}."
            said = f"{m / 1000:,.0f} kilometres" if m >= 20000 or (kind == "long" and m >= 10000) else f"{m:,.0f} metres"
            return f"{the} is {said} {word if kind == 'tall' else 'long'}."
        if kind == "area":
            km = amount(v, KM2)
            return f"{the} covers about {big(km)} square kilometres." if km and km >= 1 else None
        text, when = day(v)
        if not text:
            return None
        if kind == "age":
            if "Q5" not in [x.get("id") for x in values(claims, "P31")]:
                return None  # buildings and countries have no birthday
            if claims.get("P570"):
                gone, _ = day(values(claims, "P570")[0])
                return f"{title} was born on {text} and died on {gone}." if gone and when else None
            if not when:
                return f"{title} was born in {text}."
            now = date.today()
            return f"{title} is {now.year - when.year - ((now.month, now.day) < (when.month, when.day))} years old, born on {text}."
        on = "on" if when else "in"
        return {"born": f"{title} was born {on} {text}.", "died": f"{title} died {on} {text}.", "since": f"{the} was founded {on if when else 'in'} {text}."}[kind]
    return None


def answer(message):
    for pattern, kind in ASK:
        m = pattern.search(message)
        if not m:
            continue
        name = re.sub(r"'s$", "", m.group(1).strip(" .,?!"))
        if not re.search(r"[A-Z]", name) or len(name.split()) > 6 or re.search(r"\b(you|your|my|me|i|we|our|it|this|that|he|she|luna)\b", name, re.I):
            return None
        key = (kind, name.lower())
        if key in known and time.time() - known[key][0] < 7200:
            return known[key][1]
        t = time.time()
        try:
            reply = find(*kind.split(), name)
        except (requests.RequestException, KeyError, ValueError, IndexError) as e:
            print(f"[FACTS] {name}: {e!r}"[:160], flush=True)
            return None
        print(f"[FACTS] {message!r} {time.time() - t:.1f}s: {reply!r}", flush=True)
        if reply:
            known[key] = (time.time(), reply)
        return reply
    return None


def duckduckgo(query):
    """DuckDuckGo's official instant answers, as one more source to read"""
    words = re.sub(r"^\W*(?:who|what|when|where|which|how)(?:'s| is| are| was| were| did| do| does)?\s+(?:the )?", "", query, flags=re.I)
    r = requests.get("https://api.duckduckgo.com/", params={"q": words, "format": "json", "no_html": 1, "skip_disambig": 1}, headers=AGENT, timeout=6)
    r.raise_for_status()
    d = r.json()
    text = d.get("AbstractText") or (d.get("Answer") if isinstance(d.get("Answer"), str) else "")
    return [{"title": d.get("Heading", ""), "body": text[:2000]}] if text else []
