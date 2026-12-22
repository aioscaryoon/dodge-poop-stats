# SNS 공개 화면(로그인 없이)에서 영상별 조회수를 읽어 JSON으로 돌려준다.
import asyncio, json, os, re, sys, time, urllib.parse, urllib.request
from pathlib import Path
from playwright.async_api import async_playwright

HERE = Path(__file__).parent
CONF = json.loads((HERE / "videos.json").read_text(encoding="utf-8"))

# "조회수 1.2만회", "1,234", "3.4K", "조회수 없음" 같은 글자를 숫자로 바꾼다.
def num(t):
    t = (t or "").replace(",", "").strip()
    if not t or "없음" in t or "No views" in t:
        return 0
    m = re.search(r"([\d.]+)\s*(천|만|억|K|M|B)?", t, re.I)
    if not m:
        return 0
    v = float(m.group(1))
    mul = {"천": 1e3, "만": 1e4, "억": 1e8, "k": 1e3, "m": 1e6, "b": 1e9}.get((m.group(2) or "").lower(), 1)
    return int(round(v * mul))

# 제목 글자로 어떤 영상인지 고른다(설정의 keywords). 못 찾으면 None.
def match(title):
    low = (title or "").lower()
    for v in CONF["videos"]:
        if any(k.lower() in low for k in v.get("keywords", [])):
            return v["id"]
    return None

# 플랫폼별 고유 ID(인스타·페북 릴스)로 영상을 고른다.
def match_id(platform, rid):
    for v in CONF["videos"]:
        if rid in v.get(platform, []):
            return v["id"]
    return None

async def youtube(ctx, handle):
    p = await ctx.new_page()
    await p.goto(f"https://www.youtube.com/@{handle}/shorts", wait_until="domcontentloaded")
    await p.wait_for_selector("ytd-rich-item-renderer", timeout=20000)
    await p.wait_for_timeout(1500)
    rows = await p.eval_on_selector_all("ytd-rich-item-renderer", "els=>els.map(e=>[e.innerText.replace(/\\s+/g,' ').trim(), e.querySelector('a[href*=\"/shorts/\"]')?.href||''])")
    out = []
    for r, url in rows:
        m = re.search(r"(조회수.*?(?:회|없음)|[\d.,]+[KMB]?\s*views|No views)\s*$", r)
        title = r[: m.start()].strip() if m else r
        out.append({"title": title, "views": num(m.group(1) if m else ""), "url": url})
    return out

# 틱톡·X는 자동 브라우저(로그인 안 한 공개 화면)를 막는다. playstats.live()가 로그인된 전용 크롬으로
# 방금 읽어 둔 play-csv/<이름>.json(15분 안)을 쓴다. 그 파일에 {"error": ...}가 있으면 그 사유로 실패 처리한다.
def logged(name):
    f = HERE / "play-csv" / f"{name}.json"
    if not f.exists() or time.time() - f.stat().st_mtime > 900:
        raise RuntimeError(f"{name} 새 값 없음(로그인: python playstats.py --login)")
    d = json.loads(f.read_text(encoding="utf-8"))
    if isinstance(d, dict):
        raise RuntimeError(d.get("error", "읽기 실패"))
    return d

async def tiktok(ctx, user):
    return logged("tiktok")

async def reels(ctx, url, sel):
    p = await ctx.new_page()
    await p.goto(url, wait_until="domcontentloaded")
    await p.wait_for_selector(sel, timeout=25000)
    await p.wait_for_timeout(1500)
    return await p.eval_on_selector_all(sel, "els=>els.map(a=>({href:a.getAttribute('href'), views:a.innerText.replace(/\\s+/g,' ').trim()}))")

async def xposts(ctx, user):
    return logged("x")

# Threads 조회수는 공개 화면에 없어서 공식 Threads API(무료)로 읽는다.
# 토큰: 환경변수 THREADS_TOKEN 또는 ~/.oscarstudio/threads-token.txt (긴 수명 토큰, 60일). 7일 넘으면 자동 연장해 같은 파일에 다시 쓴다.
TH_KEY = Path(os.environ.get("THREADS_TOKEN_FILE", Path.home() / ".oscarstudio" / "threads-token.txt"))
TH_API = "https://graph.threads.com"

def th_get(path, **q):
    with urllib.request.urlopen(f"{TH_API}/{path}?{urllib.parse.urlencode(q)}", timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))

def th_token():
    tok = os.environ.get("THREADS_TOKEN") or (TH_KEY.read_text(encoding="utf-8").strip() if TH_KEY.exists() else "")
    if tok and not os.environ.get("THREADS_TOKEN") and time.time() - TH_KEY.stat().st_mtime > 7 * 86400:
        try:
            new = th_get("refresh_access_token", grant_type="th_refresh_token", access_token=tok).get("access_token")
            if new:
                TH_KEY.write_text(new, encoding="utf-8")
                tok = new
        except Exception:
            pass  # 연장 실패해도 기존 토큰으로 계속 읽는다
    return tok

async def threads(ctx=None):
    tok = th_token()
    if not tok:   # 토큰이 없으면 playstats.live()가 로그인 화면에서 방금 읽어 둔 값을 쓴다
        return logged("threads")
    def work():
        posts = th_get("v1.0/me/threads", fields="id,text,media_type,permalink", limit=50, access_token=tok).get("data", [])
        out = []
        for m in posts:
            if m.get("media_type") != "VIDEO":
                continue
            ins = th_get(f"v1.0/{m['id']}/insights", metric="views", access_token=tok).get("data", [])
            v = next((d["values"][0]["value"] for d in ins if d.get("name") == "views"), 0)
            out.append({"title": m.get("text", ""), "views": v, "url": m.get("permalink", "")})
        return out
    return await asyncio.to_thread(work)

