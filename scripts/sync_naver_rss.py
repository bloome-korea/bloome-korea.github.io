#!/usr/bin/env python3
"""네이버 블로그 최신 글을 홈페이지(index.html)에 정적 카드로 넣는 동기화 스크립트.

GitHub Actions(.github/workflows/sync-naver-rss.yml)가 하루 4번 실행합니다. 로컬에서도 실행할 수 있습니다.
  python3 scripts/sync_naver_rss.py                # 저장소 루트 기준
  python3 scripts/sync_naver_rss.py --site <폴더>   # 다른 사이트 폴더

하는 일
1. https://rss.blog.naver.com/bloome_wirye.xml 에서 최신 글을 읽습니다.
2. 글마다 모바일 페이지(m.blog.naver.com)의 og:image를 찾고, 없으면 RSS 설명의 첫 이미지를 씁니다.
3. 네이버 이미지 서버는 다른 사이트에서 바로 띄우는 것(외부 Referer)을 403으로 막기 때문에,
   사진을 내려받아 가로 720px JPG로 줄여 naver-thumbs/<글번호>.jpg 로 저장합니다. 목록에서 빠진 썸네일은 지웁니다.
4. index.html 의 <!-- NAVER_RSS_START --> 와 <!-- NAVER_RSS_END --> 사이를 카드 HTML로 바꾸고
   naver-blog-latest.json 을 만듭니다.
5. 제목의 가운뎃점(·)은 쉼표로 바꾸고, 금지 표현(wirye, 보세, 동대문)이 든 글은 건너뜁니다.
네트워크 오류나 글이 하나도 없으면 아무 파일도 바꾸지 않고 종료 코드 1로 끝납니다.
"""
import argparse, html, io, json, os, re, sys, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

RSS_URL = "https://rss.blog.naver.com/bloome_wirye.xml"
BLOG_ID = "bloome_wirye"
COUNT = 6
THUMB_W = 720
UA = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"}
START, END = "<!-- NAVER_RSS_START -->", "<!-- NAVER_RSS_END -->"
KST = timezone(timedelta(hours=9))

def get(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)  # Referer 없이 요청해야 이미지가 내려와요
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def clean_title(t):
    t = html.unescape(t or "").strip()
    t = re.sub(r"\s*·\s*", ", ", t)
    t = re.sub(r"\s+", " ", t)
    return t

def banned(t):
    return ("wirye" in t.lower()) or ("동대문" in t) or bool(re.search(r"보세(?!요)", t))

def og_image(log_no):
    try:
        h = get(f"https://m.blog.naver.com/{BLOG_ID}/{log_no}").decode("utf-8", "ignore")
        m = re.search(r'<meta\s+property="og:image"\s+content="([^"]+)"', h)
        return html.unescape(m.group(1)) if m else None
    except Exception as e:
        print(f"  og:image 실패 {log_no}: {e}", file=sys.stderr)
        return None

def save_thumb(url, path):
    from PIL import Image, ImageOps
    data = get(url)
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if im.width < 200:
        raise ValueError(f"사진이 너무 작음 {im.size}")
    if im.width > THUMB_W:
        im = im.resize((THUMB_W, round(im.height * THUMB_W / im.width)), Image.LANCZOS)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "JPEG", quality=80, optimize=True, progressive=True)
    return im.size

def fetch_posts():
    root = ET.fromstring(get(RSS_URL))
    out = []
    for it in root.findall("./channel/item"):
        link = it.findtext("link") or ""
        m = re.search(r"/(\d{9,})", link)
        if not m:
            continue
        log_no = m.group(1)
        title = clean_title(it.findtext("title"))
        if banned(title):
            print(f"  건너뜀(금지 표현): {log_no}")
            continue
        try:
            dt = datetime.strptime(it.findtext("pubDate").strip(), "%a, %d %b %Y %H:%M:%S %z").astimezone(KST)
        except Exception:
            dt = None
        desc = it.findtext("description") or ""
        m2 = re.search(r'<img[^>]+src="([^"]+)"', desc)
        rss_img = html.unescape(m2.group(1)) if m2 else None
        out.append({"log_no": log_no, "title": title, "url": f"https://blog.naver.com/{BLOG_ID}/{log_no}",
                    "date": dt.strftime("%Y-%m-%d") if dt else "", "rss_img": rss_img})
        if len(out) >= COUNT:
            break
    return out

