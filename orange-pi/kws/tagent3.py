import sys,time,re; sys.path.insert(0,".")
from datetime import datetime
import pet_agent as A
src=open("llm_server.py").read()
ns={"re":re}; exec(re.search(r"^MAY_DO = re.compile\(.*?\n.*?\n", src, re.S|re.M).group(0), ns)
A.allowed=ns["MAY_DO"]; A.model=lambda: "llama3.2:3b-instruct-q4_0"; A.options={"num_thread":2}
now=datetime.now().replace(hour=19,minute=0,second=0).timestamp()
for m in ["at 8","at 10","by 6:15","at 9 pm","for 30 minutes","at 7"]: print(m,"->",A.clock_times(m,now))
for m in ["Get my room ready for studying at 8 and remind me 30 minutes before",
          "In 20 minutes make it cozy and turn the fan off, then good night at 11",
          "At 10 turn off the lights and play rain sounds, and wake me up at 6:15",
          "Set up my room for a movie at 9: lights off, bulb 2 purple, fan on"]:
    t=time.time(); steps=A.make_plan(m, now)
    print(round(time.time()-t,1),"s", m); [print("   ", datetime.fromtimestamp(s["at"]).strftime("%a %H:%M"), "|", s["command"]) for s in steps]
