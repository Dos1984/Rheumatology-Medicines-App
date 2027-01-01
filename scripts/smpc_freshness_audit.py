"""Read-only regulatory source monitoring; no changes to clinical content."""
import datetime
import hashlib
import json
import pathlib
import re
import urllib.request
import urllib.parse
from collections import Counter
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parents[1]
MASTER = ROOT / "data/regulatory-master.json"
OUT = ROOT / "data/quarterly-regulatory-audit.json"
POLICY = ("Quarterly regulatory audit only. Never auto-publish prescribing changes. "
          "Changed/uncertain records require clinical review before promotion to the live app.")
DATE = r"(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+\d{4})"
DATE_PATTERNS = [
    r"Summary of Product Characteristics last updated on medicines\.ie:\s*" + DATE,
    r"\bLast updated:\s*" + DATE,
    r"This page was last updated on\s*" + DATE,
]


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
        self.pdf_paths = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        path = dict(attrs).get("data-pdf-url")
        if path:
            self.pdf_paths.append(path)

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def normalise_date(value):
    if not value:
        return None
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.datetime.strptime(value.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    return None


def parse_html(html):
    parser = VisibleText()
    parser.feed(html)
    return parser


def extract_dates(html):
    visible = " ".join(" ".join(parse_html(html).parts).split())
    # Prefer the explicitly labelled SmPC update date over a generic page date.
    for pattern in DATE_PATTERNS:
        dates = {normalise_date(m.group(1)) for m in re.finditer(pattern, visible, re.I)}
        dates.discard(None)
        if dates:
            return next(iter(dates)) if len(dates) == 1 else None
    return None


def linked_spc(html, page_url):
    """Follow only one explicit medicines.ie SPC viewer URL on the same origin."""
    page = urllib.parse.urlsplit(page_url)
    if page.hostname not in {"medicines.ie", "www.medicines.ie"} or page.scheme != "https":
        return None
    paths = set()
    for path in parse_html(html).pdf_paths:
        target = urllib.parse.urljoin(page_url, path)
        parsed = urllib.parse.urlsplit(target)
        if (parsed.scheme == "https" and parsed.netloc == page.netloc
                and "/document/spc/" in parsed.path and parsed.path.endswith("/file")):
            paths.add(target)
    return next(iter(paths)) if len(paths) == 1 else None


def key(row):
    return (row.get("active_ingredient"), row.get("brand_product"),
            row.get("source_url"))


def fetch(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": "RheumatologyMedicinesQuarterlyAudit/2.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read(), response.headers.get("Content-Type", ""), response.geturl()


def audit_record(record, previous, fetch_source=fetch):
    row = {field: record.get(field) for field in
           ("active_ingredient", "brand_product", "source_url", "source_type", "regulatory_status")}
    row["checked_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    row["observed_update_text"] = None
    url = row["source_url"]
    if not url:
        row["status"] = "exception-no-current-source"
        return row
    try:
        body, content_type, final_url = fetch_source(url)
        row["resolved_url"] = final_url
        if not body:
            raise ValueError("Empty response")
        # A redirect is observable, not proof the destination is equivalent.
        if body.startswith(b"%PDF-"):
            row["source_format"] = "pdf"
            row["document_sha256"] = hashlib.sha256(body).hexdigest()
        elif "pdf" in content_type.lower():
            raise ValueError("Expected PDF signature missing")
        elif "html" in content_type.lower() or body.lstrip().startswith(b"<"):
            row["source_format"] = "html"
            html = body.decode("utf-8", "replace")
            row["observed_update_text"] = extract_dates(html)
            document_url = linked_spc(html, final_url)
            if document_url:
                row["document_url"] = document_url
                document, _, document_final = fetch_source(document_url)
                row["document_resolved_url"] = document_final
                if not document.startswith(b"%PDF-"):
                    raise ValueError("Linked SPC PDF signature missing")
                row["document_sha256"] = hashlib.sha256(document).hexdigest()
        else:
            row["source_format"] = "other"

        # Only compare the same product and URL from a successful prior check.
        prior = previous.get(key(row), {})
        if prior.get("status") in {"check-failed", "exception-no-current-source"}:
            prior = {}
        # Do not silently carry forward a previous baseline when retrieval fails,
        # the URL is changed, a redirect changes, or an observation disappears.
        if prior.get("resolved_url") and prior["resolved_url"] != final_url:
            row["status"] = "source-redirect-changed-review"
        elif row.get("document_sha256"):
            before = prior.get("document_sha256")
            row["previous_document_sha256"] = before
            row["status"] = ("document-url-changed-review" if prior.get("document_url") and prior.get("document_url") != row.get("document_url") else
                             "document-baseline-captured-review" if not before else
                             "document-bytes-changed-review" if before != row["document_sha256"]
                             else "document-bytes-unchanged-review")
        elif row["observed_update_text"]:
            before = normalise_date(prior.get("observed_update_text"))
            row["previous_observed_update_text"] = before
            row["status"] = ("date-baseline-captured-review" if not before else
                             "source-date-changed-review" if before != row["observed_update_text"]
                             else "source-date-unchanged-review")
        else:
            row["status"] = "reachable-manual-review"
    except Exception as exc:
        row["status"] = "check-failed"
        row["error"] = str(exc)[:300]
    return row


def main(master=MASTER, out=OUT, fetch_source=fetch):
    data = json.loads(master.read_text())
    previous = {}
    if out.exists():
        previous = {key(row): row for row in json.loads(out.read_text()).get("results", [])}
    results = [audit_record(record, previous, fetch_source) for record in data.get("records", [])]
    summary = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "policy": POLICY,
        "source_hierarchy": data.get("source_hierarchy", []),
        "status_counts": dict(sorted(Counter(row["status"] for row in results).items())),
        "results": results,
    }
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"Audited {len(results)} canonical regulatory records. Review all source change signals and uncertainties; no status establishes clinical verification.")
    print(json.dumps(summary["status_counts"], sort_keys=True))
    return summary


if __name__ == "__main__":
    main()
