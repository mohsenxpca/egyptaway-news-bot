"""Gradual News & Sports Publisher + Old-Post Internal Backlinker for news.egyptaway.com (Blog 5418993415932482142).

Gradual Ramp-Up (so Google sees a natural return of publishing):
  - Days 1-7   (Week 1): max 2 posts/day, >= 360 min (6h) gap
  - Days 8-14  (Week 2): max 3 posts/day, >= 240 min (4h) gap
  - Days 15+   (Week 3+): max 5 posts/day, >= 180 min (3h) gap

On every new post published:
  - Finds 2-3 related OLD posts on blog 5418993415932482142 (same label / shared keywords)
  - Injects a clean internal backlink box pointing to the NEW post so old high-view articles boost it.
"""
import argparse
import datetime
import difflib
import email.utils
import html
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import io

import requests
from bs4 import BeautifulSoup
try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps
except ImportError:
    Image = None

BLOG_ID = "5418993415932482142"
SITE_URL = "https://news.egyptaway.com"
CAIRO = datetime.timezone(datetime.timedelta(hours=2))
STATE_FILE = "state.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"}

DIRECT_RSS_FEEDS = [
    ("رياضة", "https://www.almasryalyoum.com/rss/rssfeeds?sectionId=8"),
    ("اقتصاد", "https://www.almasryalyoum.com/rss/rssfeeds?sectionId=4"),
    ("أخبار", "https://www.almasryalyoum.com/rss/rssfeeds?sectionId=3"),
]

