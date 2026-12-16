# Runs many phrases through the desk pet with every switch, the music server and the AI disabled.
# Usage: python3 ~/model_test/phrase_test.py
import os, sys, tempfile
home=os.path.expanduser("~"); tmp=tempfile.mkdtemp(); sys.path[:0]=[home,tmp]
src=open(home+"/llm_server.py").read(); open(tmp+"/llm_check.py","w").write(src[:src.index("\npet_home.setup(")])
import llm_check as m, pet_skills as s, pet_more, pet_home, pet_panel, requests
s.DATA_FILE=tmp+"/data.json"; s.data.clear(); s.data.update({"items":[],"lists":{},"light":{"hue":190,"sat":100,"mode":"breathe"}})
import pet_archive; pet_archive.FILE=tmp+'/m.db'
import pet_journal; pet_journal.FILE=tmp+"/events.json"; pet_journal.events.clear()
calls=[]; realget=requests.get; realpost=requests.post
m.execute_action=lambda *a: calls.append(a[0].split(".")[1]+":"+a[2]); m.ha_set=lambda v,e,**d: calls.append(e.split(".")[1]+":"+v+str(d))
class R: text="ok"; status_code=200; raise_for_status=staticmethod(lambda:None); json=staticmethod(lambda:{})
def post(u,*a,**k):
    if ":5006" in u: calls.append("music"+u.split("5006")[1]+str(k.get("params") or k.get("json") or "")); return R
    if "11434" in u: calls.append("AI"); raise requests.Timeout("ai")
    if "/api/template" in u or "get_forecasts" in u: return realpost(u,*a,**k)
    raise SystemExit("BLOCKED "+u)
