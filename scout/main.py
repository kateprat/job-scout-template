"""Job Scout — collect postings, filter, score against your CV, tailor CVs, email a digest.

    python -m scout.main                 # full run (what GitHub Actions does)
    python -m scout.main --dry-run       # no email; writes output/digest.html instead
    python -m scout.main --jobs-file f.json --dry-run   # skip fetching, use saved postings
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
from pathlib import Path

import re

import yaml

from . import docx_cv, mailer, prefilter, render, scoring, sources, tailor

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
SEEN = ROOT / "data" / "seen.json"
log = logging.getLogger("scout")

def load_yaml(p: str) -> dict:
    return yaml.safe_load((ROOT / p).read_text(encoding="utf-8"))


DE_WORDS = re.compile(r"\b(und|der|die|das|wir|sie|mit|für|eine?|ist|sind|auf|von|zu|bei|ihre?|unser)\b", re.I)
EN_WORDS = re.compile(r"\b(and|the|we|you|with|for|an?|is|are|on|of|to|at|your|our)\b", re.I)


def posting_language(job) -> str:
    text = f"{job.title} {job.description}"[:4000]
    return "de" if len(DE_WORDS.findall(text)) > len(EN_WORDS.findall(text)) else "en"


NO_PHOTO_ASKED = re.compile(r"without (a )?photo|no photo|ohne (bewerbungs)?foto|kein(e|en)? (bewerbungs)?foto|"
                            r"anonymi[sz]ed application|anonymisierte bewerbung|sans photo", re.I)


def wants_photo(job, profile: dict) -> bool:
    """Photo unless the ad asks for none or the job is in a country where photos aren't customary."""
    if NO_PHOTO_ASKED.search(job.description or ""):
        return False
    pat = profile.get("cv", {}).get("no_photo_locations")
    return not (pat and re.search(pat, f"{job.location} {job.source}", re.I))


def style_warnings(cvs: list[dict], profile: dict) -> list[str]:
    """Phrases you decided not to use (config/profile.yaml → style.avoid_phrases) found in a master CV."""
    out = []
    for c in cvs:
        text = tailor.cv_text(c).lower()
        for ph in profile.get("style", {}).get("avoid_phrases", []):
            if re.search(r"(?<![a-z])" + re.escape(ph.lower()) + r"(?![a-z])", text):
                out.append(f"'{ph}' appears in master_cv ({c.get('language', 'en')})")
    return out


def load_seen() -> dict:
    return json.loads(SEEN.read_text()) if SEEN.exists() else {}


def save_seen(seen: dict, keep_days: int = 150) -> None:
    cutoff = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
    seen = {k: v for k, v in seen.items() if v.get("date", "9999") >= cutoff}
    SEEN.parent.mkdir(exist_ok=True)
    SEEN.write_text(json.dumps(seen, indent=0, sort_keys=True))


