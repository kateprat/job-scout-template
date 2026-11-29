"""Read job-alert emails (Indeed, Glassdoor, LinkedIn, jobs.ch, ...) from a DEDICATED mailbox.

Use a separate Gmail account that only receives job alerts — the scout never touches your
personal inbox. Processed alert emails are marked as read.
"""
from __future__ import annotations

import email
import imaplib
import logging
import os
import re
from email.header import decode_header, make_header

from bs4 import BeautifulSoup

from .sources import Job

log = logging.getLogger(__name__)

# sender domain -> (site name, regex a job link must match)
SITES = {
    "indeed": ("Indeed", re.compile(r"indeed\.[a-z.]+/(rc/clk|viewjob|pagead|jobs\?|m/viewjob)|jk=", re.I)),
    "glassdoor": ("Glassdoor", re.compile(r"glassdoor\.[a-z.]+/.*(job-listing|joblisting|partner|jobs/|jl=)", re.I)),
    "linkedin": ("LinkedIn", re.compile(r"linkedin\.com/(comm/)?jobs/view", re.I)),
    "jobs.ch": ("jobs.ch", re.compile(r"jobs\.ch/.*(detail|vacancies/)", re.I)),
    "jobup": ("jobup.ch", re.compile(r"jobup\.ch/.*(detail|vacancies/)", re.I)),
}
SKIP_TEXT = re.compile(r"^(view|see|apply|show|alle|more|unsubscribe|manage|edit|settings|jobs?|"
                       r"view all|see all|alle jobs|mehr|easy apply)\b", re.I)


def _site(sender: str):
    s = sender.lower()
    return next((v for k, v in SITES.items() if k in s), None)


def parse_alert(html: str, site: str, link_rx: re.Pattern) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=True):
        href, title = a["href"], re.sub(r"\s+", " ", a.get_text(" ")).strip()
        if not link_rx.search(href) or not (5 <= len(title) <= 140) or SKIP_TEXT.match(title):
            continue
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        # company / location usually sit in the same table cell or block as the title
        block = a.find_parent(["td", "div", "li", "table"])
        ctx = re.sub(r"\s+", " ", block.get_text(" ")).strip() if block else ""
        ctx = ctx.replace(title, "", 1).strip(" -·|")[:300]
        parts = [p.strip() for p in re.split(r"\s[-·|–]\s|\n", ctx) if p.strip()]
        out.append(Job(source=f"alert:{site}", company=parts[0][:80] if parts else site,
                       title=title, location=" ".join(parts[1:3])[:120] if len(parts) > 1 else ctx[:120],
                       url=href, description=ctx))
    return out


def fetch_alerts(mark_read: bool = True) -> list[Job]:
    user = (os.environ.get("ALERTS_USER") or os.environ.get("SMTP_USER") or "").strip()
    pw = (os.environ.get("ALERTS_PASSWORD") or os.environ.get("SMTP_PASSWORD") or "").strip()
    if not (user and pw):
        raise RuntimeError("no mailbox credentials set")
    host = os.environ.get("IMAP_HOST", "imap.gmail.com")
    jobs = []
    with imaplib.IMAP4_SSL(host) as M:
        M.login(user, pw)
        M.select("INBOX")
        _, data = M.search(None, "UNSEEN")
        for num in data[0].split():
            _, msg_data = M.fetch(num, "(BODY.PEEK[])")
            msg = email.message_from_bytes(msg_data[0][1])
            sender = str(make_header(decode_header(msg.get("From", ""))))
            site = _site(sender)
            if not site:
                continue  # not a job alert — leave it untouched and unread
            html = ""
            for part in msg.walk():
                if part.get_content_type() == "text/html":
                    html += part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
            found = parse_alert(html, *site)
            log.info("%s alert: %d jobs", site[0], len(found))
            jobs += found
            if mark_read:
                M.store(num, "+FLAGS", "\\Seen")
    return jobs
