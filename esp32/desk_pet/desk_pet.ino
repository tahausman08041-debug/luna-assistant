// Desk pet: hold BOOT, ask something, let go -> it answers out loud.
// The Orange Pi does the thinking: POST the recording to /talk, get a spoken WAV back.
// It also plays songs from the music server on Dany ("play ...", or http://192.168.1.201:5006).
// Build with PSRAM=opi:  esp32:esp32:esp32s3:PSRAM=opi
// LED: off at rest. Blue = listening (follows your voice), purple/pink = thinking,
// its own colour flickering = talking, flowing colours = music, flashing = timer or alarm, red = problem
#include <WiFi.h>
#include <HTTPClient.h>
#include <freertos/stream_buffer.h>
#include <freertos/idf_additions.h>
#include <ESP_I2S.h>
#include <math.h>

const char *WIFI_NAMES[] = {"MyWiFi", "Alex"};  // tried in this order (Alex's choice), same password on both
const char *WIFI_PASS = "PUT_WIFI_PASSWORD_HERE";
const char *TALK_URL = "http://192.168.1.202:5008/talk_stream";
const char *TTS_URL = "http://192.168.1.202:5007/tts?text=";
const char *DUE_URL = "http://192.168.1.202:5005/due";
const char *DISCO_URL = "http://192.168.1.202:5005/disco_led";
const char *WAKE_HOST = "192.168.1.202";
const int WAKE_PORT = 5010;
const char *MUSIC_STATUS_URL = "http://192.168.1.201:5006/status";
const char *MUSIC_FINISHED_URL = "http://192.168.1.201:5006/finished?v=";

const int SPK_BCLK = 4, SPK_WS = 5, SPK_DOUT = 6;
const int MIC_SCK = 7, MIC_WS = 15, MIC_SD = 16;
const int BUTTON = 0;                     // BOOT button, pressed = LOW

const uint32_t MIC_RATE = 16000;          // what Whisper wants
const uint32_t SPK_RATE = 22050;          // what Piper sends
const size_t MAX_SAMPLES = MIC_RATE * 15; // longest question: 15 s

I2SClass mic, spk;
uint8_t *wavOut;                          // 44 byte WAV header + recording
int16_t *rec;                             // the recording inside wavOut

// ---- Light ----
// A small task animates the LED, so it keeps moving whatever the rest is doing.
enum Mood { IDLE, LISTENING, THINKING, TALKING, MUSIC, RINGING, TROUBLE };
volatile Mood mood = IDLE;
volatile float loudness = 0;              // 0..1, follows the mic or the speaker
volatile int lightHue = 190, lightSat = 100;
volatile char lightMode = 'b';            // while talking: r = rainbow, anything else = its own colour
volatile bool calm = false;               // a recitation is playing: soft still light
volatile bool night = false;              // 23:00-7:00, much dimmer
volatile unsigned long nightGlowUntil = 0;  // night light: warm dim glow when someone gets up at night
volatile bool discoLed = false;           // disco mode: the light shows the bulbs' colours on the beat
volatile int discoHue = 0, discoBri = 0;
volatile long playVersion = -1;           // the song being played, and how many bytes of it the speaker has had
volatile size_t playedBytes = 0;
void discoPick();                        // below, with the disco task

void hsv(float h, float s, float v) {     // h 0..360, s and v 0..1
  h = fmodf(h + 360, 360);
  auto channel = [&](float n) {
    float k = fmodf(n + h / 60, 6);
    return (uint8_t)(255 * v * (1 - s * max(0.0f, min(min(k, 4 - k), 1.0f))));
  };
  rgbLedWrite(RGB_BUILTIN, channel(5), channel(3), channel(1));
}

void lightTask(void *) {
  float level = 0, hue = 0, shown = 0;
  Mood last = IDLE;
  unsigned long since = 0;
  while (true) {
    unsigned long now = millis();
    if (mood != last) { last = mood; since = now; }
    float t = (now - since) / 1000.0f;
    float l = loudness;
    level = l > level ? l : level * 0.85f + l * 0.15f;  // quick up, slow down
    loudness = l * 0.8f;
    float top = night ? 0.12f : 0.35f;    // brightest it gets
    bool theme = lightMode == 't';        // the dashboard's colour theme: every mood uses her own colour
    float sat = lightSat / 100.0f;
    switch (last) {
      case LISTENING:
        if (theme) hsv(lightHue, sat, top * (0.25f + 0.75f * level));              // steady colour, follows your voice
        else hsv(215 - 35 * level, 1, top * (0.25f + 0.75f * level));
        break;
      case THINKING:
        if (theme) hsv(lightHue + 20 * sinf(t * 2.5f), sat, top * (0.2f + 0.45f * (0.5f + 0.5f * sinf(t * 5))));  // slow pulse
        else hsv(280 + 60 * sinf(t * 2.5f), 1, top * (0.35f + 0.3f * sinf(t * 7)));
        break;
      case TALKING:
        if (lightMode == 'r') { hue += 2 + 3 * level; hsv(hue, 1, top * (0.35f + 0.65f * level)); }
        else hsv(lightHue + 25 * level, lightSat / 100.0f, top * (0.35f + 0.65f * level));
        break;
      case MUSIC:
        if (calm) { hsv(150, 0.8f, top * 0.3f); break; }
        if (discoLed) discoPick();
        if (discoLed && discoBri) { hsv(discoHue, 1, top * discoBri / 100.0f); break; }
        if (theme) { hue += 0.02f + 0.1f * level; hsv(lightHue + 30 * sinf(hue), sat, top * (0.15f + 0.85f * level)); break; }  // drifts around her colour
        hue += 0.4f + 3 * level; hsv(hue, 1, top * (0.15f + 0.85f * level)); break;
      case RINGING:   hsv(now / 250 % 2 ? 40 : 320, 1, now / 125 % 2 ? 0.35f : 0.05f); break;
      case TROUBLE:   hsv(0, 1, top * (0.5f + 0.5f * cosf(t * 6))); break;
      default:
        if (nightGlowUntil > now) {       // night light: warm and very dim, fades out at the end
          float left = (nightGlowUntil - now) / 1000.0f;
          hsv(28, 0.85f, 0.05f * min(1.0f, left / 10.0f));
        } else hsv(0, 0, 0);              // at rest: off (Alex's choice)
    }
    if (hue > 360) hue -= 360;
    delay(25);
  }
}

