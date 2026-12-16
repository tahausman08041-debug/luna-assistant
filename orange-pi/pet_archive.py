"""Luna's big memory: every chat, event and fact, kept for good and searched when needed. ~/luna_memory.db, at most 5 GB.
When that is ever full, the oldest events go first, then the oldest chats. Facts and diary lines always stay."""
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

FILE = os.path.expanduser("~/luna_memory.db")
LIMIT = 5 * 1024 ** 3
lock = threading.RLock()
SECRET = re.compile(r"\b(pass ?word|passcode|pin( code| number)?|cvv|card number|otp)\b", re.I)
EMPTY = set("a an the is are was were be my your i you me we it its that this what when where who which how why do does did to of in on at for and or about tell told say said talk talked talking ask asked remember "
            "luna please can could have has had am much many name there with from by last first time day today yesterday night morning evening week ago our us ever mention mentioned discuss chat conversation something anything thing things "
            "monday tuesday wednesday thursday friday saturday sunday days earlier just".split())
DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


def db():
    c = sqlite3.connect(FILE, timeout=10)
    c.execute("create table if not exists mem(id integer primary key, at real, kind text, text text)")
    c.execute("create index if not exists mem_at on mem(kind, at)")
    c.execute("create virtual table if not exists words using fts5(text, content='mem', content_rowid='id', tokenize='porter unicode61')")
    return c


def add(kind, text, at=None):
    """kind: event, chat, fact, diary"""
    text = re.sub(r"\s+", " ", text or "").strip()[:1000]
    if not text or SECRET.search(text):
        return
    try:
        with lock:
            c = db()
            with c:
                n = c.execute("insert into mem(at, kind, text) values(?,?,?)", (at or time.time(), kind, text)).lastrowid
                c.execute("insert into words(rowid, text) values(?,?)", (n, text))
            c.close()
    except sqlite3.Error as e:
        print(f"[ARCHIVE ERROR] {e}", flush=True)
    if kind == "event":
        import pet_stats
        pet_stats.add(text, at or time.time())  # also as a row she can count


def when(message, now=None):
    """(from, to) that a question is about, or None: "yesterday", "last night", "this morning", "on Friday", "3 days ago" """
    low, now = message.lower(), now or datetime.now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    span = lambda a, b: (a.timestamp(), b.timestamp())
    if re.search(r"\blast night\b", low):
        return span(day - timedelta(hours=6), day + timedelta(hours=5))
    if "yesterday" in low:
        a = day - timedelta(days=1)
        return span(a + timedelta(hours=12), a + timedelta(hours=24)) if re.search(r"yesterday (evening|afternoon|night)", low) else span(a, a + timedelta(hours=12)) if "yesterday morning" in low else span(a, day)
    if re.search(r"\bthis morning\b", low):
        return span(day + timedelta(hours=4), day + timedelta(hours=12))
    if re.search(r"\b(today|tonight)\b", low):
        return span(day, now)
    m = re.search(r"\b(\d+|two|three|four|five|six|seven) (day|week)s? ago\b", low)
    if m:
        n = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}.get(m.group(1)) or int(m.group(1))
        a = day - timedelta(days=n * (7 if m.group(2) == "week" else 1))
        return span(a, a + timedelta(days=7 if m.group(2) == "week" else 1))
    if re.search(r"\blast week\b", low):
        return span(day - timedelta(days=7), now)
    m = re.search(rf"\b(?:on|last) ({'|'.join(DAYS)})\b", low)
    if m:
        a = day - timedelta(days=(now.weekday() - DAYS.index(m.group(1))) % 7 or 7)
        return span(a, a + timedelta(days=1))
    return None


def search(message, kinds, most=6, span=None):
    """[(at, kind, text)], oldest first: what fits the words of the question best, or the newest if it has no real words"""
    terms = [w for w in re.findall(r"[a-z0-9]{2,}", re.sub(r"'\w+", "", message.lower())) if w not in EMPTY]
    where = f"mem.kind in ({','.join('?' * len(kinds))})" + (" and mem.at between ? and ?" if span else "")
    args = [*kinds, *(span or ())]
    try:
        with lock:
            c = db()
            rows = []
            if terms:
                rows = c.execute(f"select mem.at, mem.kind, mem.text from words join mem on mem.id = words.rowid where words match ? and {where} order by bm25(words) limit ?",
                                 (" OR ".join(f'"{t}"' for t in terms), *args, most)).fetchall()
            elif span or not terms:
                rows = c.execute(f"select mem.at, mem.kind, mem.text from mem where {where} order by mem.at desc limit ?", (*args, most)).fetchall()
            c.close()
        return sorted(rows)
    except sqlite3.Error as e:
        print(f"[ARCHIVE ERROR] {e}", flush=True)
        return []


def count():
    try:
        with lock:
            c = db()
            got = dict(c.execute("select kind, count(*) from mem group by kind").fetchall())
            c.close()
        return got, os.path.getsize(FILE)
    except (sqlite3.Error, OSError):
        return {}, 0


def prune(limit=None):
    """Only when the 5 GB are full: the oldest tenth of the events goes, then of the chats"""
    limit = limit or LIMIT
    if not os.path.exists(FILE) or os.path.getsize(FILE) < limit:
        return 0
    with lock:
        c = db()
        gone = 0
        for kind in ("event", "chat"):
            n = c.execute("select count(*) from mem where kind=?", (kind,)).fetchone()[0]
            if n < 20:
                continue
            with c:
                old = c.execute("select id, text from mem where kind=? order by at limit ?", (kind, max(1, n // 10))).fetchall()
                c.executemany("insert into words(words, rowid, text) values('delete',?,?)", old)
                c.executemany("delete from mem where id=?", [(i,) for i, _ in old])
            gone += len(old)
            break
        c.execute("vacuum")
        c.close()
    print(f"[ARCHIVE] full: {gone} old entries removed", flush=True)
    return gone
