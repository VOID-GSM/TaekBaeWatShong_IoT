"""택배함 키오스크 메인.

스레드 1: 바코드 스캐너 → 택배 상태 보고 도착/수령 API 자동 선택
스레드 2(메인): 카메라 AI → 방문마다 '손 댐' 여부 기록
방문이 끝나면 두 정보를 맞춰서 '손 댐 + 스캔 없음' 이면 미스캔 의심으로 기록/알림
"""
import argparse
import json
import re
import logging
import threading
import time
from collections import deque
from datetime import datetime

import cv2
import requests

import config
from api_client import ApiError, ParcelApi, normalize_invoice
from scanner import scan_loop
from speaker import Speaker
from viewer import Viewer
from vision import BoxWatcher, Visit

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(name)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("main")

api = ParcelApi()
scan_history: deque[tuple[float, str, str]] = deque(maxlen=200)  # (시각, 송장, 결과)
history_lock = threading.Lock()
_last_scan = {"code": None, "t": 0.0}


# ── 스캔 처리 ────────────────────────────────────────
def handle_scan(raw):
    invoice = normalize_invoice(raw)
    now = time.time()
    # 연속(Continuous) 모드에서는 바코드가 스캐너 앞에 있는 동안 계속 읽힌다.
    # 같은 바코드가 계속 들어오면 마지막으로 읽힌 시각만 갱신하고 무시한다.
    # → 바코드를 치운 뒤 DUPLICATE_SCAN_SEC가 지나야 같은 바코드를 새 스캔으로 처리한다.
    if invoice == _last_scan["code"] and now - _last_scan["t"] < config.DUPLICATE_SCAN_SEC:
        _last_scan["t"] = now
        return
    _last_scan.update(code=invoice, t=now)
    log.info("스캔: %s", invoice)

    if config.SCANNER_MODE == "listen":
        result = "HEARD"   # 처리는 키오스크 웹이 한다. 여기서는 찍었다는 사실만 기록
    elif config.KIOSK_SCAN_API:
        result = scan_with_kiosk_api(invoice)
    else:
        result = scan_with_legacy_api(invoice)

    with history_lock:
        scan_history.append((now, invoice, result))


# 수령 대기: 택배 바코드를 찍었는데 서버가 CLAIMER_REQUIRED를 주면,
# 가져가는 사람이 앱의 수령 QR을 카메라에 보여 줄 때까지 이 송장을 기억해 둔다.
pending_claim = {"invoice": None, "until": 0.0}
pending_lock = threading.Lock()
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


def waiting_for_qr() -> bool:
    with pending_lock:
        return pending_claim["invoice"] is not None and time.time() < pending_claim["until"]


def _api_error_result(e, invoice):
    msg = _server_message(e)
    if e.status == 404:
        log.warning("등록되지 않은 송장 %s", invoice)
        return "NOT_FOUND"
    if e.status == 409:
        log.info("처리할 수 없는 상태: %s", msg or invoice)
        return "INVALID_STATUS"
    if e.status == 400:
        log.warning("요청 거부: %s", msg)
        return "BAD_REQUEST"
    if e.status == 403:
        log.error("403: %s", msg or "키오스크(KIOSK)·학생생활안전부(STAFF) 계정이 아님 — .env 의 STAFF_EMAIL 확인")
        return "FORBIDDEN"
    log.error("API 오류: %s", e)
    return f"ERROR_{e.status}"


def _server_message(e):
    try:
        return json.loads(e.body).get("message")
    except (ValueError, AttributeError):
        return None


