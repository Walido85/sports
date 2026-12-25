import asyncio
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

try:
    from playwright.async_api import async_playwright
    from playwright_stealth import Stealth
    HAS_PLAYWRIGHT = True
except Exception:
    HAS_PLAYWRIGHT = False

sys.stdout.reconfigure(line_buffering=True)

RAW = "https://raw.githubusercontent.com/Walido85/sports/data/"
FOOTBALL_URL = RAW + "football.json"
HISTORY_URL = RAW + "history.json"
DETAILS_URL = RAW + "match_details.json"
SQUADS_URL = RAW + "squads.json"
AR_DICT_URL = RAW + "ar_dict.json"

API_BASE = "https://prod-cdn-public-api.livescore.com/v1/api/app/"
LIVE_API = API_BASE + "live/soccer/0?countryCode=TN&locale=en"
LIVE_API_AR = API_BASE + "live/soccer/0?countryCode=TN&locale=ar"
DATE_API = API_BASE + "date/soccer/{ymd}/0?countryCode=TN&locale=en"
STAGE_API = API_BASE + "stage/soccer/{stage_path}/0?countryCode=TN&locale=en"
STAGE_API_AR = API_BASE + "stage/soccer/{stage_path}/0?countryCode=TN&locale=ar"
LOGO_CDN = "https://lsm-static-prod.livescore.com/medium/"
COMP_LOGO_CDN = "https://static.livescore.com/competition/high/"
FLAG_LOGO_CDN = "https://static.livescore.com/i2/fh/"
SITE = "https://www.livescore.com/en/football/"

PAST_DAYS = 5
FUTURE_DAYS = 14
API_CONCURRENCY = 12
DOM_CONCURRENCY = 3
MAX_DETAILS = 70
MAX_SQUADS_PER_RUN = 16
STANDINGS_REFRESH_MINUTES = 45
AR_REFRESH_HOURS = 6

# Curated high-precision Arabic names (overrides raw machine/mixed LiveScore strings like "ES حمام سوسه")
CURATED_AR_TEAMS = {
    # Tunisia Ligue 1 (all current & recent clubs)
    "esperance": "الترجي الرياضي التونسي",
    "esperance de tunis": "الترجي الرياضي التونسي",
    "esperance sportive de tunis": "الترجي الرياضي التونسي",
    "club africain": "النادي الإفريقي",
    "etoile du sahel": "النجم الرياضي الساحلي",
    "etoile sportive du sahel": "النجم الرياضي الساحلي",
    "cs sfaxien": "النادي الرياضي الصفاقسي",
    "us monastir": "الاتحاد الرياضي المنستيري",
    "stade tunisien": "الملعب التونسي",
    "ca bizertin": "النادي الرياضي البنزرتي",
    "ben guerdane": "اتحاد بن قردان",
    "us ben guerdane": "اتحاد بن قردان",
    "zarzis": "الترجي الرياضي الجرجيسي",
    "es zarzis": "الترجي الرياضي الجرجيسي",
    "olympique de beja": "الأولمبي الباجي",
    "etoile metlaoui": "نجم المتلوي",
    "es metlaoui": "نجم المتلوي",
    "avenir de la marsa": "المستقبل الرياضي بالمرسى",
    "as marsa": "المستقبل الرياضي بالمرسى",
    "cs hammam lif": "النادي الرياضي لحمام الأنف",
    "es hamam sousse": "الأمل الرياضي بحمام سوسة",
    "es hammam sousse": "الأمل الرياضي بحمام سوسة",
    "js omrane": "الشبيبة الرياضية بالعمران",
    "ps sakiet eddaier": "تقدم ساقية الدائر",
    "as soliman": "المستقبل الرياضي بسليمان",
    "as gabes": "المستقبل الرياضي بقابس",
    "egs gafsa": "القوافل الرياضية بقفصة",
    "us tataouine": "اتحاد تطاوين",
    "js kairouanaise": "الشبيبة الرياضية القيروانية",
    "stade gabesien": "الملعب القابسي",
    "tunisia": "منتخب تونس",
    # Major CAF / Arab clubs
    "al ahly": "الأهلي المصري",
    "zamalek": "الزمالك",
    "pyramids": "بيراميدز",
    "pyramids fc": "بيراميدز",
    "mamelodi sundowns": "ماميلودي صن داونز",
    "wydad": "الوداد الرياضي",
    "wydad casablanca": "الوداد الرياضي",
    "raja casablanca": "الرجاء الرياضي",
    "as far": "الجيش الملكي",
    "rs berkane": "نهضة بركان",
    "mc alger": "مولودية الجزائر",
    "cr belouizdad": "شباب بلوزداد",
    "usm alger": "اتحاد العاصمة",
    "js kabylie": "شبيبة القبائل",
    "al hilal omdurman": "الهلال السوداني",
    "petro atletico": "بيترو أتلتيكو",
    "simba": "سيمبا",
    "young africans": "يانغ أفريكانز",
    "tp mazembe": "تي بي مازيمبي",
    "orlando pirates": "أورلاندو بايرتس",
    "stade malien": "الملعب المالي",
    # European giants (clean Arabic)
    "real madrid": "ريال مدريد",
    "barcelona": "برشلونة",
    "atletico madrid": "أتلتيكو مدريد",
    "manchester city": "مانشستر سيتي",
    "manchester united": "مانشستر يونايتد",
    "liverpool": "ليفربول",
    "arsenal": "أرسنال",
    "chelsea": "تشيلسي",
    "tottenham hotspur": "توتنهام",
    "newcastle united": "نيوكاسل يونايتد",
    "aston villa": "أستون فيلا",
    "paris saint germain": "باريس سان جيرمان",
    "olympique de marseille": "أولمبيك مرسيليا",
    "marseille": "مرسيليا",
    "lyon": "أولمبيك ليون",
    "olympique lyonnais": "أولمبيك ليون",
    "as monaco": "موناكو",
    "monaco": "موناكو",
    "lille": "ليل",
    "bayern munich": "بايرن ميونخ",
    "borussia dortmund": "بوروسيا دورتموند",
    "bayer leverkusen": "باير ليفركوزن",
    "rb leipzig": "لايبزيغ",
    "inter": "إنتر ميلان",
    "inter milan": "إنتر ميلان",
    "ac milan": "ميلان",
    "juventus": "يوفنتوس",
    "napoli": "نابولي",
    "as roma": "روما",
    "roma": "روما",
    "lazio": "لاتسيو",
    "atalanta": "أتالانتا",
    "fiorentina": "فيورنتينا",
}

CURATED_AR_ROUNDS = {
    "ligue i": "الرابطة التونسية المحترفة الأولى",
    "ligue 1": "الدوري الفرنسي",
    "premier league": "الدوري الإنجليزي الممتاز",
    "laliga": "الدوري الإسباني",
    "serie a": "الدوري الإيطالي",
    "bundesliga": "الدوري الألماني",
    "league stage": "مرحلة الدوري",
    "group a": "المجموعة أ",
    "group b": "المجموعة ب",
    "group c": "المجموعة ج",
    "group d": "المجموعة د",
    "group e": "المجموعة هـ",
    "group f": "المجموعة و",
    "group g": "المجموعة ز",
    "group h": "المجموعة ح",
    "knockout round play offs": "ملحق الأدوار الإقصائية",
    "round of 16": "دور الـ16",
    "quarter finals": "ربع النهائي",
    "semi finals": "نصف النهائي",
    "final": "النهائي",
}

