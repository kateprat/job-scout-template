"""Rule-based matching — no AI API needed.

score (0-100) = skills (40) + title (20) + similarity to CV (25) + location (15) - penalties
"""
from __future__ import annotations

import logging
import re

from .prefilter import REMOTE, Places

log = logging.getLogger(__name__)

JUNIOR = re.compile(r"\b(junior|jr\.?|entry[- ]level|graduate|trainee|praktikant|berufseinsteiger)\b", re.I)
PENSUM = re.compile(r"(\d{2,3})\s*%?\s*(?:-|–|bis|to)\s*(\d{2,3})\s*%|(\d{2,3})\s*%", re.I)


def workload_range(text: str):
    """Swiss-style workload in an ad ('80-100%', '60 – 80 %', '100%'). Returns (min, max) or None."""
    for m in PENSUM.finditer(text or ""):
        if m.group(3):
            v = int(m.group(3))
            if 20 <= v <= 100:
                return v, v
        else:
            a, b = int(m.group(1)), int(m.group(2))
            if 10 <= a <= b <= 100:
                return a, b
    return None


EXEC = re.compile(r"\b(head of|director|vp|vice president|chief)\b", re.I)  # for senior people
SENIOR_HARD = re.compile(r"\b(principal|head of|director|vp|vice president|chief|staff)\b", re.I)
SENIOR_SOFT = re.compile(r"\b(senior|sr\.?|lead)\b", re.I)
PHD_REQ = re.compile(r"(phd|ph\.d|doctorate|doktorat|promotion)[^.]{0,60}(required|essential|mandatory|erforderlich|"
                     r"vorausgesetzt|must)|(required|essential|must have)[^.]{0,40}(phd|ph\.d|doctorate)", re.I)
YEARS_REQ = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?(?:years|yrs|jahre)", re.I)
LANG_REQ = re.compile(r"(fluent|fliessend|fließend|verhandlungssicher|excellent|native)[^.]{0,40}"
                      r"(french|français|franz|italian|italien|spanish|dutch|norwegian|danish|swedish|"
                      r"portuguese|japanese|mandarin|chinese)", re.I)


def normalize_spelling(text: str) -> str:
    """British -> American spelling, so 'visualisation' matches 'visualiz' and 'modelling' matches 'modeling'."""
    text = re.sub(r"(?<=[a-z])is(ation|ations|e|ed|es|ing)\b", r"iz\1", text.lower())
    return re.sub(r"(?<=[a-z])ll(ing|ed)\b", r"l\1", text)


def _term_re(term: str) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])" + re.escape(normalize_spelling(term)), re.I)


def ad_word(term: str, text: str) -> str:
    """The full word the ad uses for a term or stem ('visualiz' -> 'visualization')."""
    m = re.search(r"(?<![a-z0-9])" + re.escape(normalize_spelling(term)) + r"[a-z0-9-]*", normalize_spelling(text))
    return m.group(0) if m else term


def _within(word: str, other: str) -> bool:
    return word != other and re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", other) is not None


def display_terms(terms: list[str], text: str) -> list[str]:
    """Show each matched skill once, as the ad writes it ('statistic' + 'statistics' -> 'statistics')."""
    words = list(dict.fromkeys(ad_word(t, text) for t in terms))
    return [w for w in words if not any(_within(w, o) for o in words)]