def scan_with_kiosk_api(invoice):
    """PATCH /parcel/kiosk/scan 한 번으로 처리 (서버가 상태 판단)."""
    try:
        res = api.kiosk_scan(invoice, config.DEFAULT_ZONE)
    except ApiError as e:
        return _api_error_result(e, invoice)
    except requests.RequestException as e:
        log.error("네트워크 오류: %s", e)
        return "NETWORK_ERROR"

    action = res["action"]
    p = res.get("parcel", {})
    if action == "ARRIVED":
        log.info("✅ 도착 처리: %s (%s)", p.get("alias"), p.get("ownerName"))
    elif action == "CLAIMER_REQUIRED" and not config.PI_CLAIM_QR:
        log.info("이미 도착한 택배예요 (%s) — 수령은 웹 키오스크에서 해 주세요", p.get("alias"))
    elif action == "CLAIMER_REQUIRED":
        with pending_lock:
            pending_claim.update(invoice=invoice, until=time.time() + config.CLAIM_QR_WAIT_SEC)
        log.info("📱 수령하려면 앱의 '수령 QR'을 카메라에 보여 주세요 (%d초 안에) — %s",
                 config.CLAIM_QR_WAIT_SEC, p.get("alias"))
    else:
        log.info("✅ 수령 처리: %s", p.get("alias"))
    return action


def handle_qr(token):
    """카메라가 수령 QR을 읽었을 때 호출된다."""
    token = token.strip()
    if not UUID_RE.match(token):
        return
    with pending_lock:
        invoice = pending_claim["invoice"]
        if invoice is None or time.time() >= pending_claim["until"]:
            return
    log.info("수령 QR 인식 → 수령 처리 요청 (%s)", invoice)
    try:
        api.kiosk_scan(invoice, claimer_qr_token=token)
    except ApiError as e:
        result = _api_error_result(e, invoice)
        if result == "BAD_REQUEST":
            log.warning("QR이 만료됐어요. 앱에서 새 QR을 띄워 다시 보여 주세요.")
        return  # 대기 상태는 유지 → 새 QR로 다시 시도 가능
    except requests.RequestException as e:
        log.error("네트워크 오류: %s", e)
        return
    with pending_lock:
        pending_claim.update(invoice=None, until=0.0)
    with history_lock:
        scan_history.append((time.time(), invoice, "CLAIMED"))
    log.info("✅ 수령 처리 완료: %s", invoice)


def scan_with_legacy_api(invoice):
    """서버에 키오스크 API가 없을 때: 목록 조회 후 complete / claim."""
    try:
        parcel = api.find_parcel(invoice)
        if parcel is None:
            result = "NOT_FOUND"
            log.warning("등록되지 않은 송장 %s", invoice)
        elif parcel["status"] == "PENDING":
            api.complete(invoice, config.DEFAULT_ZONE)
            result = "ARRIVED"
            log.info("✅ 도착 처리: %s (%s)", parcel["alias"], parcel.get("ownerName"))
        elif parcel["status"] == "ARRIVED":
            api.claim(invoice)
            result = "CLAIMED"
            log.info("✅ 수령 처리: %s", parcel["alias"])
        else:
            result = "ALREADY_CLAIMED"
            log.info("이미 수령된 택배 %s", invoice)
    except ApiError as e:
        result = f"ERROR_{e.status}"
        if e.status == 403:
            log.error("403: 권한 없음 — 수령 API가 택배 주인 본인만 허용하는지 확인 (CLAIM_PATH)")
        else:
            log.error("API 오류: %s", e)
    except requests.RequestException as e:
        result = "NETWORK_ERROR"
        log.error("네트워크 오류: %s", e)
    return result


# ── 방문 판정 ────────────────────────────────────────
def judge_visit(v: Visit):
    """방문 종료 후 SCAN_GRACE_SEC 만큼 기다렸다가 스캔 기록과 맞춰 판정."""
    def _judge():
        time.sleep(config.SCAN_GRACE_SEC)
        start, end = v.started - 2, v.last_seen + config.SCAN_GRACE_SEC
        with history_lock:
            scans = [s for s in scan_history if start <= s[0] <= end]

        if v.touched_at is None:
            log.info("판정: 지나감 (손 안 댐)")
        elif scans:
            log.info("판정: 정상 — 손 댐 + 스캔 %d건 %s", len(scans), [s[1] for s in scans])
        else:
            log.warning("🚨 판정: 미스캔 의심 — 택배함에 손을 댔지만 스캔 없이 떠남")
            report_suspect(v)
    threading.Thread(target=_judge, daemon=True).start()