# 구글 플레이 공개 화면의 다운로드 수(구간, 예: 10+)와 별점·리뷰 수를 읽는다. 정확한 설치 수는 Play Console에만 있다.
async def play(ctx):
    try:
        p = await ctx.new_page()
        await p.goto(f"https://play.google.com/store/apps/details?id={CONF['accounts']['play']}&hl=ko&gl=KR", wait_until="domcontentloaded")
        await p.wait_for_selector("text=다운로드", timeout=25000)
        lines = [l.strip() for l in (await p.evaluate("document.body.innerText")).split("\n") if l.strip()]
        i = lines.index("다운로드")
        r = {"downloads": lines[i - 1]}
        for j in range(max(0, i - 8), i):
            if re.fullmatch(r"\d\.\d", lines[j].replace("star", "").strip()):
                r["rating"] = lines[j].replace("star", "").strip()
            m = re.search(r"리뷰\s*([\d,.천만]+)\s*개", lines[j])
            if m:
                r["reviews"] = m.group(1)
        return r
    except Exception as e:
        return {"error": f"{type(e).__name__}: {str(e)[:120]}"}

# 한 SNS를 읽고 {영상id: 조회수} + 못 맞춘 영상 목록을 만든다. 실패하면 error를 남긴다.
async def run(name, coro, key, home=""):
    t = {}
    links = {}   # 영상id -> 그 영상 주소(조회수 칸을 누르면 연다). 주소를 못 읽은 SNS는 home(내 프로필)으로 연다
    reel = {"instagram": "https://www.instagram.com/reel/{}/", "facebook": "https://www.facebook.com/reel/{}"}.get(key)
    if reel:   # 인스타·페북은 videos.json에 적어 둔 릴스 ID로 바로 주소를 만든다(목록에 안 보이는 영상도)
        for v in CONF["videos"]:
            if v.get(key):
                links[v["id"]] = reel.format(v[key][0])
    extra = []
    try:
        rows = await asyncio.wait_for(coro, 60)
        for r in rows:
            if key in ("instagram", "facebook"):
                rid = re.search(r"/reel/(\w+)", r["href"] or "")
                rid = rid.group(1) if rid else ""
                vid = match_id(key, rid)
                v = num(r["views"])
                label = rid
                r["url"] = urllib.parse.urljoin(home, r["href"] or "")
            elif key in ("x", "threads"):
                vid = match(r["title"])
                v = num(r["views"]) if isinstance(r["views"], str) else r["views"]   # 스레드는 숫자로 온다
                label = r["title"][:40]
                if not vid:
                    continue  # 고정글·링크 답글 등 영상 글이 아닌 것은 건너뜀
            else:
                vid = match(r["title"])
                v = num(r["views"]) if isinstance(r["views"], str) else r["views"]
                label = r["title"][:40]
            if vid:
                t[vid] = t.get(vid, 0) + v
                if r.get("url"):
                    links.setdefault(vid, r["url"])
            else:
                extra.append({"title": label, "views": v})
        return {"name": name, "views": t, "extra": extra, "links": links, "home": home}
    except Exception as e:
        return {"name": name, "views": t, "extra": extra, "links": links, "home": home, "error": f"{type(e).__name__}: {str(e)[:120]}"}

async def main():
    global CONF  # 서버를 다시 켜지 않아도 videos.json 수정이 바로 반영되게 매번 다시 읽는다
    CONF = json.loads((HERE / "videos.json").read_text(encoding="utf-8"))
    a = CONF["accounts"]
    async with async_playwright() as pw:
        b = await pw.chromium.launch(headless=True)
        ctx = await b.new_context(locale="ko-KR", viewport={"width": 1280, "height": 900},
                                  extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9"})
        jobs = [
            run("유튜브 한국어", youtube(ctx, a["youtube_ko"]), "youtube", f"https://www.youtube.com/@{a['youtube_ko']}/shorts"),
            run("유튜브 영어", youtube(ctx, a["youtube_en"]), "youtube", f"https://www.youtube.com/@{a['youtube_en']}/shorts"),
            run("틱톡", tiktok(ctx, a["tiktok"]), "tiktok", f"https://www.tiktok.com/@{a['tiktok']}"),
            run("인스타그램", reels(ctx, f"https://www.instagram.com/{a['instagram']}/reels/", 'a[href*="/reel/"]'), "instagram", f"https://www.instagram.com/{a['instagram']}/reels/"),
            run("페이스북", reels(ctx, f"https://www.facebook.com/profile.php?id={a['facebook']}&sk=reels_tab", 'a[href*="/reel/"][href*="fb_shorts"]'), "facebook", f"https://www.facebook.com/profile.php?id={a['facebook']}&sk=reels_tab"),
            run("X", xposts(ctx, a["x"]), "x", f"https://x.com/{a['x']}"),
            run("스레드", threads(), "threads", f"https://www.threads.com/@{a['threads']}"),
        ]
        *res, gp = await asyncio.gather(*jobs, play(ctx))
        await b.close()
    return {"at": time.strftime("%Y-%m-%d %H:%M"), "videos": CONF["videos"], "channels": res, "play": gp}

def scrape():
    return asyncio.run(main())

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(scrape(), ensure_ascii=False, indent=1))