// ---- Speaker ----
bool muted = false;                       // only during the silent self-test

void play(const int16_t *s, size_t n, float gain) {
  if (muted) gain = 0;
  int16_t buf[256 * 2];
  while (n) {
    size_t c = n < 256 ? n : 256;
    float sum = 0;
    for (size_t i = 0; i < c; i++) sum += abs((int)s[i]);
    loudness = max((float)loudness, min(1.0f, sum / c / 6000));
    for (size_t i = 0; i < c; i++) buf[2 * i] = buf[2 * i + 1] = (int16_t)(s[i] * gain);
    spk.write((uint8_t *)buf, c * 4);
    s += c;
    n -= c;
  }
}

void silence(int ms) {
  int16_t z[220] = {0};
  for (int i = 0; i < ms / 10; i++) play(z, 220, 1);
}

void beep(int hz, int pause = 120) {
  const int n = 1764;  // 80 ms
  int16_t b[n];
  for (int i = 0; i < n; i++) b[i] = 2000 * sinf(PI * i / n) * sinf(2 * PI * hz * i / SPK_RATE);
  play(b, n, 1);
  silence(pause);
}

// Recording a note sounds different from "go ahead": three quick notes up at the start, two down at the end
bool noteNext = false;
void recordSound(bool start) {
  if (start) { beep(600, 10); beep(900, 10); beep(1250, 60); }
  else { beep(1250, 10); beep(700); }
}

void problem(const char *why) {
  Serial.printf("Problem: %s\n", why);
  mood = TROUBLE;
  beep(500);
  beep(400);
  delay(1200);
}

// ---- Microphone ----
// Reads one block and filters it. Called all the time, so no old audio is left over
// and the filter has settled before the button is pressed.
size_t readMic(int16_t *dst) {
  static int32_t raw[256 * 2];
  const float w = 2 * PI * 120 / MIC_RATE, cw = cosf(w), al = sinf(w) / 1.4142f, a0 = 1 + al;
  const float b0 = (1 + cw) / 2 / a0, b1 = -(1 + cw) / a0, a1 = -2 * cw / a0, a2 = (1 - al) / a0;
  static float z1 = 0, z2 = 0;
  size_t frames = mic.readBytes((char *)raw, sizeof(raw)) / 8;
  float sum = 0;
  for (size_t i = 0; i < frames; i++) {
    float x = raw[2 * i] / 65536.0f;  // left channel (L/R pin is on GND)
    float y = b0 * x + z1;
    z1 = b1 * x - a1 * y + z2;
    z2 = b0 * x - a2 * y;
    dst[i] = (int16_t)constrain(y, -32767.0f, 32767.0f);
    sum += fabsf(y);
  }
  if (frames) loudness = max((float)loudness, min(1.0f, sum / frames / 1200));
  return frames;
}

void put32(uint8_t *p, uint32_t v) { memcpy(p, &v, 4); }
void put16(uint8_t *p, uint16_t v) { memcpy(p, &v, 2); }

void wavHeader(uint8_t *h, uint32_t dataBytes) {
  memcpy(h, "RIFF", 4);      put32(h + 4, 36 + dataBytes);
  memcpy(h + 8, "WAVEfmt ", 8); put32(h + 16, 16);
  put16(h + 20, 1);          put16(h + 22, 1);
  put32(h + 24, MIC_RATE);   put32(h + 28, MIC_RATE * 2);
  put16(h + 32, 2);          put16(h + 34, 16);
  memcpy(h + 36, "data", 4); put32(h + 40, dataBytes);
}

// ---- WiFi ----
// Joins MyWiFi if it can, otherwise Alex (2.4 GHz only, the ESP32-S3 has no 5 GHz).
// Several access points can share a name: it takes the strongest one.
int firstName = 0;                       // which of WIFI_NAMES to try first; "T" and "I" over USB switch it until a restart

