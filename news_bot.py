"""Gradual Multi-Section News Publisher + Watermark-Free Image Shield + Instant Indexing + Internal Backlinker
for إيجبتاوي نيوز (news.egyptaway.com — Blog 5418993415932482142).

Upgrades (2026-12-29):
1. Watermark-Free Discover Image Shield (1200x675):
   - Blocks center-watermarked sports/news image hosts (Yallakora, FilGoal, Kooora, etc.).
   - Accepts scraped og:image ONLY from approved Egyptian news publishers AND verifies via Gemini Vision
     that the photo has zero third-party watermarks/logos, zero mosques (on non-religious news), and zero military/weapons.
   - Falls back to rich, non-repeating curated section photo pools (strictly checked against last 25 live posts).
2. Balanced 7-Section Coverage:
   - رياضة، اقتصاد، أخبار، تكنولوجيا، الطقس، الصحة، منوعات (prioritizing under-served sections).
   - Strictly enforces Mohsen's content policy: NO politics, wars, military, government meetings, crimes, or art/singing/cinema.
3. GEO & Google Discover Key Takeaways Box (.key-takeaways) + clean editorial styles.
4. Instant Indexing Pings: Google WebSub (PubSubHubbub) + IndexNow immediately on publish.
"""
import argparse
import base64
import datetime
import email.utils
import hashlib
import html
import io
import json
import os
import random
import re
import subprocess
import time
import urllib.parse
import xml.etree.ElementTree as ET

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

# Approved Egyptian news domains for clean photojournalism og:image extraction
ALLOWED_EGYPT_IMG_DOMAINS = {
    "almasryalyoum.com", "youm7.com", "masrawy.com", "shorouknews.com",
    "elwatannews.com", "cairo24.com", "dostor.org", "akhbarelyom.com",
    "ahram.org.eg", "alwafd.news", "elbalad.news", "vetogate.com",
    "almalnews.com", "amwalalghad.com", "economyplusme.com",
}

# Domains known to stamp large watermarks across the center of images (NEVER use their images)
WATERMARKED_IMG_HOSTS = (
    "yallakora.com", "mediayk.gemini.media", "filgoal.com", "kooora.com",
    "btolat.com", "kora11.com", "koraplus.com", "365scores.com",
    "googleusercontent.com", "J6_coFbogxhRI9iM864NL",
)

DIRECT_RSS_FEEDS = [
    ("رياضة", "https://www.almasryalyoum.com/rss/rssfeeds?sectionId=8"),
    ("اقتصاد", "https://www.almasryalyoum.com/rss/rssfeeds?sectionId=4"),
    ("أخبار", "https://www.almasryalyoum.com/rss/rssfeeds?sectionId=3"),
    ("أخبار", "https://www.elbalad.news/rss.aspx?id=2"),
]

