"""Builds and sends the digest email (SMTP, e.g. Gmail with an app password)."""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

CHANCE = {"high": "#1a7f4b", "medium": "#b7791f", "low": "#a33"}


def build_html(matches: list[dict], health: list[dict], stats: dict, track_labels: dict | None = None,
               warnings: list[str] | None = None) -> str:
    e = html.escape
    TRACK = track_labels or {}
    rows = []
    for m in matches:
        kw = m.get("keywords") or {}
        kw_line = ""
        if kw.get("covered") or kw.get("missing"):
            kw_line = (f"<div style='font-size:13px;color:#444'><b>Ad keywords in your CV:</b> {e(', '.join(kw.get('covered', [])) or '—')}"
                       f"<br><b>Ad keywords not in your CV:</b> {e(', '.join(kw.get('missing', [])) or '—')}</div>")
        cv_line = (f"<div style='color:#0d6e8a'>📎 Tailored CV ({e(m.get('cv_lang', 'en').upper())}) attached as PDF + Word: {e(m['cv_file'])}"
                   f"{' — ' + e(m['emphasis']) if m.get('emphasis') else ''}</div>") if m.get("cv_file") else ""
        rows.append(f"""
<div style="border:1px solid #d7e2e8;border-radius:8px;padding:12px 14px;margin:0 0 12px">
  <div style="font-size:15px;font-weight:600"><a href="{e(m['url'])}" style="color:#0d3b52">{e(m['title'])}</a></div>
  <div style="color:#555">{e(m['company'])} · {e(m['location'])} · <i>{TRACK.get(m['track'], m['track'])}</i></div>
  <div style="margin:6px 0"><b>{m['score']}/100</b> ·
    <span style="color:{CHANCE.get(m['chance'], '#333')}">chance: {e(m['chance'])}</span>
</div>
  <div style="margin-top:4px"><b>Matches your:</b> {e(m.get('why', ''))}</div>
  <div><b>Gaps:</b> {e(m.get('gaps', ''))}</div>
  {kw_line}
  {cv_line}
</div>""")
    bad = [h for h in health if not h["ok"] or h["count"] == 0]
    health_html = "".join(
        f"<li>{e(h['source'])}: {'error — ' + e(h.get('error', '')) if not h['ok'] else '0 postings found, even in a browser — check the URL or use the site’s job alerts'}</li>"
        for h in bad)
    body = "".join(rows) or "<p>No new matches above your threshold this time.</p>"
    return f"""<div style="font-family:Arial,sans-serif;font-size:14px;color:#1d2733;max-width:720px">
<h2 style="color:#0d3b52;margin-bottom:4px">Job Scout — {len(matches)} new match{'es' if len(matches) != 1 else ''}</h2>
<div style="color:#666;margin-bottom:14px">Scanned {stats['collected']} postings from {stats['sources_ok']} sources ·
{stats['new']} new · {stats['screened']} scored</div>
{body}
<p style="color:#666;font-size:12px">Tailored CVs only reorder bullets and skills from your master CV
(cv/master_cv.yaml, cv/master_cv.de.yaml for German ads) and pick one of your summary variants — nothing is reworded or added.
"Not in your CV" keywords are for you to judge: mention them in a cover letter only if they are true.</p>
{('<h3 style="color:#a33">Style check</h3><ul style="font-size:12px;color:#555">' + ''.join(f'<li>{e(w)}</li>' for w in warnings) + '</ul>') if warnings else ''}
{('<h3 style="color:#a33">Sources to check</h3><ul style="font-size:12px;color:#555">' + health_html + '</ul>') if bad else ''}
</div>"""


def send(subject: str, html_body: str, attachments: list[Path]) -> None:
    user, pw = os.environ["SMTP_USER"].strip(), os.environ["SMTP_PASSWORD"].strip()
    to = (os.environ.get("MAIL_TO") or "").strip() or user
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, formataddr(("Job Scout", user)), to
    msg.set_content("Your job scout digest is in the HTML part of this email.")
    msg.add_alternative(html_body, subtype="html")
    docx_type = ("application", "vnd.openxmlformats-officedocument.wordprocessingml.document")
    for p in attachments:
        maintype, subtype = docx_type if p.suffix == ".docx" else ("application", "pdf")
        msg.add_attachment(p.read_bytes(), maintype=maintype, subtype=subtype, filename=p.name)
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context()) as s:
        s.login(user, pw)
        s.send_message(msg)
