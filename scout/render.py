from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup, escape

ROOT = Path(__file__).resolve().parent.parent


def safe_name(s: str, n: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:n] or "job"


def inline_md(text: str) -> Markup:
    """**bold** and *italic* in CV text (e.g. your name in a publication, species names)."""
    t = str(escape(text))
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"\*(.+?)\*", r"<i>\1</i>", t)
    return Markup(t)


def plain(text: str) -> str:
    return re.sub(r"\*{1,2}(.+?)\*{1,2}", r"\1", text or "")


def render_pdf(cv: dict, out_path: Path, layout: str = "two-column", with_photo: bool = True,
               template: str = "template.html.j2") -> int:
    """Write the CV as a text-based PDF (readable by ATS scanners). Returns the number of pages."""
    from weasyprint import HTML
    env = Environment(loader=FileSystemLoader(ROOT / "cv"), autoescape=True)
    env.filters["inline_md"] = inline_md
    cv = dict(cv)
    cv.setdefault("summary", (cv.get("summaries") or {}).get("default", ""))
    cv.setdefault("headline", (cv.get("headlines") or {}).get("default", ""))
    photo = ROOT / "cv" / cv["photo"] if cv.get("photo") else None
    cv["photo_src"] = photo.as_uri() if (photo and photo.exists() and with_photo) else ""
    if not (ROOT / "cv" / template).exists():
        template = "template.html.j2"
    html = env.get_template(template).render(cv=cv, layout=layout)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = HTML(string=html, base_url=str(ROOT / "cv") + "/").render()
    doc.write_pdf(out_path)
    return len(doc.pages)
