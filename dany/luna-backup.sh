#!/bin/sh
# Nightly copy of Luna's memory from the Orange Pi to Dany (Alex, 16 Dec 2026). Keeps 14 days.
set -e
dest="$HOME/luna_backup"
mkdir -p "$dest"
day=$(date +%F)
ssh -o BatchMode=yes -o ConnectTimeout=10 orangepi@192.168.1.202 '
  cd ~
  python3 -c "import sqlite3; s=sqlite3.connect(\"luna_memory.db\"); d=sqlite3.connect(\"/tmp/luna_memory.backup.db\"); s.backup(d); d.close()"
  tar czf - --ignore-failed-read -C ~ .pet_skills.json .luna_events.json .luna_chat.json .luna_voiceprint.npy .luna_code .luna_voice .luna_dash_tokens luna_icons apk/version.json $(ls *.py) -C /tmp luna_memory.backup.db
  rm -f /tmp/luna_memory.backup.db' > "$dest/luna-$day.tar.gz.part"
mv "$dest/luna-$day.tar.gz.part" "$dest/luna-$day.tar.gz"
ls -1t "$dest"/luna-*.tar.gz | tail -n +15 | xargs -r rm -f
echo "$(date) ok $(du -h "$dest/luna-$day.tar.gz" | cut -f1)" >> "$dest/log.txt"