bool wifiReady() {
  if (WiFi.status() == WL_CONNECTED) return true;
  Serial.println("Looking for WiFi");
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  delay(100);
  int found = WiFi.scanNetworks();
  const int NAMES = sizeof(WIFI_NAMES) / sizeof(WIFI_NAMES[0]);
  String ssid[NAMES];
  uint8_t bssid[NAMES][6];
  int channel[NAMES], rssi[NAMES];
  for (int k = 0; k < NAMES; k++) {
    rssi[k] = -1000;
    for (int i = 0; i < found; i++) {
      if (!WiFi.SSID(i).equalsIgnoreCase(WIFI_NAMES[k]) || WiFi.RSSI(i) <= rssi[k]) continue;
      ssid[k] = WiFi.SSID(i);
      rssi[k] = WiFi.RSSI(i);
      channel[k] = WiFi.channel(i);
      memcpy(bssid[k], WiFi.BSSID(i), 6);
    }
  }
  WiFi.scanDelete();
  for (int turn = 0; turn < NAMES; turn++) {
    int k = (firstName + turn) % NAMES;
    if (rssi[k] == -1000) { Serial.printf("  %s: not found\n", WIFI_NAMES[k]); continue; }
    WiFi.begin(ssid[k].c_str(), WIFI_PASS, channel[k], bssid[k]);
    for (int i = 0; i < 48 && WiFi.status() != WL_CONNECTED; i++) delay(250);
    bool ok = WiFi.status() == WL_CONNECTED;
    Serial.printf("WiFi %s (%d dBm, channel %d): %s\n", ssid[k].c_str(), rssi[k], channel[k], ok ? WiFi.localIP().toString().c_str() : "FAILED");
    if (ok) { WiFi.setSleep(false); return true; }
    WiFi.disconnect();
    delay(200);
  }
  return false;
}

// ---- Volume ----
// 0-21, kept by the music server. 8 is the original loudness (gain 0.2).
volatile int volumeLevel = 8;

float volumeGain() {
  return min(0.9f, 0.2f * powf(volumeLevel / 8.0f, 1.6f));
}

// ---- Music ----
// A background task follows the music server and keeps a buffer of about 20 seconds
// filled, so WiFi hiccups are not heard. loop() plays from that buffer.
const size_t RING = 1024 * 1024;
uint8_t *ring;
size_t ringHead = 0, ringCount = 0;       // protected by ringLock
SemaphoreHandle_t ringLock;

size_t ringFree() {
  xSemaphoreTake(ringLock, portMAX_DELAY);
  size_t f = RING - ringCount;
  xSemaphoreGive(ringLock);
  return f;
}

void ringClear() {
  xSemaphoreTake(ringLock, portMAX_DELAY);
  ringHead = ringCount = 0;
  xSemaphoreGive(ringLock);
}

void ringPut(const uint8_t *d, size_t n) {  // the caller checked ringFree()
  xSemaphoreTake(ringLock, portMAX_DELAY);
  size_t tail = (ringHead + ringCount) % RING, first = min(n, RING - tail);
  memcpy(ring + tail, d, first);
  memcpy(ring, d + first, n - first);
  ringCount += n;
  xSemaphoreGive(ringLock);
}

size_t ringGet(uint8_t *d, size_t n) {
  xSemaphoreTake(ringLock, portMAX_DELAY);
  n = min(n, ringCount) & ~(size_t)1;       // whole samples only
  size_t first = min(n, RING - ringHead);
  memcpy(d, ring + ringHead, first);
  memcpy(d + first, ring, n - first);
  ringHead = (ringHead + n) % RING;
  ringCount -= n;
  xSemaphoreGive(ringLock);
  return n;
}

// ---- "Hey Luna" ----
// Only while it is switched on in the control panel (http://192.168.1.202:5005/panel):
// sends the mic's sound to the Orange Pi, which answers "W" when it hears the words.
// Left = mic, right = what the speaker is playing, so that the Orange Pi can subtract the song.
volatile bool wakeOn = false, wakeHeard = false;
StreamBufferHandle_t wakeSound;
volatile uint32_t wakeDropped = 0, wakeSlowest = 0;  // for the log

void sendToWake(const int16_t *heard, const int16_t *played, size_t n) {
  int16_t both[256 * 2];
  for (size_t i = 0; i < n; i++) { both[2 * i] = heard[i]; both[2 * i + 1] = played ? played[i] : 0; }
  // whole blocks only, or left and right would swap
  if (!wakeOn || !n) return;
  if (xStreamBufferSpacesAvailable(wakeSound) >= n * 4) xStreamBufferSend(wakeSound, both, n * 4, 0);
  else wakeDropped++;
}

// In a silent room nothing is sent: the WiFi is shared with the lamps, and the sound is 64 KB a second.
// The half second before a sound is kept and sent first, so the start of "Hey Luna" isn't lost.
void listenForName(const int16_t *heard, const int16_t *played, size_t n, float level, float room) {
  const int KEEP = 32;                    // blocks of 16 ms
  static int16_t before[KEEP][256];
  static int count = 0, next = 0, hold = 0, quiet = 0;
  static float smooth = 0;                // over about 5 blocks, so a click or a bit of hiss isn't a voice
  static unsigned long logged = 0;
  static int sent = 0, all = 0;
  if (n != 256) return;
  smooth += (level - smooth) * 0.2f;
  all++;
  if (millis() - logged > 10000) {
    Serial.printf("Sent %d%% of the sound, room %.0f, now %.0f\n", sent * 100 / max(1, all), room, smooth);
    sent = all = 0;
    logged = millis();
  }
  if (played || smooth > max(room * 2.0f, room + 25)) {
    if (hold <= 0) {
      for (int i = 0; i < count; i++) sendToWake(before[(next - count + i + KEEP) % KEEP], nullptr, 256);
      count = 0;
    }
    hold = 80;                            // go on for 1.3 s after the last sound
  }
  if (hold > 0) {
    hold--;
    quiet = 0;
    sent++;
    sendToWake(heard, played, n);
    return;
  }
  memcpy(before[next], heard, sizeof(before[0]));
  next = (next + 1) % KEEP;
  count = min(count + 1, KEEP);
  if (++quiet >= 400) {                   // a sign of life every 6 s keeps the connection open
    quiet = 0;
    sendToWake(heard, nullptr, n);
  }
}