def report_suspect(v: Visit):
    config.SNAPSHOT_DIR.mkdir(exist_ok=True)
    ts = datetime.fromtimestamp(v.touched_at).strftime("%Y%m%d_%H%M%S")
    path = config.SNAPSHOT_DIR / f"suspect_{ts}.jpg"
    if v.snapshot is not None:
        cv2.imwrite(str(path), v.snapshot)
    log.warning("증거 사진 저장: %s", path)

    if config.ALERT_API and path.exists():
        try:
            occurred = datetime.fromtimestamp(v.touched_at).isoformat(timespec="seconds")
            api.post_alert(path.read_bytes(), occurred)
            log.info("서버에 미스캔 의심 기록 업로드")
        except Exception as e:
            log.error("서버 업로드 실패: %s", e)

    if config.ALERT_WEBHOOK:
        try:
            with open(path, "rb") as f:
                requests.post(config.ALERT_WEBHOOK,
                              data={"content": f"🚨 택배함 미스캔 의심 ({ts})"},
                              files={"file": f}, timeout=10)
        except Exception as e:
            log.error("웹훅 실패: %s", e)


speaker = Speaker()


def on_box_event(kind):
    """서성임/손 댐 → 정상 이용 중이 아니면 택배함 안내음."""
    if waiting_for_qr():
        return  # 수령 QR을 기다리는 중 = 정상 수령 중
    with history_lock:
        recent = any(time.time() - t < config.RECENT_SCAN_SEC for t, _, _ in scan_history)
    if recent:
        return  # 방금 바코드를 찍은 사람
    speaker.play(config.BOX_WARNING_SOUND, "서성임" if kind == "LOITER" else "손 댐")


def purge_old_snapshots():
    """보관 기간(기본 7일)이 지난 사진을 지웁니다. 하루에 한 번 실행."""
    while True:
        cutoff = time.time() - config.SNAPSHOT_RETENTION_DAYS * 86400
        if config.SNAPSHOT_DIR.exists():
            for f in config.SNAPSHOT_DIR.glob("*.jpg"):
                if f.stat().st_mtime < cutoff:
                    f.unlink(missing_ok=True)
                    log.info("보관 기간 지난 사진 삭제: %s", f.name)
        time.sleep(86400)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true", help="모니터에 카메라 화면 표시")
    ap.add_argument("--view", action="store_true", help="노트북 브라우저로 카메라 화면 보기 (SSH 터널 필요)")
    ap.add_argument("--no-camera", action="store_true", help="스캐너만 테스트")
    ap.add_argument("--arrival", action="store_true", help="택배 도착 처리만 하기 (스캐너 독점, 카메라 끔)")
    args = ap.parse_args()
    if args.arrival:
        config.SCANNER_MODE = "arrival"
        args.no_camera = True

    log.info("스캔 방식: %s / 서버 알림 업로드: %s",
             "키오스크 API(/parcel/kiosk/scan)" if config.KIOSK_SCAN_API else "기존 API(목록 조회 + complete/claim)",
             "켜짐" if config.ALERT_API else "꺼짐")
    threading.Thread(target=scan_loop, args=(handle_scan, config.SCANNER_MODE != "listen"),
                     daemon=True).start()
    threading.Thread(target=purge_old_snapshots, daemon=True).start()
    threading.Thread(target=api.keep_alive, daemon=True).start()
    if args.no_camera:
        while True:
            time.sleep(60)
    viewer = Viewer() if args.view else None
    if viewer:
        viewer.start()
    BoxWatcher(on_visit_end=judge_visit, on_qr=handle_qr, qr_active=waiting_for_qr,
               on_box_event=on_box_event).run(show=args.show, viewer=viewer)


if __name__ == "__main__":
    main()
