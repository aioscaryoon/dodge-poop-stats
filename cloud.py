# PC가 꺼져 있어도 조회수를 새로 읽는다(GitHub Actions에서 1시간마다, 2026-12-22).
# 로그인 없이 읽히는 유튜브(한·영)·인스타·페북·플레이 스토어만 새로 읽고(스레드는 THREADS_TOKEN 비밀 값이 있을 때만),
# 틱톡·X·Play Console 설치 수는 PC가 마지막으로 올린 숫자(STATS_URL/data.json)를 그대로 쓴다. 결과는 data.json(이 저장소)에 쓴다.
import asyncio, json, os, time, urllib.request
from pathlib import Path

HERE = Path(__file__).parent
ACCOUNTS = {"youtube_ko": "gogoscar", "youtube_en": "oscarstudio_games", "instagram": "oscarstudio_kr",
            "facebook": "61597573255204", "threads": "oscarstudio_kr", "play": "kr.co.oscarstudio.dodgepoop"}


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
                scrape.run("인스타그램", scrape.reels(ctx, f"https://www.instagram.com/{a['instagram']}/reels/", 'a[href*="/reel/"]'), "instagram", f"https://www.instagram.com/{a['instagram']}/reels/"),
                scrape.run("페이스북", scrape.reels(ctx, f"https://www.facebook.com/profile.php?id={a['facebook']}&sk=reels_tab", 'a[href*="/reel/"][href*="fb_shorts"]'), "facebook", f"https://www.facebook.com/profile.php?id={a['facebook']}&sk=reels_tab"),
                scrape.run("스레드", scrape.threads(), "threads", f"https://www.threads.com/@{a['threads']}"),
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