requests.post=post; m.web_search=lambda *a,**k:[]
import pet_web, pet_study
pet_study.light=lambda d: calls.append('LIGHT %s'%d['color_temp_kelvin'])
pet_study.lights_back=lambda: calls.append('LIGHTS BACK')
pet_study.lights_start=lambda: calls.append('LIGHTS WHITE')
pet_web.setup(lambda *a: calls.append('WEB') or [], lambda: 'x', {})
import pet_sunrise
pet_sunrise.enabled=lambda: True
pet_sunrise.test=lambda n=60: calls.append('SUNRISE TEST')
import pet_routines, pet_phone
pet_phone.setup(lambda s,d: calls.append("RING "+s))
pet_routines.setup(lambda e,a: calls.append(e+":"+a), lambda e,k: calls.append(e+":"+str(k)), lambda e: {"state":"on"}); pet_routines.requests.post=post
pet_home.read=m.ha_state; pet_home.all_states=lambda: realget(m.HA_URL+"/api/states",headers=m.HEADERS,timeout=10).json(); pet_home.enabled=lambda f:False
pet_more.weather=lambda:"(weather)"; pet_more.location=lambda:(51.5074,-0.1278); pet_more.enabled=lambda f:f=="hanafi_asr"
T="""Turn on the light.|Two.|Turn off all the lights.|Turn on light 2.|Turn off light 3 and turn on the fan.|Set the fan to 70%.|Fan speed 3.|Turn the fan down.|Make the lights warm.|Dim bulb 1.|Turn on the bed lights.|Turn off the AC.|Turn off the main breaker.|Turn off Abu's room fan.|Switch off the fridge.|Turn off the fan in 30 minutes.|Cancel that.|Turn off light 2 at 11 pm.|Set an alarm for 7 a.m.|Cancel the alarm.|Set a timer for 5 minutes.|How long is left?|How much time is left on the timer?|Stop the timer.|Remind me to turn off the fan at 10.|Remind me to pray Isha in 10 minutes.|Volume up.|Set volume to 30%.|Turn it up.|Louder.|Play my playlist.|Play let down.|Skip.|Stop.|Stop the music in 10 minutes.|What's playing?|Play a guessing game.|50.|I give up.|What time is it?|What time is it in Dubai?|What's the date?|What's the weather?|Will it rain tomorrow?|What's the weather in Karachi?|Is the power out?|How much battery is left?|Is the fridge on?|When is Asr?|What's the next prayer?|Who is Imran Khan?|What is a transistor?|What is the capital of Japan?|How far is your city from Karachi?|100 dollars in rupees.|What's 20% of 350?|How many grams in a tola?|Spell rhythm.|Define inertia.|Tell me a joke.|Tell me a fun fact.|What's the news?|Add eggs to my shopping list.|What's on my shopping list?|Good morning.|Good night.|Goodnight Luna.|I'm going to sleep.|Cozy mode.|Cosy mode please.|Bright mode.|How do I get a good night's sleep?|Change your light to red.|What's your name?|Thank you.|Why is the sky blue?|I feel sad.|Never mind.|Wake up alarm.|Like 140 watt PM.|Wake up alarm.|Uhh...|Banana.|630 am|Regular alarm.|No. No. Gansalola. Alarms.|Cancel all alarm alarms. I don't want an alarm.|Rock paper scissors.|Scissors. Scissors.|Um, rock!|Wake up alarm.|7.|Set a wake up alarm for 6.30 am.|Regular alarm.|8 am.|Set a regular alarm for 9 pm.|Wake me up at 5 am.|What alarms do I have?|Cancel all alarms.|Test the wake up alarm for 5 minutes.|Test wake-up alarm.|I woke up late today|I'm awake.|I am up|Wake up.|Study session.|How long is left in my study session?|Start a pomodoro.|End study session.|Set a gentle alarm.|7.|Gentle alarm.|Half past six.|Gentle alarm|6.30 in the morning|Gentle alarm|seven fifteen a.m.|Gentle alarm|In 5 minutes.|Gentle alarm.|Turn on light 2.|Never mind.|Set an alarm.|8 pm.|What alarms do I have?|Cancel all alarms.|7.|Set a gentle alarm for 11.39 pm.|Gentle alarm at 7 a.m.|What alarms do I have?|Cancel my alarms.|Set a normal alarm for 8.|Test the gentle alarm.|Test the gentle alarm for 5 minutes.|Test gentle wake in five minutes|Take a quiz off me from physics chapter 10.|Stop quiz.|What is the electronic configuration of CACL2?|How tall is Burj Khalifa?|Who is the president of America?|What's your favourite colour?|How was your day?|What should I eat?|Search the web for cat facts.|Play campfire sounds.|Play birds.|Play cricket sounds.|Play brown noise for 10 minutes.|Play waves.|Turn off the birds.|Play Fireflies.|Turn off surah.|Sturn off the surah.|Stop the Quran.|Turn off the recitation.|Turn off the rain.|Stop the white noise.|Turn off the music.|Stop.|Wake me up gently at 7 am.|Play Surah Yaseen.|Send my shopping list to my phone.|Where's my phone?|Found it.|I can't find my phone.|Stop.|What is a phone?|My phone is red.|Play white noise.|Play rain sounds for 30 minutes.|Play ocean waves.|Play some relaxing sounds.|Will it rain today?|What's the Islamic date?|Tell me a riddle.|Is it a banana?|I give up.|Rock paper scissors.|Rock.|Paper.|Would you rather?|Play Let It Happen.|What is rock?|How do I play cricket?|What is thermal expansion?|Is echo cut from the exam?|What is cut from physics chapter 14?|Quiz me on physics chapter 10.|Set volume to 20%.|Stop quiz.|Volume to 25%.|I said 25.|Turn volume 2.25.|Up.|Bride mode.|Cozy board.|Cozy blood.|Light the bright mode.|Make bulb 1 red.|What's the electronic configuration of NACL?|Electronic configuration of salt.|What is the electron configuration of iron?|Electronic configuration of copper|What's the atomic number of gold?|What is the atomic mass of oxygen?|What's the symbol for potassium?|Which element has atomic number 17?|Turn on the iron|Who was Isaac Newton?|What is photosynthesis?""".split("|")
for t in T:
    calls.clear()
    try: r=m.voice_reply(t)
    except SystemExit as e: r=(str(e),"!!!")
    except Exception as e: r=(repr(e),"!!!")
    __import__("time").sleep(2.6 if r[1]=="routine" else .1 if r[1]=="setting" else 0)
    print(f"{t:40}[{r[1]}] {r[0][:105]}  {calls or ''}")
