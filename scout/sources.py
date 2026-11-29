"""Fetchers for job boards and company career portals. Each returns a list of Job."""
from __future__ import annotations

import hashlib
import html
import logging
import os
import re
import time
from dataclasses import dataclass, field, asdict
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)
UA = {"User-Agent": "Mozilla/5.0 (job-scout; personal job search)"}
TIMEOUT = 25


@dataclass
class Job:
    source: str
    company: str
    title: str
    location: str
    url: str
    description: str = ""
    posted: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def uid(self) -> str:
        key = (self.url.split("?")[0] if self.url else f"{self.company}|{self.title}|{self.location}")
        return hashlib.sha1(key.lower().encode()).hexdigest()[:16]

    def to_dict(self):
        d = asdict(self)
        d["uid"] = self.uid
        return d


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTHS.update({"mär": 3, "mai": 5, "okt": 10, "dez": 12, "juni": 6, "juli": 7})
OLD_PHRASES = re.compile(r"last quarter|letztes quartal|dernier trimestre|ultimo trimestre|last month|letzter monat|"
                         r"\b([2-9]|1[0-2])\+? ?months? ago|vor ([2-9]|1[0-2]) monaten|\b[3-9]\d\+? days? ago|"
                         r"vor [3-9]\d tagen|30\+ days? ago|\b\d+ years? ago", re.I)
DATE_LABEL = re.compile(r"(published|publication date|posted|date posted|veröffentlicht|publiziert|online seit|"
                        r"publié|date de publication)\W{0,3}\s*(.{4,25})", re.I)


def _parse_date(text: str):
    import datetime as dt
    t = text.strip().lower()
    for rx, order in ((r"(\d{4})-(\d{1,2})-(\d{1,2})", "ymd"), (r"(\d{1,2})[./](\d{1,2})[./](\d{4})", "dmy")):
        m = re.search(rx, t)
        if m:
            a, b, c = map(int, m.groups())
            y, mo, d = (a, b, c) if order == "ymd" else (c, b, a)
            try:
                return dt.date(y, mo, d)
            except ValueError:
                return None
    m = re.search(r"(\d{1,2})\.?\s+([a-zä]{3,9})\.?\s+(\d{4})", t) or re.search(r"([a-zä]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", t)
    if m:
        g = m.groups()
        day, mon, year = (g[0], g[1], g[2]) if g[0].isdigit() else (g[1], g[0], g[2])
        mo = MONTHS.get(mon[:4]) or MONTHS.get(mon[:3])
        if mo:
            try:
                return dt.date(int(year), mo, int(day))
            except ValueError:
                return None
    return None


def posting_age_days(job) -> int | None:
    """Best guess of how old a posting is, from its date field or phrases like 'Last quarter'. None = unknown."""
    import datetime as dt
    today = dt.date.today()
    if job.posted:
        d = _parse_date(job.posted[:10]) or _parse_date(job.posted)
        if d:
            return (today - d).days
    text = f"{job.title} {job.description[:3000]}"
    if OLD_PHRASES.search(text):
        return 999
    m = DATE_LABEL.search(text)
    if m:
        d = _parse_date(m.group(2))
        if d:
            return (today - d).days
    return None


JUNK = re.compile(r"\b(last quarter|last month|yesterday|today|new|neu|is this job relevant to you\?|"
                  r"place of work\s*:.*|workload\s*:.*|arbeitsort\s*:.*|pensum\s*:.*)", re.I)


def clean_title(a_tag) -> str:
    """Job boards wrap whole cards in the link; prefer the heading inside it and drop card noise."""
    for sel in ("h1", "h2", "h3", "h4", "[class*=title]", "[class*=Title]", "strong"):
        el = a_tag.select_one(sel)
        if el:
            t = re.sub(r"\s+", " ", el.get_text(" ")).strip()
            if 4 <= len(t) <= 140:
                return t
    t = re.sub(r"\s+", " ", a_tag.get_text(" ")).strip()
    return re.sub(r"\s{2,}", " ", JUNK.sub(" ", t)).strip(" -·|")


