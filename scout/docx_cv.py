"""Editable Word (.docx) version of a (tailored) CV: same content as the PDF, simple one-column layout
that is easy to edit in Word, Pages or Google Docs and safe for ATS scanners."""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
DARK, ACCENT, GREY = RGBColor(0x0D, 0x3B, 0x52), RGBColor(0x0D, 0x6E, 0x8A), RGBColor(0x5B, 0x6F, 0x7C)


def _para(doc_or_cell, text="", size=9.5, bold=False, color=None, space_after=1.5, align=None):
    p = doc_or_cell.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.space_before = Pt(0)
    if align:
        p.alignment = align
    if text:
        r = p.add_run(text)
        r.font.size, r.bold = Pt(size), bold
        if color:
            r.font.color.rgb = color
    return p


def _heading(doc, text):
    p = _para(doc, text.upper(), size=8.5, bold=True, color=ACCENT, space_after=1.5)
    p.paragraph_format.space_before = Pt(5)
    p.runs[0].font.spacing = Pt(1)


def _right_tab(p, width_cm):
    """Right-aligned tab stop so dates line up at the right margin."""
    tabs = p._p.get_or_add_pPr()
    el = OxmlElement("w:tabs")
    tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "right")
    tab.set(qn("w:pos"), str(int(width_cm * 567)))
    el.append(tab)
    tabs.append(el)


def _no_borders(table):
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"), "nil")
        borders.append(b)
    tbl_pr.append(borders)


def render_docx(cv: dict, out_path: Path, with_photo: bool = True) -> Path:
    L = cv.get("labels") or {}
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(1.8)
    sec.top_margin = sec.bottom_margin = Cm(1.2)
    width = 21.0 - 3.6
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Arial", Pt(9.5)

    # header: name, headline, contact | photo
    photo = ROOT / "cv" / cv["photo"] if (with_photo and cv.get("photo")) else None
    head = doc.add_table(rows=1, cols=2 if (photo and photo.exists()) else 1)
    _no_borders(head)
    left = head.rows[0].cells[0]
    left.paragraphs[0].add_run(cv["name"]).bold = True
    left.paragraphs[0].runs[0].font.size, left.paragraphs[0].runs[0].font.color.rgb = Pt(20), DARK
    _para(left, cv.get("headline") or (cv.get("headlines") or {}).get("default", ""), size=10.5, color=GREY, space_after=3)
    c = cv["contact"]
    contact = " · ".join(x for x in [c.get("email"), c.get("phone"), c.get("address"), c.get("citizenship")] if x)
    _para(left, contact, size=8.5, color=GREY, space_after=0)
    links = " · ".join(x for x in [(c.get("linkedin_url") or "").replace("https://www.", ""), c.get("github")] if x)
    if links:
        _para(left, links, size=8.5, color=GREY, space_after=0)
    if len(head.rows[0].cells) == 2:
        head.autofit = False
        for col, w in zip(head.columns, (Cm(width - 3.2), Cm(3.2))):
            col.width = w
            for cell in col.cells:
                cell.width = w
        pr = head.rows[0].cells[1].paragraphs[0]
        pr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pr.add_run().add_picture(str(photo), width=Cm(2.8))

    _para(doc, cv.get("summary") or cv["summaries"].get("default", ""), space_after=2).paragraph_format.space_before = Pt(6)

    _heading(doc, L.get("experience", "Professional experience"))
    for e in cv["experience"]:
        p = _para(doc, space_after=0.5)
        _right_tab(p, width)
        p.add_run(e["title"]).bold = True
        p.add_run((f" · {e['org']}" if e.get("org") else "") + (f", {e['place']}" if e.get("place") else ""))
        d = p.add_run(f"\t{e['dates']}")
        d.font.color.rgb, d.font.size = GREY, Pt(8.5)
        for b in e["bullets"]:
            bp = doc.add_paragraph(b["text"], style="List Bullet")
            bp.paragraph_format.space_after = Pt(0.5)
        doc.paragraphs[-1].paragraph_format.space_after = Pt(4)

    _heading(doc, L.get("education", "Education"))
    for e in cv["education"]:
        p = _para(doc, space_after=0.5)
        _right_tab(p, width)
        p.add_run(f"{e['degree']} · {e['org']}").bold = True
        d = p.add_run(f"\t{e['dates']}")
        d.font.color.rgb, d.font.size = GREY, Pt(8.5)
        if e.get("note"):
            _para(doc, e["note"], size=9, color=GREY, space_after=2)

    if cv.get("publications"):
        _heading(doc, L.get("publication", "Publication"))
        for pub in cv["publications"]:
            _para(doc, pub, size=9, color=GREY)

    _heading(doc, L.get("skills", "Skills"))
    rows = [(g["label"], " · ".join(g["items"])) for g in cv["skills"]]
    rows += [(L.get("languages", "Languages"), " · ".join(cv["languages"])),
             (L.get("interests", "Interests"), ", ".join(cv["interests"]))]
    for label, text in rows:
        p = _para(doc, space_after=1)
        p.add_run(f"{label}: ").bold = True
        p.add_run(text)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    return out_path
