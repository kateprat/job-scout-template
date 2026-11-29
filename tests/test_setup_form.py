import yaml

from scout import prefilter, setup_from_issue as S
from scout.sources import Job

BODY = """### Full name

Maria Muster

### Title under your name

Marine Biologist · MSc

### Email for your CV

maria@example.com

### Phone (optional)

_No response_

### Address or city for your CV

Bern

### Citizenship / work permits

Swiss citizen

### LinkedIn URL (optional)

_No response_

### Short profile (2–3 sentences, shown at the top of your CV)

Marine biologist with fieldwork experience.

### Job titles you want (one per line)

Research Assistant
Data Analyst

### Where you live, and towns you'd commute to (comma-separated)

Bern, Thun

### Your country

Switzerland

### Your country for the job search

ch

### Remote work

Fine, also outside my area

### Optional: a field you'd move anywhere for (keywords, one per line)

ocean
marine

### Optional: countries you'd move to for that field (search codes, comma-separated)

gb, nl

### Optional: countries/regions where you can work without a visa

Switzerland, EU

### Optional: words in job titles you never want (one per line)

_No response_

### Work experience

```markdown
## Research Assistant | Example Institute | Kiel | 2022 – 2024
- Collected plankton samples on research cruises
- Analysed data in R
```

### Education

```markdown
## MSc Marine Biology | University of Bergen | 2020 – 2022
Thesis: Plankton dynamics
```

### Skills (one group per line, `Group: item, item, item`)

```markdown
Programming: R, Python
Field: Sampling, Microscopy
```

### Languages (one per line)

German – native
English – fluent

### Interests (optional, comma-separated)

Diving, hiking

### Optional: publications (one per line; **bold** your name, *italic* journal)

_No response_
"""


def test_form_to_files():
    f = S.parse_form(BODY)
    cv = S.build_cv(f)
    assert cv["name"] == "Maria Muster" and cv["contact"]["phone"] == ""
    assert cv["experience"][0]["org"] == "Example Institute" and len(cv["experience"][0]["bullets"]) == 2
    assert cv["education"][0]["note"] == "Thesis: Plankton dynamics"
    assert cv["skills"][0] == {"id": "programming", "label": "Programming", "items": ["R", "Python"]}
    base = yaml.safe_load(open("tests/fixtures/profile.yaml"))
    prof = S.build_profile(f, cv, base)
    assert set(prof["tracks"]) == {"main", "field"} and prof["tracks"]["field"]["location"] == "anywhere"
    src = S.build_sources(f, prof, {"companies": [{"type": "page"}]})
    assert src["adzuna"][0] == {"country": "ch", "queries": ["Research Assistant", "Data Analyst"]}
    assert {a["country"] for a in src["adzuna"]} == {"ch", "gb", "nl"} and src["companies"] == []
    # the generated profile actually works with the filter
    job = Job("t", "Uni", "Data Analyst", "Bern", "u", "data analysis with R and Python")
    assert prefilter.classify(job, prof)["track"] == "main"
    ocean = Job("t", "Lab", "Marine Data Analyst", "Plymouth, UK", "u", "ocean marine data analysis R")
    assert prefilter.classify(ocean, prof)["track"] in ("field", "main")
