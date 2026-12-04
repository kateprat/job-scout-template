# Job Scout

Scans job boards, RSS feeds, company career pages and your job-alert emails (Indeed, Glassdoor,
LinkedIn, jobs.ch) on a schedule, scores every new posting against **your** CV, and emails you a
digest with a **tailored CV (PDF) for each strong match**. Free: it runs on GitHub Actions, with no AI
or paid API.

## How it works

1. **Collect**: Adzuna job search, Remotive, RSS feeds, company portals (Greenhouse, Lever, Ashby, SmartRecruiters, Workday), careers pages scanned like a feed, and job-alert emails → `config/sources.yaml`
2. **Filter**: keywords and location rules per search track; postings already seen are skipped
3. **Score 0–100**: your skills found in the posting, title fit, similarity to your CV, and location, minus points for titles above your `seniority`, "PhD required", many years asked, other required languages, visa, and a workload (%) outside your range
4. **Tailor**: your CV bullets and skills are reordered by relevance and a matching summary is picked. Reserve bullets/skills (`optional: true`) appear only when the posting is about them, and are dropped again if the CV runs over one page. German postings use `cv/master_cv.de.yaml` if you have one. The photo is left out when the ad or country asks for none. Nothing is reworded or added
5. **Email**: HTML digest with which of the posting's keywords your CV covers and which it's missing, plus per match a tailored CV as PDF, editable Word (.docx), and with `cv.ats_variant: true` also a plain one-column ATS PDF

## Set it up for yourself (about 30 minutes)

You need a free GitHub account.

### 1. Make your own private copy
Click **Use this template → Create a new repository**, choose **Private**, and name it, e.g. `job-scout`.
(If you got this as a zip: create a new private repo and upload all files.)

### 2 + 3, the easy way: fill in the setup form
In your copy, go to **Issues → New issue → Set up my job search**, fill it in and submit.
A few minutes later the scout writes your CV file and search settings and replies on the issue with a summary.
Edit the issue to change your answers; the files update again. (Only you and collaborators can trigger this.)
Then check `cv/master_cv.yaml` and `config/profile.yaml` once and fine-tune by hand if you like (steps 2–4 below).

### 2. Put in your CV: `cv/master_cv.yaml`
Replace the example person with your own facts: experience bullets, education, skills, languages.
Write 2–3 **summary variants** (e.g. `default`, `research`, or one per search track).
Only true facts: the tailored CVs only reorder what is in this file.

### 3. Describe your search: `config/profile.yaml`
- `home`: your city (and towns you'd commute to), your country, and where you can work without a visa
- `tracks`: one block per kind of job you want. For each:
  - `location: home` (near you, or remote) or `location: anywhere`
  - `include_keywords` / `title_terms`: words in the job titles you want
  - `domain_keywords` (optional): the posting must be about this field (e.g. ocean, health, climate)
  - `summary_variant` (optional): which summary from your CV to use
- `skill_terms`: your skills and how much each counts (1–3)
- `exclude_title_keywords`: titles you never want
- `seniority`: `junior`, `mid` or `senior`, which decides which titles lose points
- `workload` (optional): e.g. `{min: 80, max: 100}` for the % you want
- `cv`: photo rules and whether to attach .docx files
- `matching.min_score`: raise it for fewer but better matches

### 4. Choose where to look: `config/sources.yaml`
Adjust the Adzuna countries and search words, and add the career pages of companies you like
(instructions at the top of the file).

### 5. Accounts and secrets
1. **Adzuna** (free): register at developer.adzuna.com. The dashboard shows the *Application ID* and *Application Key*.
2. **A separate Gmail just for the scout** (e.g. `yourname.jobscout@gmail.com`). It sends you the digest and receives job alerts, so your personal inbox is never accessed. Turn on 2-Step Verification, then create an app password at myaccount.google.com/apppasswords.
3. Optional: on Indeed, Glassdoor, LinkedIn or jobs.ch, set up job alerts sent to the scout Gmail.
4. In your repo: **Settings → Secrets and variables → Actions → New repository secret**:

   | Name | Value |
   |---|---|
   | `ADZUNA_APP_ID` | Adzuna Application ID |
   | `ADZUNA_APP_KEY` | Adzuna Application Key |
   | `SMTP_USER` | the scout Gmail address |
   | `SMTP_PASSWORD` | its 16-character app password |
   | `MAIL_TO` | your personal email address |

### 6. Run it
**Actions → Job Scout → Run workflow** (tick *Dry run* for a test; results are a download on the run page).
Tick **Forget already-sent jobs** to get earlier jobs emailed again (e.g. after improving your CV).
Set **Max tailored CVs** to limit how many CVs one run makes.

### 7. Run it automatically (optional)
Nothing runs on its own until you pick one of these. Without either, the scout only runs when you click *Run workflow*.

**Option A, GitHub only (simplest).** In `.github/workflows/scout.yml`, remove the `#` in front of `schedule:` and the
`- cron:` lines, and set your times, e.g. daily (`"43 5 * * *"`) or weekly on Mondays (`"43 5 * * 1"`).
Times are in UTC (Zurich is UTC+1 in winter, UTC+2 in summer). GitHub sometimes starts scheduled runs late or skips
them, so keep the later backup lines: a backup only runs if no run succeeded in the last 20 hours, so you never get
two emails.

**Option B, exact times (free, more reliable).** A free [cron-job.org](https://cron-job.org) account starts the run
on time, in your own time zone:
1. GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
   Repository access: only your scout repo. Permissions: **Actions: Read and write**. Copy the token.
2. On cron-job.org, set your time zone in Settings, then *Create cronjob*:
   - URL: `https://api.github.com/repos/YOUR-USERNAME/YOUR-REPO/actions/workflows/scout.yml/dispatches`
   - Schedule: *Custom*, your weekdays and time
   - *Advanced* tab: request method **POST**, request body `{"ref":"main"}`, and these headers
     (key without a colon, then value):

     | Key | Value |
     |---|---|
     | `Authorization` | `Bearer YOUR-TOKEN` (the word Bearer, a space, the token) |
     | `Accept` | `application/vnd.github+json` |
     | `X-GitHub-Api-Version` | `2022-11-28` |
     | `Content-Type` | `application/json` |
   - *Notifications* tab: switch on "execution of the cronjob fails" (after 1 failure) and
     "the cronjob will be disabled because of too many failures"
3. Click *Test run* (bottom of the job editor, next to *Save*): cron-job.org should show `204`, and a new
   run appears under *Actions* in GitHub (it does a full run and emails you).
4. In `scout.yml`, uncomment `schedule:` and only the backup `- cron:` lines (not the first one), so GitHub steps in
   if cron-job.org ever misses a run.

## Notes

- Free: a run takes about 5 minutes; private repos get 2,000 free GitHub Actions minutes per month.
- LinkedIn, Indeed and Glassdoor are not scraped (their terms forbid it); use their email alerts instead.
- The email lists sources that failed or found nothing, so you can fix or remove them.

---

Created with help of AI.
