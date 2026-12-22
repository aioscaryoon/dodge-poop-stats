# PC가 꺼져 있어도 조회수를 새로 읽는다(GitHub Actions에서 1시간마다, 2026-12-22).
# 로그인 없이 읽히는 유튜브(한·영)·인스타·페북·플레이 스토어만 새로 읽고(스레드는 THREADS_TOKEN 비밀 값이 있을 때만),
# 틱톡·X·Play Console 설치 수는 PC가 마지막으로 올린 숫자(STATS_URL/data.json)를 그대로 쓴다. 결과는 data.json(이 저장소)에 쓴다.
import asyncio, json, os, re, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
ACCOUNTS = {"youtube_ko": "gogoscar", "youtube_en": "oscarstudio_games", "instagram": "oscarstudio_kr",
            "facebook": "61597573255204", "threads": "oscarstudio_kr", "tiktok": "oscstudio", "play": "kr.co.oscarstudio.dodgepoop"}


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


# 틱톡은 프로필 목록이 자동 브라우저를 막지만, 영상 한 편의 공개 화면(일반 요청)에는 조회수(playCount)가 들어 있다.
# 영상 ID는 PC가 읽어 둔 틱톡 링크와 videos.json의 "tiktok" 칸에서 가져온다(새 영상은 둘 중 하나에 올라야 읽힌다).
async def tiktok(base, home):
    ch = next((c for c in base["channels"] if c["name"] == "틱톡"), {})
    ids = {vid: re.search(r"/video/(\d+)", u).group(1) for vid, u in ch.get("links", {}).items() if "/video/" in u}
    for v in base["videos"]:
        if v.get("tiktok"):
            ids[v["id"]] = v["tiktok"][0]
    ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
          "Accept-Language": "ko-KR,ko;q=0.9"}
    def work():
        views, links, fails = {}, {}, []
        for vid, tid in ids.items():
            url = f"{home}/video/{tid}"
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=ua), timeout=30) as r:
                    m = re.search(r'"playCount":(\d+)', r.read().decode("utf-8", "replace"))
            except Exception as e:
                m = None
                print("  tiktok", tid, type(e).__name__)
            if m:
                views[vid], links[vid] = int(m.group(1)), url
            else:
                fails.append(tid)
            time.sleep(1)
        c = {"name": "틱톡", "views": views, "extra": [], "links": links, "home": home}
        if not views:   # 한 편도 못 읽으면 실패로 두어 merge가 PC 값을 지킨다
            c["error"] = f"틱톡 조회수 못 읽음({len(fails)}편)"
        return c
    return await asyncio.to_thread(work)


def main():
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
                tiktok(base, f"https://www.tiktok.com/@{a['tiktok']}"),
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
    (HERE / "data.json").write_text(json.dumps({"now": now}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
