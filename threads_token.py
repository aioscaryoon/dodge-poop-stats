# 스레드 조회수를 클라우드(GitHub Actions)에서 읽게 하는 토큰을 등록한다(2026-12-22).
#   python threads_token.py         : 개발자 대시보드(Threads API 액세스 > 설정 > 사용자 토큰 생성기)에서 복사한
#                                     60일 토큰을 붙여 넣으면 ~/.oscarstudio/threads-token.txt 에 저장하고 GitHub 비밀 값 THREADS_TOKEN 으로 넣는다.
#   python threads_token.py --sync  : 파일의 토큰을 비밀 값으로 다시 넣는다. PC 조회수 서버(sns-views/scrape.py)가
#                                     토큰을 7일마다 연장한 뒤 부른다(클라우드 쪽 토큰도 같이 새것이 된다).
# 토큰은 화면에 보이지 않게 받고 어디에도 출력하지 않는다.
import getpass, json, subprocess, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

KEY = Path.home() / ".oscarstudio" / "threads-token.txt"
REPO = "aioscaryoon/dodge-poop-stats"
GH = r"C:\Program Files\GitHub CLI\gh.exe"


def secret(tok):
    r = subprocess.run([GH, "secret", "set", "THREADS_TOKEN", "-R", REPO], input=tok.encode(), capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        sys.exit(f"GitHub 비밀 값 넣기 실패({r.returncode}). 토큰은 파일에 저장됨: Claude에게 알려 주세요.")


if "--sync" in sys.argv:
    secret(KEY.read_text(encoding="utf-8").strip())
    print("threads token synced")
    sys.exit()

tok = getpass.getpass("스레드 액세스 토큰 붙여넣기(화면에 안 보임) 후 Enter: ").strip()
try:
    for path, q in (("me", {"fields": "username"}), ("me/threads", {"fields": "id", "limit": 1})):
        with urllib.request.urlopen(f"https://graph.threads.com/v1.0/{path}?{urllib.parse.urlencode(dict(q, access_token=tok))}", timeout=30) as r:
            me = json.loads(r.read().decode("utf-8")) if path == "me" else me
except urllib.error.HTTPError as e:
    msg = json.loads(e.read().decode("utf-8", "replace") or "{}").get("error", {}).get("message", "")
    sys.exit(f"토큰으로 스레드를 못 읽음: {e.code} {msg}")   # Meta 오류 문구에는 토큰이 들어가지 않는다
KEY.parent.mkdir(parents=True, exist_ok=True)
KEY.write_text(tok, encoding="utf-8")
secret(tok)
print(f"등록 완료: @{me.get('username')}, 글 읽기 OK (60일 토큰, PC 조회수 서버가 7일마다 연장해 클라우드에도 넣음)")
