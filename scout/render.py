from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent


def safe_name(s: str, n: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:n] or "job"


def render_pdf(cv: dict, out_path: Path) -> Path:
    from weasyprint import HTML
    env = Environment(loader=FileSystemLoader(ROOT / "cv"), autoescape=select_autoescape())
    if "summary" not in cv:
        cv = {**cv, "summary": cv["summaries"]["default"]}
    html = env.get_template("template.html.j2").render(cv=cv)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html).write_pdf(out_path)
    return out_path