# Keep Google News only as secondary fallback (if direct RSS returns too few items)
FEEDS = [
    ("رياضة", "https://news.google.com/rss/search?q=" + urllib.parse.quote("الدوري المصري OR الأهلي OR الزمالك OR محمد صلاح when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("أخبار", "https://news.google.com/rss/search?q=" + urllib.parse.quote("أخبار مصر اليوم OR الطقس في مصر OR التعليم OR المترو when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("اقتصاد", "https://news.google.com/rss/search?q=" + urllib.parse.quote("سعر الذهب اليوم في مصر OR سعر الدولار OR البنك المركزي when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
]

BANNED_WORDS = re.compile(
    r"(?:حرب|غارة|قصف|صاروخ|وزير|رئيس\s*الجمهورية|رئيس\s*الوزراء|مساجين|سجن|انتخابات|برلمان|أغنية|كليب|رقص|مهرجان|مسلسل|فيلم)",
    re.I,
)
BANNED_SOURCES = ["يلا كورة", "في الجول", "اليوم السابع", "مصراوي", "القاهرة 24", "الوطن", "المصري اليوم", "صدى البلد", "الدستور", "الشروق"]

FALLBACK_IMGS = {
    "رياضة": [
        "https://images.pexels.com/photos/274506/pexels-photo-274506.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
        "https://images.pexels.com/photos/114296/pexels-photo-114296.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
        "https://images.pexels.com/photos/364308/pexels-photo-364308.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
    ],
    "اقتصاد": [
        "https://images.pexels.com/photos/4386431/pexels-photo-4386431.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
        "https://images.pexels.com/photos/259200/pexels-photo-259200.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
    ],
    "أخبار": [
        "https://images.pexels.com/photos/3184291/pexels-photo-3184291.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
        "https://images.pexels.com/photos/3184325/pexels-photo-3184325.jpeg?auto=compress&cs=tinysrgb&w=1200&h=675&fit=crop",
    ],
}


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            return json.load(open(STATE_FILE, encoding="utf-8"))
        except Exception:
            pass
    return {"start_date": datetime.datetime.now(CAIRO).date().isoformat(), "done": [], "backlinked": {}}


def save_state(st):
    with open(STATE_FILE, "w", encoding="utf-8") as fp:
        json.dump(st, fp, ensure_ascii=False, indent=2)


def get_ramp_limits(start_date_str, today_str):
    try:
        d0 = datetime.date.fromisoformat(start_date_str)
        d1 = datetime.date.fromisoformat(today_str)
        days = max(0, (d1 - d0).days)
    except Exception:
        days = 0
    if days < 7:
        return 10, 90, f"Week 1 (Day {days+1}): max 10/day, 1.5h gap"
    if days < 14:
        return 14, 75, f"Week 2 (Day {days+1}): max 14/day, 1.25h gap"
    return 20, 60, f"Week 3+ (Day {days+1}): max 20/day, 1h gap"


def blogger_token():
    r = requests.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": os.environ["BLOGGER_CLIENT_ID"],
            "client_secret": os.environ["BLOGGER_CLIENT_SECRET"],
            "refresh_token": os.environ["BLOGGER_REFRESH_TOKEN"],
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["access_token"]


def b_api(method, path, tok, params=None, body=None):
    r = requests.request(
        method,
        "https://www.googleapis.com/blogger/v3" + path,
        params=params,
        json=body,
        headers={"Authorization": "Bearer " + tok},
        timeout=45,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"Blogger {r.status_code}: {r.text[:250]}")
    return r.json() if r.text else {}


def call_gemini(prompt):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Missing GEMINI_API_KEY")
    # Auto-discover available flash-lite / flash models (avoids 404 on model version updates)
    models_to_try = []
    try:
        mr = requests.get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": key}, params={"pageSize": 200}, timeout=20)
        if mr.status_code == 200:
            names = [m["name"].split("/", 1)[1] for m in mr.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
            lite = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash-lite", n)), reverse=True)
            flash = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash", n)), reverse=True)
            models_to_try = lite[:2] + flash[:2]
    except Exception:
        pass
    if not models_to_try:
        models_to_try = ["gemini-2.5-flash", "gemini-2.0-flash"]

    last_err = None
    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = requests.post(
            url,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json", "maxOutputTokens": 4096},
            },
            timeout=90,
        )
        if r.status_code in (404, 429, 500, 503):
            last_err = f"{model}: HTTP {r.status_code}"
            continue
        r.raise_for_status()
        txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(re.sub(r"^```(?:json)?|```$", "", txt.strip()))
    raise RuntimeError(f"All Gemini models failed: {last_err}")


def fetch_yallakora_candidates(done_urls):
    """Scrape Yallakora homepage directly (same proven pattern as matches-data/news.py)."""
    out = []
    base = "https://www.yallakora.com/"
    proxy = "https://www-yallakora-com.translate.goog/?_x_tr_sl=ar&_x_tr_tl=ar&_x_tr_hl=ar"
    html_text = ""
    for target in (base, proxy):
        try:
            r = requests.get(target, headers=UA, timeout=25)
            if r.status_code == 200 and len(r.text) > 1000:
                html_text = r.text
                break
        except Exception:
            pass
    if not html_text:
        return out
    soup = BeautifulSoup(html_text, "html.parser")
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].split("#")[0].replace("https://www-yallakora-com.translate.goog", "")
        href = re.sub(r"\?_x_tr_[^\s\"']*", "", href)
        m = re.search(r"/news/(\d+)/", href)
        if not m or m.group(1) in seen:
            continue
        link = urllib.parse.urljoin(base, href)
        if link in done_urls:
            continue
        title = (a.get("title") or "").strip()
        if not title:
            t = a.find(["h3", "h4", "p"]) or a
            title = t.get_text(" ", strip=True)
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 15 or BANNED_WORDS.search(title):
            continue
        img_u = ""
        img = a.find("img")
        if img:
            src = (img.get("data-src") or img.get("src") or "").replace("\\", "/").strip()
            if src and not src.startswith("data:"):
                img_u = urllib.parse.urljoin(base, src)
        seen.add(m.group(1))
        out.append({"id": int(m.group(1)), "label": "رياضة", "title": title, "link": link, "img": img_u, "ts": 0.0, "src": "yallakora"})
        if len(out) >= 20:
            break
    out.sort(key=lambda x: -x["id"])
    # Check published time on top 8 newest Yallakora articles so we never post yesterday's news
    fresh = []
    now_ts = time.time()
    for it in out[:8]:
        try:
            r = requests.get(it["link"], headers=UA, timeout=12)
            m_dt = re.search(r'article:published_time["\']\s+content=["\']([^"\']+)["\']', r.text, re.I) or re.search(r'"datePublished"\s*:\s*"([^"]+)"', r.text, re.I)
            if m_dt:
                dt = datetime.datetime.fromisoformat(m_dt.group(1).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=CAIRO)
                it["ts"] = dt.timestamp()
        except Exception:
            pass
        if it["ts"] == 0.0:
            # Estimate slightly behind now only if page blocked pubDate parsing, ranked by ID
            it["ts"] = now_ts - (len(fresh) * 600 + 3600)
        fresh.append(it)
    return fresh


def fetch_candidates(done_urls):
    cands = []
    now_ts = time.time()
    # 1. Direct Egyptian News RSS (real URLs + real RSS images + exact pubDate!)
    for label, rss_url in DIRECT_RSS_FEEDS:
        try:
            r = requests.get(rss_url, headers=UA, timeout=20)
            if r.status_code != 200 or not r.content:
                continue
            root = ET.fromstring(r.content)
            for item in root.findall("./channel/item")[:20]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not title or not link or link in done_urls:
                    continue
                if BANNED_WORDS.search(title):
                    continue
                ts = 0.0
                pub_raw = (item.findtext("pubDate") or "").strip()
                if pub_raw:
                    try:
                        dt = email.utils.parsedate_to_datetime(pub_raw)
                        if dt.tzinfo is None:
                            dt = dt.replace(tzinfo=datetime.timezone.utc)
                        ts = dt.timestamp()
                    except Exception:
                        pass
                lbl = label
                if re.search(r"الذهب|الدولار|البنك|الفائدة|عيار|أسعار\s*العملات|البورصة|التضخم", title):
                    lbl = "اقتصاد"
                elif re.search(r"الأهلي|الزمالك|مباراة|الدوري|الكونفدرالية|ريال\s*مدريد|برشلونة|صلاح|الكرة|يلا\s*كورة|بيراميدز|منتخب", title):
                    lbl = "رياضة"
                img_u = ""
                enc = item.find("enclosure")
                if enc is not None and (enc.get("url") or "").startswith("http"):
                    img_u = enc.get("url").strip()
                if not img_u:
                    for mc in item.iter():
                        if mc.tag.endswith("content") or mc.tag.endswith("thumbnail"):
                            u = (mc.get("url") or "").strip()
                            if u.startswith("http"):
                                img_u = u
                                break
                if not img_u:
                    desc = item.findtext("description") or ""
                    mm = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', desc, re.I)
                    if mm:
                        img_u = mm.group(1).strip()
                cands.append({"label": lbl, "title": title, "link": link, "img": img_u, "ts": ts, "src": "rss"})
        except Exception as e:
            print(f"Direct RSS warning ({label} {rss_url[:35]}): {e}")

    # 2. Direct Yallakora Sports scraper (sorted by newest ID + datePublished)
    try:
        cands.extend(fetch_yallakora_candidates(done_urls))
    except Exception as e:
        print(f"Yallakora warning: {e}")

    # 3. Filter to FRESH news only (<= 6 hours old; widen to <= 12 hours only if < 3 fresh items)
    # Never publish yesterday's news!
    fresh_6h = [c for c in cands if c.get("ts", 0) >= now_ts - 6 * 3600]
    if len(fresh_6h) >= 3:
        selected = fresh_6h
    else:
        fresh_12h = [c for c in cands if c.get("ts", 0) >= now_ts - 12 * 3600]
        selected = fresh_12h if fresh_12h else [c for c in cands if c.get("ts", 0) >= now_ts - 24 * 3600]

    # Deduplicate by link and normalized title so the same story never appears from 2 sections
    deduped, seen_links, seen_titles = [], set(), set()
    for c in selected:
        lk = c.get("link", "").split("#")[0].rstrip("/")
        tk = re.sub(r"\s+", " ", c.get("title", "")).strip()
        if lk in seen_links or tk in seen_titles:
            continue
        seen_links.add(lk)
        seen_titles.add(tk)
        deduped.append(c)

    # Strictly newest-first by exact timestamp (NO random.shuffle!)
    deduped.sort(key=lambda x: -x.get("ts", 0))
    return deduped


def fetch_source_og_image(gn_link):
    """Decode Google News link to real source URL and extract og:image (never Google News logo)."""
    try:
        target = gn_link
        if "news.google.com" in gn_link:
            try:
                from googlenewsdecoder import new_decoderv1
                dec = new_decoderv1(gn_link)
                if dec and dec.get("status") and dec.get("decoded_url"):
                    target = dec["decoded_url"]
            except Exception:
                pass
        if "news.google.com" in target:
            r = requests.get(target, headers=UA, timeout=15, allow_redirects=True)
            m_url = re.search(r'data-n-au="([^"]+)"', r.text) or re.search(r'<a[^>]+href="(https?://(?!news\.google)[^"]+)"', r.text)
            if "news.google.com" not in r.url:
                target = r.url
            elif m_url:
                target = html.unescape(m_url.group(1))
        if "news.google.com" in target:
            return None
        r = requests.get(target, headers=UA, timeout=15, allow_redirects=True)
        soup = BeautifulSoup(r.text, "html.parser")
        for prop in ("og:image", "twitter:image"):
            tag = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if tag and tag.get("content", "").startswith("http"):
                img_u = tag["content"].strip()
                if "J6_coFbogxhRI9iM864NL" in img_u or "googleusercontent.com" in img_u:
                    continue
                return img_u
    except Exception as e:
        print(f"  [og:image] warning: {e}")
    return None


def brand_and_push_image(src_url, slug):
    """Download source image, apply subtle edit (5% crop + contrast/color/sharpness), add transparent watermark, and push to GitHub."""
    if not Image or not src_url:
        return None
    try:
        r = requests.get(src_url, headers=UA, timeout=20)
        if r.status_code != 200 or len(r.content) < 4000:
            return None
        im = Image.open(io.BytesIO(r.content)).convert("RGBA")
        w0, h0 = im.size
        if w0 < 350 or h0 < 200:
            return None
        if w0 > 400 and h0 > 250:
            im = im.crop((int(w0 * 0.05), int(h0 * 0.05), int(w0 * 0.95), int(h0 * 0.95)))
        im = ImageOps.fit(im, (1200, 675), centering=(0.5, 0.35), method=Image.Resampling.LANCZOS)
        rgb = im.convert("RGB")
        rgb = ImageEnhance.Contrast(rgb).enhance(1.06)
        rgb = ImageEnhance.Color(rgb).enhance(1.05)
        rgb = ImageEnhance.Sharpness(rgb).enhance(1.1)
        im = rgb.convert("RGBA")

        overlay = Image.new("RGBA", (1200, 675), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        # Transparent pill watermark in top-left corner
        draw.rounded_rectangle([(24, 20), (268, 66)], radius=10, fill=(11, 36, 71, 135))
        try:
            font = ImageFont.load_default(size=22)
        except TypeError:
            font = ImageFont.load_default()
        draw.text((146, 43), "EGYPTAWAY NEWS", fill=(255, 255, 255, 220), font=font, anchor="mm")
        final_im = Image.alpha_composite(im, overlay).convert("RGB")

        os.makedirs("img", exist_ok=True)
        fname = f"{slug}.jpg"
        out_p = os.path.join("img", fname)
        final_im.save(out_p, "JPEG", quality=88, optimize=True)

        if os.environ.get("GITHUB_ACTIONS") == "true":
            subprocess.run(["git", "config", "user.name", "news-bot"], check=False, capture_output=True)
            subprocess.run(["git", "config", "user.email", "news-bot@users.noreply.github.com"], check=False, capture_output=True)
            subprocess.run(["git", "add", out_p], check=False, capture_output=True)
            subprocess.run(["git", "commit", "-m", f"img: {fname}"], check=False, capture_output=True)
            subprocess.run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=False, capture_output=True)
            subprocess.run(["git", "push", "origin", "main"], check=False, capture_output=True)
            raw_u = f"https://raw.githubusercontent.com/mohsenxpca/egyptaway-news-bot/main/img/{fname}"
            return f"https://wsrv.nl/?url={urllib.parse.quote(raw_u, safe='')}&w=1200&output=webp&q=85"
        return out_p
    except Exception as e:
        print(f"  [brand_image] warning: {e}")
    return None


EDITORIAL_STYLES = [
    ("خبر عاجل مباشر (الهرم المقلوب)", "350 إلى 500 كلمة", "ابدأ مباشرة بأهم معلومة في الخبر (من/ماذا/متى/أين)، فقرات قصيرة جداً ومباشرة بأسلوب صحفي مصري حديث، بدون عناوين مبالغ فيها أو مقدمات إنشائية."),
    ("تقرير إخباري متكامل", "500 إلى 700 كلمة", "مقدمة خبرية واضحة، يليها 2 إلى 3 عناوين فرعية <h2> قصيرة وطبيعية، مع تضمين أهم الأرقام والتفاصيل داخل السياق."),
    ("ملخص سريع في نقاط + تفاصيل", "400 إلى 600 كلمة", "فقرة تمهيدية قوية من سطرين، ثم قائمة <ul> بأهم 3-4 نقاط في الخبر، يليها شرح التفاصيل والخطوات القادمة."),
    ("متابعة إخبارية بأسلوب سؤال وجواب", "450 إلى 650 كلمة", "خبر مباشر في أول فقرتين، ثم 2 إلى 3 محاور فرعية تجيب مباشرة على ما يتساءل عنه القارئ العادي."),
    ("قراءة صحفية هادئة", "450 إلى 650 كلمة", "أسلوب صحفي إنساني متنوع الطول في الفقرات، يركز على تأثير الخبر على القارئ أو الجمهور بدون تكرار أو حشو."),
]

BYLINES = {
    "رياضة": ["قسم الرياضة", "محررو الرياضة", "متابعة رياضية"],
    "اقتصاد": ["قسم الاقتصاد", "محررو الأسواق", "متابعة اقتصادية"],
    "أخبار": ["قسم الأخبار", "فريق التحرير", "متابعة إخبارية"],
}

AI_CLICHES = [
    "يُعد موضوع", "في هذا المقال الشامل", "في عالمنا المتسارع", "مما لا شك فيه",
    "الجدير بالذكر", "في الختام", "ختاماً", "دليل شامل", "بشكل احترافي",
]


def fetch_source_facts(url):
    """Extract plain factual paragraphs from source article strictly for fact-grounding (not verbatim copying)."""
    try:
        r = requests.get(url, headers=UA, timeout=15, allow_redirects=True)
        if r.status_code != 200 or not r.text:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "nav", "header", "footer", "aside", "form", "noscript"]):
            tag.decompose()
        paras = []
        for p in soup.find_all("p"):
            txt = re.sub(r"\s+", " ", p.get_text(" ", strip=True)).strip()
            if len(txt) < 40 or len(txt) > 600:
                continue
            if any(bad in txt for bad in ("تابعوا", "اشتركوا", "حقوق النشر", "جميع الحقوق", "اقرأ أيضاً", "شارك الخبر")):
                continue
            paras.append(txt)
            if sum(len(x) for x in paras) >= 2200:
                break
        return "\n".join(paras)[:2400]
    except Exception:
        return ""


