#!/bin/sh
# Skærm til browseren (så du kan logge ind via Home Assistant) og VNC kun på localhost
Xvfb :99 -screen 0 1280x900x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
sleep 2
x11vnc -display :99 -forever -shared -nopw -listen 127.0.0.1 -rfbport 5900 -noipv6 -quiet -o /tmp/x11vnc.log &
export DISPLAY=:99
exec python3 /app/robot.py
