"""택배함 영역(ROI) 맞추기: 화면에서 택배함 꼭짓점을 차례로 클릭 → Enter.
출력된 BOX_ROI 값을 config.py에 붙여 넣으세요. (모니터 연결 또는 VNC 필요)"""
import cv2
import numpy as np

import config
from vision import open_camera

pts = []
grab = open_camera()
w, h = config.CAM_SIZE


def on_click(event, x, y, *_):
    if event == cv2.EVENT_LBUTTONDOWN:
        pts.append((x, y))


cv2.namedWindow("calibrate")
cv2.setMouseCallback("calibrate", on_click)
while True:
    frame = grab()
    if frame is None:   # 웹캠이 다시 연결되는 중
        continue
    img = frame.copy()
    for p in pts:
        cv2.circle(img, p, 5, (0, 200, 255), -1)
    if len(pts) > 1:
        cv2.polylines(img, [np.array(pts, np.int32)], len(pts) > 2, (0, 200, 255), 2)
    cv2.putText(img, "click corners, Enter=save, Backspace=undo", (10, 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    cv2.imshow("calibrate", img)
    k = cv2.waitKey(30)
    if k == 13 and len(pts) >= 3:
        break
    if k == 8 and pts:
        pts.pop()

print("BOX_ROI =", [(round(x / w, 3), round(y / h, 3)) for x, y in pts])
