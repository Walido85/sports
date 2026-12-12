import asyncio
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from playwright.async_api import async_playwright
from playwright_stealth import Stealth

sys.stdout.reconfigure(line_buffering=True)

RAW = "https://raw.githubusercontent.com/Walido85/sports/data/"
FOOTBALL_URL = RAW + "football.json"
HISTORY_URL = RAW + "history.json"
DETAILS_URL = RAW + "match_details.json"
SQUADS_URL = RAW + "squads.json"

API_BASE = "https://prod-cdn-public-api.livescore.com/v1/api/app/"
LIVE_API = API_BASE + "live/soccer/0?countryCode=TN&locale=en"
DATE_API = API_BASE + "date/soccer/{ymd}/0?countryCode=TN&locale=en"
LOGO_CDN = "https://lsm-static-prod.livescore.com/medium/"
SITE = "https://www.livescore.com/en/football/"

PAST_DAYS = 2
FUTURE_DAYS = 14
API_CONCURRENCY = 10
DOM_CONCURRENCY = 4
MAX_DETAILS = 35
MAX_SQUADS_PER_RUN = 16
STANDINGS_REFRESH_MINUTES = 30

LEAGUES = [
    ("tunisia-ligue-1", "Tunisia Ligue 1", "tunisia/ligue-i/", True),
    ("premier-league", "Premier League", "england/premier-league/", True),
    ("laliga", "LaLiga", "spain/laliga/", True),
    ("serie-a", "Serie A", "italy/serie-a/", True),
    ("bundesliga", "Bundesliga", "germany/bundesliga/", True),
    ("ligue-1", "Ligue 1", "france/ligue-1/", True),
    ("uefa-champions-league", "UEFA Champions League", "europe/champions-league/", False),
    ("uefa-europa-league", "UEFA Europa League", "europe/europa-league/", False),
    ("caf-champions-league", "CAF Champions League", "africa/caf-champions-league/", False),
]

