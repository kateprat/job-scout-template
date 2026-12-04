import datetime as dt
import json
from pathlib import Path

import yaml

from scout import main as scout_main, prefilter, scoring, sources, tailor
from scout.sources import Job

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
CV = yaml.safe_load((FIX / "cv.yaml").read_text())
PROFILE = yaml.safe_load((FIX / "profile.yaml").read_text())
PROFILE["similarity"] = "tfidf"  # no model download in tests

GOOD = ("We are looking for a Data Scientist to build time series forecasting models in Python and SQL, "
        "deploy them with Docker and CI/CD, and work with machine learning, Bayesian statistics and PyTorch. "
        "Hybrid work, office in Zurich. ") * 3


class FakeResp:
    def __init__(self, text): self.text, self.content = text, text.encode()


def test_prefilter():
    assert prefilter.classify(Job("t", "A", "Senior Data Scientist", "Zürich", "u1", "forecasting"), PROFILE)["track"] == "tech"
    assert prefilter.classify(Job("t", "B", "Marine Data Scientist", "Plymouth, UK", "u2", "ocean data machine learning"), PROFILE)["track"] == "ocean"
    assert prefilter.classify(Job("t", "A", "Data Scientist", "Berlin", "u3", "on-site only"), PROFILE) is None
    assert prefilter.classify(Job("t", "A", "Sales Manager Data", "Zürich", "u4", ""), PROFILE) is None


def test_scoring_ranks_sensibly():
    sc = scoring.Scorer(CV, PROFILE)
    good = sc.score(Job("t", "A", "Data Scientist", "Zürich", "u", GOOD), "tech")
    senior = sc.score(Job("t", "A", "Head of Data Science", "Zürich", "u",
                          GOOD + " PhD required. 10+ years of experience. Fluent French essential."), "tech")
    assert good["score"] >= 75 and good["chance"] == "high"
    assert senior["score"] < good["score"] - 30 and "PhD required" in senior["gaps"]
    far = sc.score(Job("t", "B", "Ocean Data Scientist", "Hobart, Australia", "u", GOOD), "ocean")
    assert "visa" in far["gaps"]


def test_page_scanner(monkeypatch):
    html = """<html><body><nav><a href="/jobs">Jobs</a></nav><ul>
      <li><a href="/jobs/123-data-scientist">Data Scientist (80-100%)</a> Zurich</li>
      <li><a href="/jobs/124">Postdoc in Ocean Modelling</a></li>
      <li><a href="/about">About us</a></li><li><a href="/jobs/apply">Apply</a></li></ul></body></html>"""
    monkeypatch.setattr(sources, "_get", lambda url, **kw: FakeResp(html))
    jobs = sources.fetch_page("https://example.org/careers", "Ex", "Zurich")
    assert [j.title for j in jobs] == ["Data Scientist (80-100%)", "Postdoc in Ocean Modelling"]
    assert jobs[0].url == "https://example.org/jobs/123-data-scientist"


def test_rss(monkeypatch):
    rss = """<?xml version="1.0"?><rss version="2.0"><channel><title>Jobs</title>
      <item><title>Marine Data Analyst</title><link>https://x.org/1</link><description>ocean data</description></item>
      </channel></rss>"""
    monkeypatch.setattr(sources, "_get", lambda url, **kw: FakeResp(rss))
    jobs = sources.fetch_rss("https://x.org/feed", "X", "Kiel")
    assert jobs[0].title == "Marine Data Analyst" and jobs[0].location == "Kiel"


def test_tailor_adds_nothing():
    job = Job("t", "Ocean Lab", "Marine Data Scientist", "Plymouth", "u", "ocean data pipelines docker monitoring grafana")
    t, _ = tailor.tailor(job, {"track": "ocean"}, CV, PROFILE)
    assert t["summary"] == CV["summaries"]["ocean"]
    for a, b in zip(t["experience"], CV["experience"]):
        master = {x["text"] for x in b["bullets"]}
        required = {x["text"] for x in b["bullets"] if not x.get("optional")}
        got = {x["text"] for x in a["bullets"]}
        assert required <= got <= master  # nothing new, nothing required dropped
    for a, b in zip(t["skills"], CV["skills"]):
        assert sorted(a["items"]) == sorted(b["items"])
    assert t["experience"][0]["bullets"][0]["id"] in ("cur_pipelines", "cur_docker")


def test_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(scout_main, "load_yaml", lambda p: PROFILE if "profile" in p else CV if "master_cv" in p
                        else yaml.safe_load((ROOT / p).read_text()))
    jobs = [Job("fixture", "Acme", "Data Scientist", "Zürich", "https://x/1", GOOD).to_dict(),
            Job("fixture", "Shop", "Cashier", "Zürich", "https://x/2", "").to_dict()]
    f = tmp_path / "jobs.json"
    f.write_text(json.dumps(jobs))
    scout_main.main(["--jobs-file", str(f), "--dry-run", "--ignore-seen"])
    out = ROOT / "output" / dt.date.today().isoformat()
    res = json.loads((out / "matches.json").read_text())
    assert len(res["matches"]) == 1 and res["matches"][0]["cv_file"].endswith(".pdf")
    assert (out / res["matches"][0]["cv_file"]).stat().st_size > 5000
    assert (out / res["matches"][0]["cv_file"].replace(".pdf", ".docx")).exists()


