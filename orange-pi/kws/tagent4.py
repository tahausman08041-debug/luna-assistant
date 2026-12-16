import sys,time; sys.path.insert(0,".")
import pet_agent as A, pet_skills, pet_guard, pet_journal
ok=lambda c,m: print(("ok  " if c else "BAD ")+m)
ran=[]; A.run=lambda c: (ran.append(c), "Done.")[1]; A.enabled=lambda n: True
pet_skills.save=lambda: None; pet_journal.write=lambda *a,**k: None
pet_skills.data["plan"]=[]; n0=len(pet_skills.data["items"])
now=time.time()
say=A.carry_out([{"at":now,"command":"play rain sounds"},{"at":now+600,"command":"remind me: get ready"},{"at":now+1200,"command":"focus mode"}],now)
print(say)
ok(ran==["play rain sounds"],"now-step ran")
ok(len(pet_skills.data["items"])==n0+1,"reminder booked")
ok(len(pet_skills.data["plan"])==1,"later step kept")
print(A.handle("What's the plan?"))
A.run_due(now+1250); ok(ran[-1]=="focus mode" and not pet_skills.data["plan"],"later step ran on time")
pet_skills.data["plan"]=[{"at":now,"command":"turn on the fan"}]; pet_guard.away=lambda: {"at":1}
A.run_due(now+5); ok(ran[-1]!="turn on the fan","skipped while away")
pet_guard.away=lambda: None
pet_skills.data["plan"]=[{"at":now+999,"command":"x"}]; print(A.handle("Cancel the plan")); ok(not pet_skills.data["plan"],"cancelled")
ok(not A.asked_for("cozy mode","Set up my room for a movie at 9: lights off"),"no cozy unless asked")