# (slug, display_name, livescore_web_path, api_stage_paths, fallback_flag_code, has_stats_tabs)
LEAGUES = [
    (
        "tunisia-ligue-1",
        "Tunisia Ligue 1",
        "tunisia/ligue-i/",
        ["tunisia/ligue-i"],
        "tunisia",
        True,
    ),
    (
        "premier-league",
        "Premier League",
        "england/premier-league/",
        ["england/premier-league"],
        "england",
        True,
    ),
    (
        "laliga",
        "LaLiga",
        "spain/laliga/",
        ["spain/laliga"],
        "spain",
        True,
    ),
    (
        "serie-a",
        "Serie A",
        "italy/serie-a/",
        ["italy/serie-a"],
        "italy",
        True,
    ),
    (
        "bundesliga",
        "Bundesliga",
        "germany/bundesliga/",
        ["germany/bundesliga"],
        "germany",
        True,
    ),
    (
        "ligue-1",
        "Ligue 1",
        "france/ligue-1/",
        ["france/ligue-1"],
        "france",
        True,
    ),
    (
        "uefa-champions-league",
        "UEFA Champions League",
        "europe/champions-league/",
        [
            "champions-league/league-stage",
            "champions-league/knockout-round-play-offs",
            "champions-league/round-of-16",
            "champions-league/quarter-finals",
            "champions-league/semi-finals",
            "champions-league/final",
        ],
        "europe",
        False,
    ),
    (
        "uefa-europa-league",
        "UEFA Europa League",
        "europe/europa-league/",
        [
            "europa-league/league-stage",
            "europa-league/knockout-round-play-offs",
            "europa-league/round-of-16",
            "europa-league/quarter-finals",
            "europa-league/semi-finals",
            "europa-league/final",
        ],
        "europe",
        False,
    ),
    (
        "caf-champions-league",
        "CAF Champions League",
        "africa/caf-champions-league/",
        [
            "africa/champions-league-group-a",
            "africa/champions-league-group-b",
            "africa/champions-league-group-c",
            "africa/champions-league-group-d",
            "africa/caf-champions-league-quarter-finals",
            "africa/caf-champions-league-semi-finals",
            "africa/caf-champions-league-final",
        ],
        "africa",
        False,
    ),
]

HEADERS = {
    "Accept": "application/json",
    "Origin": "https://www.livescore.com",
    "Referer": "https://www.livescore.com/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
}

BLOCKED_RESOURCE_TYPES = {"image", "media", "font"}
BLOCKED_URL_PARTS = (
    "googlesyndication",
    "doubleclick",
    "googletagmanager",
    "google-analytics",
    "melbet",
    "facebook.net",
    "criteo",
    "taboola",
    "outbrain",
    "amazon-adsystem",
    "adnxs",
)

BAD_STAGE_RE = re.compile(
    r"\b(women|woman|feminine|femenina|frauen|u15|u16|u17|u18|u19|u20|u21|u23|youth|reserves?|amateur|futsal|beach)\b"
)

STATS_DOM_JS = r"""() => {
  const out = { goals: [], assists: [] };
  const headings = Array.from(document.querySelectorAll('h2, h3, div, span')).filter(el => {
    const t = (el.innerText || '').trim();
    return t === 'Goals' || t === 'Assists';
  });
  for (const h of headings) {
    const key = h.innerText.trim().toLowerCase();
    if (out[key].length) continue;
    let box = h.closest('section') || h.parentElement?.parentElement || h.parentElement;
    if (!box) continue;
    const rows = box.querySelectorAll('a[href*="/football/"], tr, div[role="row"]');
    for (const r of rows) {
      const lines = (r.innerText || '').split('\n').map(s => s.trim()).filter(Boolean);
      if (lines.length < 3) continue;
      const rank = /^\d+$/.test(lines[0]) ? lines[0] : String(out[key].length + 1);
      const startIdx = /^\d+$/.test(lines[0]) ? 1 : 0;
      const name = lines[startIdx] || '';
      if (!name || name === 'Player' || name === 'Team' || name === 'Goals' || name === 'Assists') continue;
      const nums = lines.slice(startIdx + 1).filter(x => /^[+-]?\d+(\.\d+)?$/.test(x));
      const sub = lines.slice(startIdx + 1).find(x => !/^[+-]?\d+(\.\d+)?$/.test(x)) || '';
      const rawLogo = r.querySelector('img')?.getAttribute('src') || r.querySelector('img')?.src || '';
      const logo = rawLogo.startsWith('http') ? rawLogo : '';
      if (nums.length >= 1) {
        out[key].push({
          rank,
          name,
          sub,
          logo,
          val: nums[0] || '0',
          xg: nums[1] || '',
          diff: nums[2] || ''
        });
      }
      if (out[key].length >= 10) break;
    }
  }
  return out;
}"""


def http_get_json(url, timeout=12):
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        pass
    return None


async def async_get_json(url, sem, timeout=12):
    async with sem:
        return await asyncio.to_thread(http_get_json, url, timeout)


def load_json(url, label):
    """Fetch previous JSON state from GitHub Raw with cache-busting."""
    sep = "&" if "?" in url else "?"
    busted_url = f"{url}{sep}t={int(time.time())}"
    try:
        req = urllib.request.Request(
            busted_url,
            headers={
                "User-Agent": "Twensa/9.2",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
            },
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict):
                    print(f"Loaded {label} ({len(data)} entries)")
                    return data
    except Exception as exc:
        print(f"Starting fresh {label} ({exc})")
    return {}


def has_standings_rows(st):
    if not isinstance(st, dict):
        return False
    if st.get("type") == "single" and isinstance(st.get("table"), list) and len(st["table"]) > 0:
        return True
    if st.get("type") == "groups" and isinstance(st.get("groups"), list):
        return any(isinstance(g.get("table"), list) and len(g["table"]) > 0 for g in st["groups"])
    return False


def should_run_dom_stats(prev_football):
    if "--api-only" in sys.argv or not HAS_PLAYWRIGHT:
        return False
    if "--force-full" in sys.argv:
        return True
    if "--fast" in sys.argv:
        return False
    ts_raw = (prev_football or {}).get("stats_updated_at") or ""
    if not ts_raw:
        return True
    try:
        prev_dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        age_mins = (datetime.now(timezone.utc) - prev_dt).total_seconds() / 60.0
        return age_mins >= STANDINGS_REFRESH_MINUTES
    except Exception:
        return True


