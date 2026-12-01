"""SMIF Job Bot: posts new finance internship listings to Slack.

Reads the SimplifyJobs Summer 2027 internship list, keeps the finance and
quant roles, and posts any it hasn't posted before to a Slack channel.
Runs inside GitHub Actions (see .github/workflows/job-bot.yml).
"""

import json
import os
import re
import time
import urllib.request

LISTINGS_URL = (
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/"
    "dev/.github/scripts/listings.json"
)
SEEN_FILE = "seen.json"
WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"  # print instead of posting

# Which roles count as "finance". Edit these to change what gets posted.
FINANCE_CATEGORIES = {"Quant", "Quantitative Finance"}
FINANCE_KEYWORDS = re.compile(
    r"\b(investment|banking|asset management|wealth|sales (?:&|and) trading|"
    r"trading|trader|equity|capital markets|private equity|venture capital|"
    r"hedge fund|portfolio|finance|financial|m&a|mergers|credit|"
    r"fixed income|treasury|risk)\b",
    re.IGNORECASE,
)
MAX_AGE_DAYS = 3        # ignore old listings that were just edited
MAX_POSTS_PER_RUN = 25  # safety cap so a bad update can't flood the channel


def fetch_listings():
    req = urllib.request.Request(LISTINGS_URL, headers={"User-Agent": "smif-job-bot"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def is_finance(job):
    return job.get("category") in FINANCE_CATEGORIES or bool(
        FINANCE_KEYWORDS.search(job.get("title", ""))
    )


def slack_message(job):
    locations = job.get("locations") or ["Location not listed"]
    where = ", ".join(locations[:3])
    if len(locations) > 3:
        where += f" +{len(locations) - 3} more"
    tag = "Quant" if job.get("category") in FINANCE_CATEGORIES else "Finance"
    company = job.get("company_name", "Unknown company")
    title = job.get("title", "Internship")
    text = f"*{company}* · {title}\n:round_pushpin: {where}  ·  _{tag}_"
    if job.get("sponsorship") == "Does Not Offer Sponsorship":
        text += "  ·  :passport_control: No sponsorship"
    return {
        "text": f"New internship: {company} · {title}",
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": text},
                "accessory": {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Apply"},
                    "url": job["url"],
                },
            }
        ],
    }


def post_to_slack(payload):
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def main():
    if not WEBHOOK_URL and not DRY_RUN:
        raise SystemExit("SLACK_WEBHOOK_URL is not set.")

    listings = fetch_listings()
    finance_jobs = [j for j in listings if j.get("id") and j.get("url") and is_finance(j)]

    # First run: remember everything that's already up, but don't post it,
    # so the channel doesn't get hundreds of old listings at once.
    if not os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "w") as f:
            json.dump(sorted(j["id"] for j in finance_jobs), f, indent=0)
        print(f"First run: saved {len(finance_jobs)} existing listings, posted nothing.")
        return

    with open(SEEN_FILE) as f:
        seen = set(json.load(f))

    cutoff = time.time() - MAX_AGE_DAYS * 86400
    new_jobs = [
        j for j in finance_jobs
        if j["id"] not in seen
        and j.get("active")
        and j.get("is_visible", True)
        and j.get("date_posted", 0) >= cutoff
    ]
    new_jobs.sort(key=lambda j: j.get("date_posted", 0))

    posted = 0
    for job in new_jobs[:MAX_POSTS_PER_RUN]:
        payload = slack_message(job)
        if DRY_RUN:
            print("WOULD POST:", payload["text"])
        else:
            post_to_slack(payload)
            time.sleep(1.1)  # Slack allows about 1 message per second
        seen.add(job["id"])
        posted += 1

    # Remember skipped and older ones too, so they never post later.
    seen.update(j["id"] for j in finance_jobs)
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f, indent=0)
    print(f"Posted {posted} new listing(s).")


if __name__ == "__main__":
    main()