def strip_html(s: str) -> str:
    if not s:
        return ""
    text = BeautifulSoup(html.unescape(s), "html.parser").get_text(" ")
    return re.sub(r"\s+", " ", text).strip()


def _get(url, **kw):
    r = requests.get(url, headers=UA, timeout=TIMEOUT, **kw)
    r.raise_for_status()
    return r


# ---------- aggregators ----------

def fetch_adzuna(country: str, query: str, max_days_old: int) -> list[Job]:
    app_id = (os.environ.get("ADZUNA_APP_ID") or "").strip()
    app_key = (os.environ.get("ADZUNA_APP_KEY") or "").strip()
    if not (app_id and app_key):
        raise RuntimeError("ADZUNA_APP_ID / ADZUNA_APP_KEY not set")
    url = f"https://api.adzuna.com/v1/api/jobs/{country}/search/1"
    params = {"app_id": app_id, "app_key": app_key, "what": query, "results_per_page": 50,
              "max_days_old": max_days_old, "content-type": "application/json"}
    data = _get(url, params=params).json()
    time.sleep(2.6)  # Adzuna free plan: max 25 requests per minute
    return [Job(source=f"adzuna:{country}", company=(r.get("company") or {}).get("display_name", ""),
                title=r.get("title", ""), location=(r.get("location") or {}).get("display_name", ""),
                url=r.get("redirect_url", ""), description=strip_html(r.get("description", "")),
                posted=r.get("created", ""))
            for r in data.get("results", [])]


def fetch_remotive(search: str) -> list[Job]:
    data = _get("https://remotive.com/api/remote-jobs", params={"search": search, "limit": 100}).json()
    return [Job(source="remotive", company=r.get("company_name", ""), title=r.get("title", ""),
                location="Remote — " + (r.get("candidate_required_location") or "anywhere"),
                url=r.get("url", ""), description=strip_html(r.get("description", "")),
                posted=r.get("publication_date", ""))
            for r in data.get("jobs", [])]


# ---------- company ATS portals ----------

def fetch_greenhouse(slug: str, company: str) -> list[Job]:
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"}).json()
    return [Job(source="greenhouse", company=company, title=j.get("title", ""),
                location=(j.get("location") or {}).get("name", ""), url=j.get("absolute_url", ""),
                description=strip_html(j.get("content", "")), posted=j.get("updated_at", ""))
            for j in data.get("jobs", [])]


def fetch_lever(slug: str, company: str) -> list[Job]:
    data = _get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}).json()
    out = []
    for j in data:
        cats = j.get("categories") or {}
        loc = cats.get("location", "")
        if j.get("workplaceType"):
            loc = f"{loc} ({j['workplaceType']})"
        out.append(Job(source="lever", company=company, title=j.get("text", ""), location=loc,
                       url=j.get("hostedUrl", ""), description=j.get("descriptionPlain", "")
                       + " " + " ".join(strip_html(l.get("content", "")) for l in j.get("lists", []))))
    return out


def fetch_ashby(slug: str, company: str) -> list[Job]:
    data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}").json()
    return [Job(source="ashby", company=company, title=j.get("title", ""),
                location=(j.get("location") or "") + (" (remote)" if j.get("isRemote") else ""),
                url=j.get("jobUrl", ""), description=j.get("descriptionPlain", ""),
                posted=j.get("publishedAt", ""))
            for j in data.get("jobs", [])]


def fetch_smartrecruiters(slug: str, company: str) -> list[Job]:
    data = _get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings", params={"limit": 100}).json()
    out = []
    for j in data.get("content", []):
        loc = j.get("location") or {}
        out.append(Job(source="smartrecruiters", company=company, title=j.get("name", ""),
                       location=", ".join(x for x in [loc.get("city"), loc.get("country")] if x)
                       + (" (remote)" if loc.get("remote") else ""),
                       url=f"https://jobs.smartrecruiters.com/{slug}/{j.get('id')}",
                       posted=j.get("releasedDate", "")))
    return out