void wakeTask(void *) {
  static uint8_t chunk[1024];
  WiFiClient link;
  while (true) {
    if (!wakeOn || WiFi.status() != WL_CONNECTED) {
      if (link.connected()) link.stop();
      delay(500);
      continue;
    }
    if (!link.connected()) {
      link.stop();
      if (!link.connect(WAKE_HOST, WAKE_PORT, 2000)) { delay(3000); continue; }
      link.setNoDelay(true);
      Serial.println("Listening for Hey Luna");
    }
    size_t n = xStreamBufferReceive(wakeSound, chunk, sizeof(chunk), pdMS_TO_TICKS(200));
    unsigned long t = millis();
    if (n && link.write(chunk, n) != n) { Serial.println("Wake link lost"); link.stop(); }
    wakeSlowest = max((uint32_t)wakeSlowest, (uint32_t)(millis() - t));
    while (link.available()) if (link.read() == 'W') wakeHeard = true;
  }
}

// ---- Timers, alarms, reminders and the light's colour ----
// The Orange Pi keeps them. It answers "hue,saturation,mode,night|kind|what to say".
volatile bool ringReady = false;          // set here, cleared by loop() once it has rung
String ringKind, ringText;

// Backup brain: the next alarms and timers are kept here too, so they still ring if the WiFi or the Orange Pi is down
volatile unsigned long dueOkAt = 0;       // when the Orange Pi last answered
time_t backupAt[8];
bool backupRung[8];
volatile int backupN = 0;

void fetchBackup() {
  static unsigned long last = 0;
  if (last && millis() - last < 60000) return;
  last = millis();
  HTTPClient http;
  http.setConnectTimeout(2000);
  http.setTimeout(2000);
  http.begin("http://192.168.1.202:5005/backup");
  if (http.GET() == HTTP_CODE_OK) {
    String s = http.getString();
    int n = 0, from = 0;
    while (n < 8 && from < (int)s.length()) {
      int end = s.indexOf('\n', from);
      if (end < 0) end = s.length();
      long t = s.substring(from, end).toInt();
      if (t > 1700000000) {
        bool same = false;                // keep "already rung" for ones we knew
        for (int i = 0; i < backupN; i++) if (backupAt[i] == t) { same = backupRung[i]; }
        backupAt[n] = t; backupRung[n] = same; n++;
      }
      from = end + 1;
    }
    backupN = n;
  }
  http.end();
}

// Knocks and other things the mic notices: the Orange Pi decides what to do
void tellServer(const char *kind) {
  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(1500);
  http.begin(String("http://192.168.1.202:5005/event?kind=") + kind);
  http.GET();
  http.end();
}

void checkDue(const String &where) {       // where = "?v=song&pos=bytes played", for disco mode
  if (ringReady) return;
  HTTPClient http;
  http.setConnectTimeout(2000);
  http.setTimeout(2000);
  static bool told = false;               // once after a restart: why it restarted, for the log
  String extra = told ? "" : String(where.length() ? "&" : "?") + "boot=" + (int)esp_reset_reason();
  http.begin(String(DUE_URL) + where + extra);
  if (http.GET() == HTTP_CODE_OK) {
    told = true;
    dueOkAt = millis();
    String s = http.getString();
    int a = s.indexOf('|'), b = s.indexOf('|', a + 1);
    int c1 = s.indexOf(','), c2 = s.indexOf(',', c1 + 1), c3 = s.indexOf(',', c2 + 1);
    if (a > 0 && b > a && c3 > 0 && c3 < a) {
      lightHue = s.substring(0, c1).toInt();
      lightSat = s.substring(c1 + 1, c2).toInt();
      lightMode = s[c2 + 1] == 'r' ? 'r' : s[c2 + 1] == 'o' ? 'o' : s[c2 + 1] == 't' ? 't' : 'b';  // t = the dashboard's colour theme
      discoLed = s[c2 + 1] == 'd';
      if (!discoLed) discoBri = 0;
      night = s[c3 + 1] == '1';
      wakeOn = s[c3 + 2] == ',' && s[c3 + 3] == '1';
      if (b > a + 1) {
        ringKind = s.substring(a + 1, b);
        ringText = s.substring(b + 1);
        ringReady = true;
      }
    }
  }
  http.end();
  if (dueOkAt && millis() - dueOkAt < 5000) fetchBackup();
}

// ---- Disco: the light changes exactly when the bulbs do ----
// The Orange Pi sends each colour to the bulbs a little early (they are slow) and tells us the same
// colour with its place in the song ("bytes hue brightness" per line). We show it when the speaker gets there.
// Two lists: the task fills one while the light reads the other, then they swap.
const int DMAX = 24;
size_t dAt[2][DMAX];
int dHue[2][DMAX], dBri[2][DMAX], dCount[2] = {0, 0};
volatile int dCur = 0;                    // the list the light reads
volatile long dVersion = -2;              // the song that list belongs to

