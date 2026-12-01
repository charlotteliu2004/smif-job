"""SMIF Job Bot: posts new finance internship and new grad listings to Slack.

Reads the SimplifyJobs Summer 2027 internship list and New Grad list, keeps
the finance and quant roles, and posts any it hasn't posted before to Slack.
Runs inside GitHub Actions (see .github/workflows/job-bot.yml).
"""

import json
import os
import re
import time
import urllib.request

# Each source: name -> (label shown in Slack, listings file URL)
SOURCES = {
    "internships": (
        "Internship",
        "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/"
        "dev/.github/scripts/listings.json",
    ),
    "new_grad": (
        "New grad",
        "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/"
        "dev/.github/scripts/listings.json",
    ),
}
SEEN_FILE = "seen.json"
WEBHOOK_URL = os.environ.get("SLACK_WEBHOOK_URL", "")
DRY_RUN = os.environ.get("DRY_RUN") == "1"  # print instead of posting
TEST_POST = os.environ.get("TEST_POST") == "true"  # post the newest finance job once, as a test

# Which roles count as "finance". Edit these to change what gets posted.
FINANCE_CATEGORIES = {"Quant", "Quantitative Finance"}
FINANCE_KEYWORDS = re.compile(
    r"\b(investment|banking|asset management|wealth|sales (?:&|and) trading|"
    r"trading|trader|equity|capital markets|private equity|venture capital|"
    r"hedge fund|portfolio|finance|financial|m&a|mergers|credit|"
    r"fixed income|treasury|risk)\b",
    re.IGNORECASE,
)
# Skip tech roles even at finance firms (the Simplify lists are tech-heavy).
EXCLUDE_KEYWORDS = re.compile(
    r"\b(software|engineer|engineering|developer|development program|"
    r"machine learning|ml|ai|technology|technical|tech|devops|infrastructure|"
    r"hardware|data scientist|data engineer|cyber|security|it|cloud|"
    r"product manager|ux|designer|trading cards)\b",
    re.IGNORECASE,
)
MAX_AGE_DAYS = 3        # ignore old listings that were just edited
MAX_POSTS_PER_RUN = 25  # safety cap so a bad update can't flood the channel


def fetch_listings(url):
    req = urllib.request.Request(url, headers={"User-Agent": "smif-job-bot"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


GRAD_ONLY_TITLE = re.compile(
    r"\b(ph\.?d|postdoc\w*|post-doc\w*|predoc\w*|pre-doc\w*|doctoral|mba|master'?s)\b",
    re.IGNORECASE,
)


def grad_only(job):
    """True if the role isn't open to bachelor's students (master's/PhD/MBA only)."""
    degrees = set(job.get("degrees") or [])
    if degrees and "Bachelor's" not in degrees:
        return True
    return bool(GRAD_ONLY_TITLE.search(job.get("title", "")))


def is_finance(job):
    title = job.get("title", "")
    if EXCLUDE_KEYWORDS.search(title) or grad_only(job):
        return False
    return job.get("category") in FINANCE_CATEGORIES or bool(FINANCE_KEYWORDS.search(title))


# Tags people can search for in Slack. A job can get more than one.
ROLE_TAGS = [
    ("ib-role", r"investment bank|\bib\b|m&a|mergers|capital markets|leveraged finance|"
                r"restructuring|corporate finance|ecm|dcm|coverage"),
    ("am-role", r"asset management|investment management|wealth|portfolio manag|"
                r"investment analyst|\bfunds?\b|equity research"),
    ("trading-role", r"trading|trader|sales (?:&|and) trading|\bmarkets\b|structuring"),
    ("pe-vc-role", r"private equity|venture|growth equity|private credit"),
    ("consulting-role", r"consult|advisory"),
    ("quant-role", r"quant"),
]
US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV "
    "NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC"
).split()
US_NAMES = {"NYC", "SF", "LA", "South SF", "Remote in USA", "United States", "USA", "US",
            "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut",
            "Delaware", "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa",
            "Kansas", "Kentucky", "Louisiana", "Maine", "Maryland", "Massachusetts", "Michigan",
            "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
            "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina",
            "North Dakota", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Rhode Island",
            "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
            "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming"}


def is_us(location):
    loc = location.strip()
    return loc in US_NAMES or loc.split(", ")[-1] in US_STATES


def job_tags(job):
    title = job.get("title", "")
    tags = [tag for tag, pattern in ROLE_TAGS if re.search(pattern, title, re.IGNORECASE)]
    if job.get("category") in FINANCE_CATEGORIES and "quant-role" not in tags:
        tags.append("quant-role")
    if not tags:
        tags.append("finance-role")
    locations = job.get("locations") or []
    if any(is_us(l) for l in locations):
        tags.append("us-role")
    if locations and not all(is_us(l) for l in locations):
        tags.append("intl-role")
    return tags


COLORS = {"Internship": "#2E6FD8", "New grad": "#1D9E75"}
ICONS = {"Internship": ":briefcase:", "New grad": ":mortar_board:"}


def slack_message(job, kind):
    locations = job.get("locations") or ["Not listed"]
    where = ", ".join(locations[:3])
    if len(locations) > 3:
        where += f" +{len(locations) - 3} more"
    tag = "Quant" if job.get("category") in FINANCE_CATEGORIES else "Finance"
    company = job.get("company_name", "Unknown company")
    title = job.get("title", "Role")
    posted = time.strftime("%b %d", time.gmtime(job.get("date_posted", time.time())))

    fields = [
        {"type": "mrkdwn", "text": f"*Location*\n{where}"},
        {"type": "mrkdwn", "text": f"*Type*\n{kind} · {tag}"},
    ]
    terms = [t for t in (job.get("terms") or []) if t and t != "N/A"]
    if terms:
        fields.append({"type": "mrkdwn", "text": f"*Term*\n{', '.join(terms[:3])}"})
    degrees = list(dict.fromkeys(job.get("degrees") or []))  # drop duplicates
    if degrees:
        fields.append({"type": "mrkdwn", "text": f"*Degree*\n{', '.join(degrees)}"})
    if job.get("sponsorship") == "Does Not Offer Sponsorship":
        fields.append({"type": "mrkdwn", "text": "*Sponsorship*\nNot offered"})
    elif job.get("sponsorship") == "U.S. Citizenship is Required":
        fields.append({"type": "mrkdwn", "text": "*Citizenship*\nU.S. citizens only"})

    tags = "  ".join(f"`{t}`" for t in job_tags(job))
    return {
        "text": f"{kind}: {company} · {title}",  # notification preview
        "blocks": [  # small searchable tag line above the card
            {"type": "context", "elements": [{"type": "mrkdwn", "text": f":label: {tags}"}]}
        ],
        "attachments": [{
            "color": COLORS.get(kind, "#888780"),
            "blocks": [
                {"type": "header", "text": {"type": "plain_text", "emoji": True,
                                            "text": f"{ICONS.get(kind, '')} {company}"[:150]}},
                {"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*"}},
                {"type": "section", "fields": fields},
                {"type": "actions", "elements": [{
                    "type": "button", "style": "primary",
                    "text": {"type": "plain_text", "text": "Apply now"},
                    "url": job["url"],
                }]},
                {"type": "context", "elements": [
                    {"type": "mrkdwn", "text": f"Posted {posted} · via Simplify"}]},
            ],
        }],
    }


