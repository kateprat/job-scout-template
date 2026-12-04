"""Tailor the master CV to a job without any rewording.

- bullets and skills are REORDERED by relevance to the posting
- reserve bullets/skills (`optional: true` / `optional_items`) are shown only when the posting is about them
- headline and summary come from the variants written in the master CV
Every tailored CV is therefore exactly as true as the master CV.
"""
from __future__ import annotations

import copy
import re

RESEARCH = re.compile(r"\b(research|institute|institut|universit|postdoc|phd|laborator|forschung)", re.I)
OPTIONAL_MIN_RELEVANCE = 2.0  # how strongly a reserve item must match the posting to be shown


def _relevance(text: str, job_text: str, terms: list[tuple[str, float]]) -> float:
    t, j = text.lower(), job_text.lower()
    score = sum(w for term, w in terms if term in t and term in j)
    words = {w for w in re.findall(r"[a-zäöüé][a-zäöüé\-]{3,}", t)}
    return score + 0.15 * sum(1 for w in words if w in j)


def pick_variant(job, track: str, cv: dict, profile: dict) -> str:
    summaries = cv.get("summaries", {})
    wanted = profile["tracks"].get(track, {}).get("summary_variant")
    if wanted in summaries:
        return wanted
    if "research" in summaries and RESEARCH.search(f"{job.title} {job.company}"):
        return "research"
    return "default" if "default" in summaries else next(iter(summaries))


def tailor(job, result: dict, cv: dict, profile: dict, drop_optional: int = 0) -> tuple[dict, str]:
    """drop_optional: number of reserve items to leave out (used to keep the CV on one page)."""
    terms = list(profile["skill_terms"].items())
    job_text = f"{job.title} {job.description}"
    t = copy.deepcopy(cv)

    variant = pick_variant(job, result["track"], cv, profile)
    t["summary"] = cv["summaries"][variant]
    heads = cv.get("headlines") or {}
    t["headline"] = heads.get(variant) or heads.get("default") or cv.get("headline", "")

    # reserve items that match the posting, strongest first
    reserve = []
    for exp in t["experience"]:
        for b in exp["bullets"]:
            if b.get("optional"):
                reserve.append((_relevance(b["text"], job_text, terms), "b", b["id"]))
    for g in t["skills"]:
        for i in g.get("optional_items", []) or []:
            reserve.append((_relevance(i, job_text, terms), "s", i))
    reserve = sorted([r for r in reserve if r[0] >= OPTIONAL_MIN_RELEVANCE], reverse=True)
    if drop_optional:
        reserve = reserve[: max(0, len(reserve) - drop_optional)]
    shown = {(kind, key) for _, kind, key in reserve}

    lead = ""
    for exp in t["experience"]:
        kept = [b for b in exp["bullets"] if not b.get("optional") or ("b", b["id"]) in shown]
        exp["bullets"] = sorted(kept, key=lambda b: -_relevance(b["text"], job_text, terms))
        if exp is t["experience"][0] and exp["bullets"]:
            lead = exp["bullets"][0]["text"][:60].rsplit(" ", 1)[0] + "…"

    for g in t["skills"]:
        extra = [i for i in (g.get("optional_items") or []) if ("s", i) in shown]
        g["items"] = sorted(g["items"] + extra, key=lambda i: -_relevance(i, job_text, terms))

    added = [k for _, kind, k in reserve if kind == "s"] + \
            [b["text"][:40] + "…" for e in t["experience"] for b in e["bullets"] if b.get("optional")]
    emphasis = f"Leads with: {lead}" + (f" · reserve items shown: {'; '.join(added)}" if added else "")
    return t, emphasis


def keyword_report(job, cv_texts: list[str], profile: dict) -> dict:
    """Which of the posting's keywords your CV already covers, and which it doesn't (for your cover letter).
    Each keyword is shown once, in the ad's own wording; British and American spellings count as the same."""
    from .scoring import _within, ad_word, normalize_spelling
    vocab = list(profile["skill_terms"]) + list(profile.get("ats_terms", []))
    job_l = normalize_spelling(f" {job.title} {job.description} ")
    cv_l = normalize_spelling(" ".join(cv_texts))

    def has(text, term):
        return re.search(r"(?<![a-z0-9])" + re.escape(normalize_spelling(term)), text) is not None

    groups: dict[str, list[str]] = {}
    for t in vocab:
        if has(job_l, t):
            groups.setdefault(ad_word(t, job_l), []).append(t)
    for w in list(groups):
        outer = next((o for o in groups if _within(w, o)), None)
        if outer:
            groups[outer] += groups.pop(w)
    covered = [w for w, ts in groups.items() if has(cv_l, w) or any(has(cv_l, t) for t in ts)]
    return {"covered": covered, "missing": [w for w in groups if w not in covered]}


def cv_text(cv: dict) -> str:
    return " ".join([cv.get("headline", "")] + list((cv.get("headlines") or {}).values())
                    + list(cv.get("summaries", {}).values())
                    + [e.get("title", "") for e in cv["experience"]]
                    + [b["text"] for e in cv["experience"] for b in e["bullets"]]
                    + [i for s in cv["skills"] for i in s["items"] + (s.get("optional_items") or [])]
                    + [f"{e['degree']} {e.get('note', '')}" for e in cv["education"]]
                    + [str(x) for x in (cv.get("languages") or [])])
