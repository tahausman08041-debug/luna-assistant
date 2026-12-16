import sys; sys.path.insert(0,".")
import pet_gym as G, pet_skills
G.enabled=lambda n: True; pet_skills.save=lambda: None; pet_skills.data["gym"]={}
for q in ["What should I train today?","I did chest and triceps today","Log bench press 40 kg 3 sets of 10","I did bench press 45 kg","What's my best bench press?",
          "I weigh 62 kg","How much do I weigh?","When did I last train chest?","What did I do at the gym last time?","How many times did I go to the gym this week?",
          "What should I train today?","I'm going to the gym","I'm back","Turn on the fan","I'm 16 years old"]:
    print(q,"->",G.handle(q))
print("live:",G.live())