class Scorer:
    def __init__(self, cv: dict, profile: dict):
        self.profile = profile
        self.places = Places(profile)
        self.years_soft = profile.get("matching", {}).get("years_soft", 5)
        self.years_hard = profile.get("matching", {}).get("years_hard", 7)
        # seniority: junior | mid (default) | senior  — senior titles aren't penalised for senior people
        self.level = profile.get("seniority", "mid")
        wl = profile.get("workload")  # e.g. {min: 80, max: 90}
        self.workload = (wl["min"], wl["max"]) if wl else None
        self.terms = [(t, w, _term_re(t)) for t, w in profile["skill_terms"].items()]
        self.hard_gaps = [(re.compile(p, re.I), label) for p, label in profile.get("hard_gaps", {}).items()]
        self.title_terms = {k: [_term_re(x) for x in v["title_terms"]] for k, v in profile["tracks"].items()}
        self.cv_text = " ".join(
            [b["text"] for e in cv["experience"] for b in e["bullets"]]
            + list(cv["summaries"].values())
            + [i for s in cv["skills"] for i in s["items"]]
            + [f"{e['degree']} {e.get('note', '')}" for e in cv["education"]])
        self.sim = self._make_similarity(profile.get("similarity", "auto"))

    # --- similarity backend: multilingual embeddings if available, else TF-IDF ---
    def _make_similarity(self, mode: str):
        if mode in ("auto", "embeddings"):
            try:
                from sentence_transformers import SentenceTransformer
                model = SentenceTransformer("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
                cv_vec = model.encode(self.cv_text, normalize_embeddings=True)
                log.info("similarity: multilingual embeddings")
                return lambda text: max(0.0, min(1.0, (float(model.encode(text[:4000], normalize_embeddings=True) @ cv_vec) - 0.15) / 0.45))
            except Exception as e:  # noqa: BLE001
                if mode == "embeddings":
                    raise
                log.info("embeddings unavailable (%s) — using TF-IDF", type(e).__name__)
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        def tfidf(text: str) -> float:
            v = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True).fit([self.cv_text, text])
            m = v.transform([self.cv_text, text])
            return min(1.0, float(cosine_similarity(m[0], m[1])[0, 0]) / 0.30)
        return tfidf

    def score(self, job, track: str) -> dict:
        text = normalize_spelling(f"{job.title}. {job.description}")
        hits = [(t, w) for t, w, rx in self.terms if rx.search(text)]
        skill_pts = 40 * min(1.0, sum(w for _, w in hits) / 14)
        title_pts = 20 if any(rx.search(normalize_spelling(job.title)) for rx in self.title_terms[track]) else 0
        sim = self.sim(text) if len(job.description) > 200 else 0.4
        sim_pts = 25 * sim

        loc, gaps, pl = job.location, [], self.places
        if self.profile["tracks"][track].get("location", "home") == "home":
            if pl.is_home_city(loc):
                loc_pts = 15
            elif pl.is_home_country(loc):
                loc_pts = 12 if REMOTE.search(text) else 6
            elif REMOTE.search(loc + " " + job.description[:1500]):
                loc_pts = 10
            elif job.source.startswith("alert:"):
                loc_pts = 10; gaps.append("location not in alert — check")
            else:
                loc_pts = 0
        else:  # "anywhere"
            if pl.is_home_country(loc) or pl.open.search(loc):
                loc_pts = 15
            elif re.search(r"remote", loc, re.I):
                loc_pts = 12
            else:
                loc_pts = 8; gaps.append("outside your work-permit area — check visa")

        pen = 0
        if self.level == "senior":
            if EXEC.search(job.title):
                pen += 8; gaps.append("head/lead role — check scope")
            if JUNIOR.search(job.title):
                pen += 15; gaps.append("junior title")
        elif SENIOR_HARD.search(job.title):
            pen += 25; gaps.append("very senior title")
        elif SENIOR_SOFT.search(job.title):
            pen += 6 if self.level == "mid" else 15; gaps.append("senior title")
        if self.workload:
            wr = workload_range(f"{job.title} {job.description[:2500]}")
            lo, hi = self.workload
            if wr and wr[0] <= hi and wr[1] >= lo:
                loc_pts += 3  # small bonus: the ad allows the wanted workload
            elif wr and wr[0] > hi:
                pen += 4; gaps.append(f"{wr[0]}–{wr[1]}% only — ask about {lo}–{hi}%")
            elif wr and wr[1] < lo:
                pen += 10; gaps.append(f"only {wr[1]}%")
        if PHD_REQ.search(job.description):
            pen += 25; gaps.append("PhD required")
        yrs = [int(y) for y in YEARS_REQ.findall(job.description) if 0 < int(y) < 30]
        if yrs and max(yrs) >= self.years_soft:
            pen += 12 if max(yrs) >= self.years_hard else 6; gaps.append(f"asks {max(yrs)}+ years")
        if LANG_REQ.search(job.description):
            pen += 10; gaps.append("other language required (" + LANG_REQ.search(job.description).group(2) + ")")
        for rx, label in self.hard_gaps:
            if rx.search(job.description):
                pen += 25; gaps.append(f"requires {label}")
        if len(job.description) < 200:
            gaps.append("little description — open the posting")

        score = round(max(0, min(100, skill_pts + title_pts + sim_pts + loc_pts - pen)))
        major = any(g.startswith(("very senior", "PhD", "other language", "requires")) for g in gaps)
        chance = "high" if score >= 75 and not major else "medium" if score >= 60 else "low"
        top = display_terms([t for t, _ in sorted(hits, key=lambda x: -x[1])], text)[:8]
        return {"score": score, "chance": chance, "track": track, "location_ok": loc_pts > 0,
                "why": ", ".join(top) or "general fit", "gaps": "; ".join(gaps) or "none spotted",
                "matched_terms": [t for t, _ in hits]}