HEADERS = {
    "Accept": "application/json",
    "Origin": "https://www.livescore.com",
    "Referer": "https://www.livescore.com/",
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

STANDINGS_JS = r"""() => {
  function getStats(tid) {
    const divs = document.querySelectorAll('div[data-id^="' + tid + '_"]');
    let sfx = "";
    for (const d of divs) {
      const id = d.getAttribute('data-id') || "";
      if (id.endsWith('_played')) {
        sfx = id.replace(tid + '_', '').replace('_played', '');
        break;
      }
    }
    if (!sfx) {
      return {
        played: "0", wins: "0", draws: "0", losses: "0",
        goals_for: "0", goals_against: "0", goal_diff: "0", points: "0"
      };
    }
    const g = (k) => {
      const sel = 'div[data-id="' + tid + '_' + sfx + '_' + k + '"]';
      return document.querySelector(sel)?.innerText?.trim() || "0";
    };
    return {
      played: g('played'), wins: g('wins'), draws: g('draws'),
      losses: g('losses'), goals_for: g('goalsFor'),
      goals_against: g('goalsAgainst'), goal_diff: g('goalsDiff'),
      points: g('points')
    };
  }

  function parseRow(row) {
    const tid = (row.getAttribute('data-id') || "").replace('rw-', '');
    const nmCell = row.querySelector('div[data-id="c-nm"]');
    if (!nmCell) return null;
    const posTxt = row.querySelector('div[data-id="c-pos"]')?.innerText || "";
    const pos = (posTxt.trim().match(/\d+/) || [""])[0];
    const anchor = nmCell.querySelector('a') || nmCell.closest('a') || row.querySelector('a[href*="/team/"]') || row.querySelector('a');
    const link = anchor || nmCell;
    const team = (link.innerText || "").split('\n')[0].trim();
    const href = anchor ? (anchor.getAttribute('href') || "") : "";
    const logo = nmCell.querySelector('img')?.getAttribute('src') || nmCell.querySelector('img')?.src || "";
    if (!team) return null;
    return { position: pos, team, team_logo: logo, team_href: href, ...getStats(tid) };
  }

  const subs = document.querySelectorAll('div[data-id^="lt-tb-all-"]');
  if (subs.length > 1) {
    const groups = [];
    for (const sub of subs) {
      const tabId = sub.getAttribute('data-id').replace('lt-tb-all-', '');
      const tabEl =
        document.querySelector('div[data-id="lt-tb-all-' + tabId + '-hdr"]') ||
        document.querySelector('a[id="' + tabId + '__tab"]') ||
        document.querySelector('div[id="tb-it_' + tabId + '"] a');
      const raw = (tabEl?.innerText?.trim() || "").replace(/\s+/g, " ");
      const gname = (raw && !raw.startsWith("#")) ? raw : "";
      const table = [];
      for (const row of sub.querySelectorAll('div[data-id^="rw-"]')) {
        const e = parseRow(row);
        if (e && !table.some(t => t.team === e.team)) table.push(e);
      }
      if (table.length) groups.push({ name: gname, table });
    }
    if (groups.length === 1) return { type: "single", table: groups[0].table };
    if (groups.length > 1) {
      const extraLinks = [];
      for (const a of document.querySelectorAll('a[href*="/team/"]')) {
        const nm = (a.innerText || "").split('\n')[0].trim();
        const hr = a.getAttribute('href') || "";
        if (nm && hr) extraLinks.push({ team: nm, href: hr });
      }
      return { type: "groups", groups, extra_links: extraLinks };
    }
  }

  const table = [];
  for (const row of document.querySelectorAll('div[data-id^="rw-"]')) {
    const e = parseRow(row);
    if (e && !table.some(t => t.team === e.team)) table.push(e);
  }
  const extraLinks = [];
  for (const a of document.querySelectorAll('a[href*="/team/"]')) {
    const nm = (a.innerText || "").split('\n')[0].trim();
    const hr = a.getAttribute('href') || "";
    if (nm && hr) extraLinks.push({ team: nm, href: hr });
  }
  return { type: "single", table, extra_links: extraLinks };
}"""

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
      const logo = r.querySelector('img')?.getAttribute('src') || r.querySelector('img')?.src || '';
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

SQUAD_DOM_JS = r"""() => {
  const res = { coach: null, groups: { goalkeepers: [], defenders: [], midfielders: [], forwards: [] } };
  const text = document.body.innerText || '';
  const lines = text.split('\n').map(s => s.trim()).filter(Boolean);
  let section = '';
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    const low = l.toLowerCase();
    if (low === 'coach' || low === 'manager') { section = 'coach'; continue; }
    if (low === 'goalkeepers' || low === 'goalkeeper') { section = 'goalkeepers'; continue; }
    if (low === 'defenders' || low === 'defender') { section = 'defenders'; continue; }
    if (low === 'midfielders' || low === 'midfielder') { section = 'midfielders'; continue; }
    if (low === 'forwards' || low === 'forward' || low === 'attackers') { section = 'forwards'; continue; }
    if (low === 'discover more' || low === 'standings' || low === 'results' || low === 'fixtures') { section = ''; continue; }

    if (section === 'coach' && !res.coach && l.length > 2 && l.length < 50 && !l.startsWith('#')) {
      const next = lines[i + 1] || '';
      res.coach = { name: l, country: (next.length < 30 && !next.startsWith('#')) ? next : '' };
      section = '';
    } else if (section in res.groups) {
      const next = lines[i + 1] || '';
      const numMatch = next.match(/^#?(\d{1,2})$/);
      if (numMatch && l.length > 1 && l.length < 50 && !/^\d+$/.test(l)) {
        const ctry = (lines[i + 2] && !/^#?\d{1,2}$/.test(lines[i + 2]) && lines[i + 2].length < 30) ? lines[i + 2] : '';
        res.groups[section].push({ name: l, number: numMatch[1], country: ctry });
        i += ctry ? 2 : 1;
      }
    }
  }
  return res;
}"""


def load_json(url, label):
    """Fetch previous JSON state from GitHub Raw with cache-busting to bypass Fastly 5m CDN cache."""
    sep = "&" if "?" in url else "?"
    busted_url = f"{url}{sep}t={int(time.time())}"
    try:
        req = urllib.request.Request(
            busted_url,
            headers={
                "User-Agent": "Twensa/8.4",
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


def should_run_full_dom(prev_football):
    """Run heavy Playwright DOM scraping every STANDINGS_REFRESH_MINUTES or if any league lacks standings."""
    if "--force-full" in sys.argv:
        return True
    if "--fast" in sys.argv:
        return False
    if not isinstance(prev_football, dict) or not prev_football.get("leagues"):
        return True
    for slug, _, _, _ in LEAGUES:
        prev_lg = prev_football.get("leagues", {}).get(slug)
        if not prev_lg or not has_standings_rows(prev_lg.get("standings")):
            return True
    ts_raw = prev_football.get("standings_updated_at") or ""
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
    return s if s.startswith("http") else (LOGO_CDN + s.lstrip("/"))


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
    st_logo = logo_url(st.get("BadgeUrl") or st.get("Img") or "")

    base = {
        "eid": eid,
        "home": home,
        "away": away,
        "home_logo": logo_url(t1.get("Img")),
        "away_logo": logo_url(t2.get("Img")),
        "date": d_lbl,
        "kickoff_iso": iso_s,
        "round": st.get("Snm") or "",
        "timezone": "UTC",
    }

    # Skip cancelled/postponed/abandoned fixtures from polluting played results.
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


async def fetch_details(ctx, m):
    eid = m.get("eid")
    if not eid:
        return {}
    merged = {}
    is_fixture = m.get("status") == "fixture"
    endpoints = ("scoreboard", "info", "lineups", "h2h") if is_fixture else ("scoreboard", "info", "statistics", "incidents", "lineups", "h2h")
    for ep in endpoints:
        try:
            r = await ctx.request.get(f"{API_BASE}{ep}/soccer/{eid}?locale=en", headers=HEADERS, timeout=7000)
            if r.status == 200:
                part = await r.json()
                if isinstance(part, dict):
                    merged.update(part)
        except Exception:
            continue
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
            if not r.get("team_logo") and norm(r["team"]) in logo_map:
                r["team_logo"] = logo_map[norm(r["team"])]
            for k in ("played", "wins", "draws", "losses", "goals_for", "goals_against", "goal_diff", "points"):
                r[k] = str(r[k])
        return rows

    def fill(tbl):
        for r in tbl:
            tk = norm(r.get("team"))
            r["form"] = forms.get(tk, [])
            if not r.get("team_logo") and tk in logo_map:
                r["team_logo"] = logo_map[tk]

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
    tbl = standings.get("table", []) if isinstance(standings, dict) else []
    for r in tbl:
        try:
            gf = int(r.get("goals_for", 0))
        except Exception:
            gf = 0
        team_goals.append({"name": r.get("team", ""), "logo": r.get("team_logo", ""), "val": str(gf), "xg": "", "diff": str(r.get("goal_diff", ""))})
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


async def scrape_live(ctx):
    out = []
    try:
        r = await ctx.request.get(LIVE_API, headers=HEADERS, timeout=15000)
        if r.status == 200:
            data = await r.json()
            for st in (data.get("Stages") or []):
                if is_excluded_stage(st):
                    continue
                tracked_slug = stage_to_slug(st)
                for ev in (st.get("Events") or []):
                    b, it = parse_event(ev, st, tracked_slug=tracked_slug)
                    if b == "live" and it:
                        out.append(it)
    except Exception as e:
        print(f"Live API error: {e}")

    # Prioritize tracked Twensa leagues first so SSR & JSON-LD highlight core competitions.
    out.sort(key=lambda m: (0 if m.get("is_tracked") else 1, m.get("kickoff_iso") or ""))
    out = merge_matches(out, [], limit=100)
    tracked_cnt = sum(1 for m in out if m.get("is_tracked"))
    print(f"live: {len(out)} senior matches ({tracked_cnt} in tracked leagues)")
    return {"matches": out, "count": len(out), "updated_at": datetime.now(timezone.utc).isoformat()}


async def scrape_dates(ctx):
    today = datetime.now(timezone.utc).date()
    days = [(today + timedelta(days=d)).strftime("%Y%m%d") for d in range(-PAST_DAYS, FUTURE_DAYS + 1)]
    by_lg = {slug: {"fixtures": [], "results": [], "league_logo": ""} for slug, _, _, _ in LEAGUES}
    sem = asyncio.Semaphore(API_CONCURRENCY)

    async def one_day(ymd):
        async with sem:
            try:
                r = await ctx.request.get(DATE_API.format(ymd=ymd), headers=HEADERS, timeout=12000)
                return (await r.json()).get("Stages") or [] if r.status == 200 else []
            except Exception:
                return []

    for stages in await asyncio.gather(*(one_day(d) for d in days)):
        for st in stages:
            slug = stage_to_slug(st)
            if not slug:
                continue
            lg_logo = logo_url(st.get("BadgeUrl") or st.get("Img") or "")
            if lg_logo and not by_lg[slug]["league_logo"]:
                by_lg[slug]["league_logo"] = lg_logo
            for ev in (st.get("Events") or []):
                b, it = parse_event(ev, st, tracked_slug=slug)
                if b == "fixture":
                    by_lg[slug]["fixtures"].append(it)
                elif b == "result":
                    by_lg[slug]["results"].append(it)
    return by_lg


async def scrape_league_dom(ctx, sem, slug, name, path, has_stats_tabs):
    async with sem:
        page = await ctx.new_page()
        st, lg_logo = {}, ""
        p_stats, t_stats = {"goals": [], "assists": []}, {"goals": [], "assists": []}
        try:
            await page.goto(SITE + path + "standings/", wait_until="domcontentloaded", timeout=30000)
            try:
                el = await page.query_selector('img[src*="stage"], img[src*="competition"], img.Ok')
                if el:
                    lg_logo = await el.get_attribute("src") or ""
            except Exception:
                pass
            try:
                await page.wait_for_selector('div[data-id^="rw-"]', timeout=10000)
                st = await page.evaluate(STANDINGS_JS)
            except Exception as e:
                print(f"{name} standings warn: {e}")

            if has_stats_tabs:
                for sub_path, target in (("player-stats/", "player"), ("team-stats/", "team")):
                    try:
                        await page.goto(SITE + path + sub_path, wait_until="domcontentloaded", timeout=15000)
                        try:
                            await page.wait_for_function(
                                "() => document.body.innerText.includes('Goals') || document.body.innerText.includes('Assists')",
                                timeout=3500,
                            )
                        except Exception:
                            pass
                        parsed = await page.evaluate(STATS_DOM_JS)
                        if target == "player" and (parsed.get("goals") or parsed.get("assists")):
                            p_stats = parsed
                        elif target == "team" and (parsed.get("goals") or parsed.get("assists")):
                            t_stats = parsed
                    except Exception:
                        continue
        except Exception as e:
            print(f"{name} DOM err: {e}")
        finally:
            await page.close()
        return slug, st, lg_logo, p_stats, t_stats


async def scrape_squads_batch(ctx, team_links, squads_cache):
    pending = [
        (tkey, info)
        for tkey, info in team_links.items()
        if info.get("href") and not (tkey in squads_cache and squads_cache[tkey].get("groups"))
    ][:MAX_SQUADS_PER_RUN]

    if not pending:
        return squads_cache

    sem = asyncio.Semaphore(DOM_CONCURRENCY)
    fetched = 0

    async def fetch_one_squad(tkey, info):
        nonlocal fetched
        async with sem:
            page = await ctx.new_page()
            try:
                href = info["href"]
                url = href if href.startswith("http") else ("https://www.livescore.com" + href)
                if not url.endswith("/"):
                    url += "/"
                await page.goto(url + "squad/", wait_until="domcontentloaded", timeout=15000)
                try:
                    await page.wait_for_function(
                        "() => document.body.innerText.includes('Goalkeepers') || document.body.innerText.includes('Coach')",
                        timeout=3500,
                    )
                except Exception:
                    pass
                sq = await page.evaluate(SQUAD_DOM_JS)
                has_players = any(sq.get("groups", {}).get(k) for k in ("goalkeepers", "defenders", "midfielders", "forwards"))
                if has_players or sq.get("coach"):
                    sq["team"] = info["team"]
                    sq["logo"] = info.get("logo", "")
                    sq["updated_at"] = datetime.now(timezone.utc).isoformat()
                    squads_cache[tkey] = sq
                    fetched += 1
            except Exception:
                pass
            finally:
                await page.close()

    await asyncio.gather(*(fetch_one_squad(tk, inf) for tk, inf in pending))
    if fetched:
        print(f"Scraped {fetched} new team squads (total cached: {len(squads_cache)})")
    return squads_cache


async def enrich_all(ctx, payload, cache):
    todo, seen = [], set()
    # Prioritize tracked live matches + top upcoming fixtures so SportsEvent JSON-LD always has real stadium & kickoff_iso.
    for m in payload.get("live", {}).get("matches", []):
        eid = m.get("eid")
        if eid and eid not in seen:
            seen.add(eid)
            todo.append(m)
    for lg in payload.get("leagues", {}).values():
        for m in (lg.get("fixtures") or [])[:6]:
            eid = m.get("eid")
            if eid and eid not in seen:
                seen.add(eid)
                if eid in cache and cache[eid].get("stadium") and cache[eid].get("h2h"):
                    m.update(cache[eid])
                else:
                    todo.append(m)
        for m in (lg.get("results") or [])[:3]:
            eid = m.get("eid")
            if eid and eid not in seen:
                seen.add(eid)
                if eid in cache and cache[eid].get("stats"):
                    m.update(cache[eid])
                else:
                    todo.append(m)

    batch = todo[:MAX_DETAILS]
    sem = asyncio.Semaphore(API_CONCURRENCY)

    async def work(m):
        async with sem:
            info = await fetch_details(ctx, m)
            if info:
                m.update(info)
                if m.get("eid"):
                    cache[m["eid"]] = info

    if batch:
        await asyncio.gather(*(work(m) for m in batch))
        print(f"Enriched {len(batch)} matches (info, lineups, stats, events, h2h)")

    for lg in payload.get("leagues", {}).values():
        for b in ("fixtures", "results"):
            for m in lg.get(b, []):
                eid = m.get("eid")
                if eid and eid in cache:
                    for k, v in cache[eid].items():
                        m.setdefault(k, v)

    if len(cache) > 600:
        keys = list(cache.keys())[-600:]
        cache = {k: cache[k] for k in keys}
    return cache


async def main():
    t0 = datetime.now(timezone.utc)
    prev_football = load_json(FOOTBALL_URL, "previous_football")
    old_hist = load_json(HISTORY_URL, "history")
    cache = clean_cache(load_json(DETAILS_URL, "match_details"))
    squads_cache = load_json(SQUADS_URL, "squads")
    run_full_dom = should_run_full_dom(prev_football)
    print(f"Scrape mode: {'FULL (API + Standings/Stats/Squads)' if run_full_dom else 'FAST (API + Cached Standings)'}")

    new_hist = {}
    team_links = {}
    payload = {
        "updated_at": t0.isoformat(),
        "standings_updated_at": t0.isoformat() if run_full_dom else (prev_football.get("standings_updated_at") or t0.isoformat()),
        "live": {},
        "leagues": {},
    }

    async with Stealth().use_async(async_playwright()) as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = await browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
            timezone_id="UTC",
            locale="en-GB",
        )
        await ctx.route("**/*", route_blocker)

        live_task = scrape_live(ctx)
        dates_task = scrape_dates(ctx)

        if run_full_dom:
            dom_sem = asyncio.Semaphore(DOM_CONCURRENCY)
            dom_tasks = [scrape_league_dom(ctx, dom_sem, slug, name, path, has_st) for slug, name, path, has_st in LEAGUES]
            all_res = await asyncio.gather(live_task, dates_task, *dom_tasks)
            payload["live"] = all_res[0]
            date_data = all_res[1]
            dom_map = {r[0]: r[1:] for r in all_res[2:]}
        else:
            payload["live"], date_data = await asyncio.gather(live_task, dates_task)
            dom_map = {}

        # Build API logo map to backfill any missing Playwright standings logos (since images are blocked in DOM mode).
        api_logo_map = {}
        for m in payload["live"].get("matches", []):
            if m.get("home_logo"):
                api_logo_map[norm(m.get("home"))] = m["home_logo"]
            if m.get("away_logo"):
                api_logo_map[norm(m.get("away"))] = m["away_logo"]
        for d_lg in date_data.values():
            for bucket in ("fixtures", "results"):
                for m in d_lg.get(bucket, []):
                    if m.get("home_logo"):
                        api_logo_map[norm(m.get("home"))] = m["home_logo"]
                    if m.get("away_logo"):
                        api_logo_map[norm(m.get("away"))] = m["away_logo"]

        live_eids = {str(m.get("eid")) for m in payload["live"].get("matches", []) if m.get("eid")}

        for slug, name, path, _ in LEAGUES:
            prev_lg = (prev_football.get("leagues") or {}).get(slug, {})
            if run_full_dom and slug in dom_map:
                st, dom_logo, p_stats, t_stats = dom_map[slug]
            else:
                st = prev_lg.get("standings") or {}
                dom_logo = prev_lg.get("league_logo") or ""
                p_stats = prev_lg.get("player_stats") or {"goals": [], "assists": []}
                t_stats = prev_lg.get("team_stats") or {"goals": [], "assists": []}

            # Never overwrite valid cached standings/stats with empty dicts on a transient Playwright timeout.
            if not has_standings_rows(st) and has_standings_rows(prev_lg.get("standings")):
                st = prev_lg["standings"]
                print(f"{name}: preserved cached standings fallback")

            raw_fx = [m for m in date_data[slug]["fixtures"] if str(m.get("eid") or "") not in live_eids]
            fx = merge_matches(raw_fx, [], limit=60)
            fx.sort(key=lambda m: m.get("kickoff_iso") or "9999")
            rs = merge_matches(date_data[slug]["results"], old_hist.get(slug, []), limit=150)
            rs.sort(key=lambda m: m.get("kickoff_iso") or "", reverse=True)
            st = attach_form_and_splits(st, rs, logo_map=api_logo_map)

            extra_map = {norm(x["team"]): x["href"] for x in (st.pop("extra_links", None) or []) if x.get("team") and x.get("href")}
            rows_all = st.get("table", []) if st.get("type") == "single" else [r for g in st.get("groups", []) for r in g.get("table", [])]
            for r in rows_all:
                t_clean = r.get("team") or ""
                hr = r.pop("team_href", None) or extra_map.get(norm(t_clean), "")
                if t_clean and hr:
                    team_links[norm(t_clean)] = {"team": t_clean, "logo": r.get("team_logo", ""), "href": hr}

            fb_p, fb_t = build_fallback_stats(st, rs)
            if not p_stats.get("goals") and not p_stats.get("assists"):
                prev_ps = prev_lg.get("player_stats") or {}
                p_stats = prev_ps if (prev_ps.get("goals") or prev_ps.get("assists")) else fb_p
            if not t_stats.get("goals") and not t_stats.get("assists"):
                prev_ts = prev_lg.get("team_stats") or {}
                t_stats = prev_ts if (prev_ts.get("goals") or prev_ts.get("assists")) else fb_t

            final_logo = dom_logo or date_data[slug]["league_logo"] or prev_lg.get("league_logo", "")
            print(f"{name}: {len(fx)} Fix | {len(rs)} Res | {len(rows_all)} Teams | PS:{len(p_stats.get('goals', []))} TS:{len(t_stats.get('goals', []))}")
            payload["leagues"][slug] = {
                "slug": slug,
                "league": name,
                "league_logo": final_logo,
                "fixtures": fx[:40],
                "results": rs[:60],
                "standings": st,
                "player_stats": p_stats,
                "team_stats": t_stats,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            new_hist[slug] = rs

        cache = await enrich_all(ctx, payload, cache)
        if run_full_dom and team_links:
            print(f"Collected {len(team_links)} club squad links")
            squads_cache = await scrape_squads_batch(ctx, team_links, squads_cache)
        await browser.close()

    os.makedirs("public", exist_ok=True)
    with open("public/football.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/history.json", "w", encoding="utf-8") as f:
        json.dump(new_hist, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/match_details.json", "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    with open("public/squads.json", "w", encoding="utf-8") as f:
        json.dump(squads_cache, f, ensure_ascii=False, separators=(",", ":"))

    elapsed = (datetime.now(timezone.utc) - t0).total_seconds()
    print(f"Done in {elapsed:.1f}s -> saved football.json, history.json, match_details.json & squads.json")


if __name__ == "__main__":
    asyncio.run(main())
