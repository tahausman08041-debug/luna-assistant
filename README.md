# Luna 🌙 — a local voice assistant that lives on your desk

<p align="center"><img src="docs/app-home.jpg" width="260" alt="The Luna app: home"> <img src="docs/app-music.jpg" width="260" alt="The Luna app: music"></p>

Luna is a small desk robot you talk to, like a home-made Jarvis. You say **"Hey Luna"**, she answers with her own voice, switches your room's lights and fan, keeps alarms and timers, helps you study, plays music, guards your room while you're out, and learns your habits.

**Everything runs at home.** No cloud AI, no subscriptions: speech recognition, the AI brain and the voice all run on a small computer in your house. Luna only goes online to look things up.

> Built over a few weeks in December 2026, with help from Claude. It's made for one specific room, so expect to change names, devices and addresses to fit yours.

## What she can do

**Talking**
- "Hey Luna" wake word (works over music too), push-to-talk button as backup
- Natural answers from a local AI (Llama 3.2 3B), with a personality: calm, a little sassy, cares about your studies and sleep
- The AI always gets live facts (what's on, alarms, study timer, music…), so it answers instead of guessing
- Knows your voice: your voice alone unlocks the room
- Web answers (Wikipedia + search), maths, unit conversion, dictionary, school science facts
- Follows up: "I have a physics test tomorrow" → next day "How did the physics test go?"
- Daily diary: "what did I do yesterday?"

**Your room** (through Home Assistant)
- Lights, fan, smart bulbs (colours, brightness), LED strip
- Routines: good night, cozy mode, bright mode, focus mode, disco mode (bulbs dance to the music in sync with Luna's light)
- **Agent mode:** "Get my room ready for studying at 8 and remind me 30 minutes before" becomes a timed plan she carries out
- **Habits:** notices what you switch at the same time every day and offers to automate it
- Presence sensor + mic: lights off when the room is empty, back on when you return
- Restores your room after a power cut, announces power cuts and the inverter battery
- Room electricity estimate ("how much electricity did my room use this week?")

**Security**
- "I'm leaving" locks the room: switches pressed by anyone else flip back, Luna asks "who's there?", visitors need a secret code (or your voice)
- Knock detection: tells you and your phone when someone knocks (door thuds, not claps)
- Backup brain: alarms still ring if the server or WiFi is down
- Night light: a dim warm glow when you get up at night
- Laptop lock when you leave, alerts if someone uses it

**Study**
- Pomodoro study sessions with study lights, phone Do Not Disturb, prayer-time pauses, eye and water breaks
- Class 10 textbook lookups and quizzes, weekly study report
- Your test schedule: "what's my test tomorrow?", a reminder the evening before
- Gym log: "I did legs today", "what should I train today?"

**Daily life**
- Timers, alarms, reminders, lists, notes; sunrise wake-up alarm with birds
- Acapella music, Quran recitation, nature sounds
- Morning report and night report

**The Luna app** (Android)
- Chat, room tiles, music player, study stats and tests, notes, abilities (switch any feature on/off), colour themes
- Hold-to-talk voice messages that play in your room
- Notifications from Luna, instant, on your home WiFi
- Updates itself

## How it fits together

```
 [Luna's body: ESP32-S3]  mic + speaker + RGB light, sits on the desk
        |  WiFi (sound stream, answers)
 [Brain: Orange Pi / any Linux box]
        - wake_server.py   "Hey Luna" (sherpa-onnx) + knock detection
        - stt_server.py    speech to text (faster-whisper)
        - llm_server.py    the script + the AI (Ollama, Llama 3.2 3B) + the app's web page
        - tts_server.py    her voice (Piper)
        |                          |
 [Home Assistant]            [Music server: music_server.py on a 2nd Pi]
  lights, fan, bulbs,          acapellas, Quran, nature sounds
  sensors
```

How a question flows: your voice → Whisper turns it into text → **the script** tries first (instant, exact) → if it isn't sure, **the AI** gets it together with the live facts → Piper speaks the answer.

## Parts

| Part | What I used |
|---|---|
| Body | ESP32-S3 N16R8 dev board (16 MB flash, 8 MB PSRAM) |
| Microphone | INMP441 (I2S) |
| Amplifier | MAX98357A (I2S) |
| Speaker | small 4 Ω speaker (mine is from an old smart speaker) |
| Brain | Orange Pi 4 Pro, 12 GB RAM (a Raspberry Pi 5 8 GB or any Linux PC works) |
| Music server | any Raspberry Pi (optional, can run on the brain) |
| Smart home | Home Assistant with your lights/fan (I use Tuya devices via LocalTuya) |
| Optional | presence sensor, smart bulbs, LED strip on a smart plug |

Tip: give the amplifier a 1000 µF capacitor across VIN/GND and short thick power wires, or it crackles at high volume.

## Folders

- `esp32/desk_pet/` — Luna's firmware (Arduino, ESP32 core 4.x)
- `orange-pi/` — the brain: all the `pet_*.py` skills, the servers, tests in `kws/`
- `dany/` — the music server and its web page, plus the nightly backup script
- `android/` — the Luna app (a small WebView app with notifications)
- `laptop/` — optional Windows helper (lock the laptop, open sites by voice)

See **[SETUP.md](SETUP.md)** to build your own.

## Status

This is a personal project shared as-is. It works well in my room, but it's not a polished product: some parts assume my devices and names. Ideas, issues and pull requests are welcome.

## License

MIT — do what you like with it.