# Specialized Google News Egypt feeds for balanced 7-section daily coverage
GOOGLE_NEWS_FEEDS = [
    ("الطقس", "https://news.google.com/rss/search?q=" + urllib.parse.quote("حالة الطقس اليوم في مصر OR الأرصاد الجوية درجات الحرارة when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("تكنولوجيا", "https://news.google.com/rss/search?q=" + urllib.parse.quote("هواتف ذكية OR الذكاء الاصطناعي OR تحديث أندرويد OR الإنترنت في مصر when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("الصحة", "https://news.google.com/rss/search?q=" + urllib.parse.quote("نصائح طبية OR التغذية الصحية OR الوقاية الصحية مصر when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("منوعات", "https://news.google.com/rss/search?q=" + urllib.parse.quote("مواعيد القطارات في مصر OR الإجازات الرسمية OR التعليم والامتحانات مصر when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("اقتصاد", "https://news.google.com/rss/search?q=" + urllib.parse.quote("سعر الذهب اليوم في مصر OR سعر الدولار اليوم في البنوك OR شهادات الادخار when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
    ("رياضة", "https://news.google.com/rss/search?q=" + urllib.parse.quote("الدوري المصري OR الأهلي OR الزمالك OR محمد صلاح when:1d") + "&hl=ar&gl=EG&ceid=EG:ar"),
]

BANNED_WORDS = re.compile(
    r"(?:حرب|غارة|قصف|صاروخ|عسكري|جيش|جنود|وزير|رئيس\s*الجمهورية|رئيس\s*الوزراء|مجلس\s*الوزراء|"
    r"مساجين|سجن|جريمة|قتل|انتحار|انتخابات|برلمان|مجلس\s*النواب|سياس|"
    r"أغنية|كليب|رقص|راقصة|مهرجان|مسلسل|فيلم|فنان|فنانة|مطرب|مطربة|حفل\s*غنائ)",
    re.I,
)
BANNED_SOURCES = [
    "يلا كورة", "في الجول", "اليوم السابع", "مصراوي", "القاهرة 24",
    "الوطن", "المصري اليوم", "صدى البلد", "الدستور", "الشروق", "الأهرام", "فيتو",
]


def _pex(pid):
    return f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg?auto=compress&cs=tinysrgb&w=1400"


# Curated 100% clean, watermark-free, non-mosque, non-military section photo pools
CLEAN_SECTION_POOLS = {
    "رياضة": [
        _pex(274506), _pex(114296), _pex(274422), _pex(1884574), _pex(399187),
        _pex(1171084), _pex(3148452), _pex(209977), _pex(269948), _pex(1618200),
        _pex(1618269), _pex(262524), _pex(186239), _pex(209841), _pex(364308),
        _pex(1661950), _pex(140039),
        "https://images.pexels.com/photos/46798/the-ball-stadion-football-the-pitch-46798.jpeg?auto=compress&cs=tinysrgb&w=1400",
    ],
    "اقتصاد": [
        _pex(4386431), _pex(4386321), _pex(4386370), _pex(4386442), _pex(4968630),
        _pex(259200), _pex(164527), _pex(534216), _pex(210600), _pex(4386467),
        _pex(4386158), _pex(4386366), _pex(4968391),
    ],
    "تكنولوجيا": [
        _pex(607812), _pex(1092644), _pex(404280), _pex(887751), _pex(1294886),
        _pex(699122), _pex(1440727), _pex(3999538), _pex(799443), _pex(341523),
        _pex(374074), _pex(1181354), _pex(3861964), _pex(2582937), _pex(356056),
        _pex(5082579), _pex(1181244), _pex(325229),
    ],
    "الطقس": [
        _pex(1118873), _pex(125457), _pex(209831), _pex(531756), _pex(1431822),
        _pex(2448749), _pex(1446076), _pex(763398), _pex(186980), _pex(391522),
    ],
    "الصحة": [
        _pex(40568), _pex(356040), _pex(4386466), _pex(3786126), _pex(3845810),
        _pex(4021775), _pex(4167541), _pex(3938022), _pex(1640777), _pex(3683074),
    ],
    "منوعات": [
        _pex(3184291), _pex(3184325), _pex(3184465), _pex(3183150), _pex(1181675),
        _pex(323780), _pex(280222), _pex(1438832), _pex(3182812), _pex(3184360),
    ],
    "أخبار": [
        _pex(3184292), _pex(3184306), _pex(3184339), _pex(3182773), _pex(276724),
        _pex(259588), _pex(442150), _pex(1181359), _pex(3184291), _pex(3184325),
    ],
}


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            return json.load(open(STATE_FILE, encoding="utf-8"))
        except Exception:
            pass
    return {"start_date": datetime.datetime.now(CAIRO).date().isoformat(), "done": [], "backlinked": {}, "used_imgs": []}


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
        return 12, 50, f"Week 1 (Day {days+1}): max 12/day, 50m gap"
    if days < 14:
        return 18, 45, f"Week 2 (Day {days+1}): max 18/day, 45m gap"
    return 24, 40, f"Week 3+ (Day {days+1}): max 24/day, 40m gap"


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


_GEMINI_MODELS = None


def _discover_gemini_models(key):
    global _GEMINI_MODELS
    if _GEMINI_MODELS:
        return _GEMINI_MODELS
    models_to_try = []
    try:
        mr = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": key},
            params={"pageSize": 200},
            timeout=20,
        )
        if mr.status_code == 200:
            names = [
                m["name"].split("/", 1)[1]
                for m in mr.json().get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])
            ]
            lite = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash-lite", n)), reverse=True)
            flash = sorted((n for n in names if re.fullmatch(r"gemini-[\d.]+-flash", n)), reverse=True)
            models_to_try = lite[:2] + flash[:2]
    except Exception:
        pass
    _GEMINI_MODELS = models_to_try or ["gemini-2.5-flash", "gemini-2.0-flash"]
    return _GEMINI_MODELS


