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

import yaml

from . import mailer, prefilter, render, scoring, sources, tailor

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
SEEN = ROOT / "data" / "seen.json"
log = logging.getLogger("scout")

def load_yaml(p: str) -> dict:
    return yaml.safe_load((ROOT / p).read_text(encoding="utf-8"))


def load_seen() -> dict:
    return json.loads(SEEN.read_text()) if SEEN.exists() else {}


def save_seen(seen: dict, keep_days: int = 150) -> None:
    cutoff = (dt.date.today() - dt.timedelta(days=keep_days)).isoformat()
    seen = {k: v for k, v in seen.items() if v.get("date", "9999") >= cutoff}
    SEEN.parent.mkdir(exist_ok=True)
    SEEN.write_text(json.dumps(seen, indent=0, sort_keys=True))


def run(args) -> None:
    profile, cv, srcs = load_yaml("config/profile.yaml"), load_yaml("cv/master_cv.yaml"), load_yaml("config/sources.yaml")
    mcfg = profile["matching"]
    if args.max_tailor is not None:
        mcfg["max_tailor_per_run"] = args.max_tailor
    today = dt.date.today().isoformat()

    # 1. collect
    if args.jobs_file:
        jobs = [sources.Job(**{k: v for k, v in d.items() if k != "uid"}) for d in json.loads(Path(args.jobs_file).read_text())]
        health = [{"source": "jobs-file", "ok": True, "count": len(jobs)}]
    else:
        jobs, health = sources.collect(srcs, mcfg["max_days_old"])
    log.info("collected %d unique postings", len(jobs))

    # 2. new only + keyword prefilter
    seen = {} if args.ignore_seen else load_seen()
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

    # 4. tailored CVs
    run_dir = OUT / today
    attachments = []
    for m in [m for m in matches if m["score"] >= mcfg["tailor_min_score"]][: mcfg["max_tailor_per_run"]]:
        try:
            tcv, emphasis = tailor.tailor(m["_job"], m, cv, profile)
            fname = f"CV_{render.safe_name(cv['name'], 30)}_{render.safe_name(m['company'], 25)}_{render.safe_name(m['title'], 35)}.pdf"
            attachments.append(render.render_pdf(tcv, run_dir / fname))
            m["cv_file"], m["emphasis"] = fname, emphasis
        except Exception as e:  # noqa: BLE001
            log.error("tailoring failed for %s: %s", m["title"], e)

    # 5. report + email
    stats = {"collected": len(jobs), "new": len(new), "screened": len(scores),
             "sources_ok": sum(h["ok"] for h in health)}
    for m in matches:
        m.pop("_job", None)
    html_body = mailer.build_html(matches, health, stats, {k: v.get("label", k) for k, v in profile["tracks"].items()})
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "digest.html").write_text(html_body, encoding="utf-8")
    (run_dir / "matches.json").write_text(json.dumps({"stats": stats, "matches": matches, "health": health},
                                                     indent=1, ensure_ascii=False))
    report = ROOT / "reports" / f"{today}.md"
    report.parent.mkdir(exist_ok=True)
    report.write_text(f"# Job Scout {today}\n\n" + "\n".join(
        f"- **{m['score']}** [{m['title']}]({m['url']}) — {m['company']}, {m['location']} ({m['track']}, chance {m['chance']})"
        for m in matches) + ("\n" if matches else "No new matches.\n"), encoding="utf-8")

    if not args.ignore_seen:
        save_seen(seen)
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
