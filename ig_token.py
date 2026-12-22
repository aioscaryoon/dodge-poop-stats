# 인스타 조회수를 클라우드(GitHub Actions)에서 읽게 하는 토큰을 등록·연장한다(2026-12-22).
#   python ig_token.py            : 개발자 대시보드(Instagram API > 액세스 토큰 생성)에서 복사한 토큰을 붙여 넣으면
#                                   ~/.oscarstudio/ig-token.txt 에 저장하고 GitHub 비밀 값 IG_TOKEN, IG_ID 로 넣는다.
#   python ig_token.py --refresh  : 저장된 토큰(60일)을 새 60일 토큰으로 연장해 파일·비밀 값을 바꾼다.
#                                   PC 조회수 서버(server.py)가 7일마다 부른다.
# 토큰은 화면에 보이지 않게 받고 어디에도 출력하지 않는다.
import getpass, json, os, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path

API = "https://graph.instagram.com"
KEY = Path.home() / ".oscarstudio" / "ig-token.txt"
REPO = "aioscaryoon/dodge-poop-stats"
GH = r"C:\Program Files\GitHub CLI\gh.exe"


def get(path, **q):
    with urllib.request.urlopen(f"{API}/{path}?{urllib.parse.urlencode(q)}", timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def secret(name, val):
    subprocess.run([GH, "secret", "set", name, "-R", REPO], input=val.encode(), check=True,
                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if "--refresh" in sys.argv:
    tok = get("refresh_access_token", grant_type="ig_refresh_token", access_token=KEY.read_text(encoding="utf-8").strip())["access_token"]
    KEY.write_text(tok, encoding="utf-8")
    secret("IG_TOKEN", tok)
    print("ig token refreshed")
    sys.exit()

tok = getpass.getpass("인스타 액세스 토큰 붙여넣기(화면에 안 보임) 후 Enter: ").strip()
me = get("v21.0/me", fields="user_id,username", access_token=tok)
get(f"v21.0/{me['user_id']}/media", fields="id", limit=1, access_token=tok)   # 게시물이 읽히는지 확인
KEY.parent.mkdir(parents=True, exist_ok=True)
KEY.write_text(tok, encoding="utf-8")
secret("IG_TOKEN", tok)
secret("IG_ID", str(me["user_id"]))
print(f"등록 완료: @{me['username']}, 게시물 읽기 OK (60일 토큰, PC 조회수 서버가 7일마다 자동 연장)")