def test_alert_parser():
    from scout import alerts
    html = """<table><tr><td><a href="https://ch.indeed.com/rc/clk?jk=abc123">Data Scientist (80-100%)</a>
      <br>Swiss Re - Zürich</td></tr>
      <tr><td><a href="https://ch.indeed.com/rc/clk?jk=def456">Marine Data Analyst</a><br>Ocean Org - Remote</td></tr>
      <tr><td><a href="https://ch.indeed.com/jobs?q=data">View all jobs</a></td></tr>
      <tr><td><a href="https://ch.indeed.com/unsubscribe">Unsubscribe</a></td></tr></table>"""
    jobs = alerts.parse_alert(html, *alerts._site("Indeed <alert@indeed.com>"))
    assert [j.title for j in jobs] == ["Data Scientist (80-100%)", "Marine Data Analyst"]
    assert "Zürich" in jobs[0].location or "Zürich" in jobs[0].description
    assert prefilter.classify(jobs[0], PROFILE)["track"] == "tech"


def test_optional_bullet_only_when_relevant():
    plain = Job("t", "A", "Data Analyst", "Zürich", "u", "python sql dashboards " * 10)
    gisjob = Job("t", "B", "GIS Data Analyst", "Zürich", "u", "gis qgis mapping sensor locations python " * 10)
    prof = {**PROFILE, "skill_terms": {**PROFILE["skill_terms"], "gis": 3, "qgis": 2}}
    t1, _ = tailor.tailor(plain, {"track": "tech"}, CV, prof)
    t2, _ = tailor.tailor(gisjob, {"track": "tech"}, CV, prof)
    ids = lambda t: [b["id"] for b in t["experience"][0]["bullets"]]
    assert "cur_gis" not in ids(t1) and "cur_gis" in ids(t2)


def test_keyword_report_and_language():
    job = Job("t", "A", "Data Scientist", "Zürich", "u",
              "Wir suchen eine Person mit Python, SQL und AWS sowie Erfahrung mit Spark für unser Team in Zürich.")
    rep = tailor.keyword_report(job, [tailor.cv_text(CV)], PROFILE)
    assert "python" in rep["covered"] and "aws" in rep["missing"] and "spark" in rep["missing"]
    assert scout_main.posting_language(job) == "de"


def test_real_cvs_render_one_page_and_pass_style(tmp_path):
    from scout import render
    real_profile = yaml.safe_load((ROOT / "config/profile.yaml").read_text())
    for f in ["master_cv.yaml", "master_cv.de.yaml"]:
        p = ROOT / "cv" / f
        if not p.exists():
            continue
        c = yaml.safe_load(p.read_text())
        max_pages = real_profile.get("cv", {}).get("max_pages", 1)
        assert render.render_pdf(c, tmp_path / f"{f}.pdf") <= max_pages
        assert render.render_pdf(c, tmp_path / f"{f}_ats.pdf", "one-column") <= max_pages + 1
        assert scout_main.style_warnings([c], real_profile) == []


def test_photo_rules():
    ch = Job("t", "A", "Data Scientist", "Zürich", "u", "python")
    uk = Job("adzuna:gb", "B", "Marine Data Scientist", "Plymouth, UK", "u", "ocean data")
    anon = Job("t", "C", "Data Scientist", "Basel", "u", "Bitte senden Sie Ihre Unterlagen ohne Foto.")
    assert scout_main.wants_photo(ch, PROFILE)
    assert not scout_main.wants_photo(uk, PROFILE)
    assert not scout_main.wants_photo(anon, PROFILE)


