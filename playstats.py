# Play Console 통계 내보내기(Google Cloud Storage)에서 총 설치 수·활성 기기 수를 날짜별로 읽는다.
# 필요: videos.json의 accounts.play_bucket(예: pubsite_prod_rev_0123456789), 서비스 계정 키 파일(KEY).
# 키 파일은 이 폴더 밖(사용자 폴더)에 두고 어디에도 올리지 않는다.
import csv, io, json, os, re
from pathlib import Path

KEY = Path(os.environ.get("PLAY_STATS_KEY", Path.home() / ".oscarstudio" / "play-stats-key.json"))
CONF = json.loads((Path(__file__).parent / "videos.json").read_text(encoding="utf-8"))

LOCAL = Path(__file__).parent / "play-csv"   # Play Console에서 내려받은 월별 overview CSV (버킷을 못 읽을 때 씀)

# 통계 CSV(UTF-16, 날짜별 한 줄)에서 [날짜, 그날 기기 획득, 활성 기기 수]를 뽑는다.
# Console의 "총 설치 수"는 기기 획득 누적이다(12/9 17로 확인). Total User Installs 열은 Play가 0으로만 채워 쓰지 않는다.
def parse(raw):
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig")
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        def g(name):
            v = (r.get(name) or "").replace(",", "").strip()
            return int(float(v)) if v else 0
        rows.append([r["Date"], g("Daily Device Installs"), g("Active Device Installs")])
    return rows

# 월별 파일(이름 끝 YYYYMM_overview.csv → 내용)을 합쳐 [날짜, 누적 총 설치 수, 활성 기기 수]로 만든다.
def build(files):
    days, total = [], 0
    for name in sorted(files):
        days += parse(files[name])
    have = {d[0] for d in days}
    extra = LOCAL / "console.json"   # CSV보다 이틀쯤 앞선 Console 화면 값
    if extra.exists():
        days += [[d, *v] for d, v in json.loads(extra.read_text(encoding="utf-8")).items() if d[:1].isdigit() and d not in have]
    out = []
    for d, new, active in sorted(days):
        total += new
        out.append([d, total, active])
    return out

# 버튼을 누를 때 로그인된 전용 크롬 프로필로 Play Console 통계(최근 2주 → console.json)와
# Threads 내 글 조회수(글 화면의 "조회 N회" → threads.json)를 새로 읽는다.
# 처음 한 번: python playstats.py --login 으로 열린 크롬 창에서 대표님이 직접 로그인하고 창을 닫는다.
PROFILE = Path.home() / ".oscarstudio" / "sns-browser"   # Play Console·Threads에 로그인된 전용 크롬 프로필
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
DAY = re.compile(r"(\d{4})년 (\d{1,2})월 (\d{1,2})일\s+전체 중 비율\s+([\d,]+)")

def table(text):
    return {f"{y}-{int(m):02d}-{int(d):02d}": int(v.replace(",", "")) for y, m, d, v in DAY.findall(text)}

def live():
    app = CONF["accounts"].get("play_console")
    if not app:
        return "play_console 설정 없음"
    if not PROFILE.exists():
        return "로그인 필요(python playstats.py --login)"
    import datetime
    from playwright.sync_api import sync_playwright
    end = datetime.date.today(); start = end - datetime.timedelta(days=13)
    rng = f"{start:%Y_%m_%d}-{end:%Y_%m_%d}"
    base = f"https://play.google.com/console/u/1/developers/{app}/statistics?dimension=COUNTRY&dimensionValues=OVERALL&tab=APP_STATISTICS&dateRange={rng}&metrics="
    LOCAL.mkdir(exist_ok=True)
    try:
        with sync_playwright() as pw:
            # X는 headless 크롬을 막아서(응답 오류) 보통 창을 화면 밖에 띄워 읽는다
            ctx = pw.chromium.launch_persistent_context(str(PROFILE), executable_path=CHROME, headless=False, locale="ko-KR",
                                                        args=["--window-position=-32000,-32000"])
            page = ctx.new_page()
            err = console_live(page, base)
            # SNS는 Play 로그인과 따로 읽는다. 결과(목록) 또는 {"error": ...}를 play-csv/<이름>.json에 남기면 scrape.py가 가져다 쓴다.
            for name, fn in (("threads", threads_live), ("x", x_live), ("tiktok", tiktok_live)):
                r = fn(page)
                if r is not None:
                    (LOCAL / f"{name}.json").write_text(json.dumps(r if isinstance(r, list) else {"error": r}, ensure_ascii=False, indent=1), encoding="utf-8")
            ctx.close()
            return err
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:120]}"

