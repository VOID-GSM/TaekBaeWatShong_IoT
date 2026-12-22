"""USB 바코드 스캐너 읽기.

DE1200 같은 USB 스캐너는 대부분 '키보드'로 인식되어 바코드를 타이핑한 뒤 Enter를 칩니다.
evdev로 장치를 독점(grab)해서 읽으면 화면/터미널에 글자가 새지 않고, 모니터 없이도 동작합니다.
"""
import logging
import time

import evdev
from evdev import ecodes

import config

log = logging.getLogger("scanner")

KEYMAP = {
    **{getattr(ecodes, f"KEY_{c}"): c.lower() for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
    **{getattr(ecodes, f"KEY_{d}"): d for d in "0123456789"},
    ecodes.KEY_MINUS: "-", ecodes.KEY_SPACE: " ", ecodes.KEY_DOT: ".",
    ecodes.KEY_SLASH: "/", ecodes.KEY_EQUAL: "=",
    **{getattr(ecodes, f"KEY_KP{d}"): d for d in "0123456789"},
}
SHIFT_MAP = {"-": "_", "=": "+", "/": "?", ".": ">",
             "1": "!", "2": "@", "3": "#", "4": "$", "5": "%",
             "6": "^", "7": "&", "8": "*", "9": "(", "0": ")"}


def find_scanner():
    if config.SCANNER_DEVICE:
        return evdev.InputDevice(config.SCANNER_DEVICE)
    for path in evdev.list_devices():
        dev = evdev.InputDevice(path)
        if any(h in dev.name.lower() for h in config.SCANNER_NAME_HINTS):
            return dev
    names = [evdev.InputDevice(p).name for p in evdev.list_devices()]
    raise RuntimeError(f"스캐너를 못 찾음. 연결된 입력장치: {names} → SCANNER_DEVICE 지정")


def scan_loop(on_scan, exclusive=True):
    """바코드 한 줄이 들어올 때마다 on_scan(code) 호출. 장치가 빠지면 재연결.
    exclusive=False 면 독점하지 않아서 키오스크 웹도 같은 입력을 받는다."""
    while True:
        try:
            dev = find_scanner()
            if exclusive:
                dev.grab()
            log.info("스캐너 연결: %s (%s) — %s", dev.name, dev.path,
                     "도착 처리용으로 독점" if exclusive else "듣기만 함(웹과 같이 사용)")
            buf, shift = [], False
            for ev in dev.read_loop():
                if ev.type != ecodes.EV_KEY:
                    continue
                if ev.code in (ecodes.KEY_LEFTSHIFT, ecodes.KEY_RIGHTSHIFT):
                    shift = ev.value != 0
                    continue
                if ev.value != 1:      # 1=눌림만 처리
                    continue
                if ev.code in (ecodes.KEY_ENTER, ecodes.KEY_KPENTER):
                    code = "".join(buf).strip()
                    buf.clear()
                    if code:
                        on_scan(code)
                    continue
                ch = KEYMAP.get(ev.code)
                if ch:
                    if shift:
                        ch = SHIFT_MAP.get(ch, ch.upper())
                    buf.append(ch)
        except (OSError, RuntimeError) as e:
            log.warning("스캐너 끊김/없음: %s — 3초 후 재시도", e)
            time.sleep(3)
