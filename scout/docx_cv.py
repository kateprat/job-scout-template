"""Editable Word (.docx) version of a (tailored) CV in the same two-column design as the PDF:
grey sidebar with round photo, contact and skills; main column with experience and education.
Uses the Inter font if it is installed on the computer opening the file, otherwise a similar sans-serif."""
from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
NAVY, TEXT, GREY, LIGHT = RGBColor(0x1D, 0x3B, 0x6B), RGBColor(0x22, 0x30, 0x3C), RGBColor(0x7B, 0x87, 0x94), RGBColor(0x52, 0x60, 0x6D)
SIDEBAR_BG = "EEF2F6"
SIDE_W, MAIN_W = Cm(6.6), Cm(14.4)


def _font(run, size, bold=False, italic=False, color=TEXT):
    run.font.name = "Inter"
    run._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:ascii"), "Inter")
    run.font.size, run.bold, run.italic = Pt(size), bold, italic
    run.font.color.rgb = color
    return run


def _md_runs(p, text, size, color=TEXT, bold=False):
    """Write text with **bold** / *italic* markers as formatted runs."""
    for part in re.split(r"(\*\*.+?\*\*|\*.+?\*)", text or ""):
        if not part:
            continue
        if part.startswith("**"):
            _font(p.add_run(part[2:-2]), size, True, color=color)
        elif part.startswith("*"):
            _font(p.add_run(part[1:-1]), size, bold, True, color=color)
        else:
            _font(p.add_run(part), size, bold, color=color)


def _p(cell, text="", size=9.4, bold=False, color=TEXT, after=2, before=0, line=1.15):
    p = cell.add_paragraph()
    f = p.paragraph_format
    f.space_after, f.space_before, f.line_spacing = Pt(after), Pt(before), line
    if text:
        _md_runs(p, text, size, color, bold)
    return p


def _shade(cell, hex_color):
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_color)
    cell._tc.get_or_add_tcPr().insert_element_before(shd, "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText",
                                                     "w:vAlign", "w:hideMark", "w:headers", "w:cellIns",
                                                     "w:cellDel", "w:cellMerge", "w:tcPrChange")


def _cell_margins(cell, top, left, bottom, right):
    mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(int(val * 567)))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    cell._tc.get_or_add_tcPr().insert_element_before(mar, "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark",
                                                     "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge",
                                                     "w:tcPrChange")


P_AFTER_BDR = ("w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
               "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid",
               "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
               "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId",
               "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
P_AFTER_TABS = P_AFTER_BDR[2:]


def _no_borders(table):
    """Word expects table properties in a fixed order, so insert at the right place."""
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = OxmlElement(f"w:{side}")
        b.set(qn("w:val"), "nil")
        borders.append(b)
    table._tbl.tblPr.insert_element_before(borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
                                           "w:tblCaption", "w:tblDescription", "w:tblPrChange")


def _border(p, side, size, color, space):
    bdr = OxmlElement("w:pBdr")
    b = OxmlElement(f"w:{side}")
    b.set(qn("w:val"), "single")
    b.set(qn("w:sz"), str(size))
    b.set(qn("w:space"), str(space))
    b.set(qn("w:color"), color)
    bdr.append(b)
    p._p.get_or_add_pPr().insert_element_before(bdr, *P_AFTER_BDR)


def _right_tab(p, pos_cm):
    tabs = OxmlElement("w:tabs")
    tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "right")
    tab.set(qn("w:pos"), str(int(pos_cm * 567)))
    tabs.append(tab)
    p._p.get_or_add_pPr().insert_element_before(tabs, *P_AFTER_TABS)


def _round_photo(path: Path) -> io.BytesIO:
    from PIL import Image, ImageDraw
    im = Image.open(path).convert("RGBA")
    side = min(im.size)
    im = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2))
    mask = Image.new("L", (side, side), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, side, side), fill=255)
    im.putalpha(mask)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    buf.seek(0)
    return buf