# Play Console 통계 표 두 개(기기 획득, 활성 기기)를 읽어 console.json에 더한다. 문제가 있으면 그 사유를 돌려준다.
def console_live(page, base):
    got = {}
    try:
        for key, metric in (("new", "DEVICE_ACQUISITION-ALL-EVENTS-PER_INTERVAL-DAY"), ("active", "ACTIVE_DEVICES-ALL-UNIQUE-PER_INTERVAL-DAY")):
            page.goto(base + metric, wait_until="domcontentloaded", timeout=60000)
            if "accounts.google.com" in page.url:
                return "로그인 만료(python playstats.py --login)"
            grid = page.get_by_role("grid", name="데이터 표").first
            grid.wait_for(state="attached", timeout=40000)
            page.wait_for_timeout(1500)
            got[key] = table(grid.inner_text())
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:120]}"
    if not got.get("active"):
        return "Console 표를 못 읽음"
    p = LOCAL / "console.json"
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for d, act in got["active"].items():   # 기기 획득 표는 0인 날을 빼고 보여 준다
        old[d] = [got["new"].get(d, 0), act]
    p.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    return None

# 무한 스크롤 목록을 내려가며 지금 화면에 있는 항목을 모은다(목록은 지나간 글을 지우므로 매번 모아 둔다).
def collect(page, js, rounds=25):
    seen = {}
    for _ in range(rounds):
        for k, v in page.evaluate(js):
            seen.setdefault(k, v)
        page.mouse.wheel(0, 1500)
        page.wait_for_timeout(500)
    return seen

X_VIEWS = (re.compile(r"([\d,.]+(?:\s*[천만KM])?)\s*(?:Views|조회수)", re.I), re.compile(r"조회수\s*([\d,.]+(?:\s*[천만KM])?)"))

def x_live(page):
    """X 내 글 중 영상 글마다 [본문, 조회수]. 목록에는 조회수가 안 나와서 글 화면을 하나씩 연다."""
    h = CONF["accounts"].get("x")
    if not h:
        return None
    try:
        page.goto(f"https://x.com/{h}", wait_until="domcontentloaded", timeout=60000)
        try:
            page.wait_for_selector("article", timeout=30000)
        except Exception:
            return "X 로그인 필요(python playstats.py --login)"
        if page.locator('[data-testid="loginButton"], a[href="/login"]').count():
            return "X 로그인 필요(python playstats.py --login)"
        ids = collect(page, f"""()=>[...document.querySelectorAll('article')].map(a=>{{
            const h=a.querySelector('a[href*="/{h}/status/"] time')?.closest('a')?.getAttribute('href')||'';
            return [h.split('/status/')[1]||'', a.querySelector('[data-testid=tweetText]')?.innerText||'']}}).filter(r=>r[0])""", 15)
        out = []
        for sid, text in ids.items():
            page.goto(f"https://x.com/{h}/status/{sid}", wait_until="domcontentloaded", timeout=60000)
            art = page.locator("article").first
            art.wait_for(timeout=20000)
            page.wait_for_timeout(1500)
            if art.locator("video, [data-testid=videoPlayer]").count() == 0:
                continue   # 영상 없는 글은 건너뜀
            body = art.inner_text()
            m = X_VIEWS[0].search(body) or X_VIEWS[1].search(body)
            out.append({"title": text, "views": m.group(1) if m else "0", "url": f"https://x.com/{h}/status/{sid}"})
        return out or "X 영상 글을 못 읽음(로그인 확인: python playstats.py --login)"
    except Exception as e:
        return f"X {type(e).__name__}: {str(e)[:100]}"

TT_ROW = re.compile(r"\n\d{2}:\d{2}\n(.+)\n.+\n(?:모두|나만|친구|Everyone|Only me|Friends)\n([\d,.]+[천만KM]?)\n")

def tiktok_live(page):
    """TikTok Studio 게시물 목록의 [설명, 조회 수]. 공개 프로필은 자동 브라우저를 막아서 로그인한 Studio에서 읽는다."""
    try:
        try:   # 로그인이 안 돼 있으면 로그인 화면으로 넘어가며 goto가 끊긴다
            page.goto("https://www.tiktok.com/tiktokstudio/content", wait_until="domcontentloaded", timeout=60000)
        except Exception:
            pass
        page.wait_for_timeout(6000)
        if "login" in page.url:
            return "틱톡 로그인 필요(python playstats.py --login)"
        page.mouse.move(700, 500)
        # 목록은 보이는 줄만 화면에 두므로(위 글은 내리면 사라짐) 조금씩 내리며 매번 모은다
        rows, links = {}, {}
        for _ in range(20):
            text = "\n" + page.inner_text("body") + "\n"
            for t, v in TT_ROW.findall(text):
                rows.setdefault(t, v)
            for href, txt in page.eval_on_selector_all("a[href*='/video/']", "els=>els.map(e=>[e.href,(e.innerText||'').trim()])"):
                if txt:
                    links.setdefault(txt[:30], href)
            page.mouse.wheel(0, 400)
            page.wait_for_timeout(500)
        out = [{"title": t, "views": v} for t, v in rows.items()]
        # 글마다 영상 주소(/video/ID)를 설명 앞부분으로 짝지어 붙인다(위젯 조회수 링크)
        for r in out:
            for txt, href in links.items():
                if r["title"].startswith(txt):
                    r["url"] = href
                    break
        return out or "틱톡 Studio 목록을 못 읽음"
    except Exception as e:
        return f"틱톡 {type(e).__name__}: {str(e)[:100]}"

VIEWS = re.compile(r"조회\s*([\d,]+)\s*회")