def test_alerts_readonly_and_remembered(monkeypatch, tmp_path):
    from scout import alerts
    html = '<a href="https://ch.indeed.com/rc/clk?jk=1">Data Scientist (80-100%)</a><br>Acme - Zürich'
    raw = (b"From: Indeed <alert@indeed.com>\r\nMessage-ID: <a1@indeed>\r\nContent-Type: text/html\r\n\r\n"
           + html.encode())
    other = b"From: Friend <x@example.com>\r\nMessage-ID: <p1@x>\r\nContent-Type: text/plain\r\n\r\nhi"
    calls = []

    class FakeIMAP:
        def __init__(self, host): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def login(self, u, p): pass
        def select(self, box, readonly=False): calls.append(("select", readonly))
        def search(self, *a): return "OK", [b"1 2"]
        def fetch(self, num, what):
            calls.append(("fetch", num, what))
            return "OK", [(b"", raw if num == b"1" else other)]
        def store(self, *a): calls.append(("store",))  # must never be called

    monkeypatch.setattr(alerts.imaplib, "IMAP4_SSL", FakeIMAP)
    monkeypatch.setattr(alerts, "STATE", tmp_path / "alerts_seen.json")
    monkeypatch.setenv("SMTP_USER", "scout@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "pw")
    jobs = alerts.fetch_alerts()
    assert [j.title for j in jobs] == ["Data Scientist (80-100%)"]
    assert ("select", True) in calls and ("store",) not in calls
    assert not any(c[0] == "fetch" and c[1] == b"2" and "BODY.PEEK[]" in c[2] for c in calls)  # personal mail never opened
    alerts.save_processed()
    assert alerts.fetch_alerts() == []  # remembered: not processed twice


def test_whole_word_keywords():
    prof = {**PROFILE, "exclude_title_keywords": ["intern", "doctoral", "sales"]}
    research = Job("t", "ETH", "Research Scientist in Geotechnical Engineering", "Zurich", "u", "research machine learning")
    sea = Job("t", "NOC", "Data Scientist, North Sea observations", "Southampton, UK", "u", "sea ocean data python")
    m = prefilter.classify(research, prof)
    assert m is None or m["track"] != "ocean"
    assert prefilter.classify(sea, prof)["track"] == "ocean"
    assert prefilter.classify(Job("t", "A", "International Data Scientist", "Zürich", "u", "python"), prof) is not None
    assert prefilter.classify(Job("t", "A", "Data Science Intern", "Zürich", "u", "python"), prof) is None
    assert prefilter.classify(Job("t", "A", "Doctoral Student in Machine Learning", "Zürich", "u", "ml"), prof) is None


def test_posting_age_and_titles():
    from bs4 import BeautifulSoup
    old = Job("page", "jobs.ch", "Advanced Data Engineer", "Zurich", "u", "Last quarter Place of work : Schlieren")
    dated = Job("page", "X", "Data Scientist", "Zurich", "u", "Publication date: 03 July 2026. We are hiring.")
    fresh = Job("remotive", "Y", "Data Scientist", "Remote", "u", "python", posted=dt.date.today().isoformat())
    unknown = Job("page", "Z", "Data Scientist", "Zurich", "u", "python")
    assert sources.posting_age_days(old) > 100
    assert sources.posting_age_days(dated) > 21
    assert sources.posting_age_days(fresh) == 0
    assert sources.posting_age_days(unknown) is None
    a = BeautifulSoup('<a href="/x"><span>Last quarter</span><h2>Advanced Data Engineer</h2>'
                      '<p>Place of work : Schlieren</p><p>Is this job relevant to you?</p></a>', "html.parser").a
    assert sources.clean_title(a) == "Advanced Data Engineer"
    b = BeautifulSoup('<a href="/y">Last quarter (Junior) ML Engineer Place of work : Zurich Workload : 100%</a>',
                      "html.parser").a
    assert sources.clean_title(b) == "(Junior) ML Engineer"


def test_workload_and_seniority():
    from scout.scoring import workload_range
    assert workload_range("Data Analyst (80-100%)") == (80, 100)
    assert workload_range("Pensum 60 – 80 %") == (60, 80)
    assert workload_range("100% position") == (100, 100)
    prof = {**PROFILE, "seniority": "senior", "workload": {"min": 80, "max": 90}, "similarity": "tfidf"}
    sc = scoring.Scorer(CV, prof)
    flex = sc.score(Job("t", "A", "Senior Data Scientist (80-100%)", "Zürich", "u", GOOD), "tech")
    full = sc.score(Job("t", "A", "Senior Data Scientist (100%)", "Zürich", "u", GOOD), "tech")
    junior = sc.score(Job("t", "A", "Junior Data Scientist (80-100%)", "Zürich", "u", GOOD), "tech")
    assert flex["score"] > full["score"] > junior["score"]
    assert "ask about 80–90%" in full["gaps"] and "senior" not in flex["gaps"]


def test_hard_gaps():
    prof = dict(PROFILE, hard_gaps={"(msc|phd)[^.]{0,40}hydrolog": "a hydrology degree"})
    sc = scoring.Scorer(CV, prof)
    plain = sc.score(Job("t", "A", "Data Scientist", "Zürich", "u", GOOD), "tech")
    gap = sc.score(Job("t", "A", "Data Scientist", "Zürich", "u", GOOD + " MSc or PhD in hydrology."), "tech")
    assert gap["score"] <= plain["score"] - 20 and gap["chance"] != "high"
    assert "requires a hydrology degree" in gap["gaps"]


def test_keyword_report_wording_spelling_and_languages():
    cv = dict(CV, languages=["German – native", "English – native"])
    cv["skills"] = CV["skills"] + [{"items": ["Data visualisation"]}]
    prof = dict(PROFILE, skill_terms=dict(PROFILE["skill_terms"], visualiz=1, statistic=1),
                ats_terms=list(PROFILE.get("ats_terms", [])) + ["statistics", "data visualization", "german"])
    job = Job("t", "A", "Data Scientist", "Zürich", "u",
              "We need statistics and data visualization skills. Fluent German required.")
    rep = tailor.keyword_report(job, [tailor.cv_text(cv)], prof)
    words = rep["covered"] + rep["missing"]
    assert "visualiz" not in words and "statistic" not in words
    assert words.count("data visualization") == 1 and "data visualization" in rep["covered"]
    assert "german" in rep["covered"]
