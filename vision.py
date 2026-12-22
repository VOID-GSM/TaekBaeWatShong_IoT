"""카메라 + 포즈 인식 AI로 '택배함에 손을 댔는지' 판단.

YOLOv8 포즈 모델은 사람마다 17개 관절 좌표를 주는데, 그중 손목(9, 10번)이
택배함 영역(ROI) 안에 들어오면 '택배함에 손을 댄 것'으로 봅니다.
"""
import glob
import logging
import os
import time
from dataclasses import dataclass, field

import cv2
import numpy as np
from ultralytics import YOLO

import config

log = logging.getLogger("vision")
LEFT_WRIST, RIGHT_WRIST = 9, 10


@dataclass
class Visit:
    """사람 1회 방문(화면에 나타남 → 사라짐)."""
    started: float
    last_seen: float
    touched_at: float | None = None      # 처음 손 댄 시각
    loiter_fired: bool = False           # 서성임 안내를 이번 방문에 이미 했는지
    snapshot: np.ndarray | None = field(default=None, repr=False)


def find_usb_camera() -> str:
    """USB 웹캠의 /dev/videoN 경로. 카메라 모듈(CSI)은 by-id 목록에 나오지 않는다."""
    if config.USB_CAMERA_DEVICE:
        return os.path.realpath(config.USB_CAMERA_DEVICE)
    found = sorted(glob.glob("/dev/v4l/by-id/usb-*-video-index0"))
    if not found:
        raise RuntimeError("USB 웹캠을 못 찾음 → 연결을 확인하거나 .env 의 USB_CAMERA_DEVICE 지정")
    return os.path.realpath(found[0])


def open_usb_camera():
    """USB 웹캠. 선이 빠지거나 화면이 안 들어오면 다시 연결한다."""
    def connect():
        path = find_usb_camera()
        cap = cv2.VideoCapture(path, cv2.CAP_V4L2)
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAM_SIZE[0])
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAM_SIZE[1])
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)   # 밀린 옛날 화면 대신 최신 화면을 본다
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"USB 웹캠을 열 수 없음: {path} (다른 프로그램이 쓰는 중인지 확인)")
        log.info("USB 웹캠 연결: %s", path)
        return cap

    cap = connect()

    def grab():
        nonlocal cap
        if cap is not None:
            ok, frame = cap.read()
            if ok:
                return frame
            log.warning("웹캠 화면이 안 들어옴 → 다시 연결")
            cap.release()
            cap = None
        try:
            cap = connect()
        except RuntimeError as e:
            log.warning("%s — 3초 후 재시도", e)
            time.sleep(3)
        return None

    return grab


def open_csi_camera():
    """라즈베리파이 카메라 모듈 (CSI)."""
    from picamera2 import Picamera2
    cam = Picamera2()
    cam.configure(cam.create_video_configuration(
        main={"size": config.CAM_SIZE, "format": "RGB888"}))
    cam.start()
    time.sleep(1)
    return lambda: cam.capture_array()  # RGB888 = 실제 BGR 순서


def open_camera():
    """CAMERA_SOURCE 에 적힌 카메라만 연다(다른 카메라는 키오스크 웹이 쓴다)."""
    return open_usb_camera() if config.CAMERA_SOURCE == "usb" else open_csi_camera()


class BoxWatcher:
    def __init__(self, on_visit_end, on_qr=None, qr_active=None, on_box_event=None):
        self.model = YOLO(config.MODEL_PATH, task="pose")
        self.on_visit_end = on_visit_end
        # 택배함 앞 행동 알림: "LOITER"(서성임) / "TOUCH"(손 댐) → 안내음 판단은 main에서
        self.on_box_event = on_box_event or (lambda kind: None)
        # 바코드 스캐너(DE1200)는 1D 전용이라 QR을 못 읽는다 → 수령 QR은 카메라로 읽는다.
        self.on_qr = on_qr
        self.qr_active = qr_active or (lambda: False)
        self.qr = cv2.QRCodeDetector()
        self.last_qr = (None, 0.0)
        w, h = config.CAM_SIZE
        self.roi = np.array([(x * w, y * h) for x, y in config.BOX_ROI], np.int32)
        self.visit: Visit | None = None
        self.in_box_streak = 0

    def _hand_in_box(self, result) -> tuple[bool, bool]:
        """(사람 있음, 손목이 ROI 안) 반환"""
        if result.keypoints is None or result.boxes is None or len(result.boxes) == 0:
            return False, False
        person = False
        kps = result.keypoints.data.cpu().numpy()       # (사람수, 17, 3) x,y,conf
        confs = result.boxes.conf.cpu().numpy()
        for kp, c in zip(kps, confs):
            if c < config.PERSON_CONF:
                continue
            person = True
            for idx in (LEFT_WRIST, RIGHT_WRIST):
                x, y, kc = kp[idx]
                if kc >= config.KEYPOINT_CONF and \
                        cv2.pointPolygonTest(self.roi, (float(x), float(y)), False) >= 0:
                    return True, True
        return person, False

    def _read_qr(self, frame, now):
        """수령 대기 중일 때만 QR을 찾는다(평소엔 CPU 아끼기)."""
        if not (self.on_qr and self.qr_active()):
            return
        try:
            text, _, _ = self.qr.detectAndDecode(frame)
        except cv2.error:
            return
        if not text:
            return
        last_text, last_t = self.last_qr
        if text == last_text and now - last_t < 3:
            return   # 같은 QR이 계속 보이면 3초에 한 번만 보낸다
        self.last_qr = (text, now)
        self.on_qr(text)

    def step(self, frame):
        now = time.time()
        self._read_qr(frame, now)
        res = self.model.predict(frame, imgsz=config.MODEL_IMGSZ, verbose=False)[0]
        person, hand = self._hand_in_box(res)

        if person:
            if self.visit is None:
                self.visit = Visit(started=now, last_seen=now)
                log.info("사람 등장")
            self.visit.last_seen = now
            if not self.visit.loiter_fired and now - self.visit.started >= config.LOITER_SEC:
                self.visit.loiter_fired = True
                log.info("택배함 앞 서성임 감지 (%d초 이상)", config.LOITER_SEC)
                self.on_box_event("LOITER")

        self.in_box_streak = self.in_box_streak + 1 if hand else 0
        if self.visit and self.in_box_streak >= config.HAND_IN_BOX_FRAMES \
                and self.visit.touched_at is None:
            self.visit.touched_at = now
            self.visit.snapshot = res.plot()            # 관절 그려진 증거 사진
            log.info("택배함에 손 댐 감지")
            self.on_box_event("TOUCH")

        if self.visit and now - self.visit.last_seen > config.PERSON_GONE_SEC:
            v, self.visit = self.visit, None
            self.in_box_streak = 0
            log.info("사람 떠남 (손 댐=%s)", v.touched_at is not None)
            self.on_visit_end(v)
        return res

    def run(self, show=False, viewer=None):
        grab = open_camera()
        while True:
            frame = grab()
            if frame is None:
                time.sleep(0.1)
                continue
            res = self.step(frame)
            watched = viewer is not None and viewer.watching
            if not (show or watched):
                continue
            img = res.plot()
            cv2.polylines(img, [self.roi], True, (0, 200, 255), 2)
            if watched:
                viewer.push(img)
            if show:
                cv2.imshow("parcel-box", img)
                if cv2.waitKey(1) == 27:
                    break
