# 인스타 조회수를 클라우드(GitHub Actions)에서 읽게 하는 토큰을 한 번 등록한다(2026-12-22).
# 그래프 API 탐색기에서 만든 사용자 토큰을 붙여 넣으면: (앱 시크릿이 있으면 60일 토큰으로 바꾼 뒤)
# 페이스북 페이지 토큰(긴 수명 사용자 토큰에서 나오면 만료 없음)과 연결된 인스타 계정 ID를 찾아
# GitHub 비밀 값 IG_TOKEN, IG_ID로 넣는다. 토큰·시크릿은 화면에 보이지 않게 받고 어디에도 출력·저장하지 않는다.
import getpass, json, subprocess, urllib.parse, urllib.request

API = "https://graph.facebook.com/v21.0"
APP_ID = "1877925146964819"
REPO = "aioscaryoon/dodge-poop-stats"
GH = r"C:\Program Files\GitHub CLI\gh.exe"


def get(path, **q):
    with urllib.request.urlopen(f"{API}/{path}?{urllib.parse.urlencode(q)}", timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


tok = getpass.getpass("탐색기의 액세스 토큰 붙여넣기(화면에 안 보임) 후 Enter: ").strip()
sec = getpass.getpass("앱 시크릿 코드(없으면 그냥 Enter): ").strip()
if sec:
    tok = get("oauth/access_token", grant_type="fb_exchange_token", client_id=APP_ID,
              client_secret=sec, fb_exchange_token=tok)["access_token"]
pages = get("me/accounts", fields="name,access_token,instagram_business_account{id,username}", access_token=tok).get("data", [])
page = next((p for p in pages if p.get("instagram_business_account")), None)
if not page:
    raise SystemExit("인스타 계정이 연결된 페이스북 페이지를 못 찾음: " + ", ".join(p["name"] for p in pages))
ig = page["instagram_business_account"]
ptok = page["access_token"]
media = get(f"{ig['id']}/media", fields="id", limit=1, access_token=ptok)   # 읽히는지 확인
exp = get("debug_token", input_token=ptok, access_token=ptok)["data"].get("expires_at", 0)
for name, val in (("IG_TOKEN", ptok), ("IG_ID", ig["id"])):
    subprocess.run([GH, "secret", "set", name, "-R", REPO], input=val.encode(), check=True)
print(f"등록 완료: @{ig['username']} (페이지 {page['name']}), 게시물 읽기 OK, 토큰 " + ("만료 없음" if not exp else "만료 있음(앱 시크릿을 넣어 다시 실행하면 만료 없음)"))