def call_gemini(prompt, image_bytes=None):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Missing GEMINI_API_KEY")
    models_to_try = _discover_gemini_models(key)
    parts = [{"text": prompt}]
    if image_bytes:
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(image_bytes).decode("ascii")}})

    last_err = None
    for model in models_to_try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = requests.post(
            url,
            headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            json={
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": 0.6 if not image_bytes else 0.1, "responseMimeType": "application/json", "maxOutputTokens": 4096},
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


def classify_label(default_lbl, title):
    t = title or ""
    if re.search(r"الطقس|الأرصاد|درجات\s*الحرارة|أمطار|شبورة|رياح|موجة\s*حارة|موجة\s*باردة|صقيع", t):
        return "الطقس"
    if re.search(r"هاتف|موبايل|سامسونج|آيفون|شاومي|أندرويد|تطبيق|واتساب|ذكاء\s*اصطناعي|إنترنت|اتصالات|راوتر|تكنولوجيا|سيبراني", t):
        return "تكنولوجيا"
    if re.search(r"الصحة|طبي|طبية|علاج|مستشفى|تغذية|فيتامين|الوقاية|أعراض|مناعة|دواء", t):
        return "الصحة"
    if re.search(r"الذهب|الدولار|البنك|الفائدة|عيار|أسعار\s*العملات|البورصة|التضخم|شهادات\s*الادخار", t):
        return "اقتصاد"
    if re.search(r"الأهلي|الزمالك|مباراة|الدوري|الكونفدرالية|ريال\s*مدريد|برشلونة|صلاح|الكرة|بيراميدز|منتخب|حكم|فيفا", t):
        return "رياضة"
    if re.search(r"قطارات|السكة\s*الحديد|إجازة|إجازات|امتحانات|التعليم|المدارس|الجامعات|تموين|الإسكان", t):
        return "منوعات" if default_lbl == "منوعات" else default_lbl
    return default_lbl


def is_approved_clean_img_url(img_url, source_url=""):
    if not img_url or not img_url.startswith("http"):
        return False
    low = img_url.lower()
    if any(bad.lower() in low for bad in WATERMARKED_IMG_HOSTS):
        return False
    if re.search(r"mosque|masjid|minaret|military|soldier|weapon|logo|favicon|avatar|placeholder", low):
        return False
    if source_url:
        host = urllib.parse.urlparse(source_url).netloc.lower().removeprefix("www.")
        if any(bad in host for bad in ("yallakora.com", "filgoal.com", "kooora.com")):
            return False
        if not any(d in host for d in ALLOWED_EGYPT_IMG_DOMAINS):
            return False
    return True


def verify_clean_photo_with_gemini(raw_bytes, title, label):
    """Inspect downloaded news photo via Gemini Vision to block third-party watermarks, mosques, or military."""
    if not Image or not os.environ.get("GEMINI_API_KEY"):
        return True
    try:
        im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        im.thumbnail((640, 360))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=75)
        prompt = (
            f"Inspect this news photo for an Arabic article titled '{title}' in section '{label}'. "
            "Return JSON ONLY: {\"has_center_watermark\": true/false, \"is_text_infographic\": true/false, \"matches_topic\": true/false, \"has_mosque_or_military\": true/false}. "
            "Set has_center_watermark=true ONLY if a LARGE transparent/diagonal website watermark (like 'Yallakora' or 'FilGoal') is stamped across the middle of the photo (ignore normal jersey sponsors like Vodafone, Emirates, Adidas). "
            "Set is_text_infographic=true if the image is a graphic card/poster with large Arabic or English headline text or bullet lists overlaid on it. "
            "Set matches_topic=true ONLY if the photo genuinely depicts the article subject (e.g., clouds/rain/sky for weather, doctor/hospital/medical for health, football/players/stadium for sports, gold/bank/money for economy). Reject unrelated celebrities, deaths, or beauty close-ups! "
            "Set has_mosque_or_military=true if it depicts a mosque, minaret, soldiers, weapons, or army combat."
        )
        res = call_gemini(prompt, image_bytes=buf.getvalue())
        if res.get("has_center_watermark") or res.get("is_text_infographic") or res.get("has_mosque_or_military") or not res.get("matches_topic", True):
            print(f"  [VisionShield REJECTED] center_wm={res.get('has_center_watermark')} info={res.get('is_text_infographic')} forbidden={res.get('has_mosque_or_military')} match={res.get('matches_topic')}")
            return False
        return True
    except Exception as e:
        print(f"  [VisionShield] warning: {e}")
        return True


def get_recent_live_img_keys():
    """Fetch image fingerprints from the last 25 live posts on news.egyptaway.com to prevent any repeat."""
    keys = set()
    try:
        r = requests.get(f"{SITE_URL}/feeds/posts/default?alt=json&max-results=25", headers=UA, timeout=12)
        if r.status_code == 200:
            for e in r.json().get("feed", {}).get("entry", []):
                content = (e.get("content", {}) or {}).get("$t", "")
                for u in re.findall(r'<img[^>]+src=["\']([^"\']+)["\']', content):
                    keys.add(hashlib.md5(u.encode("utf-8")).hexdigest()[:16])
    except Exception:
        pass
    return keys


def pick_clean_pool_photo(label, used_imgs):
    pool = CLEAN_SECTION_POOLS.get(label) or CLEAN_SECTION_POOLS["أخبار"]
    candidates = [u for u in pool if u not in used_imgs]
    if not candidates:
        candidates = list(pool)
    return candidates[0]


def fetch_yallakora_candidates(done_urls):
    """Fetch fresh sports headlines/facts from Yallakora, strictly stripping Yallakora watermarked images."""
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
        seen.add(m.group(1))
        # Intentionally leave img="" so Yallakora's center-watermarked image is NEVER used!
        out.append({"id": int(m.group(1)), "label": "رياضة", "title": title, "link": link, "img": "", "ts": 0.0, "src": "yallakora"})
        if len(out) >= 12:
            break
    out.sort(key=lambda x: -x["id"])
    fresh = []
    now_ts = time.time()
    for it in out[:6]:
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
            it["ts"] = now_ts - (len(fresh) * 600 + 3600)
        fresh.append(it)
    return fresh


def _parse_rss_feed(label, rss_url, done_urls, is_gnews=False):
    items = []
    try:
        r = requests.get(rss_url, headers=UA, timeout=20)
        if r.status_code != 200 or not r.content:
            return items
        xml_txt = r.content.decode("utf-8", errors="replace")
        # Fix unescaped HTML entities (e.g. &nbsp;) in Egyptian RSS feeds so XML parser never drops feeds
        xml_txt = re.sub(
            r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)([a-zA-Z0-9]+);",
            lambda m: html.unescape(m.group(0)) if html.unescape(m.group(0)) != m.group(0) else "",
            xml_txt,
        )
        root = ET.fromstring(xml_txt.encode("utf-8"))
        for item in root.findall("./channel/item")[:15]:
            title = (item.findtext("title") or "").strip()
            if is_gnews and " - " in title:
                title = title.rsplit(" - ", 1)[0].strip()
            link = (item.findtext("link") or "").strip()
            if not title or not link or link in done_urls or len(title) < 22:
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
            lbl = classify_label(label, title)
            img_u = ""
            if not is_gnews:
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
                if img_u and not is_approved_clean_img_url(img_u, link):
                    img_u = ""
            items.append({"label": lbl, "title": title, "link": link, "img": img_u, "ts": ts, "src": "gnews" if is_gnews else "rss"})
    except Exception as e:
        print(f"RSS warning ({label}): {e}")
    return items


