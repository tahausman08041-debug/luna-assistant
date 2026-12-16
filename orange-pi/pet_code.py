"""The secret code for "Alex, is that you?". Only a salted hash is stored (~/.luna_code), and the code is masked in every log.
Set it with:  python3 pet_code.py   (it asks; nothing is shown)"""
import hashlib
import hmac
import json
import os
import re

FILE = os.path.expanduser("~/.luna_code")
WORDS = {"zero": "0", "oh": "0", "o": "0", "one": "1", "two": "2", "to": "2", "too": "2", "three": "3", "four": "4", "for": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "ate": "8", "nine": "9"}
TOKEN = re.compile(r"\d|\b(?:" + "|".join(WORDS) + r")\b", re.I)


def scramble(code, salt):
    return hashlib.pbkdf2_hmac("sha256", code.lstrip("0").encode(), bytes.fromhex(salt), 60000).hex()


def stored():
    try:
        with open(FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(code):
    salt = os.urandom(16).hex()
    with open(FILE, "w") as f:
        json.dump({"salt": salt, "hash": scramble(code, salt), "length": len(code)}, f)
    os.chmod(FILE, 0o600)


def digits(text):
    """"one two, three four" -> "1234" """
    return "".join(WORDS.get(t.lower(), t) for t in TOKEN.findall(text))


def right(text):
    """Is the code in this sentence? Whisper sometimes drops a zero in front."""
    s = stored()
    if not s:
        return False
    d, n = digits(text), s["length"]
    tries = {d} | {d[i:i + n] for i in range(max(0, len(d) - n) + 1)}
    real = re.sub(r"\D", "", text)  # "it is me for 1234": only the real digits
    tries |= {real} | {real[i:i + n] for i in range(max(0, len(real) - n) + 1)}
    return any(t and len(t) <= n and len(t) >= n - 1 and hmac.compare_digest(scramble(t, s["salt"]), s["hash"]) for t in list(tries)[:12])


def mask(text):
    """For logs and memory"""
    return TOKEN.sub("*", text) if text and len(digits(text)) >= 3 and right(text) else text


if __name__ == "__main__":
    import getpass
    new = getpass.getpass("New code (numbers, at least 4): ")
    if re.fullmatch(r"\d{4,8}", new) and new == getpass.getpass("Once more: "):
        save(new)
        print("Saved.")
    else:
        print("Not saved: 4 to 8 numbers, twice the same.")