def clean_cache(cache):
    for info in cache.values():
        if not isinstance(info, dict):
            continue
        st = info.get("stadium")
        if isinstance(st, dict):
            raw = str(st.get("name") or "")
            if "'Vnm'" in raw or '"Vnm"' in raw:
                nm = re.search(r"['\"]Vnm['\"]\s*:\s*['\"]([^'\"]+)['\"]", raw)
                cy = re.search(r"['\"]Vcy['\"]\s*:\s*['\"]([^'\"]+)['\"]", raw)
                if nm:
                    st["name"] = nm.group(1).strip()
                    if cy and not st.get("city"):
                        st["city"] = cy.group(1).strip()
                else:
                    info.pop("stadium", None)
    return cache


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def merge_matches(new_items, old_items, limit=150):
    out, seen = [], set()
    for it in (new_items + old_items):
        eid = str(it.get("eid") or "")
        key = eid or f"{norm(it.get('home'))}|{norm(it.get('away'))}|{it.get('date', '')}"
        if key not in seen:
            seen.add(key)
            out.append(it)
        if len(out) >= limit:
            break
    return out


def parse_esd(esd):
    s = str(esd or "").strip()
    if len(s) == 14 and s.isdigit():
        try:
            dt = datetime.strptime(s, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
            return dt.isoformat(), dt.strftime("%d %b").upper(), dt.strftime("%H:%M")
        except Exception:
            pass
    return "", "", ""


def logo_url(path):
    if not path:
        return ""
    s = str(path).strip()
    if s.startswith("data:"):
        return ""
    return s if s.startswith("http") else (LOGO_CDN + s.lstrip("/"))


def comp_logo_url(st, fallback_flag=""):
    raw = str(st.get("badgeUrl") or st.get("BadgeUrl") or "").strip()
    if raw and not raw.startswith("data:"):
        if raw.startswith("http"):
            return raw
        return COMP_LOGO_CDN + raw.lstrip("/")
    img = str(st.get("Img") or "").strip()
    if img and not img.startswith("data:"):
        return img if img.startswith("http") else (LOGO_CDN + img.lstrip("/"))
    ccd = str(st.get("Ccd") or fallback_flag or "").strip().lower()
    if ccd:
        return f"{FLAG_LOGO_CDN}{ccd}.jpg"
    return ""


def is_excluded_stage(st):
    ccd = (st.get("Ccd") or "").strip().lower()
    scd = (st.get("Scd") or "").strip().lower()
    cnm = (st.get("Cnm") or "").strip().lower()
    comp = (st.get("CompN") or "").strip().lower()
    snm = (st.get("Snm") or "").strip().lower()
    full = f"{ccd} {scd} {cnm} {comp} {snm}"
    return bool(BAD_STAGE_RE.search(full))


def stage_to_slug(st):
    if is_excluded_stage(st):
        return ""
    ccd = (st.get("Ccd") or "").strip().lower()
    scd = (st.get("Scd") or "").strip().lower()
    cnm = (st.get("Cnm") or "").strip().lower()
    comp = (st.get("CompN") or "").strip().lower()
    snm = (st.get("Snm") or "").strip().lower()
    full = f"{ccd} {scd} {cnm} {comp} {snm}"

    if ccd == "tunisia" and (scd in ("ligue-i", "ligue-1", "ligue-1-pro") or comp in ("ligue i", "ligue 1") or snm.startswith("ligue i")):
        return "tunisia-ligue-1"
    if ccd == "england" and (scd == "premier-league" or comp == "premier league") and "2" not in scd and "cup" not in scd:
        return "premier-league"
    if ccd == "spain" and (scd in ("laliga", "laliga-santander", "primera-division") or comp == "laliga") and "2" not in scd:
        return "laliga"
    if ccd == "italy" and (scd == "serie-a" or comp == "serie a") and "serie-b" not in scd and "serie-c" not in scd:
        return "serie-a"
    if ccd == "germany" and (scd == "bundesliga" or comp == "bundesliga") and "2-bundesliga" not in scd and "2." not in comp and "2." not in snm:
        return "bundesliga"
    if ccd == "france" and (scd == "ligue-1" or comp == "ligue 1") and "ligue-2" not in scd:
        return "ligue-1"
    if ("caf" in full or ccd == "africa") and ("champions-league" in scd or "champions league" in full):
        return "caf-champions-league"
    if "champions-league" in ccd or "champions-league" in scd or "champions league" in comp or "champions league" in cnm:
        if not any(x in full for x in ("caf", "afc", "concacaf", "ofc", "africa", "asia", "arab", "gulf")):
            return "uefa-champions-league"
    if "europa-league" in ccd or "europa-league" in scd or "europa league" in comp or "europa league" in cnm:
        if "conference" not in full:
            return "uefa-europa-league"
    return ""


def parse_event(ev, st, tracked_slug=""):
    t1l, t2l = ev.get("T1") or [], ev.get("T2") or []
    if not t1l or not t2l:
        return None, None
    t1 = t1l[0] if isinstance(t1l[0], dict) else {}
    t2 = t2l[0] if isinstance(t2l[0], dict) else {}
    home = (t1.get("Nm") or "").strip()
    away = (t2.get("Nm") or "").strip()
    if not home or not away:
        return None, None

    eid = str(ev.get("Eid") or "")
    iso_s, d_lbl, t_lbl = parse_esd(ev.get("Esd"))
    epr, esid = ev.get("Epr"), ev.get("Esid")
    eps = str(ev.get("Eps") or "").strip()
    tr1, tr2 = ev.get("Tr1"), ev.get("Tr2")
    ok_sc = tr1 is not None and tr2 is not None and str(tr1) != "" and str(tr2) != ""
    score = f"{tr1} - {tr2}" if ok_sc else "-- - --"

    st_name = st.get("CompN") or st.get("Snm") or st.get("Cnm") or "Other"
    st_logo = comp_logo_url(st)

    base = {
        "eid": eid,
        "home": home,
        "away": away,
        "home_tid": str(t1.get("ID") or ""),
        "away_tid": str(t2.get("ID") or ""),
        "home_logo": logo_url(t1.get("Img")),
        "away_logo": logo_url(t2.get("Img")),
        "date": d_lbl,
        "kickoff_iso": iso_s,
        "round": st.get("Snm") or "",
        "timezone": "UTC",
    }

    if eps in ("Canc.", "Postp.", "Aband.", "Awrd.", "WO"):
        return None, None

    done = (epr == 2) or (esid in (6, 13)) or (eps in ("FT", "AET", "AP"))
    live = (not done) and ((epr == 1) or (esid in (2, 3, 4, 5, 10, 11, 12)) or ("'" in eps) or (eps in ("HT", "ET", "Pen")))

    if live:
        base.update(
            {
                "status": "live",
                "score": score,
                "minute": eps or "LIVE",
                "league": st_name,
                "league_slug": tracked_slug,
                "is_tracked": bool(tracked_slug),
                "league_logo": st_logo,
            }
        )
        return "live", base
    if done:
        if not ok_sc:
            return None, None
        base.update({"status": "result", "score": score})
        return "result", base
    base.update({"status": "fixture", "time": t_lbl or "--:--"})
    return "fixture", base


def parse_api_table_rows(stage):
    """Extract clean standings rows with team logos directly from LiveScore Stage API LeagueTable."""
    lt = (stage.get("LeagueTable") or {}).get("L") or []
    if not lt or not isinstance(lt, list):
        return []
    tables = lt[0].get("Tables") or []
    if not tables or not isinstance(tables, list):
        return []
    # LTT == 1 is usually Overall table; fallback to first table.
    overall = next((t for t in tables if t.get("LTT") == 1), tables[0])
    teams = overall.get("team") or []
    rows = []
    seen = set()
    for t in teams:
        if not isinstance(t, dict):
            continue
        name = str(t.get("Tnm") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        img = logo_url(t.get("Img") or "")
        rows.append(
            {
                "position": str(t.get("rnk") or len(rows) + 1),
                "team": name,
                "team_logo": img,
                "logo": img,
                "played": str(t.get("pld", 0)),
                "wins": str(t.get("win", 0)),
                "draws": str(t.get("drw", 0)),
                "losses": str(t.get("lst", 0)),
                "goals_for": str(t.get("gf", 0)),
                "goals_against": str(t.get("ga", 0)),
                "goal_diff": str(t.get("gd", 0)),
                "points": str(t.get("pts", 0)),
            }
        )
    return rows


def parse_h2h_list(raw_list):
    out = []
    if not isinstance(raw_list, list):
        return out
    for ev in raw_list[:10]:
        if not isinstance(ev, dict):
            continue
        t1l, t2l = ev.get("T1") or [], ev.get("T2") or []
        if not t1l or not t2l:
            continue
        t1 = t1l[0] if isinstance(t1l[0], dict) else {}
        t2 = t2l[0] if isinstance(t2l[0], dict) else {}
        home, away = (t1.get("Nm") or "").strip(), (t2.get("Nm") or "").strip()
        if not home or not away:
            continue
        _, d_lbl, _ = parse_esd(ev.get("Esd"))
        tr1, tr2 = ev.get("Tr1"), ev.get("Tr2")
        sc = f"{tr1} - {tr2}" if (tr1 is not None and tr2 is not None) else "-- - --"
        comp = ev.get("CompN") or ev.get("Snm") or ev.get("Cnm") or ""
        out.append(
            {
                "home": home,
                "away": away,
                "home_logo": logo_url(t1.get("Img")),
                "away_logo": logo_url(t2.get("Img")),
                "score": sc,
                "date": d_lbl,
                "comp": comp,
                "status": str(ev.get("Eps") or "FT"),
            }
        )
    return out


def parse_details(sb):
    if not isinstance(sb, dict):
        return {}
    out = {}
    iso_s, _, _ = parse_esd(sb.get("Esd"))
    if iso_s:
        out["kickoff_iso"] = iso_s

    vo = sb.get("Venue")
    if isinstance(vo, dict):
        vn = vo.get("Vnm") or vo.get("Nm") or ""
        vc = vo.get("Vcy") or vo.get("Vct") or vo.get("City") or ""
        vco = vo.get("Vco") or vo.get("Cn") or ""
    else:
        vn = sb.get("Vnm") or (vo if isinstance(vo, str) else "")
        vc = sb.get("Vcy") or sb.get("Vct") or sb.get("City") or ""
        vco = sb.get("Vco") or ""
    if vn:
        out["stadium"] = {"name": str(vn).strip(), "city": str(vc).strip(), "country": str(vco).strip()}

    refs = sb.get("Refs") or []
    if isinstance(refs, list) and refs:
        r0 = refs[0]
        if isinstance(r0, dict) and (r0.get("Nm") or r0.get("Kn")):
            out["referee"] = {"name": str(r0.get("Nm") or r0.get("Kn")).strip(), "country": str(r0.get("Cn") or "").strip()}
        elif isinstance(r0, str) and r0.strip():
            out["referee"] = {"name": r0.strip(), "country": ""}

    if sb.get("Vsp"):
        out["attendance"] = str(sb.get("Vsp"))

    raw_st = sb.get("Stat") or []
    if isinstance(raw_st, list) and len(raw_st) >= 2:
        hs = raw_st[0] if isinstance(raw_st[0], dict) else {}
        as_ = raw_st[1] if isinstance(raw_st[1], dict) else {}
        smap = [
            ("possession", "Pss"), ("shots_on_target", "Shon"),
            ("shots_off_target", "Shof"), ("shots_blocked", "Shbl"),
            ("corners", "Cos"), ("offsides", "Ofs"), ("fouls", "Fls"),
            ("yellow_cards", "Ycs"), ("red_cards", "Rcs"), ("saves", "Gks"),
        ]
        stats = {lbl: {"home": hs.get(k, 0), "away": as_.get(k, 0)} for lbl, k in smap if k in hs or k in as_}
        if stats:
            out["stats"] = stats

    incs = sb.get("Incs") or {}
    events = []
    if isinstance(incs, dict):
        imap = {
            36: "goal", 37: "penalty_goal", 39: "own_goal",
            43: "yellow_card", 44: "second_yellow", 45: "red_card",
            46: "sub", 47: "sub",
        }
        for hk in sorted(incs.keys()):
            for inc in (incs.get(hk) or []):
                if not isinstance(inc, dict) or inc.get("IT") not in imap:
                    continue
                mn = str(inc.get("Min", "")) + (f"+{inc['MinEx']}" if inc.get("MinEx") else "")
                sub = inc.get("Incs")
                assist = sub[0].get("Pn", "") if isinstance(sub, list) and sub and isinstance(sub[0], dict) else ""
                events.append(
                    {
                        "minute": mn,
                        "type": imap[inc["IT"]],
                        "team": "home" if inc.get("Nm") == 1 else "away",
                        "player": inc.get("Pn") or "",
                        "assist": assist,
                    }
                )
    if events:
        out["events"] = events

    lus = sb.get("Lu") or []
    if isinstance(lus, list) and len(lus) >= 2:
        lineups = {}
        for i, side in enumerate(("home", "away")):
            lu = lus[i] if isinstance(lus[i], dict) else {}
            fo = "-".join(str(x) for x in lu.get("Fo", [])) if isinstance(lu.get("Fo"), list) else ""
            starters, subs, coach = [], [], ""
            for pl in (lu.get("Ps") or []):
                if not isinstance(pl, dict):
                    continue
                pn, pnum, ppos = pl.get("Snm") or pl.get("Ln") or "", pl.get("Snu") or "", pl.get("Pos")
                if ppos == 1:
                    coach = pn
                elif pl.get("Pon") == "SUB" or (isinstance(ppos, int) and ppos >= 6):
                    subs.append({"name": pn, "number": pnum})
                else:
                    starters.append({"name": pn, "number": pnum, "pos": ppos or 0})
            if fo or starters or coach:
                lineups[side] = {
                    "formation": fo,
                    "coach": coach,
                    "possible": bool(lu.get("IsP") or lu.get("Pr")),
                    "starters": starters[:11],
                    "subs": subs[:12],
                }
        if lineups:
            out["lineups"] = lineups

    h2h_root = sb.get("H2H") or sb.get("h2h")
    if isinstance(h2h_root, list) and h2h_root:
        parsed_h2h = parse_h2h_list(h2h_root)
        if parsed_h2h:
            out["h2h"] = parsed_h2h

    return out


async def fetch_details(sem, m):
    eid = m.get("eid")
    if not eid:
        return {}
    merged = {}
    is_fixture = m.get("status") == "fixture"
    endpoints = ("scoreboard", "info", "lineups", "h2h") if is_fixture else ("scoreboard", "info", "statistics", "incidents", "lineups", "h2h")
    for ep in endpoints:
        part = await async_get_json(f"{API_BASE}{ep}/soccer/{eid}?locale=en", sem, timeout=7)
        if isinstance(part, dict):
            merged.update(part)
    return parse_details(merged)


def attach_form_and_splits(standings, results, logo_map=None):
    forms = {}
    home_tbl, away_tbl = {}, {}
    logo_map = logo_map or {}

    def init_rec(d, team, logo=""):
        if team not in d:
            d[team] = {
                "team": team,
                "team_logo": logo,
                "logo": logo,
                "played": 0,
                "wins": 0,
                "draws": 0,
                "losses": 0,
                "goals_for": 0,
                "goals_against": 0,
                "goal_diff": 0,
                "points": 0,
            }

    for m in results:
        sc = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", m.get("score", ""))
        if not sc:
            continue
        hs, as_ = int(sc.group(1)), int(sc.group(2))
        h, a = m.get("home", ""), m.get("away", "")
        hk, ak = norm(h), norm(a)
        forms.setdefault(hk, [])
        forms.setdefault(ak, [])
        if len(forms[hk]) < 5:
            forms[hk].append("W" if hs > as_ else ("L" if hs < as_ else "D"))
        if len(forms[ak]) < 5:
            forms[ak].append("W" if as_ > hs else ("L" if as_ < hs else "D"))

        init_rec(home_tbl, h, m.get("home_logo", ""))
        init_rec(away_tbl, a, m.get("away_logo", ""))
        home_tbl[h]["played"] += 1
        away_tbl[a]["played"] += 1
        home_tbl[h]["goals_for"] += hs
        home_tbl[h]["goals_against"] += as_
        away_tbl[a]["goals_for"] += as_
        away_tbl[a]["goals_against"] += hs
        if hs > as_:
            home_tbl[h]["wins"] += 1
            home_tbl[h]["points"] += 3
            away_tbl[a]["losses"] += 1
        elif as_ > hs:
            away_tbl[a]["wins"] += 1
            away_tbl[a]["points"] += 3
            home_tbl[h]["losses"] += 1
        else:
            home_tbl[h]["draws"] += 1
            home_tbl[h]["points"] += 1
            away_tbl[a]["draws"] += 1
            away_tbl[a]["points"] += 1

    def finalize_split(d):
        rows = list(d.values())
        for r in rows:
            r["goal_diff"] = r["goals_for"] - r["goals_against"]
        rows.sort(key=lambda r: (r["points"], r["goal_diff"], r["goals_for"]), reverse=True)
        for idx, r in enumerate(rows, 1):
            r["position"] = str(idx)
            r["form"] = forms.get(norm(r["team"]), [])
            lg = r.get("team_logo") or r.get("logo") or logo_map.get(norm(r["team"]), "")
            r["team_logo"] = lg
            r["logo"] = lg
            for k in ("played", "wins", "draws", "losses", "goals_for", "goals_against", "goal_diff", "points"):
                r[k] = str(r[k])
        return rows

    def fill(tbl):
        for r in tbl:
            tk = norm(r.get("team"))
            r["form"] = forms.get(tk, [])
            lg = r.get("team_logo") or r.get("logo") or logo_map.get(tk, "")
            if lg and lg.startswith("data:"):
                lg = logo_map.get(tk, "")
            r["team_logo"] = lg
            r["logo"] = lg

    if isinstance(standings, dict):
        if standings.get("type") == "single" and standings.get("table"):
            fill(standings["table"])
            standings["home_table"] = finalize_split(home_tbl)
            standings["away_table"] = finalize_split(away_tbl)
        elif standings.get("type") == "groups" and standings.get("groups"):
            for g in standings["groups"]:
                if g.get("table"):
                    fill(g["table"])
    return standings


def build_fallback_stats(standings, results):
    team_goals = []
    if isinstance(standings, dict):
        if standings.get("table"):
            tbl = standings["table"]
        elif standings.get("groups"):
            tbl = [r for g in standings["groups"] for r in (g.get("table") or [])]
        else:
            tbl = []
    else:
        tbl = []

    for r in tbl:
        try:
            gf = int(r.get("goals_for", 0))
        except Exception:
            gf = 0
        team_goals.append(
            {
                "name": r.get("team", ""),
                "logo": r.get("team_logo") or r.get("logo") or "",
                "val": str(gf),
                "xg": "",
                "diff": str(r.get("goal_diff", "")),
            }
        )
    team_goals.sort(key=lambda x: int(x["val"]), reverse=True)
    for i, t in enumerate(team_goals[:10], 1):
        t["rank"] = str(i)

    scorers, assists = {}, {}
    player_club = {}
    for m in results:
        for ev in (m.get("events") or []):
            club = m.get("home", "") if ev.get("team") == "home" else m.get("away", "")
            if ev.get("type") in ("goal", "penalty_goal") and ev.get("player"):
                p = ev["player"]
                scorers[p] = scorers.get(p, 0) + 1
                if club and p not in player_club:
                    player_club[p] = club
            if ev.get("assist"):
                a = ev["assist"]
                assists[a] = assists.get(a, 0) + 1
                if club and a not in player_club:
                    player_club[a] = club

    p_goals = [{"rank": str(i), "name": k, "sub": player_club.get(k, ""), "val": str(v), "xg": "", "diff": ""} for i, (k, v) in enumerate(sorted(scorers.items(), key=lambda x: x[1], reverse=True)[:10], 1)]
    p_assists = [{"rank": str(i), "name": k, "sub": player_club.get(k, ""), "val": str(v), "xg": "", "diff": ""} for i, (k, v) in enumerate(sorted(assists.items(), key=lambda x: x[1], reverse=True)[:10], 1)]
    return {"goals": p_goals, "assists": p_assists}, {"goals": team_goals[:10], "assists": []}


ALLOWED_EXTRA_LIVE_RE = re.compile(
    r"\b("
    r"world cup|africa cup|afcon|caf confederation|arab cup|nations league|euro\b|copa america|"
    r"conference league|fa cup|efl cup|carabao|copa del rey|coupe de france|coppa italia|dfb.pokal|"
    r"tunisia cup|coupe de tunisie|super cup|supercopa|troph[eé]e des champions|"
    r"saudi pro|botola|egypt.*premier|algeria.*ligue 1"
    r")\b",
    re.I,
)


def is_allowed_live_stage(st, tracked_slug):
    if tracked_slug:
        return True
    ccd = (st.get("Ccd") or "").strip().lower()
    scd = (st.get("Scd") or "").strip().lower()
    cnm = (st.get("Cnm") or "").strip().lower()
    comp = (st.get("CompN") or "").strip().lower()
    snm = (st.get("Snm") or "").strip().lower()
    full = f"{ccd} {scd} {cnm} {comp} {snm}"
    return bool(ALLOWED_EXTRA_LIVE_RE.search(full))


async def scrape_live(sem):
    out = []
    data = await async_get_json(LIVE_API, sem, timeout=15)
    if isinstance(data, dict):
        for st in (data.get("Stages") or []):
            if is_excluded_stage(st):
                continue
            tracked_slug = stage_to_slug(st)
            if not is_allowed_live_stage(st, tracked_slug):
                continue
            for ev in (st.get("Events") or []):
                b, it = parse_event(ev, st, tracked_slug=tracked_slug)
                if b == "live" and it:
                    out.append(it)

    out.sort(key=lambda m: (0 if m.get("is_tracked") else 1, m.get("kickoff_iso") or ""))
    out = merge_matches(out, [], limit=100)
    tracked_cnt = sum(1 for m in out if m.get("is_tracked"))
    print(f"live: {len(out)} senior matches ({tracked_cnt} in tracked leagues)")
    return {"matches": out, "count": len(out), "updated_at": datetime.now(timezone.utc).isoformat()}


async def scrape_dates(sem):
    today = datetime.now(timezone.utc).date()
    days = [(today + timedelta(days=d)).strftime("%Y%m%d") for d in range(-PAST_DAYS, FUTURE_DAYS + 1)]
    by_lg = {slug: {"fixtures": [], "results": [], "league_logo": ""} for slug, *_ in LEAGUES}

    async def one_day(ymd):
        d = await async_get_json(DATE_API.format(ymd=ymd), sem, timeout=12)
        return (d.get("Stages") or []) if isinstance(d, dict) else []

    for stages in await asyncio.gather(*(one_day(d) for d in days)):
        for st in stages:
            slug = stage_to_slug(st)
            if not slug:
                continue
            lg_logo = comp_logo_url(st)
            if lg_logo and not by_lg[slug]["league_logo"]:
                by_lg[slug]["league_logo"] = lg_logo
            for ev in (st.get("Events") or []):
                b, it = parse_event(ev, st, tracked_slug=slug)
                if b == "fixture":
                    by_lg[slug]["fixtures"].append(it)
                elif b == "result":
                    by_lg[slug]["results"].append(it)
    return by_lg


def clean_ar_team_name(raw_ar):
    s = str(raw_ar or "").strip()
    if not s:
        return ""
    if re.search(r"[\u0600-\u06ff]", s):
        s = re.sub(r"\b(FC|CF|SC|AC|AS|ES|US|CS|CA|SS|SV|TSG|VfB|VfL|FSV|RB|UD|CD|SD|RCD|RC|FK|NK|SK|BK|OSC|OGC|SL|KV|KRC|BSC|AFC|SSC)\b", "", s, flags=re.I)
        s = re.sub(r"\s+", " ", s).strip()
    return s


def should_refresh_ar_dict(ar_dict, needed_teams):
    if "--force-full" in sys.argv:
        return True
    teams_map = ar_dict.get("teams") if isinstance(ar_dict, dict) else None
    if not isinstance(teams_map, dict) or len(teams_map) < 80:
        return True
    missing = sum(1 for t in needed_teams if t and t not in teams_map and t not in CURATED_AR_TEAMS)
    if missing >= 5:
        return True
    ts_raw = ar_dict.get("updated_at") or ""
    if not ts_raw:
        return True
    try:
        prev_dt = datetime.fromisoformat(ts_raw.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - prev_dt).total_seconds() >= AR_REFRESH_HOURS * 3600
    except Exception:
        return True


async def scrape_arabic_dictionary(sem, en_stage_events, en_live_events, existing_dict):
    """Fetch LiveScore locale=ar stage & live APIs and align by Event Eid / Team ID -> compact EN->AR dictionary."""
    teams = dict(existing_dict.get("teams") or {}) if isinstance(existing_dict, dict) else {}
    rounds = dict(existing_dict.get("rounds") or {}) if isinstance(existing_dict, dict) else {}

    en_by_eid = {}
    en_by_tid = {}
    for ev_info in en_stage_events + en_live_events:
        eid = ev_info.get("eid")
        if eid:
            en_by_eid[eid] = (ev_info.get("home", ""), ev_info.get("away", ""))
        if ev_info.get("home_tid") and ev_info.get("home"):
            en_by_tid[ev_info["home_tid"]] = ev_info["home"]
        if ev_info.get("away_tid") and ev_info.get("away"):
            en_by_tid[ev_info["away_tid"]] = ev_info["away"]

    stage_paths = [sp for _, _, _, spaths, _, _ in LEAGUES for sp in spaths]

    async def one_ar_stage(sp):
        d = await async_get_json(STAGE_API_AR.format(stage_path=sp), sem, timeout=12)
        return (d.get("Stages") or []) if isinstance(d, dict) else []

    async def ar_live():
        d = await async_get_json(LIVE_API_AR, sem, timeout=12)
        return (d.get("Stages") or []) if isinstance(d, dict) else []

    all_ar_stages_nested = await asyncio.gather(ar_live(), *(one_ar_stage(sp) for sp in stage_paths))
    matched_count = 0
    for stages in all_ar_stages_nested:
        for st in stages:
            for ev in (st.get("Events") or []):
                eid = str(ev.get("Eid") or "")
                t1l, t2l = ev.get("T1") or [], ev.get("T2") or []
                t1 = t1l[0] if t1l and isinstance(t1l[0], dict) else {}
                t2 = t2l[0] if t2l and isinstance(t2l[0], dict) else {}
                ar1 = clean_ar_team_name(t1.get("Nm"))
                ar2 = clean_ar_team_name(t2.get("Nm"))
                tid1 = str(t1.get("ID") or "")
                tid2 = str(t2.get("ID") or "")

                en_pair = en_by_eid.get(eid)
                en1 = (en_pair[0] if en_pair else "") or en_by_tid.get(tid1, "")
                en2 = (en_pair[1] if en_pair else "") or en_by_tid.get(tid2, "")
                if en1 and ar1 and re.search(r"[\u0600-\u06ff]", ar1):
                    teams[norm(en1)] = ar1
                    matched_count += 1
                if en2 and ar2 and re.search(r"[\u0600-\u06ff]", ar2):
                    teams[norm(en2)] = ar2
                    matched_count += 1

            lt = (st.get("LeagueTable") or {}).get("L") or []
            if lt and isinstance(lt, list):
                for tbl in (lt[0].get("Tables") or []):
                    for row in (tbl.get("team") or []):
                        if not isinstance(row, dict):
                            continue
                        tid = str(row.get("Tid") or "")
                        ar_nm = clean_ar_team_name(row.get("Tnm"))
                        en_nm = en_by_tid.get(tid, "")
                        if en_nm and ar_nm and re.search(r"[\u0600-\u06ff]", ar_nm):
                            teams[norm(en_nm)] = ar_nm

    teams.update(CURATED_AR_TEAMS)
    rounds.update(CURATED_AR_ROUNDS)
    print(f"Arabic dictionary refreshed: {len(teams)} teams, {len(rounds)} rounds ({matched_count} matched via LiveScore locale=ar)")
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "teams": teams,
        "rounds": rounds,
    }


async def scrape_competition_stages(sem):
    """Fetch complete season fixtures, results, standings & competition emblems for ALL 9 leagues via pure JSON API."""
    out = {}

    async def one_league(slug, name, stage_paths, fallback_flag):
        fixtures, results, groups = [], [], []
        single_table = []
        lg_logo = ""

        async def one_stage(sp):
            d = await async_get_json(STAGE_API.format(stage_path=sp), sem, timeout=12)
            return sp, ((d.get("Stages") or []) if isinstance(d, dict) else [])

        fetched = await asyncio.gather(*(one_stage(sp) for sp in stage_paths))
        for sp, stages in fetched:
            for st in stages:
                if is_excluded_stage(st):
                    continue
                if not lg_logo:
                    cand = comp_logo_url(st, fallback_flag=fallback_flag)
                    if cand:
                        lg_logo = cand
                for ev in (st.get("Events") or []):
                    b, it = parse_event(ev, st, tracked_slug=slug)
                    if b == "fixture":
                        fixtures.append(it)
                    elif b == "result":
                        results.append(it)
                rows = parse_api_table_rows(st)
                if rows:
                    if "group-" in sp:
                        gname = str(st.get("Snm") or sp.split("-")[-1].upper()).strip()
                        if ":" in gname:
                            gname = gname.split(":", 1)[1].strip()
                        groups.append({"name": gname, "table": rows})
                    elif not single_table:
                        single_table = rows

        if groups:
            standings = {"type": "groups", "groups": groups}
        elif single_table:
            standings = {"type": "single", "table": single_table}
        else:
            standings = {}

        if not lg_logo and fallback_flag:
            lg_logo = f"{FLAG_LOGO_CDN}{fallback_flag}.jpg"

        out[slug] = {
            "fixtures": fixtures,
            "results": results,
            "standings": standings,
            "league_logo": lg_logo,
        }

    await asyncio.gather(*(one_league(slug, name, spaths, flag) for slug, name, _, spaths, flag, _ in LEAGUES))
    return out


async def route_blocker(route):
    req = route.request
    if req.resource_type in BLOCKED_RESOURCE_TYPES:
        await route.abort()
        return
    u = req.url.lower()
    if any(b in u for b in BLOCKED_URL_PARTS):
        await route.abort()
        return
    await route.continue_()


async def scrape_dom_player_stats():
    """Optional Playwright player/team stats enhancement (runs every 45m, never blocks standings/results)."""
    stats_map = {}
    if not HAS_PLAYWRIGHT:
        return stats_map
    try:
        async with Stealth().use_async(async_playwright()) as p:
            browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            ctx = await browser.new_context(
                user_agent=HEADERS["User-Agent"],
                timezone_id="UTC",
                locale="en-GB",
            )
            await ctx.route("**/*", route_blocker)
            sem = asyncio.Semaphore(DOM_CONCURRENCY)

            async def one_stat(slug, path):
                async with sem:
                    page = await ctx.new_page()
                    ps, ts = {"goals": [], "assists": []}, {"goals": [], "assists": []}
                    try:
                        for sub_path, target in (("player-stats/", "player"), ("team-stats/", "team")):
                            try:
                                await page.goto(SITE + path + sub_path, wait_until="domcontentloaded", timeout=14000)
                                try:
                                    await page.wait_for_function(
                                        "() => document.body.innerText.includes('Goals') || document.body.innerText.includes('Assists')",
                                        timeout=3500,
                                    )
                                except Exception:
                                    pass
                                parsed = await page.evaluate(STATS_DOM_JS)
                                if target == "player" and (parsed.get("goals") or parsed.get("assists")):
                                    ps = parsed
                                elif target == "team" and (parsed.get("goals") or parsed.get("assists")):
                                    ts = parsed
                            except Exception:
                                continue
                    finally:
                        await page.close()
                    stats_map[slug] = (ps, ts)

            await asyncio.gather(*(one_stat(slug, path) for slug, _, path, _, _, has_st in LEAGUES if has_st))
            await browser.close()
    except Exception as exc:
        print(f"Optional DOM stats skipped: {exc}")
    return stats_map


async def enrich_all(sem, payload, cache):
    todo, seen = [], set()
    for m in payload.get("live", {}).get("matches", []):
        eid = m.get("eid")
        if eid and eid not in seen:
            seen.add(eid)
            todo.append(m)
    for lg in payload.get("leagues", {}).values():
        for m in (lg.get("fixtures") or [])[:4]:
            eid = m.get("eid")
            if eid and eid not in seen:
                seen.add(eid)
                if eid in cache and cache[eid].get("stadium"):
                    m.update(cache[eid])
                else:
                    todo.append(m)
        for m in (lg.get("results") or [])[:6]:
            eid = m.get("eid")
            if eid and eid not in seen:
                seen.add(eid)
                if eid in cache and (cache[eid].get("events") or cache[eid].get("stats")):
                    m.update(cache[eid])
                else:
                    todo.append(m)

    batch = todo[:MAX_DETAILS]

    async def work(m):
        info = await fetch_details(sem, m)
        if info:
            m.update(info)
            if m.get("eid"):
                cache[m["eid"]] = info

    if batch:
        await asyncio.gather(*(work(m) for m in batch))
        print(f"Enriched {len(batch)} matches (stadium, referee, events, stats, lineups, h2h)")

    for lg in payload.get("leagues", {}).values():
        for b in ("fixtures", "results"):
            for m in lg.get(b, []):
                eid = m.get("eid")
                if eid and eid in cache:
                    for k, v in cache[eid].items():
                        m.setdefault(k, v)

    if len(cache) > 900:
        keys = list(cache.keys())[-900:]
        cache = {k: cache[k] for k in keys}
    return cache


async def main():
    t0 = datetime.now(timezone.utc)
    prev_football = load_json(FOOTBALL_URL, "previous_football")
    old_hist = load_json(HISTORY_URL, "history")
    cache = clean_cache(load_json(DETAILS_URL, "match_details"))
    squads_cache = load_json(SQUADS_URL, "squads")
    ar_dict = load_json(AR_DICT_URL, "ar_dict")
    run_dom = should_run_dom_stats(prev_football)
    print(f"Scrape mode: PURE STAGE API + {'DOM STATS' if run_dom else 'CACHED/EVENT STATS'}")

    sem = asyncio.Semaphore(API_CONCURRENCY)
    tasks = [scrape_live(sem), scrape_dates(sem), scrape_competition_stages(sem)]
    if run_dom:
        tasks.append(scrape_dom_player_stats())

    results_all = await asyncio.gather(*tasks)
    live_data = results_all[0]
    date_data = results_all[1]
    stage_data = results_all[2]
    dom_stats_map = results_all[3] if run_dom else {}

    api_logo_map = {}
    for m in live_data.get("matches", []):
        if m.get("home_logo"):
            api_logo_map[norm(m.get("home"))] = m["home_logo"]
        if m.get("away_logo"):
            api_logo_map[norm(m.get("away"))] = m["away_logo"]
    for src in (date_data, stage_data):
        for d_lg in src.values():
            for bucket in ("fixtures", "results"):
                for m in d_lg.get(bucket, []):
                    if m.get("home_logo"):
                        api_logo_map[norm(m.get("home"))] = m["home_logo"]
                    if m.get("away_logo"):
                        api_logo_map[norm(m.get("away"))] = m["away_logo"]

    en_stage_events = []
    needed_teams = set()
    for d_lg in stage_data.values():
        for bucket in ("fixtures", "results"):
            for m in d_lg.get(bucket, []):
                en_stage_events.append(m)
                needed_teams.add(norm(m.get("home")))
                needed_teams.add(norm(m.get("away")))
        st_obj = d_lg.get("standings") or {}
        st_rows = st_obj.get("table") or [r for g in (st_obj.get("groups") or []) for r in (g.get("table") or [])]
        for r in st_rows:
            needed_teams.add(norm(r.get("team")))
    en_live_events = live_data.get("matches", [])
    for m in en_live_events:
        needed_teams.add(norm(m.get("home")))
        needed_teams.add(norm(m.get("away")))

    if should_refresh_ar_dict(ar_dict, needed_teams):
        ar_dict = await scrape_arabic_dictionary(sem, en_stage_events, en_live_events, ar_dict)
    else:
        ar_dict.setdefault("teams", {}).update(CURATED_AR_TEAMS)
        ar_dict.setdefault("rounds", {}).update(CURATED_AR_ROUNDS)

    for m in en_live_events:
        m.pop("home_tid", None)
        m.pop("away_tid", None)
    for src in (date_data, stage_data):
        for d_lg in src.values():
            for bucket in ("fixtures", "results"):
                for m in d_lg.get(bucket, []):
                    m.pop("home_tid", None)
                    m.pop("away_tid", None)

    all_ar_teams = ar_dict.get("teams") or {}
    compact_ar_teams = {k: all_ar_teams[k] for k in needed_teams if k in all_ar_teams}
    for k, v in CURATED_AR_TEAMS.items():
        if k in needed_teams:
            compact_ar_teams[k] = v

    live_eids = {str(m.get("eid")) for m in live_data.get("matches", []) if m.get("eid")}
    payload = {
        "updated_at": t0.isoformat(),
        "standings_updated_at": t0.isoformat(),
        "stats_updated_at": t0.isoformat() if run_dom else (prev_football.get("stats_updated_at") or t0.isoformat()),
        "i18n_ar": {
            "teams": compact_ar_teams,
            "rounds": ar_dict.get("rounds") or CURATED_AR_ROUNDS,
        },
        "live": live_data,
        "leagues": {},
    }
    new_hist = {}

    for slug, name, _, _, fallback_flag, _ in LEAGUES:
        prev_lg = (prev_football.get("leagues") or {}).get(slug, {})
        sd = stage_data.get(slug, {})
        dd = date_data.get(slug, {})

        st = sd.get("standings") or {}
        if not has_standings_rows(st) and has_standings_rows(prev_lg.get("standings")):
            st = prev_lg["standings"]

        raw_fx = [m for m in (dd.get("fixtures", []) + sd.get("fixtures", [])) if str(m.get("eid") or "") not in live_eids]
        fx = merge_matches(raw_fx, [], limit=60)
        fx.sort(key=lambda m: m.get("kickoff_iso") or "9999")

        rs = merge_matches(dd.get("results", []) + sd.get("results", []), old_hist.get(slug, []), limit=150)
        rs.sort(key=lambda m: m.get("kickoff_iso") or "", reverse=True)

        prev_logo = str(prev_lg.get("league_logo") or "")
        if prev_logo.startswith("data:"):
            prev_logo = ""
        final_logo = sd.get("league_logo") or dd.get("league_logo") or prev_logo or (f"{FLAG_LOGO_CDN}{fallback_flag}.jpg" if fallback_flag else "")

        payload["leagues"][slug] = {
            "slug": slug,
            "league": name,
            "league_logo": final_logo,
            "fixtures": fx[:40],
            "results": rs[:60],
            "standings": st,
            "player_stats": {"goals": [], "assists": []},
            "team_stats": {"goals": [], "assists": []},
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        new_hist[slug] = rs[:150]

    cache = await enrich_all(sem, payload, cache)

    for slug, name, *_ in LEAGUES:
        prev_lg = (prev_football.get("leagues") or {}).get(slug, {})
        lg_obj = payload["leagues"][slug]
        lg_obj["standings"] = attach_form_and_splits(lg_obj["standings"], lg_obj["results"], logo_map=api_logo_map)

        p_stats, t_stats = dom_stats_map.get(slug, ({"goals": [], "assists": []}, {"goals": [], "assists": []}))
        fb_p, fb_t = build_fallback_stats(lg_obj["standings"], lg_obj["results"])
        if not p_stats.get("goals") and not p_stats.get("assists"):
            prev_ps = prev_lg.get("player_stats") or {}
            p_stats = prev_ps if (prev_ps.get("goals") or prev_ps.get("assists")) else fb_p
        if not t_stats.get("goals") and not t_stats.get("assists"):
            prev_ts = prev_lg.get("team_stats") or {}
            t_stats = prev_ts if (prev_ts.get("goals") or prev_ts.get("assists")) else fb_t
        lg_obj["player_stats"] = p_stats
        lg_obj["team_stats"] = t_stats

        st_obj = lg_obj["standings"]
        rows_cnt = len(st_obj.get("table", [])) if st_obj.get("type") == "single" else sum(len(g.get("table", [])) for g in st_obj.get("groups", []))
        print(f"{name:22s}: {len(lg_obj['fixtures']):2d} Fix | {len(lg_obj['results']):2d} Res | {rows_cnt:2d} Teams | PS:{len(p_stats.get('goals', [])):2d} TS:{len(t_stats.get('goals', [])):2d} | Logo:{lg_obj['league_logo'][:45]}")

    os.makedirs("public", exist_ok=True)
    with open("public/football.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/history.json", "w", encoding="utf-8") as f:
        json.dump(new_hist, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/match_details.json", "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/squads.json", "w", encoding="utf-8") as f:
        json.dump(squads_cache, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/ar_dict.json", "w", encoding="utf-8") as f:
        json.dump(ar_dict, f, ensure_ascii=False, separators=(",", ":"))

    elapsed = (datetime.now(timezone.utc) - t0).total_seconds()
    print(f"Done in {elapsed:.1f}s -> saved football.json, history.json, match_details.json, squads.json & ar_dict.json")


if __name__ == "__main__":
    asyncio.run(main())
