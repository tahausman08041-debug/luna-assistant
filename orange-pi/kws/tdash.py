import sys; sys.path.insert(0,".")
from flask import Flask
import pet_code; pet_code.right=lambda t: t=="1234"
import pet_dash, pet_phone
pet_phone.notify=lambda *a,**k: None
app=Flask(__name__); app.register_blueprint(pet_dash.dash)
pet_dash.setup(lambda t: "echo: "+t, lambda t: "|".join(["on","off","off","on","off","on","on","off","on"]))
c=app.test_client()
ok=lambda x,m: print(("ok  " if x else "BAD ")+m)
ok(c.get("/luna/data").status_code==401,"data locked without login")
ok(c.post("/luna/chat",json={"text":"hi"}).status_code==401,"chat locked without login")
ok(c.post("/luna/login",json={"code":"999"}).status_code==403,"wrong code refused")
r=c.post("/luna/login",json={"code":"1234"}); ok(r.status_code==200,"right code works")
pet_phone.push("Test","hello phone")
r=c.get("/luna/data"); ok(r.status_code==200,"data after login"); d=r.get_json()
print({k:(v if k in ("room","study","locked","away","pushes") else "...") for k,v in d.items()})
r=c.post("/luna/chat",json={"text":"turn on light 2"}).get_json(); ok(r["reply"]=="echo: turn on light 2","chat goes to Luna")
import pet_skills; n=len(pet_skills.data["items"])
c.post("/luna/chat",json={"text":"Dinner is ready","announce":True}); ok(len(pet_skills.data["items"])==n+1 and pet_skills.data["items"][-1]["text"]=="Dinner is ready","announce queued in room")
ok(len(c.get("/luna/data").get_json()["chat"])==2,"chat history kept")
ok(b"Luna" in c.get("/luna").data,"page served")
for i in range(6): c.post("/luna/login",json={"code":"0"})
ok(c.post("/luna/login",json={"code":"1234"}).status_code==429,"slowdown after 5 wrong codes")
for s in ("app","notebook","gadget","hud"):
    r=c.get("/luna?s="+s); ok(r.status_code==200 and ('STYLE="%s"'%s).encode() in r.data,"style "+s)
ok(b'STYLE="hud"' in c.get("/luna").data,"last style remembered")