def threads_live(page):
    """내 Threads 프로필의 영상 글마다 [본문, 조회수]. 조회수는 로그인한 본인에게만 보인다."""
    h = CONF["accounts"].get("threads")
    if not h:
        return None
    try:
        page.goto(f"https://www.threads.com/@{h}", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector('a[href*="/post/"]', timeout=30000)
        if page.get_by_text("인사이트 보기").count() == 0:
            return "Threads 로그인 필요(python playstats.py --login)"
        page.mouse.move(700, 500)
        urls = collect(page, f"""()=>[...document.querySelectorAll('a[href*="/@{h}/post/"]')]
            .map(a=>[a.getAttribute('href').split('?')[0].split('/').slice(0,4).join('/'), ''])""")   # /@h/post/ID 까지만
        out = []
        for u in list(urls)[:40]:
            page.goto("https://www.threads.com" + u, wait_until="domcontentloaded", timeout=60000)
            try:   # 조회 0회인 글은 "조회 N회" 줄이 아예 없다
                page.wait_for_selector("text=/조회\\s*[\\d,]+\\s*회/", timeout=8000)
            except Exception:
                pass
            page.wait_for_timeout(800)
            if page.locator("video").count() == 0:
                continue   # 영상 없는 글(링크 답글 등)은 건너뜀
            m = VIEWS.search(page.inner_text("body"))
            out.append({"title": page.title(), "views": int(m.group(1).replace(",", "")) if m else 0, "url": "https://www.threads.com" + u})
        return out
    except Exception as e:
        return f"Threads {type(e).__name__}: {str(e)[:100]}"

def stats():
    pkg, bucket = CONF["accounts"]["play"], CONF["accounts"].get("play_bucket", "")
    files = {f.name[-20:]: f.read_bytes() for f in LOCAL.glob(f"*{pkg}_*_overview.csv")} if LOCAL.exists() else {}
    err = None
    if bucket and KEY.exists():
        try:
            from google.cloud import storage
            cli = storage.Client.from_service_account_json(str(KEY))
            for b in cli.list_blobs(bucket, prefix=f"stats/installs/installs_{pkg}_"):
                if b.name.endswith("_overview.csv"):
                    files[b.name[-20:]] = b.download_as_bytes()   # 버킷 쪽이 최신이라 덮어쓴다
        except Exception as e:
            err = f"{type(e).__name__}: {str(e)[:160]}"
    if not files:
        return {"error": err} if err else {"setup": True}
    out = {"rows": build(files)[-30:], "source": "local" if err or not bucket else "bucket"}
    if err:
        out["note"] = "Play Console에서 내려받은 파일 기준"
    return out

if __name__ == "__main__":
    import subprocess, sys
    if "--login" in sys.argv:   # 자동화 없는 보통 크롬 창: 로그인은 대표님이 직접
        PROFILE.mkdir(parents=True, exist_ok=True)
        subprocess.run([CHROME, f"--user-data-dir={PROFILE}", "--window-position=80,60", "--window-size=1280,900",   # 자동 읽기가 화면 밖에 둔 창 위치를 되돌린다
                        "https://play.google.com/console/", "https://www.threads.com/login",
                        "https://x.com/login", "https://www.tiktok.com/login"])
        sys.exit()
    assert VIEWS.search("스레드\n조회 2회\noscar").group(1) == "2"
    assert X_VIEWS[0].search("2:08 AM · Dec 20, 2026 · 5 Views").group(1) == "5"
    assert X_VIEWS[1].search("오전 2:08 · 2026년 12월 20일 · 조회수 1.2천").group(1) == "1.2천"
    tt = "\n00:40\n셋이 모이면 6화\n12월 20일 오전 2:08\n모두\n9\n0\n0\n00:30\n쫀득이 3형제\n콘텐츠 검토 중\n나만\n0\n0\n0\n"
    assert TT_ROW.findall(tt) == [("셋이 모이면 6화", "9"), ("쫀득이 3형제", "0")], TT_ROW.findall(tt)
    assert table("2026년 12월 11일\n전체 중 비율\n1\n100%\n2026년 12월 9일\n전체 중 비율\n1,002\n100%") == {"2026-12-11": 1, "2026-12-09": 1002}
    # 자체 점검: 실제 파일과 같은 UTF-16 형식으로 만든 두 달 치 예시를 누적해 본다
    head = "Date,Package name,Daily Device Installs,Total User Installs,Daily User Installs,Active Device Installs\n"
    nov = (head + "2026-11-30,p,3,0,1,14\n").encode("utf-16")
    dec = (head + "2026-12-01,p,0,0,0,13\n2026-12-02,p,2,0,9,15\n").encode("utf-16")
    got = [r for r in build({"202612_overview.csv": dec, "202611_overview.csv": nov}) if r[0] <= "2026-12-02"]
    assert got == [["2026-11-30", 3, 14], ["2026-12-01", 3, 13], ["2026-12-02", 5, 15]], got
    print("build ok")
    r = stats(); print({k: (v[-3:] if k == "rows" else v) for k, v in r.items()})