def post_to_slack(payload):
    req = urllib.request.Request(
        WEBHOOK_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def load_seen():
    if not os.path.exists(SEEN_FILE):
        return {}
    with open(SEEN_FILE) as f:
        data = json.load(f)
    if isinstance(data, list):  # older format: internships only
        return {"internships": set(data)}
    return {name: set(ids) for name, ids in data.items()}


def main():
    if not WEBHOOK_URL and not DRY_RUN:
        raise SystemExit("SLACK_WEBHOOK_URL is not set.")

    if TEST_POST:
        # Test: post the finance roles added in the last 24 hours (both lists).
        day_ago = time.time() - 86400
        recent = []
        for name, (kind, url) in SOURCES.items():
            for j in fetch_listings(url):
                if (j.get("id") and j.get("url") and j.get("active")
                        and is_finance(j) and j.get("date_posted", 0) >= day_ago):
                    recent.append((j, kind))
        recent.sort(key=lambda pair: pair[0].get("date_posted", 0))
        for job, kind in recent[:MAX_POSTS_PER_RUN]:
            payload = slack_message(job, kind)
            payload["text"] = "[Test] " + payload["text"]
            payload["attachments"][0]["blocks"][-1]["elements"][0]["text"] += " · Test post"
            if DRY_RUN:
                print("WOULD POST TEST:", payload["text"])
            else:
                post_to_slack(payload)
                time.sleep(1.1)
        print(f"Sent {len(recent[:MAX_POSTS_PER_RUN])} test post(s) from the last 24 hours.")
        return

    seen = load_seen()
    cutoff = time.time() - MAX_AGE_DAYS * 86400
    posted = 0

    for name, (kind, url) in SOURCES.items():
        listings = fetch_listings(url)
        finance_jobs = [j for j in listings if j.get("id") and j.get("url") and is_finance(j)]

        # First time seeing this source: remember what's already up, post nothing,
        # so the channel doesn't get hundreds of old listings at once.
        if name not in seen:
            seen[name] = {j["id"] for j in finance_jobs}
            print(f"{kind}: first run, saved {len(finance_jobs)} existing listings, posted nothing.")
            continue

        new_jobs = [
            j for j in finance_jobs
            if j["id"] not in seen[name]
            and j.get("active")
            and j.get("is_visible", True)
            and j.get("date_posted", 0) >= cutoff
        ]
        new_jobs.sort(key=lambda j: j.get("date_posted", 0))

        for job in new_jobs[: max(0, MAX_POSTS_PER_RUN - posted)]:
            payload = slack_message(job, kind)
            if DRY_RUN:
                print("WOULD POST:", payload["text"])
            else:
                post_to_slack(payload)
                time.sleep(1.1)  # Slack allows about 1 message per second
            posted += 1

        # Remember skipped and older ones too, so they never post later.
        seen[name].update(j["id"] for j in finance_jobs)

    with open(SEEN_FILE, "w") as f:
        json.dump({name: sorted(ids) for name, ids in seen.items()}, f, indent=0)
    print(f"Posted {posted} new listing(s).")


if __name__ == "__main__":
    main()
