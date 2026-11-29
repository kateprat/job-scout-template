"""Cheap keyword pre-filter: decides which search track a posting belongs to, or drops it.

Everything person-specific (home city, country, tracks, keywords) comes from config/profile.yaml.
"""
from __future__ import annotations

import re

REMOTE = re.compile(r"remote|home ?office|work from home|wfh|hybrid|telework|t[ée]l[ée]travail|"
                    r"mobiles arbeiten|anywhere", re.I)


class Places:
    """Compiled location patterns from the `home` section of the profile."""

    def __init__(self, profile: dict):
        h = profile["home"]
        self.city = re.compile(h["city_pattern"], re.I)
        self.country = re.compile(h["country_pattern"], re.I)
        self.open = re.compile(h.get("open_regions_pattern") or h["country_pattern"], re.I)

    def is_home_city(self, loc: str) -> bool:
        return bool(self.city.search(loc))

    def is_home_country(self, loc: str) -> bool:
        return bool(self.city.search(loc) or self.country.search(loc))


_RX: dict[str, re.Pattern] = {}


def _kw_rx(kw: str, whole: bool = False) -> re.Pattern:
    """Keywords match at the start of a word ("forecast" -> "forecasting"); short ones (<= 4 letters,
    e.g. "sea", "ship", "reef") must be the whole word, optionally plural ("sea" never matches "research")."""
    k = kw.strip().lower()
    key = f"{k}|{whole}"
    if key not in _RX:
        end = r"(?:s|es)?(?![a-zäöü])" if (whole or len(k) <= 4) else ""
        _RX[key] = re.compile(r"(?<![a-zäöü0-9])" + re.escape(k) + end)
    return _RX[key]


def _hits(text: str, kws: list[str], whole: bool = False) -> int:
    t = text.lower()
    return sum(1 for k in kws if k.strip() and _kw_rx(k, whole).search(t))


def classify(job, profile: dict, places: Places | None = None) -> dict | None:
    """Return {'track': name, 'kw_score': n} for the best-fitting track, or None to drop the job."""
    places = places or Places(profile)
    # excluded words must match whole words: "intern" must not drop "International ..." or "Internal ..."
    if _hits(job.title, profile.get("exclude_title_keywords", []), whole=True):
        return None
    text = f"{job.title} {job.description}"
    best = None
    for name, t in profile["tracks"].items():
        inc_title, inc_all = _hits(job.title, t["include_keywords"]), _hits(text, t["include_keywords"])
        score = inc_title * 3 + min(inc_all, 6)
        if t.get("domain_keywords"):  # e.g. ocean/marine: the posting must be about this domain
            dom_t = _hits(f"{job.title} {job.company}", t["domain_keywords"])
            dom_d = _hits(text, t["domain_keywords"])
            if not (dom_t or dom_d >= 2):
                continue
            score += dom_t * 3 + min(dom_d, 5)
        if t.get("require_title_match", False) and not inc_title:
            continue
        if not inc_all:
            continue
        if t.get("location", "home") == "home":
            remote_hit = t.get("remote_ok", True) and REMOTE.search(f"{job.location} {job.description[:1500]}")
            loc_ok = places.is_home_country(job.location) or remote_hit or job.source.startswith("alert:")
            if not loc_ok:
                continue
            score += 2 if places.is_home_city(job.location) else 0
        if not best or score > best["kw_score"]:
            best = {"track": name, "kw_score": score}
    return best
