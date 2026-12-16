import sys,time; sys.path.insert(0,".")
from flask import Flask
import pet_code; pet_code.right=lambda t: t=="1234"
import pet_dash, pet_phone, pet_guard, pet_skills
pet_phone.notify=lambda *a,**k: None
app=Flask(__name__); app.register_blueprint(pet_dash.dash)
pet_dash.setup(lambda t:"x", lambda t:"on|off|off|on|off|on|on|off|on")
done=[]; pet_dash.switch=lambda e,a: done.append((e,a))
pet_skills.save=lambda: None
c=app.test_client(); ok=lambda x,m: print(("ok  " if x else "BAD ")+m)
c.post("/luna/login",json={"code":"1234"})
r=c.post("/luna/toggle",json={"name":"bulb 2","on":True}).get_json(); ok(r["ok"] and done[-1]==("light.the_light_1_2","turn_on"),"bulb 2 direct LocalTuya "+str(done[-1:]))
ok("Alex said" in pet_guard.reverting["light.the_light_1_2"][2],"marked as Alex's wish")
r=c.post("/luna/toggle",json={"name":"bulb 1","on":True}).get_json(); ok(r["ok"] and done[-1][0].endswith("room_light_4"),"bulb 1 powers light 4 first")
time.sleep(3.5); ok(done[-1]==("light.the_light_2_2","turn_on"),"then bulb 1 on "+str(done[-1]))
r=c.post("/luna/toggle",json={"name":"fan","on":False}).get_json(); ok(done[-1]==("fan.alex_s_fan_fan","turn_off"),"fan off")
r=c.post("/luna/toggle",json={"name":"bed strip","on":True}).get_json(); ok(done[-1][0]=="switch.homelab_fans_switch_1","strip")
pet_guard.locked=lambda: True; n=len(done)
r=c.post("/luna/toggle",json={"name":"light 1","on":True}).get_json(); ok(not r["ok"] and len(done)==n,"refused while locked")
pet_guard.locked=lambda: False
r=c.post("/luna/accent",json={"color":"blue","luna":True}); ok(pet_skills.data["light"]["hue"]==220,"Luna light follows")
h=pet_skills.data["light"]["hue"]; c.post("/luna/accent",json={"color":"green","luna":False}); ok(pet_skills.data["light"]["hue"]==h,"page only, Luna unchanged")
ok(b'id="dots"' in c.get("/luna").data,"colour picker on page")