def rewrite_article(cand):
    facts = fetch_source_facts(cand.get("link", ""))
    style_name, word_range, style_guide = random.choice(EDITORIAL_STYLES)
    byline = random.choice(BYLINES.get(cand["label"], ["فريق التحرير"]))
    include_faq = random.random() < 0.4
    facts_block = f"\n\nالحقائق والبيانات المستخرجة من الخبر (استخدم الأرقام والأسماء والتواريخ كما هي بدون اختراع، وأعد الصياغة بالكامل بأسلوبنا الخاص ولا تنسخ جملاً حرفياً):\n{facts}" if facts else ""
    prompt = f"""أنت صحفي مصري محترف تكتب لموقع «إيجبتاوى نيوز» بأسلوب بشري طبيعي تماماً (كأن صحفياً حقيقياً كتبه من داخل صالة التحرير).
العنوان الأصلي: {cand['title']}
القسم: {cand['label']}
الأسلوب المطلوب لهذا الخبر تحديداً: {style_name}
توجيه البنية: {style_guide}
الطول الطبيعي: {word_range}{facts_block}

قواعد صارمة:
- ممنوع تماماً نسخ الجمل حرفياً من المصدر؛ اكتب صياغة صحفية أصلية 100% تعتمد على نفس الحقائق والأرقام فقط.
- ممنوع ذكر اسم أي موقع أو قناة أو جريدة كمصدر، وممنوع السياسة أو الحروب أو الفن.
- ممنوع الكليشيهات الآلية مثل: {"، ".join(AI_CLICHES)}.
- نوّع في طول الجمل والفقرات بشكل بشري طبيعي، ولا تخترع أي رقم أو تصريح غير موجود في البيانات.
- أرجع JSON صالح فقط:
{{
  "title": "عنوان صحفي مباشر وجذاب أقل من 68 حرفاً بدون مبالغة",
  "slug": "english-slug-3-to-6-words",
  "desc": "وصف ميتا طبيعي من 135 إلى 158 حرفاً",
  "body": "<p>...</p>...",
  "faq": { '[{"q": "سؤال طبيعي؟", "a": "إجابة مختصرة."}]' if include_faq else '[]' }
}}"""
    art = call_gemini(prompt)
    art["byline"] = byline
    art["style"] = style_name
    if not include_faq:
        art["faq"] = []
    for b in BANNED_SOURCES:
        art["body"] = art.get("body", "").replace(b, "مصادر مطلعة")
        art["title"] = art.get("title", "").replace(b, "")
    return art