def kdate(iso):
    if not iso:
        return ""
    y, m, d = iso.split("-")
    return f"{int(y)}년 {int(m)}월 {int(d)}일"

def render(posts):
    e = html.escape
    rows = []
    for p in posts:
        img = (f'<img src="{e(p["thumb"])}" width="{p["w"]}" height="{p["h"]}" loading="lazy" alt="{e(p["alt"])}">'
               if p.get("thumb") else '<span class="nb-noimg">BLOOMÉ</span>')
        rows.append(f'''        <li class="nb-card"><a href="{e(p["url"])}" target="_blank" rel="noopener noreferrer">
          {img}
          <span class="meta"><time datetime="{p["date"]}">{kdate(p["date"])}</time> | 네이버 블로그</span>
          <h3>{e(p["title"])}</h3>
        </a></li>''')
    stamp = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    return (f"{START}\n      <!-- 자동 생성: scripts/sync_naver_rss.py, {stamp} KST. 직접 고치지 마세요 -->\n"
            f'      <ul class="nb-list">\n' + "\n".join(rows) + f"\n      </ul>\n      {END}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", default=os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
    a = ap.parse_args()
    site = a.site
    index = os.path.join(site, "index.html")
    thumbs_dir = os.path.join(site, "naver-thumbs")
    s = open(index, encoding="utf-8").read()
    if START not in s or END not in s:
        print("index.html 에 NAVER_RSS 마커가 없습니다", file=sys.stderr)
        sys.exit(1)
    try:
        posts = fetch_posts()
    except Exception as ex:
        print(f"RSS 읽기 실패: {ex}", file=sys.stderr)
        sys.exit(1)
    if not posts:
        print("RSS에 글이 없습니다", file=sys.stderr)
        sys.exit(1)
    for p in posts:
        path = os.path.join(thumbs_dir, f"{p['log_no']}.jpg")
        p["alt"] = f"네이버 블로그 글 대표 사진: {p['title']}"
        if os.path.exists(path):
            from PIL import Image
            p["w"], p["h"] = Image.open(path).size
            p["thumb"] = f"naver-thumbs/{p['log_no']}.jpg"
            p["thumb_source"] = "기존 파일"
            continue
        for src in [og_image(p["log_no"]), p["rss_img"] and re.sub(r"\?type=\w+$", "?type=w2", p["rss_img"])]:
            if not src:
                continue
            try:
                p["w"], p["h"] = save_thumb(src, path)
                p["thumb"] = f"naver-thumbs/{p['log_no']}.jpg"
                p["thumb_source"] = src
                break
            except Exception as ex:
                print(f"  썸네일 실패 {p['log_no']} {src[:60]}: {ex}", file=sys.stderr)
    keep = {f"{p['log_no']}.jpg" for p in posts}
    if os.path.isdir(thumbs_dir):
        for f in os.listdir(thumbs_dir):
            if f.endswith(".jpg") and f not in keep:
                os.remove(os.path.join(thumbs_dir, f))
                print(f"  오래된 썸네일 삭제: {f}")
    block = render(posts)
    new = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda m: block, s, count=1, flags=re.S)
    # 생성 시각 줄만 바뀐 경우는 커밋하지 않도록 비교에서 제외
    norm = lambda x: re.sub(r"<!-- 자동 생성: .*? -->", "", x)
    if norm(new) != norm(s):
        open(index, "w", encoding="utf-8").write(new)
        print("index.html 갱신")
    else:
        print("index.html 변경 없음")
    data = [{k: p.get(k) for k in ("log_no", "title", "url", "date", "thumb", "w", "h")} for p in posts]
    jpath = os.path.join(site, "naver-blog-latest.json")
    old = open(jpath, encoding="utf-8").read() if os.path.exists(jpath) else ""
    old_posts = json.loads(old).get("posts") if old else None
    if old_posts != data:
        with open(jpath, "w", encoding="utf-8") as f:
            json.dump({"source": RSS_URL, "updated_kst": datetime.now(KST).strftime("%Y-%m-%d %H:%M"), "posts": data},
                      f, ensure_ascii=False, indent=2)
            f.write("\n")
    for p in posts:
        print(f"{p['date']} | {p['title']} | {p['url']} | {p.get('thumb') or '썸네일 없음'}")

if __name__ == "__main__":
    main()