def run(args) -> None:
    profile, cv, srcs = load_yaml("config/profile.yaml"), load_yaml("cv/master_cv.yaml"), load_yaml("config/sources.yaml")
    cvs = {cv.get("language", "en"): cv}
    if (ROOT / "cv" / "master_cv.de.yaml").exists():
        cvs["de"] = load_yaml("cv/master_cv.de.yaml")
    if cv.get("example"):
        log.warning("cv/master_cv.yaml is still the example person — set up your CV first (see README). Skipping run.")
        return
    cv_cfg = profile.get("cv", {})
    layout = cv_cfg.get("layout", "two-column")
    for c in cvs.values():  # e.g. density: roomy (more air for two-page CVs)
        if cv_cfg.get("density"):
            c.setdefault("density", cv_cfg["density"])
    tpl = cv_cfg.get("template", "template.html.j2")
    mcfg = profile["matching"]
    if args.max_tailor is not None:
        mcfg["max_tailor_per_run"] = args.max_tailor
    today = dt.date.today().isoformat()

    # first run (or after "Forget already-sent jobs"): look further back
    seen = {} if args.ignore_seen else load_seen()
    if not seen and not args.ignore_seen:
        mcfg["max_days_old"] = mcfg.get("max_days_old_first_run", mcfg["max_days_old"])
        log.info("first run / reset: looking back %d days", mcfg["max_days_old"])

    # 1. collect
    if args.jobs_file:
        jobs = [sources.Job(**{k: v for k, v in d.items() if k != "uid"}) for d in json.loads(Path(args.jobs_file).read_text())]
        health = [{"source": "jobs-file", "ok": True, "count": len(jobs)}]
    else:
        jobs, health = sources.collect(srcs, mcfg["max_days_old"])
    log.info("collected %d unique postings", len(jobs))

    # 2. new only + keyword prefilter
    new = [j for j in jobs if j.uid not in seen]
    candidates = []
    for j in new:
        meta = prefilter.classify(j, profile)
        if meta:
            candidates.append((j, meta))
        else:
            seen[j.uid] = {"date": today, "t": j.title[:60], "s": None}
    candidates.sort(key=lambda x: -x[1]["kw_score"])
    candidates = candidates[: mcfg["max_screen_per_run"]]
    for j, _ in candidates:
        sources.enrich(j)
    fresh = []
    for j, meta in candidates:
        age = sources.posting_age_days(j)
        if age is not None and age > mcfg["max_days_old"]:
            seen[j.uid] = {"date": today, "t": j.title[:60], "s": None, "old": age}
            continue
        fresh.append((j, meta))
    log.info("dropped %d postings older than %d days", len(candidates) - len(fresh), mcfg["max_days_old"])
    candidates = fresh
    log.info("%d new, %d pass prefilter", len(new), len(candidates))

    # 3. rule-based scoring
    scorer = scoring.Scorer(cv, profile)
    scores = {j.uid: scorer.score(j, meta["track"]) for j, meta in candidates}
    matches = []
    for j, meta in candidates:
        s = scores[j.uid]
        seen[j.uid] = {"date": today, "t": j.title[:60], "s": s.get("score")}
        if s["location_ok"] and s["score"] >= mcfg["min_score"]:
            matches.append({**j.to_dict(), **s, "_job": j})
    matches.sort(key=lambda m: -m["score"])

    # 4. tailored CVs (language of the posting, kept to one page)
    run_dir = OUT / today
    attachments = []
    all_cv_text = [tailor.cv_text(c) for c in cvs.values()]
    for m in matches:
        m["keywords"] = tailor.keyword_report(m["_job"], all_cv_text, profile)
    to_tailor = [] if cv.get("draft") else [m for m in matches if m["score"] >= mcfg["tailor_min_score"]]
    for m in to_tailor[: mcfg["max_tailor_per_run"]]:
        try:
            lang = posting_language(m["_job"])
            base = cvs.get(lang, cv)
            stem = f"CV_{render.safe_name(base['name'], 30)}_{render.safe_name(m['company'], 25)}_{render.safe_name(m['title'], 35)}"
            for drop in range(0, 8):
                tcv, emphasis = tailor.tailor(m["_job"], m, base, profile, drop_optional=drop)
                photo = wants_photo(m["_job"], profile)
                pages = render.render_pdf(tcv, run_dir / f"{stem}.pdf", layout, photo, tpl)
                if pages <= cv_cfg.get("max_pages", 1) or "reserve items shown" not in emphasis:
                    break
            attachments.append(run_dir / f"{stem}.pdf")
            if cv_cfg.get("attach_docx", True):
                attachments.append(docx_cv.render_docx(tcv, run_dir / f"{stem}.docx", photo))
            if cv_cfg.get("ats_variant"):
                render.render_pdf(tcv, run_dir / f"{stem}_ATS.pdf", "one-column", photo, tpl)
                attachments.append(run_dir / f"{stem}_ATS.pdf")
            m["cv_file"], m["emphasis"], m["cv_lang"] = f"{stem}.pdf", emphasis, base.get("language", "en")
            if not photo:
                m["emphasis"] += " · without photo (ad or country)"
            if pages > cv_cfg.get("max_pages", 1):
                m["emphasis"] += f" · NOTE: runs over {cv_cfg.get('max_pages', 1)} page(s)"
        except Exception as e:  # noqa: BLE001
            log.error("tailoring failed for %s: %s", m["title"], e)

    # base CVs every run (in the run's download on GitHub), so you can always check the master version
    for lang, c in cvs.items():
        try:
            render.render_pdf(c, run_dir / f"CV_base_{lang}.pdf", layout, True, tpl)
            render.render_pdf(c, run_dir / f"CV_base_{lang}_ATS.pdf", "one-column", True, tpl)
            docx_cv.render_docx(c, run_dir / f"CV_base_{lang}.docx")
        except Exception as e:  # noqa: BLE001
            log.error("base CV (%s) failed: %s", lang, e)
    warnings = style_warnings(list(cvs.values()), profile)
    if cv.get("draft"):
        warnings.insert(0, "Your CV (cv/master_cv.yaml) is still marked as a draft, so no tailored CVs were attached. "
                           "Fill in the TODO fields and delete the line 'draft: true'.")

    # 5. report + email
    stats = {"collected": len(jobs), "new": len(new), "screened": len(scores),
             "sources_ok": sum(h["ok"] for h in health)}
    for m in matches:
        m.pop("_job", None)
    html_body = mailer.build_html(matches, health, stats, {k: v.get("label", k) for k, v in profile["tracks"].items()},
                                 warnings)
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "digest.html").write_text(html_body, encoding="utf-8")
    (run_dir / "matches.json").write_text(json.dumps({"stats": stats, "matches": matches, "health": health},
                                                     indent=1, ensure_ascii=False))
    report = (OUT / "report.md") if args.ignore_seen else ROOT / "reports" / f"{today}.md"
    report.parent.mkdir(exist_ok=True)
    report.write_text(f"# Job Scout {today}\n\n" + "\n".join(
        f"- **{m['score']}** [{m['title']}]({m['url']}) — {m['company']}, {m['location']} ({m['track']}, chance {m['chance']})"
        for m in matches) + ("\n" if matches else "No new matches.\n"), encoding="utf-8")

    if not args.ignore_seen:
        save_seen(seen)
        from . import alerts
        alerts.save_processed()
    if args.dry_run:
        log.info("dry run — digest at %s", run_dir / "digest.html")
        return
    if matches or profile["email"]["send_when_empty"]:
        subj = f"{profile['email']['subject_prefix']} {len(matches)} new match{'es' if len(matches) != 1 else ''}"
        if matches:
            subj += f" — top: {matches[0]['title'][:50]} @ {matches[0]['company'][:30]}"
        mailer.send(subj, html_body, attachments)
        log.info("email sent")


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--jobs-file")
    ap.add_argument("--ignore-seen", action="store_true", help="re-screen everything, don't update seen.json")
    ap.add_argument("--max-tailor", type=int)
    args = ap.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main()
