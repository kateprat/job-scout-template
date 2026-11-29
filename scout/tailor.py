"""Tailor the master CV to a job without any AI rewriting.

Nothing is reworded or added: bullets and skills are only REORDERED by relevance to the posting,
and the summary is one of the variants you wrote in cv/master_cv.yaml. So every tailored CV is
exactly as true as the master CV.
"""
from __future__ import annotations

import copy
import re

RESEARCH = re.compile(r"\b(research|institute|institut|universit|postdoc|phd|laborator)", re.I)


def _relevance(text: str, job_text: str, terms: list[tuple[str, float]]) -> float:
    t, j = text.lower(), job_text.lower()
    score = sum(w for term, w in terms if term in t and term in j)
    words = {w for w in re.findall(r"[a-zäöü][a-zäöü\-]{3,}", t)}
    return score + 0.15 * sum(1 for w in words if w in j)


def tailor(job, result: dict, cv: dict, profile: dict) -> tuple[dict, str]:
    terms = list(profile["skill_terms"].items())
    job_text = f"{job.title} {job.description}"
    t = copy.deepcopy(cv)

    track_variant = profile["tracks"].get(result["track"], {}).get("summary_variant")
    if track_variant in cv["summaries"]:
        variant = track_variant
    elif "research" in cv["summaries"] and RESEARCH.search(job.title + " " + job.company):
        variant = "research"
    else:
        variant = "default" if "default" in cv["summaries"] else next(iter(cv["summaries"]))
    t["summary"] = cv["summaries"][variant]

    top_bullets = []
    for exp in t["experience"]:
        ranked = sorted(exp["bullets"], key=lambda b: -_relevance(b["text"], job_text, terms))
        exp["bullets"] = ranked
        if exp is t["experience"][0] and ranked:
            top_bullets.append(ranked[0]["text"][:60].rsplit(" ", 1)[0] + "…")

    for g in t["skills"]:
        g["items"] = sorted(g["items"], key=lambda i: -_relevance(i, job_text, terms))

    lead = [i for g in t["skills"] if g["id"] in ("data_science", "engineering") for i in g["items"][:2]]
    emphasis = f"Summary: '{variant}'. Leads with: {top_bullets[0] if top_bullets else '—'}; skills first: {', '.join(lead)}."
    return t, emphasis
