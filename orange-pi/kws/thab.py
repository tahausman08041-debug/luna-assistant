import sys,time,sqlite3,os
sys.path.insert(0,".")
from datetime import datetime,timedelta
import pet_skills, pet_habits as H
H.DB="/tmp/sth2/test.db"
if os.path.exists(H.DB): os.remove(H.DB)
c=sqlite3.connect(H.DB); c.execute("create table acts (id integer primary key, at real, thing text, action text, value text, who text, note text)")
now=datetime(2026,12,15,18,50)
for i in range(6):   # light 2 on by hand around 7 PM, 6 days
    t=(now-timedelta(days=i)).replace(hour=19,minute=[2,5,10,58 if False else 0,7,12][i])
    c.execute("insert into acts (at,thing,action,who,note) values (?,?,?,?,?)",(t.timestamp(),"light 2","on","person",""))
for i in range(5):   # fan on by voice ~16:30 on 5 days
    t=(now-timedelta(days=i+1)).replace(hour=16,minute=30+i)
    c.execute("insert into acts (at,thing,action,who,note) values (?,?,?,?,?)",(t.timestamp(),"fan","on","Luna",'by you, Luna, because Alex said "turn on the fan"'))
for i in range(6):   # Luna's own (power / leaving) must not count
    t=(now-timedelta(days=i)).replace(hour=8)
    c.execute("insert into acts (at,thing,action,who,note) values (?,?,?,?,?)",(t.timestamp(),"light 1","off","Luna",'by you, Luna, because Alex said "I\'m leaving"'))
c.commit()
ok=lambda c_,m: print(("ok  " if c_ else "BAD ")+m)
found=H.habits(now.timestamp()); print(found)
ok(any(p["thing"]=="light 2" and p["action"]=="on" and 1140<=p["minute"]<=1150 for p in found),"light 2 at ~7 PM found")
ok(any(p["thing"]=="fan" for p in found),"voice fan habit found")
ok(not any(p["thing"]=="light 1" for p in found),"leaving routine not a habit")
H.enabled=lambda n: True
import pet_mind
pet_mind.may_speak=lambda now=None: True; pet_mind.look=lambda now=None: True
rang=[]; pet_skills.add_item=lambda k,a,t="": rang.append(t)
pet_skills.save=lambda: None
pet_skills.data["habits"]={}
import pet_journal; pet_journal.write=lambda *a,**k: None
H.found_cache["at"]=0
r=H.offer(now.timestamp()); ok(r and "light 2" in rang[-1],"offer asked: "+(rang[-1] if rang else ""))
ok(not H.offer(now.timestamp()+60),"only one offer a day")
H.pending["at"]=time.time()
print(H.handle("Yes please")); ok(len(H.store()["autos"])==1,"automation saved")
print(H.handle("What are my automations?"))
print(H.handle("What have you noticed about me?"))
print(H.handle("Turn on the bed strip every day at 9:30 PM")); ok(len(H.store()["autos"])==2,"made by voice")
print(H.handle("turn off the fan every day at 7")); 
print(H.handle("Delete automation 1")); ok(len(H.store()["autos"])==1,"deleted one")
# run due
done=[]; H.switch=lambda e,a: done.append((e,a)); H.state=lambda e: "off"
import pet_guard
pet_skills.data.pop("away",None)
a=H.store()["autos"][0]; a["last"]=""
t=datetime(2026,12,16,21,31).timestamp(); H.run_due(t); ok(done and done[-1][1]=="turn_on","ran at its time "+str(done))
n=len(done); H.run_due(t+30); ok(len(done)==n,"once a day")
a["last"]=""; pet_skills.data["away"]={"at":1}; H.run_due(t); ok(len(done)==n,"skipped while away")
pet_skills.data.pop("away")
print(H.handle("Stop all my automations")); ok(not H.store()["autos"],"all removed")
ok(H.handle("Turn on light 2")is None,"normal command untouched")