def render_docx(cv: dict, out_path: Path, with_photo: bool = True) -> Path:
    L = cv.get("labels") or {}
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(0)
    doc.styles["Normal"].font.name = "Inter"
    doc.styles["Normal"].font.size = Pt(9.4)

    t = doc.add_table(rows=1, cols=2)
    t.alignment = WD_TABLE_ALIGNMENT.LEFT
    t.autofit = False
    _no_borders(t)
    side, main = t.rows[0].cells
    side.width, main.width = SIDE_W, MAIN_W
    t.columns[0].width, t.columns[1].width = SIDE_W, MAIN_W
    h = OxmlElement("w:trHeight")  # full-page row so the grey sidebar runs to the bottom
    h.set(qn("w:val"), str(int(29.6 * 567)))
    h.set(qn("w:hRule"), "atLeast")
    t.rows[0]._tr.get_or_add_trPr().append(h)
    _shade(side, SIDEBAR_BG)
    _cell_margins(side, 1.6, 0.8, 0.5, 0.6)
    _cell_margins(main, 1.6, 0.9, 1.0, 1.4)

    # ---- sidebar
    photo = ROOT / "cv" / cv["photo"] if (with_photo and cv.get("photo")) else None
    first = side.paragraphs[0]
    if photo and photo.exists():
        first.alignment = WD_ALIGN_PARAGRAPH.CENTER
        first.paragraph_format.space_after = Pt(4)
        first.add_run().add_picture(_round_photo(photo), width=Cm(3.6))

    def side_head(text):
        _p(side, text.upper(), 7.6, True, NAVY, after=3, before=11)

    c = cv["contact"]
    side_head(L.get("contact", "Contact"))
    for line in [c.get("email"), c.get("phone"), c.get("address"), c.get("citizenship")]:
        if line:
            _p(side, line, 8.4, after=0)
    gap = _p(side, after=0)
    gap.paragraph_format.line_spacing = 0.6
    for label, url in ((c.get("linkedin"), c.get("linkedin_url")), (c.get("github"), c.get("github_url"))):
        if label:
            p = _p(side, after=0)
            if url:
                _hyperlink(p, url, label)
            else:
                _font(p.add_run(label), 8.4)

    for g in cv["skills"]:
        side_head(g["label"])
        for item in g["items"]:
            p = _p(side, after=1.5)
            if ": " in item and g.get("style") != "lines":
                lv, rest = item.split(": ", 1)
                _font(p.add_run(f"{lv}: "), 8.4, color=GREY)
                _font(p.add_run(rest), 8.4)
            else:
                _font(p.add_run(item), 8.4)
    side_head(L.get("languages", "Languages"))
    for lang in cv["languages"]:
        _p(side, lang, 8.4, after=1.5)
    if cv.get("interests"):
        side_head(L.get("interests", "Interests"))
        _p(side, ", ".join(cv["interests"]), 8.4, after=0)

    # ---- main column
    p = main.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    _font(p.add_run(cv["name"]), 24, True, color=NAVY)
    _p(main, cv.get("headline") or (cv.get("headlines") or {}).get("default", ""), 10.5, color=LIGHT, after=10, before=3)
    prof = _p(main, cv.get("summary") or cv["summaries"].get("default", ""), 9.4,
              color=RGBColor(0x3E, 0x4C, 0x59), after=2, line=1.3)
    _border(prof, "left", 16, "1D3B6B", 6)

    tab_pos = MAIN_W.cm - 0.9 - 1.4

    def main_head(text):
        _border(_p(main, text.upper(), 8, True, NAVY, after=6, before=14), "bottom", 4, "CBD2D9", 1)

    def entry_head(role, org, dates):
        ep = _p(main, after=1)
        _right_tab(ep, tab_pos)
        _font(ep.add_run(role), 9.4, True, color=RGBColor(0x1F, 0x29, 0x33))
        if org:
            _font(ep.add_run(f" · {org}"), 8.6, color=LIGHT)
        _font(ep.add_run(f"\t{dates}"), 7.9, color=GREY)

    main_head(L.get("experience", "Professional Experience"))
    for e in cv["experience"]:
        entry_head(e["title"], ", ".join(x for x in [e.get("org"), e.get("place")] if x), e["dates"])
        for b in e["bullets"]:
            bp = main.add_paragraph(style="List Bullet")
            f = bp.paragraph_format
            f.space_after, f.line_spacing = Pt(3), 1.2
            f.left_indent, f.first_line_indent = Cm(0.4), Cm(-0.35)
            _md_runs(bp, b["text"], 9.4)
        main.paragraphs[-1].paragraph_format.space_after = Pt(9)

    main_head(L.get("education", "Education"))
    for e in cv["education"]:
        entry_head(e["degree"], e.get("org"), e["dates"])
        if e.get("note"):
            _p(main, e["note"], 8.6, color=LIGHT, after=8)
        else:
            main.paragraphs[-1].paragraph_format.space_after = Pt(8)

    if cv.get("publications"):
        main_head(L.get("publication", "Publication"))
        for pub in cv["publications"]:
            _p(main, pub, 8.5, after=0, line=1.3)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(out_path)
    return out_path


def _hyperlink(p, url, text):
    part = p.part
    r_id = part.relate_to(url, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
                          is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    for tag, val in (("w:rFonts", None), ("w:color", "22303C"), ("w:sz", "17")):
        el = OxmlElement(tag)
        if tag == "w:rFonts":
            el.set(qn("w:ascii"), "Inter")
            el.set(qn("w:hAnsi"), "Inter")
        else:
            el.set(qn("w:val"), val)
        rpr.append(el)
    run.append(rpr)
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    link.append(run)
    p._p.append(link)
