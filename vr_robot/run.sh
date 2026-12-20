#!/bin/sh
# Skærm til browseren (så du kan logge ind via Home Assistant) og VNC kun på localhost
Xvfb :99 -screen 0 1280x900x24 -nolisten tcp &
sleep 1
x11vnc -display :99 -forever -shared -nopw -localhost -rfbport 5900 -quiet -bg -o /tmp/x11vnc.log
export DISPLAY=:99
exec python3 /app/robot.py
