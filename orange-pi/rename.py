import re
def sub(f, pairs):
    s=open(f).read()
    for a,b,n in pairs:
        assert s.count(a)==n,(f,a,s.count(a)); s=s.replace(a,b)
    open(f,"w").write(s)
sub("llm_server.py",[("I\x27m Jarvis","I\x27m Lunaria",2),("\"Jarvis! Nice","\"Lunaria! Nice",2),("You are Jarvis,","You are Lunaria,",1),
 ("?\\W*jarvis\\b[","?\\W*(?:lunaria|lunari?a?h?|luneria|lunarea|lunar ?ia|jarvis)\\b[",1)])
sub("pet_panel.py",[("Hey Jarvis (no button)","Hey Lunaria (no button)",1),("Say \\\"Hey Jarvis\\\"","Say \\\"Hey Lunaria\\\"",1)])
sub("stt_server.py",[("PROMPT = (\"Turn on","PROMPT = (\"Hey Lunaria. Turn on",1)])
