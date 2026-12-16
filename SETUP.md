# Setting up your own Luna

This is a rough guide: Luna was built for one room, so plan an afternoon of adapting things. The owner's name in the code is **Alex**: search and replace it with yours.

## 1. What to change first

| What | Where |
|---|---|
| Your name ("Alex") | everywhere (search & replace) |
| WiFi name and password | `esp32/desk_pet/desk_pet.ino` (`WIFI_PASS`, the network names) |
| Brain address (192.168.1.202) | `desk_pet.ino`, `android/src/.../MainActivity.java`, `AlertService.java` |
| Home Assistant address and token | `orange-pi/llm_server.py` (`HA_URL`, `HA_TOKEN` = a long-lived token from your HA profile) |
| Your devices | `orange-pi/pet_routines.py` (`LIGHT`, `STRIP`, `MY_BULBS`), entity names in `llm_server.py` |
| Your phone for notifications | `orange-pi/pet_phone.py` (`PHONE` = your HA mobile app notify service) |
| Your location (prayer times, weather) | `orange-pi/pet_more.py` (coordinates, set to London as an example) |
| Music server address | `orange-pi/llm_server.py` (`MUSIC_URL`), `pet_dash.py` (`MUSIC`) |

## 2. The brain (Orange Pi / Raspberry Pi 5 / Linux PC)

1. Install [Ollama](https://ollama.com) and pull the model: `ollama pull llama3.2:3b-instruct-q4_0`
2. Python 3.10+ with: `pip install flask requests rapidfuzz numpy scipy`
3. Speech to text: a venv with `faster-whisper` (base.en model) for `stt_server.py`
4. Voice: a venv with [Piper](https://github.com/rhasspy/piper) and a voice (e.g. `en_US-hfc_female-medium`) for `tts_server.py`
5. Wake word: a venv with `sherpa-onnx`, a keyword-spotting model in `~/kws/model`, for `wake_server.py`
6. Optional voice ID: the 3D-Speaker CAM++ English model from the sherpa-onnx releases for `voiceid_server.py`
7. Copy `orange-pi/*.py` to the home folder and create systemd services for `llm_server.py`, `stt_server.py`, `tts_server.py` (examples in `services.txt`)
8. Set the room code once: `python3 pet_code.py` (only a salted hash is stored)
9. Control panel: `http://BRAIN-IP:5005/panel` — every feature has an on/off switch. The app page is `http://BRAIN-IP:5005/luna`.

Run the tests after changes: `python3 model_test/phrase_test.py` (70 phrases, nothing gets switched).

## 3. The body (ESP32-S3)

Wiring (female-female jumpers):

| Part | Pin → ESP32-S3 |
|---|---|
| MAX98357A | VIN→5V, GND→GND, BCLK→GPIO4, LRC→GPIO5, DIN→GPIO6, SD→3V3 |
| INMP441 | VDD→3V3, GND→GND, SCK→GPIO7, WS→GPIO15, SD→GPIO16, L/R→GND |

Build with Arduino CLI (ESP32 core 4.x, library ESP8266Audio):

```
arduino-cli compile --fqbn esp32:esp32:esp32s3:PSRAM=opi,FlashSize=16M,PartitionScheme=app3M_fat9M_16MB esp32/desk_pet
arduino-cli upload -p COMx --fqbn esp32:esp32:esp32s3:PSRAM=opi,FlashSize=16M,PartitionScheme=app3M_fat9M_16MB esp32/desk_pet
```

Hold BOOT to talk until "Hey Luna" is switched on in the panel.

## 4. Music server (optional)

`dany/music_server.py` (Flask + yt-dlp) streams raw PCM to Luna. It only plays songs whose titles say acapella / vocals only — change `VOCALS_ONLY` if you want other music. Song page: `http://MUSIC-IP:5006`.

## 5. The app (optional)

The app in `android/` is a small WebView around the `/luna` page plus a notification service. Build it with the Android SDK (build-tools 34): `aapt2` → `javac` → `d8` → `zipalign` → `apksigner`, or put the files into an Android Studio project. Change the brain address in the two Java files first.

## 6. Backups

`dany/luna-backup.sh` copies Luna's memory, settings and code from the brain every night (cron at 3 AM, keeps 14 days).
