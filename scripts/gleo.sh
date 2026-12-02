#!/bin/zsh
# Gleo 깨우기(차량 음성 버튼). 노트북 마이크 연결이 중간에 풀린 적이 있어(실측) 깨울 때마다 다시 켠다.
# 실행 뒤 "운전석에서 듣는 중…"이 뜨면 5초 안에 말한다. 듣는 중에 다시 실행하면 꺼진다.
ADB="$HOME/Library/Android/sdk/platform-tools/adb"
"$ADB" emu avd hostmicon >/dev/null 2>&1
"$ADB" shell cmd car_service inject-key 231 >/dev/null