void discoPick() {                        // called by the light every 25 ms: the newest colour whose moment has come
  int c = dCur;
  if (dVersion != playVersion) return;
  size_t now = playedBytes, best = 0;
  int pick = -1;
  for (int i = 0; i < dCount[c]; i++)
    if (dAt[c][i] <= now && dAt[c][i] >= best) { best = dAt[c][i]; pick = i; }
  if (pick >= 0) { discoHue = dHue[c][pick]; discoBri = max(8, dBri[c][pick]); }
}

void discoTask(void *) {
  unsigned long lastAsk = 0;
  while (true) {
    if (!discoLed || !wifiReady()) { dVersion = -2; delay(200); continue; }
    if (millis() - lastAsk < 250) { delay(10); continue; }
    lastAsk = millis();
    long asked = playVersion;
    HTTPClient http;
    http.setConnectTimeout(800);
    http.setTimeout(800);
    http.begin(String(DISCO_URL) + "?v=" + String(asked));
    if (http.GET() == HTTP_CODE_OK) {
      String s = http.getString();
      int w = 1 - dCur, count = 0, from = 0;
      while (from < (int)s.length() && count < DMAX) {
        int end = s.indexOf('\n', from);
        if (end < 0) end = s.length();
        String line = s.substring(from, end);
        int a = line.indexOf(' '), b = line.indexOf(' ', a + 1);
        if (a > 0 && b > a) {
          dAt[w][count] = strtoul(line.substring(0, a).c_str(), nullptr, 10);
          dHue[w][count] = line.substring(a + 1, b).toInt();
          dBri[w][count] = line.substring(b + 1).toInt();
          count++;
        }
        from = end + 1;
      }
      dCount[w] = count;
      dVersion = asked;
      dCur = w;
    }
    http.end();
  }
}

void musicTask(void *) {
  static uint8_t chunk[4096];
  String song;                              // what we are streaming, empty = nothing
  long version = -1;
  size_t got = 0, total = 0;
  bool open = false, tellFinished = false;
  HTTPClient stream;
  unsigned long lastPoll = 0, lastData = 0;

  while (true) {
    if (!wifiReady()) { delay(3000); continue; }

    if (millis() - lastPoll > 1000) {
      HTTPClient http;
      http.setConnectTimeout(2000);
      http.setTimeout(2000);
      http.begin(MUSIC_STATUS_URL);
      if (http.GET() == HTTP_CODE_OK) {     // "version|volume|url"
        String s = http.getString();
        int a = s.indexOf('|'), b = s.indexOf('|', a + 1);
        if (a > 0 && b > a) {
          long v = s.substring(0, a).toInt();
          volumeLevel = constrain(s.substring(a + 1, b).toInt(), 0L, 21L);
          if (v != version) {
            if (open) { stream.end(); open = false; }
            ringClear();
            song = version == -1 ? "" : s.substring(b + 1);  // don't start an old song after a reboot
            song.trim();
            calm = song.indexOf("/quran") > 0;
            version = v;
            got = total = 0;
            tellFinished = false;
            Serial.printf("Music: %s\n", song.length() ? song.c_str() : "nothing playing");
          }
        }
      }
      http.end();
      size_t left = RING - ringFree();
      checkDue(left ? "?v=" + String(version) + "&pos=" + String(got - left) : String());
      lastPoll = millis();
    }
    playedBytes = got - (RING - ringFree());
    playVersion = version;

    if (!song.length()) {
      if (tellFinished && ringFree() == RING) {  // played to the end: ask for the next song
        HTTPClient http;
        http.setConnectTimeout(2000);
        http.setTimeout(3000);
        http.begin(String(MUSIC_FINISHED_URL) + version);
        if (http.POST("") == HTTP_CODE_OK) tellFinished = false;
        http.end();
      }
      delay(50);
      continue;
    }

    if (!open) {
      stream.setConnectTimeout(3000);
      stream.setTimeout(5000);
      stream.begin(song);
      if (got) stream.addHeader("Range", "bytes=" + String(got) + "-");  // carry on after a WiFi drop
      int code = stream.GET();
      if (code == (got ? HTTP_CODE_PARTIAL_CONTENT : HTTP_CODE_OK)) {
        if (!got) total = stream.getSize();
        open = true;
        lastData = millis();
      } else {
        Serial.printf("Music: HTTP %d\n", code);
        stream.end();
        if (code > 0) { song = ""; tellFinished = true; }  // the song is gone, try the next
        delay(1000);
        continue;
      }
    }

    size_t room = ringFree();
    int avail = stream.getStream().available();
    if (avail > 0 && room >= sizeof(chunk)) {
      int n = stream.getStream().read(chunk, min((size_t)avail, sizeof(chunk)));
      if (n > 0) { ringPut(chunk, n); got += n; lastData = millis(); }
      if (RING - room > SPK_RATE * 2 * 3) delay(20);  // 3 s ready: leave WiFi time for the mic
    } else {
      if (room < sizeof(chunk)) lastData = millis();  // just full, not stuck
      delay(10);
    }
    if (got >= total) {
      stream.end();
      open = false;
      song = "";
      tellFinished = true;
      Serial.println("Music: fully downloaded");
    } else if (avail <= 0 && (!stream.connected() || millis() - lastData > 5000)) {
      stream.end();
      open = false;                         // reconnect where we left off
    }
  }
}

