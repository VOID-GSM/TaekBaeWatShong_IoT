"""설정값. 민감한 값(비밀번호, 토큰)은 .env 또는 환경변수로 넣으세요."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).with_name(".env"))
except ImportError:
    pass

# ── 서버 ─────────────────────────────────────────────
API_BASE = os.getenv("API_BASE", "https://taekbaewatshong-dev.https.gsmsv.site")
# 라즈베리파이는 학생안전부(ADMIN, adminType=STAFF) 계정으로 로그인합니다.
STAFF_EMAIL = os.getenv("STAFF_EMAIL", "")
STAFF_PASSWORD = os.getenv("STAFF_PASSWORD", "")
TOKEN_FILE = Path(os.getenv("TOKEN_FILE", Path(__file__).with_name(".tokens.json")))

# 도착 처리 시 넣을 보관 구역(A~F). 택배함이 한 구역이면 고정값으로 두면 됩니다.
DEFAULT_ZONE = os.getenv("DEFAULT_ZONE", "") or None

def _flag(name, default="0"):
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


# 서버에 PATCH /parcel/kiosk/scan 이 배포되면 KIOSK_SCAN_API=1 로 켜세요.
#  - 켜면: 스캔 1번 = 요청 1번. 서버가 상태를 보고 도착/수령을 알아서 처리합니다.
#  - 끄면(기본): GET /parcel 로 상태를 찾은 뒤 complete / claim 을 따로 호출합니다.
#    이때 /parcel/claim 은 택배 주인 본인만 허용돼서 수령 처리는 403이 납니다.
KIOSK_SCAN_API = _flag("KIOSK_SCAN_API", "1")   # 서버 배포 완료(#81) → 기본으로 켬
CLAIM_QR_WAIT_SEC = 60   # 택배 바코드를 찍은 뒤 수령 QR을 기다리는 시간
# 수령은 웹 키오스크(노트북·아이패드)가 맡는다 → 라즈베리파이 카메라로 수령 QR을 읽지 않음.
# 라즈베리파이에서 직접 수령까지 하려면 PI_CLAIM_QR=1
PI_CLAIM_QR = _flag("PI_CLAIM_QR", "0")
SCAN_PATH = os.getenv("SCAN_PATH", "/parcel/kiosk/scan")
CLAIM_PATH = os.getenv("CLAIM_PATH", "/parcel/claim")

# 서버에 POST /parcel/kiosk/alerts 가 배포되면 ALERT_API=1 로 켜세요.
# 켜면 미스캔 의심 사진을 서버로 올려서 학생생활안전부가 관리자 앱에서 봅니다.
ALERT_API = _flag("ALERT_API", "1")   # 서버 배포 완료(#80) → 기본으로 켬
ALERT_PATH = os.getenv("ALERT_PATH", "/parcel/kiosk/alerts")

# ── 바코드 스캐너 (USB HID 키보드 방식) ──────────────────
# 비워 두면 이름에 아래 키워드가 들어간 입력장치를 자동으로 찾습니다.
SCANNER_DEVICE = os.getenv("SCANNER_DEVICE", "")  # 예: /dev/input/event3
# "hid"는 넣지 마세요. 키보드·마우스 이름(HID 413d:2107 등)에도 들어가서 엉뚱한 장치를 잡습니다.
SCANNER_NAME_HINTS = ["barcode", "scanner", "dyscan", "usbkey"]
# 스캐너를 어떻게 쓸지
#   listen : 키오스크 웹이 수령 처리에 쓰는 스캐너를 옆에서 듣기만 한다(서버 요청 없음).
#            방금 찍은 사람을 정상 이용자로 보려는 것이라 웹과 동시에 켜 둘 수 있다.
#   arrival: 스캐너를 독점해서 도착 처리한다. 켜져 있는 동안 웹은 스캐너를 못 쓴다.
SCANNER_MODE = os.getenv("SCANNER_MODE", "arrival").strip().lower()
DUPLICATE_SCAN_SEC = 3.0  # 같은 송장 연속 스캔 무시 시간

# ── 카메라 / AI ────────────────────────────────────────
# 택배함 감시에 쓸 카메라: "usb"(USB 웹캠) / "csi"(카메라 모듈)
CAMERA_SOURCE = os.getenv("CAMERA_SOURCE", "usb").strip().lower()
USB_CAMERA_DEVICE = os.getenv("USB_CAMERA_DEVICE", "")  # 비우면 자동. 예: /dev/video1
CAM_SIZE = (640, 480)
MODEL_PATH = os.getenv("MODEL_PATH", "yolov8n-pose.pt")  # NCNN 변환 시 "yolov8n-pose_ncnn_model"
MODEL_IMGSZ = 320
PERSON_CONF = 0.5
KEYPOINT_CONF = 0.5

# 화면에서 택배함이 보이는 영역(0~1 비율 좌표 다각형). 설치 후 calibrate.py로 맞추세요.
BOX_ROI = [(0.30, 0.35), (0.95, 0.35), (0.95, 0.95), (0.30, 0.95)]

HAND_IN_BOX_FRAMES = 3      # 손목이 연속 N프레임 ROI 안에 있으면 "택배함에 손 댐"
PERSON_GONE_SEC = 4.0       # 사람이 이 시간 동안 안 보이면 방문 종료
SCAN_GRACE_SEC = 10.0       # 방문 종료 후에도 이 시간 안에 찍은 스캔은 같은 방문으로 인정
SNAPSHOT_DIR = Path(os.getenv("SNAPSHOT_DIR", Path(__file__).with_name("snapshots")))
SNAPSHOT_RETENTION_DAYS = 7   # 약관에 적은 보관 기간. 라즈베리파이에 남은 사진도 이 기간이 지나면 지웁니다.

# ── 택배함 안내음 ─────────────────────────────────────
# 사람이 택배함 앞에서 서성이거나(LOITER_SEC 이상 머묾) 택배함에 손을 대면 재생.
# 이미 바코드를 찍었거나 수령 QR을 기다리는 중이면(정상 수령 중) 재생하지 않는다.
BOX_AUDIO_ENABLED = _flag("BOX_AUDIO_ENABLED", "1")
BOX_WARNING_SOUND = Path(__file__).with_name("sounds") / "box_warning.wav"
# 재생할 스피커. 비우면 기본 출력. 예: 유선 스피커(이어폰 잭) 노드 이름
#   wpctl status 로 번호 확인 → wpctl inspect 번호 | grep node.name
BOX_AUDIO_TARGET = os.getenv("BOX_AUDIO_TARGET", "")
LOITER_SEC = 4              # 이 시간 넘게 머물면 서성임으로 봄
ALERT_COOLDOWN_SEC = 20     # 안내음이 끝나고 이 시간 안에는 다시 안 틂(안내음 길이 약 12초 포함)
RECENT_SCAN_SEC = 15        # 이 시간 안에 바코드를 찍었으면 정상 이용자로 봄

# 미스캔 의심 시 알릴 웹훅(디스코드/슬랙 등). 비워 두면 로그+사진만 남깁니다.
ALERT_WEBHOOK = os.getenv("ALERT_WEBHOOK", "")
