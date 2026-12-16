import sys; sys.path.insert(0,".")
import pet_tests as T
T.enabled=lambda n: True
for q in ["What's my test tomorrow?","What test do I have today?","When is my physics test?","When is my next test?","What tests do I have this week?","When are the pre-boards?","What's in my English test?","When is my computer test?","I have a test tomorrow","Turn on the light"]:
    print(q,"->",T.handle(q))
print("live:",T.live())
