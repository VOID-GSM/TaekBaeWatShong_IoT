"""CCTV 화면을 다른 컴퓨터의 브라우저로 보기.

학생이 찍히는 화면이라 네트워크에 열지 않는다. 파이 자신(127.0.0.1)에서만 열리므로
노트북에서는 SSH 터널로 봐야 한다:  ssh -L 8090:localhost:8090 user12@<파이 주소>
"""
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

log = logging.getLogger("viewer")

PORT = 8090
PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><title>택배함 CCTV</title>
<style>body{margin:0;background:#111;height:100vh;display:grid;place-items:center}
img{width:100vw;height:100vh;object-fit:contain}</style>
<img src="/stream" alt="택배함 CCTV 화면"></html>""".encode()


class Viewer:
    def __init__(self, port=PORT):
        self.port = port
        self._cond = threading.Condition()
        self._jpeg = None
        self._seq = 0
        self._watchers = 0

    @property
    def watching(self) -> bool:
        """보는 사람이 있을 때만 그림을 만들어 CPU를 아낀다."""
        return self._watchers > 0

    def push(self, img):
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        if ok:
            with self._cond:
                self._jpeg, self._seq = buf.tobytes(), self._seq + 1
                self._cond.notify_all()

    def start(self):
        viewer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                # 다른 웹사이트가 주소를 속여 이 화면을 가져가지 못하게 막는다
                if self.headers.get("Host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
                    return self.send_error(403)
                if self.path == "/":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(PAGE)))
                    self.end_headers()
                    self.wfile.write(PAGE)
                elif self.path == "/stream":
                    viewer._stream(self)
                else:
                    self.send_error(404)

        try:
            server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        except OSError as e:
            log.warning("CCTV 보기를 열 수 없음(%s) — 감시는 계속함", e)
            return
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info("CCTV 보기 준비됨: SSH 터널을 연 노트북에서 http://localhost:%d", self.port)

    def _stream(self, req):
        req.send_response(200)
        req.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        req.send_header("Cache-Control", "no-store")
        req.send_header("Cross-Origin-Resource-Policy", "same-origin")
        req.end_headers()
        with self._cond:
            self._watchers += 1
            seen = self._seq   # 예전에 멈춘 그림 말고 지금부터의 그림만 보낸다
        try:
            while True:
                with self._cond:
                    if not self._cond.wait_for(lambda: self._seq != seen, timeout=30):
                        break
                    seen, jpeg = self._seq, self._jpeg
                req.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpeg))
                req.wfile.write(jpeg + b"\r\n")
        except OSError:
            pass   # 브라우저를 닫음
        finally:
            with self._cond:
                self._watchers -= 1