def fetch_workday(url: str, company: str, queries: list[str] | None = None) -> list[Job]:
    m = re.match(r"https://([^/]+)/(?:[a-z]{2}-[A-Z]{2}/)?([^/?#]+)", url)
    if not m:
        raise ValueError(f"unrecognised Workday URL: {url}")
    host, site = m.groups()
    tenant = host.split(".")[0]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    out, seen = [], set()
    for q in queries or ["data"]:
        r = requests.post(api, json={"limit": 20, "offset": 0, "searchText": q, "appliedFacets": {}},
                          headers={**UA, "Content-Type": "application/json"}, timeout=TIMEOUT)
        r.raise_for_status()
        for j in r.json().get("jobPostings", []):
            path = j.get("externalPath", "")
            if path in seen:
                continue
            seen.add(path)
            out.append(Job(source="workday", company=company, title=j.get("title", ""),
                           location=j.get("locationsText", ""), url=f"https://{host}/{site}{path}",
                           posted=j.get("postedOn", ""), extra={"wd_api": f"https://{host}/wday/cxs/{tenant}/{site}{path}"}))
    return out


JOBWORDS = re.compile(
    r"scientist|engineer|analyst|developer|researcher|postdoc|post-doc|phd|doctoral|specialist|manager|"
    r"officer|technician|consultant|architect|modell|statistic|data|machine learning|\bai\b|"
    r"position|vacanc|m/w/d|w/m/d|f/m/d|m/f/d|\(\d{2,3}\s*[-–]?\s*\d{0,3}\s*%\)|\d{2,3}\s*%|"
    r"wissenschaftler|ingenieur|mitarbeiter|stelle|doktorand|chercheur|ingénieur|stagiaire", re.I)
NAVWORDS = re.compile(r"^(apply|login|log in|sign in|register|about|contact|home|news|events|search|"
                      r"privacy|imprint|impressum|cookie|newsletter|faq|more|read more|mehr|back|next|"
                      r"previous|all jobs|alle stellen|job alert|jobs?|careers?|karriere|vacancies)$", re.I)
JOBHREF = re.compile(r"job|career|karriere|position|vacanc|stelle|offre|emploi|recruit|opening|posting|apply", re.I)