// Plays 16 ms of music if there is any. Returns false if there is none.
// played gets the same sound at the mic's rate (256 samples).
bool playMusic(int16_t *played) {
  static int16_t s[353];
  static int turn = 0;
  static bool playing = false;
  if (!playing) {                           // start with 2 seconds ready, or the end of a song
    static size_t lastCount = 0;
    static unsigned long since = 0;
    xSemaphoreTake(ringLock, portMAX_DELAY);
    size_t c = ringCount;
    xSemaphoreGive(ringLock);
    if (c != lastCount) { lastCount = c; since = millis(); }
    if (c < 2 || (c < SPK_RATE * 4 && millis() - since < 1000)) return false;
    playing = true;
  }
  turn = (turn + 1) % 5;                    // 16 ms is 352.8 samples: four times 353, then 352
  const size_t want = turn ? 353 : 352;
  size_t n = ringGet((uint8_t *)s, want * 2) / 2;
  if (!n) { playing = false; return false; }
  for (size_t i = n; i < want; i++) s[i] = 0;
  for (size_t i = 0; i < 256; i++) {
    float at = i * want / 256.0f;
    size_t a = (size_t)at, b = min(a + 1, want - 1);
    played[i] = (int16_t)(s[a] + (s[b] - s[a]) * (at - a));
  }
  play(s, n, volumeLevel ? volumeGain() : 0);
  return true;
}

// ---- Ringing ----
bool pressed() { return digitalRead(BUTTON) == LOW; }

void chime(float gain) {                  // two soft bell notes
  const int n = SPK_RATE / 4;
  static int16_t b[n];
  for (int hz : {880, 1320}) {
    for (int i = 0; i < n; i++) b[i] = 30000 * expf(-5.0f * i / n) * min(1.0f, i / 200.0f) * sinf(2 * PI * hz * i / SPK_RATE);
    play(b, n, gain);
  }
}

// Alarms ring for a minute, everything else three times. BOOT stops it.
void ringNow() {
  Serial.printf("Ringing: %s: %s\n", ringKind.c_str(), ringText.c_str());
  mood = RINGING;
  float gain = max(0.15f, volumeGain());  // loud enough to hear, even when muted
  unsigned long start = millis();
  bool alarm = ringKind == "alarm";
  for (int i = 0; !pressed() && (alarm ? millis() - start < 60000 : i < (ringKind == "hello" ? 1 : 3)); i++) {
    chime(gain);
    for (int w = 0; w < 10 && !pressed(); w++) silence(50);
  }
  while (pressed()) delay(10);

  String url = TTS_URL;                   // then say what it was for
  for (char c : ringText) {
    if (isalnum((unsigned char)c)) url += c;
    else { char hex[4]; snprintf(hex, sizeof(hex), "%%%02X", (unsigned char)c); url += hex; }
  }
  HTTPClient http;
  http.setTimeout(15000);
  http.begin(url);
  int len = http.GET() == HTTP_CODE_OK ? http.getSize() : 0;
  uint8_t *clip = len > 44 ? (uint8_t *)ps_malloc(len) : nullptr;
  if (clip && (int)http.getStream().readBytes(clip, len) == len) {
    mood = TALKING;
    play((int16_t *)(clip + 44), (len - 44) / 2, gain);
    silence(200);
  }
  free(clip);
  http.end();
  ringReady = false;
}

// ---- Ask the Orange Pi and play the answer ----
// Returns whether she asked something back, so that the caller listens again.
// followUp = this is the answer to her question; if nothing was said she stays quiet.
bool ask(size_t n, bool followUp = false) {
  int peak = 1;
  for (size_t i = 0; i < n; i++) peak = max(peak, abs((int)rec[i]));
  float gain = min(16000.0f / peak, 16.0f);
  for (size_t i = 0; i < n; i++) rec[i] = (int16_t)(rec[i] * gain);
  wavHeader(wavOut, n * 2);
  Serial.printf("Heard %.1f s, peak %d\n", n / (float)MIC_RATE, peak);

  for (int i = 0; i < 80 && WiFi.status() != WL_CONNECTED; i++) delay(250);  // musicTask reconnects
  if (WiFi.status() != WL_CONNECTED) { problem("no WiFi"); return false; }
  unsigned long t = millis();
  HTTPClient http;
  const char *keep[] = {"X-Heard"};
  int code = -1;
  for (int tries = 0; tries < 3 && code == -1; tries++) {  // -1 = could not connect
    if (tries) http.end();
    http.useHTTP10(true);                 // plain bytes, no chunk markers in between
    http.begin(TALK_URL);
    http.setTimeout(60000);
    http.collectHeaders(keep, 1);
    http.addHeader("Content-Type", "audio/wav");
    if (followUp) http.addHeader("X-Follow", "1");
    code = http.POST(wavOut, 44 + n * 2);
  }
  if (code != HTTP_CODE_OK) {
    Serial.printf("HTTP %d\n", code);
    http.end();
    problem("the Orange Pi did not answer");
    return false;
  }
  Serial.printf("You: %s\n", http.header("X-Heard").c_str());

  // The answer comes sentence by sentence: 4 bytes length, 1 byte volume, then the sound.
  // Length 0 is the end; its volume byte is 1 when she asked a question. BOOT skips the rest.
  const char *trouble = nullptr;
  bool spoke = false, skipped = false, question = false;
  while (!skipped) {
    uint8_t head[5];
    if (http.getStream().readBytes(head, 5) != 5) { trouble = "the answer stopped halfway"; break; }
    uint32_t len;
    memcpy(&len, head, 4);
    if (!len) { question = head[4] >= 1; noteNext = head[4] == 2; break; }
    volumeLevel = constrain((int)head[4], 0, 21);
    uint8_t *clip = len < 4000000 ? (uint8_t *)ps_malloc(len) : nullptr;
    if (!clip) { trouble = "not enough memory for the answer"; break; }
    if (http.getStream().readBytes(clip, len) != len) { free(clip); trouble = "the answer stopped halfway"; break; }
    if (!spoke) Serial.printf("First sentence after %.1f s\n", (millis() - t) / 1000.0);
    spoke = true;
    mood = TALKING;
    silence(50);
    const int16_t *s = (const int16_t *)clip;
    for (size_t left = len / 2; left && !skipped; ) {
      size_t c = min(left, (size_t)2048);
      play(s, c, max(0.05f, volumeGain()));  // never fully silent
      s += c;
      left -= c;
      skipped = pressed();
    }
    silence(150);
    free(clip);
    mood = THINKING;                      // while the next sentence is on its way
  }
  http.end();
  if (trouble) problem(trouble);
  return question && !trouble && !skipped;
}

