# PC가 꺼져 있어도 조회수를 새로 읽는다(GitHub Actions에서 1시간마다, 2026-12-22).
# 로그인 없이 읽히는 유튜브(한·영)·인스타·페북·플레이 스토어만 새로 읽고(스레드는 THREADS_TOKEN 비밀 값이 있을 때만),
# 틱톡·X·Play Console 설치 수는 PC가 마지막으로 올린 숫자(STATS_URL/data.json)를 그대로 쓴다. 결과는 data.json(이 저장소)에 쓴다.
import asyncio, json, os, re, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
ACCOUNTS = {"youtube_ko": "gogoscar", "youtube_en": "oscarstudio_games", "instagram": "oscarstudio_kr",
            "facebook": "61597573255204", "threads": "oscarstudio_kr", "tiktok": "oscstudio", "x": "oscstudio_kr", "play": "kr.co.oscarstudio.dodgepoop",
            "play_bucket": "pubsite_prod_8063962396015527769", "bluesky": "oscstudio.bsky.social"}


# 주소의 JSON을 받는다(못 받으면 None)
def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))["now"]
    except Exception:
        return None


# 새로 읽은 SNS는 바꾸고, 못 읽은 SNS·영상은 지난 숫자를 둔다(server.py와 같은 규칙)
def merge(base, fresh):
    old = {c["name"]: c for c in base["channels"]}
    out = []
    for c in base["channels"]:
        n = fresh.get(c["name"])
        if not n or (n.get("error") and not n["views"]):
            c = dict(c)
            c["error"], c["stale"] = "pc", c.get("stale") or base["at"]   # PC가 켜져야 새로 읽는 SNS: 언제 읽은 숫자인지 보인다
            out.append(c)
            continue
        for vid, v in old[c["name"]]["views"].items():   # 일부 영상만 보이는 경우(비로그인 페북 등)
            n["views"].setdefault(vid, v)
        for vid, u in old[c["name"]].get("links", {}).items():
            n.setdefault("links", {}).setdefault(vid, u)
        n.pop("error", None)
        out.append(n)
    return out


# 인스타는 클라우드 IP에서 공개 화면이 막혀 공식 API(IG_TOKEN, IG_ID 비밀 값, ig_token.py로 등록)로 읽는다.
# scrape.run()이 읽는 모양({"href": "/reel/<코드>/", "views": "숫자"})으로 돌려준다.
async def instagram_api():
    tok, ig = os.environ.get("IG_TOKEN"), os.environ.get("IG_ID")
    if not (tok and ig):
        raise RuntimeError("IG_TOKEN 없음")
    def call(path, **q):
        with urllib.request.urlopen(f"{os.environ.get('IG_HOST') or 'https://graph.instagram.com'}/v21.0/{path}?{urllib.parse.urlencode(dict(q, access_token=tok))}", timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    def work():
        out = []
        for m in call(f"{ig}/media", fields="shortcode,media_product_type", limit=50).get("data", []):
            if m.get("media_product_type") != "REELS":
                continue
            try:
                ins = call(f"{m['id']}/insights", metric="views").get("data", [])
            except urllib.error.HTTPError as e:   # 한 편만 실패하면 그 편만 건너뛴다(빠진 값은 merge가 예전 값으로 채움)
                print("  insta", m["shortcode"], e.code, e.read().decode("utf-8", "replace")[:160])
                continue
            v = next((d["values"][0]["value"] for d in ins if d.get("name") == "views"), 0)
            out.append({"href": f"/reel/{m['shortcode']}/", "views": str(v)})
        return out
    return await asyncio.to_thread(work)


# 틱톡·X는 프로필 목록을 로그인 없이 못 읽지만, 글 한 편씩은 로그인 없이 조회수가 읽힌다.
#   틱톡: 영상 공개 화면(일반 요청) HTML의 "playCount"
#   X: 공개 글 정보를 주는 무료 공개 서비스 api.fxtwitter.com 의 "views" (X 공식 API는 유료라 안 씀)
# 글 ID는 PC가 읽어 둔 링크와 videos.json의 "tiktok"/"x" 칸에서 가져온다(새 글은 둘 중 하나에 올라야 읽힌다).
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "ko-KR,ko;q=0.9"}


def tiktok_views(tid):
    for wait in (0, 3, 8):   # 가끔 숫자 없는 화면을 주므로 조금 쉬었다 다시 받는다
        time.sleep(wait)
        with urllib.request.urlopen(urllib.request.Request(f"https://www.tiktok.com/@{ACCOUNTS['tiktok']}/video/{tid}", headers=UA), timeout=30) as r:
            m = re.search(r'"playCount":(\d+)', r.read().decode("utf-8", "replace"))
        if m:
            return int(m.group(1))
    return None


def x_views(tid):
    with urllib.request.urlopen(urllib.request.Request(f"https://api.fxtwitter.com/status/{tid}", headers={"User-Agent": "oscstudio-stats"}), timeout=30) as r:
        return (json.loads(r.read().decode("utf-8")).get("tweet") or {}).get("views")


async def per_post(base, name, key, home, pattern, url, read):
    ch = next((c for c in base["channels"] if c["name"] == name), {})
    ids = {vid: m.group(1) for vid, u in ch.get("links", {}).items() if (m := re.search(pattern, u))}
    for v in base["videos"]:
        if v.get(key):
            ids[v["id"]] = v[key][0]
    def work():
        views, links, fails = {}, {}, 0
        for vid, tid in ids.items():
            try:
                n = read(tid)
            except Exception as e:   # 지운 글(404) 등은 건너뛴다(빠진 값은 merge가 예전 값으로 채움)
                n = None
                print(" ", key, tid, type(e).__name__, str(e)[:60])
            if n is None:
                fails += 1
            else:
                views[vid], links[vid] = int(n), url.format(tid)
            time.sleep(1)
        c = {"name": name, "views": views, "extra": [], "links": links, "home": home}
        if not views:   # 한 편도 못 읽으면 실패로 두어 merge가 PC 값을 지킨다
            c["error"] = f"{name} 조회수 못 읽음({fails}편)"
        return c
    return await asyncio.to_thread(work)

