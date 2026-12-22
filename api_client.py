"""택배왔숑 서버 API 클라이언트 (STAFF 계정, 토큰 자동 갱신)."""
import json
import logging
import re
import threading
import time

import requests

import config

log = logging.getLogger("api")


def normalize_invoice(raw: str) -> str:
    """서버와 똑같이 공백·하이픈 제거."""
    return re.sub(r"[\s-]", "", raw)


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body


class ParcelApi:
    def __init__(self):
        self.s = requests.Session()
        self.lock = threading.Lock()
        self.token = None
        self.refresh_token = None
        self._load_tokens()

    # ── 토큰 ──────────────────────────────────────────
    def _load_tokens(self):
        if config.TOKEN_FILE.exists():
            data = json.loads(config.TOKEN_FILE.read_text())
            self.token, self.refresh_token = data.get("token"), data.get("refreshToken")

    def _save_tokens(self, data):
        self.token, self.refresh_token = data["token"], data["refreshToken"]
        config.TOKEN_FILE.write_text(json.dumps(data))
        config.TOKEN_FILE.chmod(0o600)

    def login(self):
        if not (config.STAFF_EMAIL and config.STAFF_PASSWORD):
            raise RuntimeError("토큰이 만료됐고 STAFF_EMAIL/PASSWORD도 없음 → python set_tokens.py 로 토큰을 다시 넣으세요")
        r = self.s.post(f"{config.API_BASE}/auth/email/admin/login",
                        json={"email": config.STAFF_EMAIL, "password": config.STAFF_PASSWORD},
                        timeout=10)
        if r.status_code != 200:
            raise ApiError(r.status_code, r.text)
        self._save_tokens(r.json())
        log.info("STAFF 로그인 성공")

    def _refresh(self):
        if not self.refresh_token:
            return self.login()
        r = self.s.post(f"{config.API_BASE}/auth/refresh",
                        json={"refreshToken": self.refresh_token}, timeout=10)
        if r.status_code == 200:
            self._save_tokens(r.json())   # refresh 토큰은 매번 새 걸로 교체해야 함
            log.info("토큰 갱신")
        else:
            log.warning("refresh 실패(%s) → 재로그인", r.status_code)
            self.login()

    def keep_alive(self):
        """refresh token은 30일 동안 안 쓰면 만료되므로 하루에 한 번 미리 갱신."""
        while True:
            time.sleep(86400)
            try:
                with self.lock:
                    self._refresh()
            except Exception as e:
                log.error("토큰 자동 갱신 실패: %s", e)

    def _request(self, method, path, **kw):
        with self.lock:
            if not self.token:
                self.login()
            for attempt in range(2):
                r = self.s.request(method, f"{config.API_BASE}{path}",
                                   headers={"Authorization": f"Bearer {self.token}"},
                                   allow_redirects=False, timeout=10, **kw)
                # 이 서버는 토큰 만료 시 401이 아니라 302(/login)를 돌려줌
                if r.status_code in (302, 401) and attempt == 0:
                    self._refresh()
                    continue
                break
            if r.status_code >= 400 or r.status_code == 302:
                raise ApiError(r.status_code, r.text)
            return r.json() if r.content else None

    # ── 택배 ──────────────────────────────────────────
    def list_parcels(self, status=None):
        params = {"status": status} if status else None
        return self._request("GET", "/parcel", params=params)["parcels"]

    def find_parcel(self, invoice):
        for p in self.list_parcels():
            if normalize_invoice(p["invoiceNumber"]) == invoice:
                return p
        return None

    def complete(self, invoice, zone=None):
        """택배 도착 처리: PENDING → ARRIVED"""
        body = {"invoiceNumber": invoice}
        if zone:
            body["zone"] = zone
        return self._request("PATCH", "/parcel/complete", json=body)

    def claim(self, invoice):
        """택배 수령 처리: ARRIVED → CLAIMED"""
        return self._request("PATCH", config.CLAIM_PATH, json={"invoiceNumber": invoice})

    # ── 키오스크 전용 API (서버 배포 후 사용) ──────────────
    def kiosk_scan(self, invoice, zone=None, claimer_qr_token=None):
        """PATCH /parcel/kiosk/scan
        응답 action: ARRIVED(도착 처리) / CLAIMER_REQUIRED(수령 QR 필요) / CLAIMED(수령 완료)
        CLAIMER_REQUIRED면 가져가는 사람 앱의 수령 QR 토큰을 claimer_qr_token으로 다시 보낸다."""
        body = {"invoiceNumber": invoice}
        if zone:
            body["zone"] = zone
        if claimer_qr_token:
            body["claimerQrToken"] = claimer_qr_token
        return self._request("PATCH", config.SCAN_PATH, json=body)

    def post_alert(self, jpeg_bytes, occurred_at_iso):
        """미스캔 의심 기록 업로드 (multipart: image + occurredAt)"""
        return self._request("POST", config.ALERT_PATH,
                             data={"occurredAt": occurred_at_iso},
                             files={"image": ("alert.jpg", jpeg_bytes, "image/jpeg")})