float blockLevel(const int16_t *s, size_t n) {
  float sum = 0;
  for (size_t i = 0; i < n; i++) sum += abs((int)s[i]);
  return n ? sum / n : 0;
}

// After "Hey Luna" there is no button to let go of, so listen until it goes quiet.
// room = how loud the room is when nobody talks. Returns 0 if nothing was said.
size_t recordUntilQuiet(float room, float pauseSeconds = 1) {
  const float speech = max(80.0f, room * 2.5f);
  size_t n = 0, lastSpeech = 0;
  int loudBlocks = 0;
  while (n + 256 <= MIC_RATE * 10) {
    size_t got = readMic(rec + n);
    if (blockLevel(rec + n, got) > speech) { loudBlocks++; lastSpeech = n; }
    n += got;
    if (loudBlocks < 6 ? n > MIC_RATE * 4 : n - lastSpeech > MIC_RATE * pauseSeconds) break;  // quiet again
    if (pressed()) break;
  }
  return loudBlocks < 6 ? 0 : n;
}

float room = 50;                         // usual loudness of the quiet room

// While she keeps asking something back, listen without "Hey Luna". Ends after 4 s of silence, BOOT, or 6 turns.
void conversation(bool question) {
  static int16_t old[256];
  for (int turn = 0; question && turn < 6 && !pressed(); turn++) {
    mood = LISTENING;
    silence(80);
    for (int i = 0; i < 12; i++) readMic(old);  // throw away the end of her own voice
    bool note = noteNext;
    noteNext = false;
    if (note) recordSound(true); else beep(1400, 50);
    size_t n = recordUntilQuiet(room, note ? 2 : 1);
    if (!n) break;
    mood = THINKING;
    if (note) recordSound(false); else beep(1000);
    question = ask(n, true);
  }
  while (pressed()) delay(10);
}

