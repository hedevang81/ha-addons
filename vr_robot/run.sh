#!/bin/sh
# Usynlig skærm til browseren (Meta kræver en "rigtig" browser)
Xvfb :99 -screen 0 1280x900x24 -nolisten tcp >/tmp/xvfb.log 2>&1 &
sleep 2
export DISPLAY=:99
exec python3 /app/robot.py