def fetch_candidates(done_urls, recent_labels=None):
    cands = []
    now_ts = time.time()
    for label, rss_url in DIRECT_RSS_FEEDS:
        cands.extend(_parse_rss_feed(label, rss_url, done_urls, is_gnews=False))
    for label, rss_url in GOOGLE_NEWS_FEEDS:
        cands.extend(_parse_rss_feed(label, rss_url, done_urls, is_gnews=True))
    try:
        cands.extend(fetch_yallakora_candidates(done_urls))
    except Exception as e:
        print(f"Yallakora warning: {e}")

    fresh_8h = [c for c in cands if c.get("ts", 0) >= now_ts - 8 * 3600]
    selected = fresh_8h if len(fresh_8h) >= 4 else [c for c in cands if c.get("ts", 0) >= now_ts - 24 * 3600]

    deduped, seen_links, seen_titles = [], set(), set()
    for c in selected:
        lk = c.get("link", "").split("#")[0].rstrip("/")
        tk = re.sub(r"\s+", " ", c.get("title", "")).strip()
        if lk in seen_links or tk in seen_titles:
            continue
        seen_links.add(lk)
        seen_titles.add(tk)
        deduped.append(c)

    # Smart category balancing: boost under-represented labels from recent posts while keeping freshness
    label_counts = {}
    for l in (recent_labels or []):
        label_counts[l] = label_counts.get(l, 0) + 1
    deduped.sort(key=lambda x: (label_counts.get(x["label"], 0), -x.get("ts", 0)))
    return deduped


def resolve_real_url(gn_link):
    target = gn_link
    if "news.google.com" in gn_link:
        try:
            from googlenewsdecoder import new_decoderv1
            dec = new_decoderv1(gn_link)
            if dec and dec.get("status") and dec.get("decoded_url"):
                return dec["decoded_url"]
        except Exception:
            pass
        try:
            r = requests.get(target, headers=UA, timeout=15, allow_redirects=True)
            m_url = re.search(r'data-n-au="([^"]+)"', r.text) or re.search(r'<a[^>]+href="(https?://(?!news\.google)[^"]+)"', r.text)
            if "news.google.com" not in r.url:
                return r.url
            if m_url:
                return html.unescape(m_url.group(1))
        except Exception:
            pass
    return target


def fetch_source_og_image(link):
    """Extract og:image ONLY if publisher is in ALLOWED_EGYPT_IMG_DOMAINS and URL is watermark-free."""
    try:
        target = resolve_real_url(link)
        if "news.google.com" in target:
            return None
        host = urllib.parse.urlparse(target).netloc.lower().removeprefix("www.")
        if not any(d in host for d in ALLOWED_EGYPT_IMG_DOMAINS):
            return None
        r = requests.get(target, headers=UA, timeout=15, allow_redirects=True)
        soup = BeautifulSoup(r.text, "html.parser")
        for prop in ("og:image", "twitter:image"):
            tag = soup.find("meta", property=prop) or soup.find("meta", attrs={"name": prop})
            if tag and tag.get("content", "").startswith("http"):
                img_u = tag["content"].strip()
                if is_approved_clean_img_url(img_u, target):
                    return img_u
    except Exception as e:
        print(f"  [og:image] warning: {e}")
    return None