void setup() {
  Serial.begin(115200);
  pinMode(BUTTON, INPUT_PULLUP);
  xTaskCreatePinnedToCore(lightTask, "light", 4096, nullptr, 1, nullptr, 0);
  wavOut =(uint8_t *)ps_malloc(44 + MAX_SAMPLES * 2);
  ring = (uint8_t *)ps_malloc(RING);
  ringLock = xSemaphoreCreateMutex();
  if (!wavOut || !ring) {
    Serial.println("No PSRAM: build with PSRAM=opi");
    while (true) delay(1000);
  }
  rec = (int16_t *)(wavOut + 44);
  spk.setPins(SPK_BCLK, SPK_WS, SPK_DOUT);
  mic.setPins(MIC_SCK, MIC_WS, -1, MIC_SD);
  bool ok = spk.begin(I2S_MODE_STD, SPK_RATE, I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO) &&
            mic.begin(I2S_MODE_STD, MIC_RATE, I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_STEREO);
  Serial.printf("\nDesk pet. Audio %s, restart reason %d\n", ok ? "ok" : "FAILED", (int)esp_reset_reason());
  // No sound at startup: it may restart at night.
  Serial.println(wifiReady() ? "Ready. Hold BOOT and talk." : "No WiFi yet, will keep trying");
  configTime(0, 0, "pool.ntp.org", "time.google.com");  // a clock for the backup alarms
  wakeSound = xStreamBufferCreateWithCaps(128 * 1024, 1024, MALLOC_CAP_SPIRAM);  // 2 seconds, WiFi can stall
  xTaskCreatePinnedToCore(wakeTask, "wake", 4096, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(musicTask, "music", 12288, nullptr, 1, nullptr, 0);
  xTaskCreatePinnedToCore(discoTask, "disco", 6144, nullptr, 1, nullptr, 0);
}

// Knock = 2 to 6 sharp hits close together, then quiet. Night light = a clear sound in the dark (23:00-7:00).
void roomSounds(float l, float room) {
  static float prev = 0;
  static unsigned long hits[8], lastKnock = 0;
  static int nh = 0;
  unsigned long now = millis();
  bool sharp = l > max(room * 5.0f, 220.0f) && prev < max(room * 2.5f, 110.0f);  // 16 Dec: 700 missed most real knocks
  prev = l;
  if (sharp && (nh == 0 || now - hits[nh - 1] > 100) && nh < 8) hits[nh++] = now;
  if (nh && now - hits[nh - 1] > 800) {     // the hits have stopped
    if (nh >= 2 && nh <= 6 && hits[nh - 1] - hits[0] < 2500 && now - lastKnock > 20000) {
      lastKnock = now;
      Serial.printf("Knock (%d hits)\n", nh);
      tellServer("knock");
    }
    nh = 0;
  }
  if (night && l > max(room * 4.0f, room + 150.0f)) nightGlowUntil = now + 90000;
}

// The Orange Pi rings alarms itself. Only when it hasn't answered for 90 s does Luna ring them on her own.
void backupRing() {
  if (!dueOkAt || millis() - dueOkAt < 90000) return;
  time_t t = time(nullptr);
  if (t < 1700000000) return;               // no clock yet
  for (int i = 0; i < backupN; i++) {
    if (backupRung[i] || backupAt[i] > t || t - backupAt[i] > 600) continue;
    backupRung[i] = true;
    Serial.println("Backup alarm: the Orange Pi isn't answering, ringing it myself");
    mood = RINGING;
    unsigned long end = millis() + 60000;
    while (millis() < end && !pressed()) { beep(880, 60); beep(1320, 260); }
    while (pressed()) delay(10);
    mood = IDLE;
  }
}

// Silent self-test over USB: send "a" to ask a question without sound (two seconds of
// nothing, so the answer is "I didn't catch that"), "r" to ring the timer without sound.
void selfTest(char what) {
  muted = true;
  if (what == 'a') {
    memset(rec, 0, MIC_RATE * 4);
    mood = THINKING;
    ask(MIC_RATE * 2);
  } else if (what == 'r') {
    ringKind = "timer";
    ringText = "Your test timer is done!";
    ringNow();
  }
  muted = false;
  mood = IDLE;
  Serial.printf("Self-test done, free heap %u, free PSRAM %u\n", (unsigned)ESP.getFreeHeap(), (unsigned)ESP.getFreePsram());
}

void loop() {
  static int16_t block[256], played[256];
  if (Serial.available()) {
    char c = Serial.read();
    if (c == 'a' || c == 'r') selfTest(c);
    if (c == 'I' || c == 'T') { firstName = c == 'T'; WiFi.disconnect(); }
  }
  if (ringReady) {
    bool morning = ringKind == "gentle" || ringKind == "hello";  // she said something and waits for an answer
    ringNow();
    if (morning) conversation(true);      // "Say I'm awake": listen for it right away
  }
  bool music = playMusic(played);
  static unsigned long lastLog = 0;
  static uint32_t turns = 0;
  turns++;
  if (millis() - lastLog > 5000) {
    if (music) Serial.printf("%u turns/5 s (313 is right), dropped %u, slowest send %u ms, heap %u (min %u), WiFi %d dBm\n", (unsigned)turns,
                             (unsigned)wakeDropped, (unsigned)wakeSlowest, (unsigned)ESP.getFreeHeap(), (unsigned)ESP.getMinFreeHeap(), (int)WiFi.RSSI());
    wakeDropped = wakeSlowest = turns = 0;
    lastLog = millis();
  }
  size_t got = readMic(block);            // 16 ms too, so music and mic stay in step
  float l = blockLevel(block, got);
  if (!music) room += (l - room) * (l < room ? 0.05f : 0.002f);
  listenForName(block, music ? played : nullptr, got, l, room);
  if (!music) roomSounds(l, room);
  backupRing();
  mood = music ? MUSIC : IDLE;
  if (wakeHeard) {
    wakeHeard = false;
    if (wakeOn) {
      mood = LISTENING;                   // a song pauses by itself while we listen and talk
      beep(1400, 50);                     // "I heard you, go ahead"; short, so little of the question is lost
      size_t n = recordUntilQuiet(room);
      if (n) { mood = THINKING; beep(1000); conversation(ask(n)); }
      wakeHeard = false;                  // ignore anything it heard itself say
      xStreamBufferReset(wakeSound);
      mood = IDLE;
      return;
    }
  }
  if (digitalRead(BUTTON) == HIGH) return;

  // Music pauses by itself while we listen and talk, then carries on.
  mood = LISTENING;
  if (music) for (int i = 0; i < 10; i++) readMic(block);  // throw away old mic audio
  size_t n = 0;
  while (digitalRead(BUTTON) == LOW && n + 256 <= MAX_SAMPLES) n += readMic(rec + n);
  if (n < MIC_RATE / 3) {
    Serial.println("Too short, hold BOOT while talking");
  } else {
    mood = THINKING;
    beep(1000);
    conversation(ask(n));
    wakeHeard = false;                    // ignore anything it heard itself say
    xStreamBufferReset(wakeSound);
  }
  mood = IDLE;
  while (digitalRead(BUTTON) == LOW) delay(10);
}
