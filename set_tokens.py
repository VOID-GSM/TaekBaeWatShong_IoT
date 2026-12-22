"""구글 로그인 계정으로 키오스크를 돌릴 때: 브라우저에서 받은 토큰을 저장합니다.

GET /auth/token?code=... 응답의 token, refreshToken 값을 붙여 넣으세요.
이후에는 키오스크가 /auth/refresh 로 알아서 갱신합니다(하루 1회 자동 갱신).
"""
import json

import config

token = input("token: ").strip()
refresh = input("refreshToken: ").strip()
if not token or len(refresh) != 43:
    raise SystemExit("값이 비었거나 refreshToken 길이(43자)가 맞지 않습니다.")
config.TOKEN_FILE.write_text(json.dumps({"token": token, "refreshToken": refresh}))
config.TOKEN_FILE.chmod(0o600)
print("저장 완료:", config.TOKEN_FILE)
