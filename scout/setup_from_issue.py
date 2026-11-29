"""Turn the "Set up my job search" issue form into cv/master_cv.yaml, config/profile.yaml and the
search part of config/sources.yaml.

    python -m scout.setup_from_issue path/to/issue_body.md   (GitHub Actions passes the issue body)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
NO_RESPONSE = {"", "_no response_", "none"}

COUNTRY_NAMES = {"ch": "switzerland|schweiz|suisse|svizzera|\\bch\\b", "de": "germany|deutschland", "at": "austria|österreich",
                 "gb": "united kingdom|\\buk\\b|england|scotland|wales", "fr": "france", "it": "italy|italia",
                 "nl": "netherlands|nederland", "es": "spain|españa|espana", "be": "belgium|belgique|belgië",
                 "pl": "poland|polska", "us": "united states|\\busa?\\b", "ca": "canada", "au": "australia",
                 "nz": "new zealand", "sg": "singapore", "in": "india", "za": "south africa", "br": "brazil",
                 "mx": "mexico"}
EU = ("germany|deutschland|france|spain|espa|portugal|italy|italia|netherlands|nederland|belgium|denmark|"
      "norway|sweden|finland|iceland|austria|greece|cyprus|malta|croatia|slovenia|poland|estonia|latvia|"
      "lithuania|ireland|luxembourg|czech|slovakia|hungary|romania|bulgaria|europe|\\beu\\b")


def parse_form(body: str) -> dict:
    """GitHub renders issue forms as '### Label' followed by the answer."""
    fields, label, buf = {}, None, []
    for line in body.splitlines():
        m = re.match(r"^###\s+(.*)$", line)
        if m:
            if label is not None:
                fields[label] = "\n".join(buf).strip()
            label, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    if label is not None:
        fields[label] = "\n".join(buf).strip()
    clean = {}
    for k, v in fields.items():
        v = re.sub(r"^```\w*\s*|\s*```$", "", v.strip()).strip()
        clean[k] = "" if v.lower() in NO_RESPONSE else v
    return clean


def _get(f: dict, start: str) -> str:
    """Answer whose label starts with `start` (labels may get small edits over time)."""
    return next((v for k, v in f.items() if k.lower().startswith(start.lower())), "")


def _lines(text: str) -> list[str]:
    return [l.strip().lstrip("-•* ").strip() for l in (text or "").splitlines() if l.strip()]


def _csv(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[,;\n]", text or "") if x.strip()]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:20] or "x"


def parse_blocks(text: str, kind: str) -> list[dict]:
    blocks, cur = [], None
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("##"):
            parts = [p.strip() for p in line.lstrip("#").split("|")]
            if kind == "experience":
                title, org, place, dates = (parts + ["", "", "", ""])[:4]
                cur = {"id": _slug(f"{org or title}_{len(blocks)}"), "title": title, "org": org, "place": place,
                       "dates": dates, "bullets": []}
            else:
                degree, org, dates = (parts + ["", "", ""])[:3]
                cur = {"degree": degree, "org": org, "dates": dates}
            blocks.append(cur)
        elif cur is not None:
            if kind == "experience" and line[:1] in "-•*":
                text_ = line.lstrip("-•* ").strip()
                cur["bullets"].append({"id": f"{cur['id']}_{len(cur['bullets']) + 1}", "text": text_})
            elif kind == "education":
                cur["note"] = (cur.get("note", "") + " " + line).strip()
    # drop the untouched example blocks from the form
    return [b for b in blocks if not (b.get("title") == "Job title" or b.get("degree", "").startswith("MSc ..."))]


def build_cv(f: dict) -> dict:
    skills = []
    for line in _lines(_get(f, "Skills")):
        if ":" in line:
            label, items = line.split(":", 1)
            skills.append({"id": _slug(label), "label": label.strip(), "items": _csv(items)})
        else:
            skills.append({"id": _slug(line), "label": "Skills", "items": _csv(line)})
    summary = _get(f, "Short profile")
    headline = _get(f, "Title under your name")
    linkedin = _get(f, "LinkedIn")
    return {
        "name": _get(f, "Full name"),
        "language": "en",
        "headlines": {"default": headline},
        "summaries": {"default": summary},
        "contact": {"email": _get(f, "Email"), "phone": _get(f, "Phone"), "address": _get(f, "Address"),
                    "citizenship": _get(f, "Citizenship"),
                    "linkedin": "LinkedIn profile" if linkedin else "", "linkedin_url": linkedin,
                    "github": "", "github_url": ""},
        "experience": parse_blocks(_get(f, "Work experience"), "experience"),
        "education": parse_blocks(_get(f, "Education"), "education"),
        "publications": _lines(_get(f, "Optional: publications")),
        "skills": skills,
        "languages": _lines(_get(f, "Languages")),
        "interests": _csv(_get(f, "Interests")),
    }


def build_profile(f: dict, cv: dict, base: dict) -> dict:
    roles = _lines(_get(f, "Job titles"))
    role_words = sorted({w for r in roles for w in re.findall(r"[a-zäöüé][a-zäöüé\-]{3,}", r.lower())})
    towns = _csv(_get(f, "Where you live"))
    code = (_get(f, "Your country for the job search") or "ch").strip().lower()
    country = _get(f, "Your country")
    remote = _get(f, "Remote work")
    dream = _lines(_get(f, "Optional: a field"))
    no_visa = _csv(_get(f, "Optional: countries/regions"))

    country_pat = "|".join(filter(None, [re.escape(country.lower()) if country else "", COUNTRY_NAMES.get(code, "")]))
    open_pat = "|".join([country_pat] + [re.escape(x.lower()) for x in no_visa if x.lower() not in ("eu", "europe")]
                        + ([EU] if any(x.lower() in ("eu", "europe") for x in no_visa) else []))
    skill_terms = {}
    for g in cv["skills"]:
        for item in g["items"]:
            for part in re.split(r"[,/&]| and ", item):
                t = part.strip().lower()
                if 2 < len(t) < 30:
                    skill_terms[t] = 2
    for w in role_words:
        skill_terms.setdefault(w, 2)

    tracks = {"main": {
        "label": " / ".join(roles[:3]) or "Main search",
        "location": "home",
        "require_title_match": True,
        "include_keywords": role_words + [r.lower() for r in roles],
        "title_terms": [r.lower() for r in roles] + role_words,
    }}
    if dream:
        tracks["field"] = {
            "label": f"{', '.join(dream[:3])} — anywhere",
            "location": "anywhere",
            "domain_keywords": [d.lower() for d in dream],
            "include_keywords": role_words + sorted({w for d in dream for w in d.lower().split()}),
            "title_terms": role_words,
        }

    prof = {k: v for k, v in base.items() if k not in ("tracks", "home", "skill_terms", "exclude_title_keywords",
                                                       "candidate_notes")}
    prof.update({
        "candidate_notes": f"Generated from the setup form for {cv['name']}. Edit freely.",
        "home": {"city_pattern": "|".join(re.escape(t.lower()) for t in towns) or "zurich",
                 "country_pattern": country_pat or "switzerland",
                 "open_regions_pattern": open_pat or country_pat},
        "tracks": tracks,
        "skill_terms": skill_terms,
        "exclude_title_keywords": [x.lower() for x in _lines(_get(f, "Optional: words"))]
                                  or base.get("exclude_title_keywords", []),
    })
    if remote.startswith("Only near home"):
        prof["tracks"]["main"]["remote_ok"] = False
    return prof


def build_sources(f: dict, profile: dict, base: dict) -> dict:
    roles = _lines(_get(f, "Job titles"))
    code = (_get(f, "Your country for the job search") or "ch").strip().lower()
    out = dict(base)
    out["adzuna"] = [{"country": code, "queries": roles[:8]}]
    dream = _lines(_get(f, "Optional: a field"))
    for c in _csv(_get(f, "Optional: countries you'd move to"))[:8]:
        c = c.lower()
        if c in COUNTRY_NAMES and c != code and dream:
            out["adzuna"].append({"country": c, "queries": [f"{d} {roles[0].lower()}" if roles else d for d in dream[:3]]})
    out["remotive"] = [{"search": r} for r in roles[:3]]
    out["companies"] = base.get("companies", []) if base.get("keep_example_companies") else []
    return out


def main(argv=None) -> None:
    argv = argv or sys.argv[1:]
    body = Path(argv[0]).read_text(encoding="utf-8")
    f = parse_form(body)
    cv = build_cv(f)
    if not cv["name"] or not cv["experience"]:
        raise SystemExit("The form needs at least a name and one work-experience block (## Title | Employer | City | Dates).")
    base_profile = yaml.safe_load((ROOT / "config/profile.yaml").read_text(encoding="utf-8"))
    base_sources = yaml.safe_load((ROOT / "config/sources.yaml").read_text(encoding="utf-8"))
    profile = build_profile(f, cv, base_profile)
    sources = build_sources(f, profile, base_sources)

    header = "# Generated from the setup form (issue). Edit freely; re-submitting the form overwrites it.\n"
    (ROOT / "cv/master_cv.yaml").write_text(header + yaml.safe_dump(cv, allow_unicode=True, sort_keys=False, width=110),
                                           encoding="utf-8")
    (ROOT / "config/profile.yaml").write_text(header + yaml.safe_dump(profile, allow_unicode=True, sort_keys=False, width=110),
                                              encoding="utf-8")
    (ROOT / "config/sources.yaml").write_text(header + yaml.safe_dump(sources, allow_unicode=True, sort_keys=False, width=110),
                                              encoding="utf-8")
    jobs = sum(len(e["bullets"]) for e in cv["experience"])
    summary = (f"Set up for **{cv['name']}**: {len(cv['experience'])} jobs ({jobs} bullets), "
               f"{len(cv['education'])} degrees, {sum(len(g['items']) for g in cv['skills'])} skills. "
               f"Searching for: {', '.join(_lines(_get(f, 'Job titles')))} "
               f"in {', '.join(_csv(_get(f, 'Where you live')))}"
               + (f"; plus {', '.join(_lines(_get(f, 'Optional: a field')))} anywhere." if _get(f, "Optional: a field") else ".")
               + "\n\nNext: add your secrets (see README), optionally upload a photo as `cv/photo.jpg` and add "
                 "`photo: photo.jpg` to `cv/master_cv.yaml`, then run **Actions → Job Scout → Run workflow** with *Dry run*.")
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    (out / "setup_summary.md").write_text(summary, encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