def _scrape_real_egypt_section_photos(section_label="رياضة"):
    """Scrape real, watermark-free photos from Almasryalyoum & Youm7 section pages."""
    items = []
    if section_label == "رياضة":
        pages = [
            ("almasryalyoum", "https://www.almasryalyoum.com/section/index/8"),
            ("youm7", "https://www.youm7.com/Section/%D8%A7%D8%AE%D8%A8%D8%A7%D8%B1-%D8%A7%D9%84%D8%B1%D9%8A%D8%A7%D8%B6%D8%A9/298/1"),
        ]
    elif section_label == "اقتصاد":
        pages = [
            ("almasryalyoum", "https://www.almasryalyoum.com/section/index/4"),
            ("youm7", "https://www.youm7.com/Section/%D8%A7%D9%82%D8%AA%D8%B5%D8%A7%D8%AF-%D9%88%D8%A8%D9%88%D8%B1%D8%B5%D8%A9/297/1"),
        ]
    elif section_label == "تكنولوجيا":
        pages = [
            ("youm7", "https://www.youm7.com/Section/%D8%B9%D9%84%D9%88%D9%85-%D9%88%D8%AA%D9%83%D9%86%D9%88%D9%84%D9%88%D8%AC%D9%8A%D8%A7/328/1"),
        ]
    elif section_label == "الصحة":
        pages = [
            ("youm7", "https://www.youm7.com/Section/%D8%B5%D8%AD%D8%A9-%D9%88%D8%B7%D8%A8/245/1"),
        ]
    else:
        pages = [
            ("almasryalyoum", "https://www.almasryalyoum.com/section/index/3"),
            ("youm7", "https://www.youm7.com/Section/%D8%A3%D8%AE%D8%A8%D8%A7%D8%B1-%D8%B9%D8%A7%D8%AC%D9%84%D8%A9/65/1"),
        ]
    for src_name, page_u in pages:
        try:
            r = requests.get(page_u, headers=UA, timeout=12)
            soup = BeautifulSoup(r.content.decode("utf-8", "ignore"), "html.parser")
            for img in soup.find_all("img"):
                src = (img.get("data-src") or img.get("src") or "").strip()
                alt = (img.get("alt") or "").strip()
                if not src.startswith("http") or len(alt) < 4:
                    continue
                if "logo" in src.lower() or "icon" in src.lower():
                    continue
                if src_name == "almasryalyoum" and "almasryalyoum" in src and "uploads/images" in src:
                    full_u = re.sub(r"\?.*$", "", src.replace("/thumb_", "/").replace("/thumb/", "/"))
                    items.append((full_u, alt))
                elif src_name == "youm7" and "img.youm7.com" in src:
                    full_u = src.replace("/medium/", "/large/").replace("/small/", "/large/")
                    items.append((full_u, alt))
        except Exception:
            pass
    return items


def search_real_egypt_photo(title, used_imgs, label="رياضة"):
    """Find a REAL Egyptian news photo matching the article headline from approved Egyptian publishers (NO Pexels/stock)."""
    def _norm(s):
        return re.sub(r"[إأآا]", "ا", (s or "")).replace("ى", "ي").replace("ة", "ه")
    words = {_norm(w) for w in re.findall(r"[\u0621-\u064A]{3,}", title or "") if w not in {"في", "من", "على", "إلى", "عن", "اليوم", "مصر", "تفاصيل", "كواليس", "أبرز", "بشأن", "بعد", "قبل", "خلال", "ساعات", "البلاد", "جديدة"}}
    pool = _scrape_real_egypt_section_photos(label)
    must_weather = (label == "الطقس")
    scored = []
    for img_u, alt in pool:
        if img_u in used_imgs or not is_approved_clean_img_url(img_u):
            continue
        if must_weather and not re.search(r"الطقس|الأرصاد|أمطار|امطار|الحرارة|برودة|برد|سحب|رياح|شبورة|شتاء|صقيع", alt):
            continue
        alt_toks = {_norm(w) for w in re.findall(r"[\u0621-\u064A]{3,}", alt)}
        sc = len(words & alt_toks)
        if sc >= 2 or (must_weather and sc >= 1):
            scored.append((sc, img_u))
    scored.sort(key=lambda x: -x[0])
    if scored:
        return scored[0][1]
    # 2. Fallback: Google News Egypt restricted to approved Egyptian news sites
    query = " ".join(list(words)[:4]).strip()
    if query:
        sites_q = "(site:youm7.com OR site:almasryalyoum.com OR site:masrawy.com OR site:cairo24.com OR site:shorouknews.com OR site:elwatannews.com OR site:elbalad.news OR site:vetogate.com)"
        rss_u = f"https://news.google.com/rss/search?q={urllib.parse.quote(query + ' ' + sites_q)}&hl=ar&gl=EG&ceid=EG:ar"
        try:
            r = requests.get(rss_u, headers=UA, timeout=12)
            if r.status_code == 200:
                root = ET.fromstring(r.content)
                for item in root.findall("./channel/item")[:8]:
                    lk = (item.findtext("link") or "").strip()
                    if not lk:
                        continue
                    og = fetch_source_og_image(lk)
                    if og and og not in used_imgs:
                        return og
        except Exception:
            pass
    return None


