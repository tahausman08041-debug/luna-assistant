"""Exit 0 = safe to restart: nothing rings within 40 minutes, no sunrise, nobody talked to Luna in the last 2 minutes,
no disco mode and no study session (a restart in the middle leaves the lights half done). Prints why not."""
import json, subprocess, sys, time
import urllib.request

d = json.load(open("/home/orangepi/.pet_skills.json"))
talk = subprocess.run("journalctl -u stt_server -u llm_server --since '-2min' --no-pager | grep -cE 'heard(=| HEY)'",
                      shell=True, capture_output=True, text=True).stdout.strip()
try:
    disco = urllib.request.urlopen("http://127.0.0.1:5005/disco_on", timeout=3).read().decode().strip() == "1"
except Exception:
    disco = False
why = [w for w, bad in [
    ("something rings soon", any(0 < i["at"] - time.time() < 2400 for i in d["items"])),
    ("sunrise", (d.get("sunrise") or {}).get("at", 0) > time.time()),
    ("talking", talk != "0"),
    ("disco", disco),
    ("studying", any(i.get("kind") == "study" for i in d["items"])),
] if bad]
if why:
    print("not now:", ", ".join(why))
sys.exit(1 if why else 0)