def render_with_browser(url: str) -> str:
    """Open the page in headless Chromium (Playwright) so JavaScript-loaded job lists appear."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(user_agent=UA["User-Agent"])
        page.goto(url, wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(2500)
        html_text = page.content()
        browser.close()
    return html_text


def fetch_page(url: str, company: str, location: str = "", link_pattern: str | None = None,
               render: str = "auto") -> list[Job]:
    """Treat a careers/search page like a feed: every link that looks like a job posting is an item.

    render: "auto" (plain fetch; if no postings are found, retry in a headless browser),
            "always" (browser only) or "never" (plain fetch only).
    """
    if render == "always":
        jobs = _links_to_jobs(render_with_browser(url), url, company, location, link_pattern)
        for j in jobs:
            j.extra["rendered"] = True
        return jobs
    jobs = _links_to_jobs(_get(url).text, url, company, location, link_pattern)
    if not jobs and render == "auto":
        try:
            jobs = _links_to_jobs(render_with_browser(url), url, company, location, link_pattern)
            for j in jobs:
                j.extra["rendered"] = True
        except ImportError:
            log.info("%s: 0 postings and no browser installed", company)
    return jobs


def _links_to_jobs(page_html: str, url: str, company: str, location: str, link_pattern: str | None) -> list[Job]:
    soup = BeautifulSoup(page_html, "html.parser")
    for t in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        t.decompose()
    pat = re.compile(link_pattern, re.I) if link_pattern else None
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        title = clean_title(a)
        href = urljoin(url, a["href"])
        if href in seen or not (6 <= len(title) <= 140) or NAVWORDS.match(title) or href.startswith(("mailto:", "tel:")):
            continue
        if pat:
            if not pat.search(href):
                continue
        elif not (JOBWORDS.search(title) and (JOBHREF.search(href) or JOBHREF.search(url))):
            continue
        seen.add(href)
        # nearby text often holds the location / short description
        ctx = a.find_parent(["li", "tr", "article", "div"])
        ctx_text = re.sub(r"\s+", " ", (ctx or a).get_text(" ")).strip()[:500]
        out.append(Job(source="page", company=company, title=title, location=location,
                       url=href, description=ctx_text if ctx_text != title else ""))
    return out


def fetch_rss(url: str, company: str, location: str = "") -> list[Job]:
    import feedparser
    feed = feedparser.parse(_get(url).content)
    if feed.bozo and not feed.entries:
        raise ValueError(f"not a valid feed: {feed.bozo_exception}")
    return [Job(source="rss", company=company, title=e.get("title", ""), location=location,
                url=e.get("link", ""), description=strip_html(e.get("summary", "")),
                posted=e.get("published", ""))
            for e in feed.entries]


def enrich(job: Job, max_chars: int = 7000) -> None:
    """Fill in a missing/short description by opening the posting itself (best effort)."""
    if len(job.description) >= 600:
        return
    try:
        if job.extra.get("wd_api"):
            info = _get(job.extra["wd_api"]).json().get("jobPostingInfo", {})
            job.description = strip_html(info.get("jobDescription", ""))[:max_chars]
            return
        soup = BeautifulSoup(_get(job.url).text, "html.parser")
        for t in soup(["script", "style", "noscript", "nav", "header", "footer"]):
            t.decompose()
        text = re.sub(r"\s+", " ", soup.get_text(" ")).strip()
        if len(text) > len(job.description):
            job.description = text[:max_chars]
    except Exception as e:  # noqa: BLE001
        log.debug("enrich failed for %s: %s", job.url, e)


# ---------- orchestration ----------

def collect(sources_cfg: dict, max_days_old: int) -> tuple[list[Job], list[dict]]:
    """Run every configured source. Returns (jobs, health) where health lists per-source results."""
    jobs, health = [], []

    def run(name, fn, *a):
        t0 = time.time()
        try:
            got = fn(*a)
            jobs.extend(got)
            rendered = any(j.extra.get("rendered") for j in got)
            health.append({"source": name, "ok": True, "count": len(got), "secs": round(time.time() - t0, 1),
                           "rendered": rendered})
            log.info("source %-55s %4d postings%s", name, len(got), " (via browser)" if rendered else "")
        except Exception as e:  # noqa: BLE001
            log.warning("source %s failed: %s", name, e)
            health.append({"source": name, "ok": False, "count": 0, "error": str(e)[:200]})

    for block in sources_cfg.get("adzuna", []):
        for q in block["queries"]:
            run(f"adzuna {block['country']}: {q}", fetch_adzuna, block["country"], q, max_days_old)
    for block in sources_cfg.get("remotive", []):
        run(f"remotive: {block['search']}", fetch_remotive, block["search"])
    for c in sources_cfg.get("companies", []):
        t, name = c["type"], c.get("company", c.get("slug", c.get("url")))
        if t == "greenhouse":
            run(f"{name} (greenhouse)", fetch_greenhouse, c["slug"], name)
        elif t == "lever":
            run(f"{name} (lever)", fetch_lever, c["slug"], name)
        elif t == "ashby":
            run(f"{name} (ashby)", fetch_ashby, c["slug"], name)
        elif t == "smartrecruiters":
            run(f"{name} (smartrecruiters)", fetch_smartrecruiters, c["slug"], name)
        elif t == "workday":
            run(f"{name} (workday)", fetch_workday, c["url"], name, c.get("queries"))
        elif t == "page":
            run(f"{name} (page)", fetch_page, c["url"], name, c.get("location", ""), c.get("link_pattern"),
                c.get("render", "auto"))
        elif t == "rss":
            run(f"{name} (rss)", fetch_rss, c["url"], name, c.get("location", ""))
        else:
            health.append({"source": name, "ok": False, "count": 0, "error": f"unknown type {t}"})

    if sources_cfg.get("alert_emails"):
        from .alerts import fetch_alerts
        run("job-alert emails (Indeed, Glassdoor, ...)", fetch_alerts)

    # de-duplicate across sources (same posting via aggregator + portal)
    uniq, keys = [], set()
    for j in jobs:
        k2 = re.sub(r"\W+", "", f"{j.company}{j.title}".lower())
        if j.uid in keys or k2 in keys:
            continue
        keys.update({j.uid, k2})
        uniq.append(j)
    return uniq, health