def inject_backlinks_into_old_posts(tok, new_url, new_title, label, state):
    """Find 2-3 related OLD posts on 5418993415932482142 and add an internal backlink to the NEW post."""
    res = b_api("GET", f"/blogs/{BLOG_ID}/posts", tok, {"status": "live", "maxResults": 100, "fetchBodies": "false"})
    items = res.get("items", [])
    words = {w for w in re.findall(r"[\u0621-\u064A]{3,}", new_title) if w not in {"في", "من", "على", "إلى", "عن", "اليوم", "مصر", "تفاصيل"}}
    scored = []
    for it in items:
        pid = it["id"]
        if it.get("url") == new_url:
            continue
        if state.get("backlinked", {}).get(pid, 0) >= 2:
            continue
        score = 0
        if label in (it.get("labels") or []):
            score += 3
        old_words = set(re.findall(r"[\u0621-\u064A]{3,}", it.get("title", "")))
        score += len(words & old_words) * 2
        if score > 0:
            scored.append((score, it))
    scored.sort(key=lambda x: -x[0])

    updated = 0
    box = (
        f'<div class="ea-news-backlink" style="background:#f8fafc;border:1px solid #cbd5e1;border-right:4px solid #ea580c;'
        f'border-radius:10px;padding:12px 16px;margin:18px 0;">'
        f'<strong>اقرأ أيضاً (متابعة جديدة):</strong> '
        f'<a href="{html.escape(new_url)}" style="color:#0f172a;font-weight:700;text-decoration:underline;">{html.escape(new_title)}</a>'
        f'</div>'
    )
    for _sc, it in scored[:3]:
        pid = it["id"]
        full = b_api("GET", f"/blogs/{BLOG_ID}/posts/{pid}", tok)
        content = full.get("content", "")
        if new_url in content:
            continue
        # Insert cleanly before closing or after first paragraph
        idx = content.find("</p>")
        new_content = (content[: idx + 4] + "\n" + box + content[idx + 4 :]) if idx != -1 else (content + "\n" + box)
        b_api("PATCH", f"/blogs/{BLOG_ID}/posts/{pid}", tok, body={"content": new_content})
        state.setdefault("backlinked", {})[pid] = state.get("backlinked", {}).get(pid, 0) + 1
        updated += 1
        print(f"  [Backlink] Injected into old post: {it.get('title', '')[:50]} ({it.get('url')})")
    return updated


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    dry = args.dry or os.environ.get("DRY_RUN") == "1"

    now = datetime.datetime.now(CAIRO)
    today = now.date().isoformat()
    st = load_state()
    day_cap, min_gap, mode_desc = get_ramp_limits(st.get("start_date", today), today)
    print(f"[{now:%Y-%m-%d %H:%M} Cairo] {mode_desc} | dry={dry}")

    burst_count = max(1, int(os.environ.get("BURST_COUNT", "1") or "1"))
    if not dry:
        tok = blogger_token()
        if burst_count == 1:
            live = b_api("GET", f"/blogs/{BLOG_ID}/posts", tok, {"status": "live", "maxResults": 20, "fetchBodies": "false"}).get("items", [])
            today_posts = [p for p in live if (p.get("published") or "").startswith(today)]
            if len(today_posts) >= day_cap:
                print(f"Daily cap reached ({len(today_posts)}/{day_cap}). Exiting cleanly.")
                return
            if live:
                try:
                    last_dt = datetime.datetime.fromisoformat(live[0]["published"].replace("Z", "+00:00")).astimezone(CAIRO)
                    gap = (now - last_dt).total_seconds() / 60.0
                    if gap < min_gap:
                        print(f"Gradual spacing active ({gap:.0f}m < {min_gap}m). Exiting cleanly.")
                        return
                except Exception:
                    pass

    done_urls = {d.get("link") for d in st.get("done", [])}
    cands = fetch_candidates(done_urls)
    if not cands:
        print("No new candidates found.")
        return

    used_imgs = set(st.get("used_imgs", []))
    published_cnt = 0
    for idx, cand in enumerate(cands):
        if published_cnt >= burst_count:
            break
        age_min = int((time.time() - cand["ts"]) / 60) if cand.get("ts") else -1
        age_str = f"{age_min}m ago" if age_min >= 0 else "unknown"
        print(f"[try {idx+1}/{len(cands)} | pub {published_cnt+1}/{burst_count}] [{cand['label']}] ({age_str}): {cand['title'][:65]}")
        src_img = (cand.get("img") or "").strip()
        if not src_img or not src_img.startswith("http"):
            src_img = fetch_source_og_image(cand["link"]) or ""
        if not src_img or "J6_coFbogxhRI9iM864NL" in src_img or "googleusercontent.com" in src_img or "pexels.com" in src_img:
            print("  [skip] No real source photo found — skipping to avoid generic/repeated stock images.")
            continue
        if src_img in used_imgs:
            print("  [skip] Duplicate source image already used — skipping.")
            continue
        if dry:
            print(f"  [DRY RUN] Real photo verified: {src_img[:90]}")
            published_cnt += 1
            continue

        try:
            art = rewrite_article(cand)
            slug = re.sub(r"[^a-z0-9-]+", "-", art.get("slug", "news-update").lower()).strip("-") or f"egyptaway-news-2026-{idx+1}"
            img_url = brand_and_push_image(src_img, slug)
            if not img_url:
                print("  [skip] Source image download/processing failed — skipping candidate.")
                continue
            faq_html = "".join(
                f'<details style="margin:8px 0;padding:10px;border:1px solid #e2e8f0;border-radius:8px;">'
                f'<summary style="font-weight:700;cursor:pointer;">{html.escape(q["q"])}</summary>'
                f'<p style="margin-top:6px;">{html.escape(q["a"])}</p></details>'
                for q in (art.get("faq") or [])[:4]
            )
            faq_block = f'<h3>الأسئلة الشائعة</h3>{faq_html}' if faq_html else ''
            byline_html = f'<p style="font-size:13px;color:#64748b;margin:6px 0 14px;">كتب: <strong>{html.escape(art.get("byline", "فريق التحرير"))}</strong></p>'
            full_html = (
                f'<div class="separator" style="text-align:center;margin:14px 0;"><img src="{img_url}" alt="{html.escape(art["title"])}" width="1200" height="675" style="max-width:100%;height:auto;border-radius:10px;"/></div>\n'
                f'{byline_html}\n{art["body"]}\n{faq_block}'
            )

            pub_dt = (datetime.datetime.now(CAIRO)).isoformat()
            d = b_api("POST", f"/blogs/{BLOG_ID}/posts", tok, {"isDraft": "true"}, {"kind": "blogger#post", "title": slug.replace("-", " "), "content": full_html, "labels": [cand["label"]]})
            b_api("POST", f"/blogs/{BLOG_ID}/posts/{d['id']}/publish", tok, {"publishDate": pub_dt})
            b_api("PATCH", f"/blogs/{BLOG_ID}/posts/{d['id']}", tok, body={"title": art["title"]})
            post_info = b_api("GET", f"/blogs/{BLOG_ID}/posts/{d['id']}", tok)
            new_url = post_info.get("url", "")
            print(f"✅ PUBLISHED on news.egyptaway.com: {new_url} | {art['title']}")

            bk_cnt = inject_backlinks_into_old_posts(tok, new_url, art["title"], cand["label"], st)
            print(f"Injected internal backlink into {bk_cnt} related old posts.")

            used_imgs.add(src_img)
            st.setdefault("used_imgs", []).append(src_img)
            st["used_imgs"] = st["used_imgs"][-200:]
            st.setdefault("done", []).append({"link": cand["link"], "url": new_url, "title": art["title"], "date": today})
            st["done"] = st["done"][-300:]
            save_state(st)
            published_cnt += 1
        except Exception as exc:
            print(f"⚠️ Error publishing {cand['title'][:40]}: {exc}")


if __name__ == "__main__":
    main()
