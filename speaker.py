"""택배함 안내음 재생 (pw-play 사용, 재생 중에도 감지 코드는 계속 돈다)."""
import logging
import shutil
import subprocess
import threading
import time

import config

log = logging.getLogger("speaker")


class Speaker:
    def __init__(self):
        self.proc = None
        self.last_played = 0.0
        self.lock = threading.Lock()
        self.available = shutil.which("pw-play") is not None
        if not self.available:
            log.warning("pw-play가 없어 안내음을 끕니다 (sudo apt install pipewire-bin)")

    def play(self, path, reason=""):
        """같은 안내음이 연달아 나오지 않게 ALERT_COOLDOWN_SEC 동안은 무시한다."""
        if not (self.available and config.BOX_AUDIO_ENABLED):
            return
        with self.lock:
            now = time.time()
            if now - self.last_played < config.ALERT_COOLDOWN_SEC:
                return
            if self.proc and self.proc.poll() is None:
                return  # 아직 재생 중
            cmd = ["pw-play"]
            if config.BOX_AUDIO_TARGET:
                cmd += ["--target", config.BOX_AUDIO_TARGET]
            cmd.append(str(path))
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.last_played = now
                log.info("🔊 안내음 재생 (%s)", reason)
            except OSError as e:
                log.error("안내음 재생 실패: %s", e)
