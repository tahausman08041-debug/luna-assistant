import re,requests,subprocess,sys,datetime as d
sys.path.insert(0,"/home/orangepi")
src=open("/home/orangepi/llm_server.py").read(); H={"Authorization":"Bearer "+re.search(r"eyJ[\w.-]+",src)[0]}; B=re.search(r"HA_URL\s*=\s*\"([^\"]+)",src)[1]
S={s["entity_id"]:s for s in requests.get(B+"/api/states",headers=H,timeout=10).json()}
t=lambda s: d.datetime.fromisoformat(s["last_changed"]).astimezone().strftime("%T")
for e in ("switch.alex_s_fan_alex_room_switches_1","switch.alex_s_fan_room_light_2","switch.alex_s_fan_room_light_3","switch.alex_s_fan_room_light_4","fan.alex_s_fan_fan","light.the_light_2_2","light.the_light_1_2","switch.homelab_fans_switch_1","binary_sensor.human_presence_sensor_occupancy"):
    s=S.get(e); print(e.split(".")[1],s["state"],"since",t(s)) if s else print(e,"missing")
off=[s for s in S.values() if s["state"]=="unavailable"]; print("unavailable",len(off),"of",len(S)); print("dropped 19:20-19:29:",[s["entity_id"] for s in off if t(s)[:4]=="19:2"][:14])
for n,i in (("panel",18),("bulb1",9),("bulb2",27),("strip",33),("Luna",31),("Dany",201)):
    o=subprocess.run(f"ping -c 5 -i 0.3 -W 1 192.168.1.{i} | grep -o '[0-9.]*% packet loss'; ip neigh show 192.168.1.{i}",shell=True,capture_output=True,text=True).stdout.split("\n"); print(n,o[0],o[1][-45:])
import pet_home as h
h.setup(lambda e: requests.get(B+"/api/states/"+e,headers=H,timeout=10).json(), lambda: requests.get(B+"/api/states",headers=H,timeout=10).json(), lambda f: False)
for q in ("Is the power out?","What's offline?"): print(q,"->",h.handle(q))
