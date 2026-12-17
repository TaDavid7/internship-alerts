"""Send new Simplify internship listings to a Google Sheet (newest on top) and/or Discord."""
import json
import os
import re
import time
import urllib.request

LISTINGS_URL = (
    "https://raw.githubusercontent.com/SimplifyJobs/"
    "Summer2027-Internships/dev/.github/scripts/listings.json"
)
SEEN_FILE = "seen.json"

# ---- Filters: edit these ----------------------------------------------
# Category must contain one of these (e.g. "Software", "AI/ML", "Quant",
# "Hardware", "Product"). Empty list = all categories.
CATEGORIES = []
# Only roles with at least one U.S. (or plain "Remote") location.
US_ONLY = True
# Only roles open to undergrads. Roles that list no degree are kept,
# since many undergrad postings leave it blank.
UNDERGRAD_ONLY = True
# A location must contain one of these (e.g. "CA", "Remote", "New York").
# Empty list = anywhere.
LOCATIONS = []
# Skip roles that require U.S. citizenship.
SKIP_CITIZENSHIP_REQUIRED = False
# -----------------------------------------------------------------------

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
    "PR": "Puerto Rico",
}
US_NAMES = {
    "nyc", "sf", "la", "south sf", "united states", "usa", "us",
    "remote", "remote in usa", "remote in us",
} | {name.lower() for name in STATES.values()}


def is_us(loc):
    loc = loc.strip()
    m = re.search(r",\s*([A-Z]{2})$", loc)  # "Austin, TX" (but not "London, UK")
    if m:
        return m.group(1) in STATES
    low = loc.lower()
    return low in US_NAMES or low.endswith(("united states", "usa"))


def undergrad_ok(job):
    degrees = job.get("degrees") or []
    return not degrees or any(d in ("Bachelor's", "Associate's") for d in degrees)

WEBHOOK = os.environ.get("DISCORD_WEBHOOK", "")
# URL of the Google Apps Script web app attached to your sheet (see sheet.gs).
SHEET_WEBHOOK = os.environ.get("SHEET_WEBHOOK", "")
# Shared secret; must match TOKEN in sheet.gs so strangers can't add rows.
SHEET_TOKEN = os.environ.get("SHEET_TOKEN", "")


def cell(value):
    """Stop listing text from being treated as a spreadsheet formula."""
    value = str(value or "")
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value
DRY_RUN = os.environ.get("DRY_RUN") == "1"
# Discord blocks Python's default user agent, so set our own.
HEADERS = {"User-Agent": "internship-alerts/1.0", "Content-Type": "application/json"}


def wanted(job):
    if not (job.get("active") and job.get("is_visible", True)):
        return False
    if CATEGORIES and not any(c.lower() in (job.get("category") or "").lower() for c in CATEGORIES):
        return False
    if US_ONLY and not any(is_us(l) for l in job.get("locations") or []):
        return False
    if UNDERGRAD_ONLY and not undergrad_ok(job):
        return False
    locs = " | ".join(job.get("locations") or []).lower()
    if LOCATIONS and not any(l.lower() in locs for l in LOCATIONS):
        return False
    if SKIP_CITIZENSHIP_REQUIRED and "citizenship" in (job.get("sponsorship") or "").lower():
        return False
    return True


def fmt(job):
    locs = ", ".join(job.get("locations") or []) or "?"
    # <url> stops Discord from adding a big link preview to every line.
    return f"**{job['company_name']}** — {job['title']} ({locs})\n<{job['url']}>"


def post(text):
    if DRY_RUN:
        print(text, "\n---")
        return
    body = json.dumps({"content": text}).encode()
    while True:
        req = urllib.request.Request(WEBHOOK, data=body, headers=HEADERS, method="POST")
        try:
            urllib.request.urlopen(req)
            time.sleep(1)  # stay well under Discord's rate limit
            return
        except urllib.error.HTTPError as e:
            if e.code == 429:  # rate limited: wait and retry
                time.sleep(float(json.loads(e.read()).get("retry_after", 2)))
            else:
                raise


def to_sheet(jobs):
    """Send rows to the Apps Script web app, which inserts them under the header."""
    if not SHEET_WEBHOOK or not jobs:
        return
    rows = []
    for j in sorted(jobs, key=lambda j: j.get("date_posted", 0), reverse=True):  # newest first
        posted = time.strftime("%Y-%m-%d", time.gmtime(j["date_posted"])) if j.get("date_posted") else ""
        rows.append([cell(v) for v in (
            posted,
            j.get("company_name"),
            j.get("title"),
            ", ".join(j.get("locations") or []),
            j.get("category"),
            j.get("sponsorship"),
            j.get("url"),
        )])
    if DRY_RUN:
        print("Sheet rows:", json.dumps(rows, indent=1))
        return
    body = json.dumps({"token": SHEET_TOKEN, "rows": rows}).encode()
    req = urllib.request.Request(SHEET_WEBHOOK, data=body, headers=HEADERS, method="POST")
    # Apps Script answers with a redirect; urllib follows it and reads the result.
    resp = urllib.request.urlopen(req, timeout=60).read().decode()
    if '"ok":true' not in resp.replace(" ", ""):
        raise RuntimeError(f"Sheet update failed: {resp[:300]}")


def send(lines):
    if not WEBHOOK and not DRY_RUN:
        return  # Discord is optional
    # Discord messages max out at 2000 characters, so batch lines into chunks.
    chunk = ""
    for line in lines:
        if len(chunk) + len(line) + 2 > 1900:
            post(chunk)
            chunk = ""
        chunk += line + "\n\n"
    if chunk:
        post(chunk)


def main():
    req = urllib.request.Request(LISTINGS_URL, headers={"User-Agent": HEADERS["User-Agent"]})
    jobs = json.load(urllib.request.urlopen(req))

    first_run = not os.path.exists(SEEN_FILE)
    seen = set() if first_run else set(json.load(open(SEEN_FILE)))

    new = [j for j in jobs if j["id"] not in seen]
    hits = sorted((j for j in new if wanted(j)), key=lambda j: j.get("date_posted", 0))

    if first_run:
        # Don't flood the channel with every existing listing on the first run.
        send([f"Internship alerts are on. Tracking {len(jobs)} listings; you'll get new ones here."])
    elif hits:
        to_sheet(hits)
        send([f"🆕 **{len(hits)} new internship(s)**"] + [fmt(j) for j in hits])

    print(f"{len(new)} new listings, {len(hits)} matched filters")
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen | {j["id"] for j in jobs}), f)


if __name__ == "__main__":
    main()