# 블루스카이는 조회수를 공개하지 않아 공개 API(로그인 없음)의 좋아요+재게시+답글+인용 수를 "반응"으로 쓴다(sns-views/scrape.py와 같음)
async def bluesky(actor):
    def work():
        url = f"https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?actor={actor}&limit=100&filter=posts_with_video"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "oscstudio-stats"}), timeout=30) as r:
            feed = json.loads(r.read().decode("utf-8")).get("feed", [])
        return [{"title": p["record"].get("text", ""),
                 "views": sum(p.get(k, 0) for k in ("likeCount", "repostCount", "replyCount", "quoteCount")),
                 "url": f"https://bsky.app/profile/{actor}/post/{p['uri'].rsplit('/', 1)[-1]}"}
                for p in (f["post"] for f in feed) if p["author"]["handle"] == actor]
    return await asyncio.to_thread(work)


def main():
    if os.environ.get("PLAY_STATS_KEY_JSON"):   # 비밀 값의 키를 저장소 밖 임시 파일로(커밋되지 않게)
        import tempfile
        f = Path(tempfile.gettempdir()) / "play-stats-key.json"
        f.write_text(os.environ["PLAY_STATS_KEY_JSON"], encoding="utf-8")
        os.environ["PLAY_STATS_KEY"] = str(f)
    pc, mine = get(os.environ["STATS_URL"].rstrip("/") + "/data.json"), None
    if (HERE / "data.json").exists():
        mine = json.loads((HERE / "data.json").read_text(encoding="utf-8"))["now"]
    base = max([d for d in (pc, mine) if d], key=lambda d: d["at"])
    (HERE / "videos.json").write_text(json.dumps({"accounts": ACCOUNTS, "videos": base["videos"]}, ensure_ascii=False), encoding="utf-8")
    import scrape   # videos.json을 쓴 뒤에 불러온다(불러올 때 읽는다)
    from playwright.async_api import async_playwright
    a = ACCOUNTS

    async def run_all():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(headless=True)
            ctx = await b.new_context(locale="ko-KR", viewport={"width": 1280, "height": 900},
                                      extra_http_headers={"Accept-Language": "ko-KR,ko;q=0.9"})
            jobs = [
                scrape.run("유튜브 한국어", scrape.youtube(ctx, a["youtube_ko"]), "youtube", f"https://www.youtube.com/@{a['youtube_ko']}/shorts"),
                scrape.run("유튜브 영어", scrape.youtube(ctx, a["youtube_en"]), "youtube", f"https://www.youtube.com/@{a['youtube_en']}/shorts"),
                scrape.run("인스타그램", (instagram_api() if os.environ.get("IG_TOKEN") else scrape.reels(ctx, f"https://www.instagram.com/{a['instagram']}/reels/", 'a[href*="/reel/"]')), "instagram", f"https://www.instagram.com/{a['instagram']}/reels/"),
                scrape.run("페이스북", scrape.reels(ctx, f"https://www.facebook.com/profile.php?id={a['facebook']}&sk=reels_tab", 'a[href*="/reel/"][href*="fb_shorts"]'), "facebook", f"https://www.facebook.com/profile.php?id={a['facebook']}&sk=reels_tab"),
                scrape.run("스레드", scrape.threads(), "threads", f"https://www.threads.com/@{a['threads']}"),
                per_post(base, "틱톡", "tiktok", f"https://www.tiktok.com/@{a['tiktok']}", r"/video/(\d+)",
                         f"https://www.tiktok.com/@{a['tiktok']}/video/{{}}", tiktok_views),
                scrape.run("블루스카이(반응)", bluesky(a["bluesky"]), "bluesky", f"https://bsky.app/profile/{a['bluesky']}"),
                per_post(base, "X", "x", f"https://x.com/{a['x']}", r"/status/(\d+)", f"https://x.com/{a['x']}/status/{{}}", x_views),
            ]
            *res, gp = await asyncio.gather(*jobs, scrape.play(ctx))
            await b.close()
            return res, gp

    res, gp = asyncio.run(run_all())
    fresh = {c["name"]: c for c in res}
    for c in res:
        print(c["name"], sum(c["views"].values()), c.get("error", "ok"))
    now = dict(base, at=time.strftime("%Y-%m-%d %H:%M"), channels=merge(base, fresh), cloud=True)
    if not gp.get("error"):
        now["play"] = gp
    if os.environ.get("PLAY_STATS_KEY"):   # 설치 수·활성 기기: Play 보고서 버킷(읽기 전용 서비스 계정, playstats.stats)
        import playstats
        con = playstats.stats()
        print("Play Console", con.get("rows", [[None]])[-1], con.get("error", "ok"))
        if con.get("rows"):   # 버킷은 2~3일 늦다: PC가 Console 화면에서 읽어 둔 더 최근 날짜는 이어 붙인다
            last = con["rows"][-1][0]
            con["rows"] = (con["rows"] + [r for r in (base.get("console") or {}).get("rows", []) if r[0] > last])[-30:]
            now["console"] = con
    (HERE / "data.json").write_text(json.dumps({"now": now}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
