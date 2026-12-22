# 인스타 조회수를 클라우드(GitHub Actions)에서 읽게 하는 토큰을 등록·연장한다(2026-12-22).
#   python ig_token.py            : 개발자 대시보드(Instagram API > 액세스 토큰 생성)에서 복사한 토큰을 붙여 넣으면
#                                   ~/.oscarstudio/ig-token.txt 에 저장하고 GitHub 비밀 값 IG_TOKEN, IG_ID 로 넣는다.
#   python ig_token.py --refresh  : 저장된 토큰(60일)을 새 60일 토큰으로 연장해 파일·비밀 값을 바꾼다.
#                                   PC 조회수 서버(server.py)가 7일마다 부른다.
# 토큰은 화면에 보이지 않게 받고 어디에도 출력하지 않는다.
import getpass, json, os, subprocess, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

API = "https://graph.instagram.com"
FB = "https://graph.facebook.com"   # 비즈니스 포트폴리오 구성 'views read'에서 만든 시스템 사용자 토큰(EAA..., 만료 없음)은 여기로
IG_ID = "17841469343821762"         # @oscarstudio_kr (개발자 대시보드 Instagram 계정 ID)
KEY = Path.home() / ".oscarstudio" / "ig-token.txt"
REPO = "aioscaryoon/dodge-poop-stats"
GH = r"C:\Program Files\GitHub CLI\gh.exe"


def get(path, host=API, **q):
    with urllib.request.urlopen(f"{host}/{path}?{urllib.parse.urlencode(q)}", timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def secret(name, val):
    subprocess.run([GH, "secret", "set", name, "-R", REPO], input=val.encode(), check=True,
                   capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


if "--refresh" in sys.argv:
    if not KEY.read_text(encoding="utf-8").startswith("IG"):
        sys.exit()   # 시스템 사용자 토큰은 만료가 없어 연장하지 않는다
    tok = get("refresh_access_token", grant_type="ig_refresh_token", access_token=KEY.read_text(encoding="utf-8").strip())["access_token"]
    KEY.write_text(tok, encoding="utf-8")
    secret("IG_TOKEN", tok)
    print("ig token refreshed")
    sys.exit()

tok = getpass.getpass("인스타 액세스 토큰 붙여넣기(화면에 안 보임) 후 Enter: ").strip()
def try_get(host, path, **q):
    try:
        return get(f"v21.0/{path}", host=host, access_token=tok, **q)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        print(f"  {host.split('//')[1]}/{path}: {e.code} {msg}")   # Meta 오류 문구에는 토큰이 들어가지 않는다
        return None

me = host = None
for h, path, q in ((API, "me", {"fields": "user_id,username"}), (FB, IG_ID, {"fields": "username"})):
    r = try_get(h, path, **q)
    if r:
        me, host = dict(r, user_id=r.get("user_id", IG_ID)), h
        break
if not me:
    try_get(FB, "me", fields="id,name")   # 진단용: 토큰 자체가 살아 있는지
    sys.exit("토큰으로 인스타 계정을 못 읽음. 위 오류 문구를 Claude에게 알려 주세요.")
if not try_get(host, f"{me['user_id']}/media", fields="id", limit=1):
    sys.exit("계정은 읽히지만 게시물 읽기 실패. 위 오류 문구를 Claude에게 알려 주세요.")
KEY.parent.mkdir(parents=True, exist_ok=True)
KEY.write_text(tok, encoding="utf-8")
secret("IG_TOKEN", tok)
secret("IG_ID", str(me["user_id"]))
secret("IG_HOST", host)
print(f"등록 완료: @{me['username']}, 게시물 읽기 OK " + ("(60일 토큰, PC 조회수 서버가 7일마다 자동 연장)" if tok.startswith("IG") else "(만료 없는 토큰)") + "")