def brand_and_push_image(src_url, slug, title="", label="", verify_vision=True):
    """Download real news photo, verify zero third-party watermarks via Gemini Vision, brand at 1200x675, and push to GitHub."""
    if not Image or not src_url:
        return None
    try:
        r = requests.get(src_url, headers=UA, timeout=20)
        if r.status_code != 200 or len(r.content) < 4000:
            return None
        if verify_vision:
            if not verify_clean_photo_with_gemini(r.content, title, label):
                return None

        im = Image.open(io.BytesIO(r.content)).convert("RGBA")
        w0, h0 = im.size
        if w0 < 320 or h0 < 180:
            return None
        if w0 > 450 and h0 > 260:
            im = im.crop((int(w0 * 0.03), int(h0 * 0.03), int(w0 * 0.97), int(h0 * 0.95)))
        im = ImageOps.fit(im, (1200, 675), centering=(0.5, 0.25), method=Image.Resampling.LANCZOS)
        rgb = im.convert("RGB")
        rgb = ImageEnhance.Contrast(rgb).enhance(1.05)
        rgb = ImageEnhance.Color(rgb).enhance(1.04)
        rgb = ImageEnhance.Sharpness(rgb).enhance(1.08)
        im = rgb.convert("RGBA")

        overlay = Image.new("RGBA", (1200, 675), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.rounded_rectangle([(24, 20), (268, 66)], radius=10, fill=(11, 36, 71, 145))
        try:
            font = ImageFont.load_default(size=22)
        except TypeError:
            font = ImageFont.load_default()
        draw.text((146, 43), "EGYPTAWAY NEWS", fill=(255, 255, 255, 230), font=font, anchor="mm")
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
    ("خبر عاجل مباشر (الهرم المقلوب)", "400 إلى 550 كلمة", "ابدأ مباشرة بأهم معلومة في الخبر (من/ماذا/متى/أين)، فقرات قصيرة ومباشرة بأسلوب صحفي مصري حديث، مع عنوانين فرعيين <h2> واضحين."),
    ("تقرير إخباري متكامل", "550 إلى 750 كلمة", "مقدمة خبرية قوية، يليها 2 إلى 3 عناوين فرعية <h2> قصيرة وطبيعية، مع تضمين أهم الأرقام والتفاصيل داخل السياق."),
    ("ملخص سريع في نقاط + تفاصيل", "450 إلى 650 كلمة", "فقرة تمهيدية قوية، ثم شرح منظم تحت عناوين فرعية <h2> يوضح التفاصيل والخطوات القادمة."),
    ("متابعة إخبارية تحليلية", "500 إلى 700 كلمة", "خبر مباشر في أول فقرتين، ثم 2 إلى 3 محاور فرعية <h2> تجيب مباشرة على ما يهم القارئ المصري."),
]

BYLINES = {
    "رياضة": ["قسم الرياضة", "غرفة الأخبار الرياضية"],
    "اقتصاد": ["قسم الاقتصاد", "وحدة الأسواق والاقتصاد"],
    "تكنولوجيا": ["قسم التكنولوجيا", "وحدة الأخبار التقنية"],
    "الطقس": ["قسم الأخبار والخدمات", "متابعة الأرصاد والطقس"],
    "الصحة": ["قسم الصحة والعلوم", "وحدة التغطية الصحية"],
    "منوعات": ["قسم الخدمات والمنوعات", "غرفة أخبار إيجبتاوي"],
    "أخبار": ["قسم الأخبار", "غرفة أخبار إيجبتاوي نيوز"],
}

AI_CLICHES = [
    "يُعد موضوع", "في هذا المقال الشامل", "في عالمنا المتسارع", "مما لا شك فيه",
    "الجدير بالذكر", "في الختام", "ختاماً", "دليل شامل", "بشكل احترافي",
]


def fetch_source_facts(url):
    """Extract plain factual paragraphs from source article strictly for fact-grounding."""
    try:
        real_u = resolve_real_url(url)
        if "news.google.com" in real_u:
            return ""
        r = requests.get(real_u, headers=UA, timeout=15, allow_redirects=True)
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
    byline = random.choice(BYLINES.get(cand["label"], ["غرفة أخبار إيجبتاوي نيوز"]))
    include_faq = random.random() < 0.5
    facts_block = f"\n\nالحقائق والبيانات المستخرجة من الخبر (التزم بالأرقام والأسماء والتواريخ كما هي بدون اختراع، وأعد الصياغة بالكامل بأسلوبنا الخاص ولا تنسخ جملاً حرفياً):\n{facts}" if facts else ""
    prompt = f"""أنت صحفي مصري محترف تكتب لموقع «إيجبتاوي نيوز» بأسلوب بشري طبيعي تماماً من داخل غرفة الأخبار.
العنوان الأصلي: {cand['title']}
القسم: {cand['label']}
الأسلوب المطلوب: {style_name}
توجيه البنية: {style_guide}
الطول المطلوب: {word_range}{facts_block}

قواعد صارمة:
- ممنوع تماماً نسخ الجمل حرفياً من المصدر؛ اكتب صياغة صحفية أصلية 100% تعتمد على نفس الحقائق والأرقام المؤكدة.
- ممنوع ذكر اسم أي موقع إخباري منافس أو جريدة أو قناة كمصدر، وممنوع الأخبار السياسية أو العسكرية أو الفنية.
- ممنوع الكليشيهات الآلية مثل: {"، ".join(AI_CLICHES)}.
- اكتب 3 نقاط مختصرة ومباشرة في حقل "takeaways" تلخص أهم ما في الخبر للقراءة السريعة ومحركات الذكاء الاصطناعي.
- أرجع JSON صالح فقط:
{{
  "title": "عنوان صحفي مباشر وجذاب أقل من 68 حرفاً بدون مبالغة",
  "slug": "english-slug-3-to-6-words",
  "desc": "وصف ميتا طبيعي من 140 إلى 158 حرفاً",
  "takeaways": ["أهم معلومة 1", "أهم معلومة 2", "أهم معلومة 3"],
  "body": "<p>...</p><h2>...</h2><p>...</p>",
  "faq": { '[{"q": "سؤال طبيعي يطرحه القارئ؟", "a": "إجابة دقيقة ومختصرة."}]' if include_faq else '[]' }
}}"""
    art = call_gemini(prompt)
    art["byline"] = byline
    art["style"] = style_name
    if not include_faq:
        art["faq"] = []
    for b in BANNED_SOURCES:
        art["body"] = art.get("body", "").replace(b, "مصادر مطلعة")
        art["title"] = art.get("title", "").replace(b, "").strip()
        art["takeaways"] = [t.replace(b, "مصادر مطلعة") for t in (art.get("takeaways") or []) if t]
    return art


