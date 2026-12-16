import sys; sys.path.insert(0,".")
from datetime import date,timedelta
import pet_diary as D, pet_skills
D.enabled=lambda n: True; D.model=lambda: "llama3.2:3b-instruct-q4_0"; D.options={"num_thread":2}
pet_skills.save=lambda: None
print("facts yesterday:", D.facts(date.today()-timedelta(days=1)))
for q in ["What did I do today?","What did I do yesterday?","What did I do on Monday?","Read my diary","Turn on the light"]:
    print(q,"->",D.handle(q))
print("AI entry:", D.write(date.today()-timedelta(days=1)))
