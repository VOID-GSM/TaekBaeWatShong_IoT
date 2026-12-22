# 택배함 키오스크 (라즈베리파이)

- **바코드 스캐너(DE1200)** → 송장 상태를 조회해 `PENDING`이면 **도착 처리**(`PATCH /parcel/complete`), `ARRIVED`이면 **수령 처리**(`PATCH /parcel/claim`)
- **USB 웹캠 + YOLOv8 포즈 AI** → 손목이 택배함 영역에 들어오면 "손 댐"으로 기록
- 방문이 끝나면 맞춰 보고 **손 댐 + 스캔 없음 = 미스캔 의심** → 사진 저장 + 웹훅 알림

## 설치 (Raspberry Pi OS Bookworm, Pi 4/5 권장)

```bash
sudo apt update && sudo apt install -y python3-picamera2 python3-venv
python3 -m venv --system-site-packages venv   # picamera2를 venv에서 쓰려면 필수
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && nano .env              # STAFF 계정 입력
sudo usermod -aG input $USER                   # 스캐너(/dev/input) 권한, 재로그인 필요
```

속도 올리기(권장): 포즈 모델을 NCNN으로 변환하면 Pi에서 몇 배 빨라집니다.

```bash
yolo export model=yolov8n-pose.pt format=ncnn imgsz=320
# .env 에 MODEL_PATH=yolov8n-pose_ncnn_model
```

## 실행 순서

```bash
python -m evdev.evtest            # 스캐너가 어떤 이름/event 번호인지 확인
python main.py --no-camera        # 1) 스캐너 + API만 테스트
python calibrate.py               # 2) 택배함 영역 클릭 → BOX_ROI 를 config.py에
python main.py --show             # 3) 화면 보면서 전체 테스트
python main.py --view             #    노트북 브라우저로 보기: 노트북에서 ssh -L 8090:localhost:8090 user12@<파이 주소> 후 http://localhost:8090
python main.py                    # 4) 실운영 (systemd 등록 추천)
```

## ⚠️ 수령 API 권한 문제

현재 `PATCH /parcel/claim`은 **택배 주인 본인 토큰**만 허용합니다. 라즈베리파이는 STAFF 계정으로 로그인하므로 수령 처리에서 403이 납니다.
백엔드에 STAFF(또는 기기 API 키)가 호출할 수 있는 키오스크용 수령 API를 추가하고, `.env`의 `CLAIM_PATH`만 바꾸면 됩니다.
