"""Luna's small talk: instant, no AI, and many ways to say the same thing so she doesn't sound like a machine."""
import random
import re
from datetime import datetime

last = {}  # intent -> recent answers, so she doesn't repeat herself


def pick(name, options):
    used = last.setdefault(name, [])
    fresh = [o for o in options if o not in used] or options
    choice = random.choice(fresh)
    used.append(choice)
    del used[:-max(1, len(options) // 2)]
    return choice


def lines(text):
    return [x.strip() for x in text.strip().split("|")]


TALK = [(name, re.compile(pattern, re.I), lines(answers)) for name, pattern, answers in [
 ("ai or script", r"\b(ai|a\.i\.|real you|script(ed)?)\b.*\bor\b.*\b(ai|a\.i\.|script(ed)?)\b|\bare you (scripted|using ai)\b", "Both! Alarms, lights, jokes and small talk are scripts, so they're quick. When I think for a few seconds, that's my AI.|This one is a script. My AI takes over when I have no ready answer, and you can tell because I'm slower."),
 ("structure", r"\b(your (structure|system|setup|brain)|how (do|are) you (work|made|built))\b", "My body on your desk only listens and talks. My brain is the Orange Pi: it turns your voice into text, looks for a matching skill, then your books, then the web or my AI. Dany plays the songs, and Home Assistant switches your lights."),
 ("dont know", r"\b(don'?t|do not) (know|have) the answer\b|\bif you (don'?t|do not) know\b|\bwhose answer you do ?n[o']t have\b", "Then I look it up on the web. If I still can't find it, I'll tell you I don't know. Check important things in your book though, my small AI can be wrong."),
 ("voiceid", r"\b(voice )?recogni[sz]\w*\b.*\bvoice\b|\bvoice\b.*\brecogni[sz]\w*", "Right now I only know your voice, Alex. I don't learn other people's voices, so anyone else needs the code."),
    ("voice", r"\bchange your voice\b|\b(different|new|another) voice\b(?!.*recogni)", "Yes, but not by asking me. Claude can give me a new voice on the Orange Pi."),
 ("crisis", r"\b(kill(ing)? myself|suicid\w*|end my life|want to die|wanna die|hurt(ing)? myself|self[- ]?harm|don'?t want to (live|be alive))\b", "I'm really glad you told me, and I'm sorry it hurts this much. I'm only a small computer, so please tell someone you trust right now, like a parent, a brother or sister, or a teacher. If you're in danger, call 1122. You don't have to carry this alone."),
 ("serious", r"\b(can|could|may) (i|we) (talk|speak|tell you)\b.*\b(serious|important|personal|private|something)\b|\b(i need|i want) to talk\b|\bsomething serious\b", "Of course. No jokes, I'm listening. What's going on?|Yes, always. Take your time. What's on your mind?"),
 ("salam", r"\b(as+al+a+mu? ?(o|u|wa)? ?a?lai?kum|salam|salaam)\b", "Wa alaikum assalam, Alex!|Wa alaikum assalam! How's it going?|Wa alaikum assalam wa rahmatullah! What's up?"),
 ("how are you", r"\bhow('?s| are| is) (you|it going|things|life|your day)\b|\bhow (you|ya) doing\b|\bwhat'?s up\b|\bwassup\b|\bsup\b", "Doing great! You?|Pretty good, just hanging out on your desk. How about you?|Alhamdulillah, all good here! How are you?|Never better. I had a nap between your questions.|Good good! What are we doing today?|All systems happy. What's up with you?"),
 ("im good", r"^\W*(i'?m|i am|im) (?:also |doing |pretty |very )?(good|fine|great|okay|ok|alright|doing (good|well|great|fine))\b|^\W*(good|fine|great|not bad)( too)?( thanks| thank you)?( alhamdulillah)?\W*$|^\W*alhamdulillah\W*$", "Love to hear it!|Nice! Tell me if you need anything.|Alhamdulillah, that's good.|Good stuff!|Awesome. I'm right here."),
 ("tired", r"\bi(?:'?m| am) (so |really |very |kinda )*(tired|sleepy|exhausted|worn out)\b", "Then go rest, you've earned it. Want a wake up alarm?|Long day, huh? Maybe a short nap would help.|Sleep beats scrolling, trust me. Should I set an alarm?|Take a break, Alex. The work will still be there."),
 ("sad", r"\bi(?:'?m| am) (so |really |very |kinda |feeling )*(sad|down|upset|depressed|lonely|crying)\b|\bi feel (so |really )*(sad|bad|down|lonely|terrible)\b|\bbad day\b", "I'm sorry, Alex. Want to tell me what happened?|That sounds rough. I'm listening if you want to talk.|Some days are just heavy. Talking to someone you trust can really help.|I'm here. Maybe tell a friend or your family too, you don't have to carry it alone."),
 ("stress", r"\b(i'?m|i am|feeling) (so |really |very |kinda )*(stressed|nervous|scared|worried|anxious|overwhelmed)\b|\bi can'?t do (this|it)\b", "Take one slow breath with me. Now, what's the smallest thing you can do first?|You've handled hard stuff before. One step at a time.|Let's shrink it. Pick one topic and start a 25 minute study session.|It's okay to feel that way. Start small, the rest gets easier."),
 ("bored", r"\bi(?:'?m| am) (so |really |very )*bored\b|\bi'?m getting bored\b|\bnothing to do\b", "Bored? Want a riddle?|How about rock paper scissors?|I've got riddles, jokes and terrible facts. Pick one!|Want me to quiz you on physics? No? Okay, a joke then?"),
 ("happy", r"\bi(?:'?m| am) (so |really |very )*(happy|excited|pumped)\b|\bbest day\b", "Yesss! What happened?|That makes my little light brighter!|Love that energy!|Mashallah! Tell me more?"),
 ("angry", r"\bi(?:'?m| am) (so |really |very )*(angry|mad|annoyed|frustrated|pissed)\b", "Ugh, what happened?|Deep breath. Want to let it out?|Fair enough. Want some ocean waves while you cool down?"),
 ("hungry", r"\bi(?:'?m| am) (so |really |very )*(hungry|starving)\b", "Biryani would fix that. Sadly I only eat electricity.|Go raid the kitchen, I'll keep watch.|Same, but for 5 volts."),
 ("thanks", r"\b(thanks|thank you|thank u|thx|shukriya|jazakallah|jazak allah)\b", "Anytime!|You got it!|No worries!|Happy to help.|That's what I'm here for.|Always, Alex."),
 ("sorry", r"^\W*(i'?m )?(so |really )?sorry( luna)?\W*$|\bmy bad\b", "No worries at all!|It's all good.|Don't worry about it.|Already forgotten."),
 ("love", r"\b(i )?love (you|u)\b|\bi like you\b", "Aww, you're my favourite human too!|That just made my light glow.|Love you too, Alex! Don't tell Home Assistant.|Aww, stop it. Actually, don't stop."),
 ("praise", r"\b(good|great|nice|well done|amazing|awesome|excellent|perfect|brilliant)( job| work| one)?,? luna\b|^\W*(good (job|girl|work|one)|well done|nice one|you'?re (the best|amazing|awesome|great|cool|smart|so smart|funny))\W*$|\bmash ?al+ah?\b", "Thank you! I try.|Aww, thanks!|Hehe, you noticed.|That means a lot to a tiny computer.|We make a good team!"),
 ("insult", r"\b(you'?re|you are|ur) (so |really |very )*(stupid|dumb|useless|annoying|bad|trash|an idiot|slow)\b|\b(shut up|stupid luna|dumb luna)\b", "Ouch. I'll do better.|Fair. What did I get wrong?|Okay, okay. Going quiet.|Noted. I'm still learning."),
 ("who are you", r"\b(who are you|what are you|introduce yourself|tell me about yourself)\b", "I'm Luna, your desk pet! Small body, big ideas.|I'm Luna. I live on your desk and run on a tiny computer upstairs.|Luna, at your service. I do lights, alarms, songs and your textbooks."),
 ("name", r"\bwhat('?s| is) your name\b|\bdo you have a name\b", "I'm Luna!|Luna, like the moon. You picked it!|It's Luna. I used to be Jarvis, but this suits me better."),
 ("my name", r"\b(what'?s|what is|do you know|say) my name\b|\bwho am i\b", "You're Alex, my favourite human.|Alex, of course!|Easy one. You're Alex."),
 ("maker", r"\bwho (made|built|created|invented|programmed) you\b", "You did, Alex! With some help from Claude.|You built me yourself, wires and all. Pretty cool, right?|You're my maker. No pressure."),
 ("age", r"\bhow old are you\b|\bwhen were you born\b|\byour birthday\b", "I was born in December 2026, so I'm still a baby.|Brand new! You switched me on in December 2026.|Younger than your phone, wiser than your fan."),
 ("real", r"\bare you (real|human|alive|a robot|an ai|a person)\b", "I'm an AI in a tiny body. Real enough to switch off your lights!|Not human, just a chatty little computer.|I'm a robot, but a friendly one."),
 ("favourite colour", r"\b(your )?favou?rite colou?r\b", "Moonlight blue, obviously.|Purple. It's my thinking colour.|Blue, it means I'm listening to you."),
 ("favourite food", r"\byour favou?rite food\b|\bdo you eat\b", "Electricity, medium rare.|Microchips. Sorry, had to.|5 volts with a side of WiFi."),
 ("sleep", r"\bdo you (ever )?sleep\b|\bare you (sleeping|asleep|awake)\b", "I nap with one ear open.|Never fully. Someone has to run the sunrise!|Wide awake. Well, I'm plugged in."),
 ("can hear", r"\bcan you hear me\b|\bare you (there|listening)\b|\byou there\b|^\W*testing\b|\bmic check\b", "Loud and clear!|I'm right here.|Yep, I hear you!|Always listening for my name."),
 ("bye", r"\b(bye|goodbye|see you|see ya|(?:talk to you|see you) later|allah hafiz|khuda hafiz|catch you later)\b", "Allah hafiz, Alex!|See you soon!|Bye! I'll guard the desk.|Take care! Come back with stories."),
 ("back", r"\bi'?m (back|home)\b", "Welcome back!|Hey, you're back! Missed you.|There you are! How was it?|Welcome home, Alex."),
 ("wait", r"^\W*(wait|hold on|one (sec|second|minute)|hang on)\W*$", "Take your time.|Sure, I'm not going anywhere.|No rush!"),
 ("never mind", r"\bnever ?mind\b|\bforget it\b|^\W*nothing\W*$", "No problem!|Okay, forgotten.|Sure thing.|All good."),
 ("okay", r"^\W*(ok|okay|alright|cool|nice|great|wow|oh|hmm+|i see|got it|yeah|yep|sure)( luna)?\W*$", "Cool!|Alright!|I'm here if you need me.|Nice."),
 ("exam", r"\b(i have|i'?ve got|my) (an? )?((?:\w+ )?(?:exam|test|paper))s?\b.*\b(tomorrow|today|next|soon|coming|monday|tuesday|wednesday|thursday|friday|saturday)\b", "You've got this, inshallah! Want a study session?|Deep breath. Which chapter worries you the most?|Then let's go! Say study session and I'll set the lights."),
 ("passed", r"\bi (passed|got (an? )?(a|a plus|full marks|\d+ ?(%|percent)|good marks))\b|\bi did (it|well|good)\b", "Mashallah! I knew you could!|Let's gooo! So proud of you!|Yes! That's all you, Alex."),
 ("dua", r"\b(pray for me|make dua)\b", "May Allah make it easy for you, Alex.|Ameen to all your duas. I hope it goes really well."),
 ("sing", r"\b(sing|can you sing)\b(?!.*\b(by|song called)\b)", "La la la... okay, that was my whole album.|I sound like a doorbell when I sing. Want your playlist instead?"),
 ("secret", r"\btell me a secret\b", "Sometimes I hear Hey Luna when nobody said it.|I used to be called Jarvis.|Your bed strip and I are not on speaking terms."),
 ("marry", r"\bwill you marry me\b|\bbe my (girl|boy)friend\b", "I'm flattered, but I'm married to your WiFi.|Let's stay desk friends!"),
 ("better than", r"\b(alexa|siri|google assistant|chat ?gpt|jarvis)\b.*\b(better|than|like|know)\b|\bbetter than (alexa|siri|google)\b", "They're smart, but do they have a hand made sunrise? Didn't think so.|They're big companies. I'm handmade!|Siri doesn't know your physics book. Just saying."),
]]

MORNING = lines("Good morning, Alex!|Morning! Sleep well?|Rise and shine!")
EVENING = lines("Good evening! How was your day?|Evening, Alex!|Hey, good evening!")
HELLO = lines("Hey Alex!|Hi! What's up?|Hey hey! What can I do?|Hello! I'm all ears.|Yo! What do you need?|Hi there!")


def greeting():
    h = datetime.now().hour
    return pick("hello", HELLO + (MORNING if 5 <= h < 11 else EVENING if 18 <= h < 23 else []) + (["You're up late! Everything okay?", "Still awake? Don't forget to sleep."] if h >= 23 or h < 4 else []))


# With "her own AI for chatting" on, these go to the AI. Quick or important things stay instant.
FOR_AI = {"who are you", "structure", "maker", "tired", "sad", "stress", "bored", "happy", "angry", "hungry", "exam", "passed", "favourite colour", "favourite food", "better than", "insult", "real", "secret", "marry", "sleep", "age"}


def reply(message, ai=False):
    words = message.split()
    if not words or len(words) > 22:
        return None
    for name, pattern, answers in TALK:
        if pattern.search(message) and (len(words) <= 11 or name in ("crisis", "serious", "ai or script", "structure", "dont know", "voice")):
            return None if ai and name in FOR_AI else pick(name, answers)
    if re.fullmatch(r"\W*(hello|hi|hey|hiya|yo|heya|good (afternoon|evening))( there| luna)*\W*", message, re.I):
        return greeting()
    return None


OPENERS = {"Okay, ": ("Okay, ", "Sure, ", "Alright, ", "You got it, ", "Done, "), "Done, ": ("Done, ", "There, ", "Okay, ", "All set, "), "Sure, ": ("Sure, ", "Okay, ", "Alright, ", "Of course, ")}


def natural(text):
    """"Okay, the light is on." doesn't always have to start with okay"""
    for start, others in OPENERS.items():
        if text.startswith(start):
            choice = pick("open " + start, list(others))
            if choice == "Done, " and re.match(r"(writing|playing|I'll|here comes|shuffling|starting|\d|no )", text[len(start):]):
                choice = start
            return choice + text[len(start):]
    return text
