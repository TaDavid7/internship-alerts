"""Post new Simplify internship listings to a Discord channel."""
import json
import os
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
CATEGORIES = ["Software", "AI/ML"]
# A location must contain one of these (e.g. "CA", "Remote", "New York").
# Empty list = anywhere.
LOCATIONS = []
# Skip roles that require U.S. citizenship.
SKIP_CITIZENSHIP_REQUIRED = False
# -----------------------------------------------------------------------

WEBHOOK = os.environ.get("DISCORD_WEBHOOK", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"
# Discord blocks Python's default user agent, so set our own.
HEADERS = {"User-Agent": "internship-alerts/1.0", "Content-Type": "application/json"}


def wanted(job):
    if not (job.get("active") and job.get("is_visible", True)):
        return False
    if CATEGORIES and not any(c.lower() in (job.get("category") or "").lower() for c in CATEGORIES):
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


def send(lines):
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
        send([f"🆕 **{len(hits)} new internship(s)**"] + [fmt(j) for j in hits])

    print(f"{len(new)} new listings, {len(hits)} matched filters")
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen | {j["id"] for j in jobs}), f)


if __name__ == "__main__":
    main()
