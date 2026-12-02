#!/bin/zsh
# 발표용 에뮬레이터 시작 + 시연 설정 한 번에.
# 에뮬레이터가 꺼져 있으면 노트북 마이크를 쓸 수 있게 켜고, 이미 켜져 있으면 설정만 다시 넣는다.
# 넣는 설정: 노트북 마이크(Gleo 음성), 위치(UX 스튜디오 서울), 차량 음량 85%. 끝에 인터넷·코스 서버를 확인하고 타랑을 연다.
set -u

SDK="$HOME/Library/Android/sdk"
ADB="$SDK/platform-tools/adb"
EMU="$SDK/emulator/emulator"
AVD="Pleos_Connect"
LON=127.02989   # UX 스튜디오 서울(강남대로 350). geo fix는 경도가 먼저
LAT=37.49398
SERVER="https://tarang.168.138.36.235.sslip.io"
LOG="${TMPDIR:-/tmp}/tarang_emulator.log"

ok()   { print -P "%F{green}✓%f $1"; }
warn() { print -P "%F{red}✗ $1%f"; }

if "$ADB" devices | grep -q "^emulator-.*device$"; then
  ok "에뮬레이터가 이미 켜져 있어요. 설정만 다시 넣어요."
else
  print "에뮬레이터를 켜요(1~2분). 로그: $LOG"
  # -allow-host-audio: 노트북 마이크 소리를 에뮬레이터로 보낸다(없으면 무음). -no-snapshot-load: 매번 새로 부팅(와이파이 끊김 방지)
  nohup "$EMU" -avd "$AVD" -no-snapshot-load -allow-host-audio >"$LOG" 2>&1 &
  disown  # 이 창을 닫아도 에뮬레이터는 계속 돈다
  "$ADB" wait-for-device
fi

print -n "부팅을 기다려요"
for _ in {1..180}; do
  [[ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == "1" ]] && break
  print -n "."; sleep 2
done
print
[[ "$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == "1" ]] || { warn "부팅이 끝나지 않았어요. 에뮬레이터 창을 확인하세요."; exit 1; }
# 차량 음량 서비스가 올라올 때까지(get-group-volume은 이 빌드에서 막혀 있어 dumpsys로 본다)
for _ in {1..60}; do "$ADB" shell dumpsys car_service 2>/dev/null | grep -q "Gain indexes" && break; sleep 2; done
# Gleo가 막 켜진 직후에 마이크를 켜면 소리가 안 들어갔다(실측). 조금 기다렸다가 맨 끝에서 켠다
sleep 20

"$ADB" emu geo fix $LON $LAT >/dev/null 2>&1 && ok "위치: UX 스튜디오 서울" || warn "위치를 넣지 못했어요"
for g in 0 1 2 5; do "$ADB" shell cmd car_service set-group-volume 0 $g 85 >/dev/null 2>&1; done
ok "차량 음량 85%% (미디어·내비 안내·음성·알림)"

if "$ADB" shell ping -c 1 -W 3 8.8.8.8 >/dev/null 2>&1; then ok "에뮬레이터 인터넷 연결됨"; else warn "에뮬레이터 인터넷이 안 돼요. 노트북 Wi-Fi를 확인하고 이 스크립트를 다시 실행하세요"; fi
code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 "$SERVER/v1/courses?lat=$LAT&lon=$LON&level=1")
[[ "$code" == "200" ]] && ok "코스 서버 응답함" || warn "코스 서버 응답 $code"

"$ADB" shell am start -n com.taraang.app/.MainActivity >/dev/null 2>&1 && ok "타랑을 열었어요"
sleep 3
"$ADB" emu avd hostmicon >/dev/null 2>&1 && ok "노트북 마이크 켬(Gleo 음성)" || warn "노트북 마이크를 켜지 못했어요"
# 노트북 마이크 연결이 켜 둔 뒤에도 저절로 풀린 적이 있다(실측). 호출어("글레오")는 풀려도 아무 표시가 없으니,
# 에뮬레이터가 켜져 있는 동안 30초마다 다시 켠다. 이전에 띄운 것은 먼저 끈다. 에뮬레이터가 꺼지면 스스로 끝난다
pkill -f "tarang_mic_keeper" 2>/dev/null
nohup zsh -c 'exec -a tarang_mic_keeper zsh -c "while \"$0\" devices | grep -q \"^emulator-.*device\$\"; do \"$0\" emu avd hostmicon >/dev/null 2>&1; sleep 30; done" "$0"' "$ADB" >/dev/null 2>&1 &
disown
ok "노트북 마이크 유지(30초마다 다시 켬)"
print
print "Gleo 부르기: 노트북 마이크에 \"글레오, 내 길 연습 열어 줘\"처럼 호출어와 명령을 한 번에 말하기"
print "  (안 깨어나면 scripts/gleo.sh 실행 → \"운전석에서 듣는 중…\"이 뜨면 명령만 말하기)"
print "홈 지도의 내 위치 버튼을 눌러 강남 코스가 뜨는지 보세요."