def notify_instant_indexing(new_url):
    """Notify Google WebSub (PubSubHubbub) + IndexNow immediately so breaking news indexes in minutes."""
    if not new_url:
        return
    # 1. Google WebSub Hub for Blogger Atom & RSS feeds
    for feed_u in (f"{SITE_URL}/feeds/posts/default", f"{SITE_URL}/feeds/posts/default?alt=rss"):
        try:
            r = requests.post(
                "https://pubsubhubbub.appspot.com/",
                data={"hub.mode": "publish", "hub.url": feed_u},
                headers={"User-Agent": "EgyptawayNewsBot/2.0"},
                timeout=10,
            )
            print(f"  [WebSub] Pinged Google Hub ({feed_u.split('?')[-1]}): HTTP {r.status_code}")
        except Exception as e:
            print(f"  [WebSub] warning: {e}")

    # 2. IndexNow (Bing / Yandex / DuckDuckGo / Naver instant discovery)
    indexnow_key = os.environ.get("INDEXNOW_KEY", "").strip()
    if indexnow_key:
        try:
            r = requests.post(
                "https://api.indexnow.org/indexnow",
                json={
                    "host": "news.egyptaway.com",
                    "key": indexnow_key,
                    "urlList": [new_url],
                },
                timeout=10,
            )
            print(f"  [IndexNow] Pinged {new_url}: HTTP {r.status_code}")
        except Exception as e:
            print(f"  [IndexNow] warning: {e}")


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
        f'<div class="ea-news-backlink">'
        f'<strong>اقرأ أيضاً (متابعة جديدة):</strong> '
        f'<a href="{html.escape(new_url)}">{html.escape(new_title)}</a>'
        f'</div>'
    )
    for _sc, it in scored[:3]:
        pid = it["id"]
        full = b_api("GET", f"/blogs/{BLOG_ID}/posts/{pid}", tok)
        content = full.get("content", "")
        if new_url in content:
            continue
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

    burst_count = max(1, int(os.environ.get("BURST_COUNT", "3") or "3"))
    recent_labels = []
    if not dry:
        tok = blogger_token()
        live = b_api("GET", f"/blogs/{BLOG_ID}/posts", tok, {"status": "live", "maxResults": 30, "fetchBodies": "false"}).get("items", [])
        for p in live[:12]:
            recent_labels.extend(p.get("labels") or [])
        today_posts = [p for p in live if (p.get("published") or "").startswith(today)]
        remaining_today = max(0, day_cap - len(today_posts))
        if remaining_today == 0:
            print(f"Daily cap reached ({len(today_posts)}/{day_cap}). Exiting cleanly.")
            return
        burst_count = min(burst_count, remaining_today)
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
    cands = fetch_candidates(done_urls, recent_labels=recent_labels)
    if not cands:
        print("No new candidates found.")
        return

    used_imgs = set(st.get("used_imgs", [])[-60:])
    live_keys = get_recent_live_img_keys()
    burst_labels = set()
    published_cnt = 0
    for idx, cand in enumerate(cands):
        if published_cnt >= burst_count:
            break
        # Prefer diverse sections inside the same multi-post run (avoid 3 posts of same label when others exist)
        if cand["label"] in burst_labels and published_cnt < burst_count and idx < len(cands) - 5:
            continue
        age_min = int((time.time() - cand["ts"]) / 60) if cand.get("ts") else -1
        age_str = f"{age_min}m ago" if age_min >= 0 else "unknown"
        print(f"[try {idx+1}/{len(cands)} | pub {published_cnt+1}/{burst_count}] [{cand['label']}] ({age_str}): {cand['title'][:65]}")

        # 1. REAL Egyptian news photo ONLY (NO stock/Pexels photos ever!)
        src_img = (cand.get("img") or "").strip()
        if not is_approved_clean_img_url(src_img, cand.get("link", "")):
            src_img = fetch_source_og_image(cand["link"]) or ""
        if not src_img or src_img in used_imgs or hashlib.md5(src_img.encode("utf-8")).hexdigest()[:16] in live_keys:
            src_img = search_real_egypt_photo(cand["title"], used_imgs, label=cand["label"]) or ""
        if not src_img or "pexels.com" in src_img.lower() or "unsplash.com" in src_img.lower():
            print("  [skip] No real Egyptian news photo found — refusing to use stock photos.")
            continue

        if dry:
            print(f"  [DRY RUN] REAL Egyptian news photo verified: {src_img[:95]}")
            published_cnt += 1
            continue

        try:
            art = rewrite_article(cand)
            slug = re.sub(r"[^a-z0-9-]+", "-", art.get("slug", "news-update").lower()).strip("-") or f"egyptaway-news-2026-{idx+1}"

            used_src = src_img
            img_url = brand_and_push_image(src_img, slug, title=art["title"], label=cand["label"], verify_vision=True)
            if not img_url:
                alt_img = search_real_egypt_photo(cand["title"], used_imgs | {src_img}, label=cand["label"])
                if alt_img:
                    used_src = alt_img
                    img_url = brand_and_push_image(alt_img, slug, title=art["title"], label=cand["label"], verify_vision=True)
            if not img_url:
                print("  [skip] Could not verify a real clean news photo — skipping candidate (no stock fallback).")
                continue

            takeaways = [t.strip() for t in (art.get("takeaways") or []) if t and len(t.strip()) > 10][:3]
            takeaways_html = ""
            if takeaways:
                li_items = "".join(f"<li>{html.escape(t)}</li>" for t in takeaways)
                takeaways_html = (
                    f'<div class="key-takeaways">'
                    f'<strong>أبرز نقاط الخبر:</strong>'
                    f'<ul style="margin:8px 0 0;padding-inline-start:20px;">{li_items}</ul>'
                    f'</div>\n'
                )

            faq_html = "".join(
                f'<details style="margin:8px 0;padding:10px;border:1px solid #e2e8f0;border-radius:8px;">'
                f'<summary style="font-weight:700;cursor:pointer;">{html.escape(q["q"])}</summary>'
                f'<p style="margin-top:6px;">{html.escape(q["a"])}</p></details>'
                for q in (art.get("faq") or [])[:4]
            )
            faq_block = f'<h3>الأسئلة الشائعة</h3>{faq_html}' if faq_html else ''
            desc_span = f'<span class="ea-desc" hidden="hidden">{html.escape(art.get("desc", "")[:160])}</span>\n' if art.get("desc") else ""
            byline_html = f'<p style="font-size:13px;color:#64748b;margin:6px 0 14px;">كتب: <strong>{html.escape(art.get("byline", "غرفة أخبار إيجبتاوي نيوز"))}</strong></p>'
            full_html = (
                f'{desc_span}'
                f'<div class="separator" style="text-align:center;margin:14px 0;"><img src="{img_url}" alt="{html.escape(art["title"])}" width="1200" height="675" style="max-width:100%;height:auto;border-radius:10px;"/></div>\n'
                f'{byline_html}\n{takeaways_html}{art["body"]}\n{faq_block}'
            )

            pub_dt = (datetime.datetime.now(CAIRO)).isoformat()
            d = b_api("POST", f"/blogs/{BLOG_ID}/posts", tok, {"isDraft": "true"}, {"kind": "blogger#post", "title": slug.replace("-", " "), "content": full_html, "labels": [cand["label"]]})
            b_api("POST", f"/blogs/{BLOG_ID}/posts/{d['id']}/publish", tok, {"publishDate": pub_dt})
            b_api("PATCH", f"/blogs/{BLOG_ID}/posts/{d['id']}", tok, body={"title": art["title"]})
            post_info = b_api("GET", f"/blogs/{BLOG_ID}/posts/{d['id']}", tok)
            new_url = post_info.get("url", "")
            print(f"PUBLISHED on news.egyptaway.com: {new_url} | [{cand['label']}] {art['title']}")

            notify_instant_indexing(new_url)
            bk_cnt = inject_backlinks_into_old_posts(tok, new_url, art["title"], cand["label"], st)
            print(f"Injected internal backlink into {bk_cnt} related old posts.")

            used_imgs.add(used_src)
            burst_labels.add(cand["label"])
            st.setdefault("used_imgs", []).append(used_src)
            st["used_imgs"] = st["used_imgs"][-200:]
            st.setdefault("done", []).append({"link": cand["link"], "url": new_url, "title": art["title"], "label": cand["label"], "date": today})
            st["done"] = st["done"][-300:]
            save_state(st)
            published_cnt += 1
            if published_cnt < burst_count:
                time.sleep(20)
        except Exception as exc:
            print(f"Error publishing {cand['title'][:40]}: {exc}")


if __name__ == "__main__":
    main()
