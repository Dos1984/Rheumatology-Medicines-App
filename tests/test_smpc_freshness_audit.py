import json
import unittest
from scripts import smpc_freshness_audit as audit

RECORD = {"active_ingredient": "Example", "brand_product": "Example pen",
          "source_url": "https://example.test/spc"}


def response(body, ctype="text/html", url=RECORD["source_url"]):
    return lambda _: (body, ctype, url)


def run(body, prior=None, ctype="text/html", url=RECORD["source_url"]):
    return audit.audit_record(RECORD, prior or {}, response(body, ctype, url))


class AuditTests(unittest.TestCase):
    def test_date_extraction_and_normalisation(self):
        old = run(b"<div>Summary of Product Characteristics last updated on medicines.ie: <b>02/01/2025</b></div>")
        self.assertEqual(old["observed_update_text"], "2025-01-02")
        self.assertEqual(old["status"], "date-baseline-captured-review")
        prior = {audit.key(old): old}
        self.assertEqual(run(b"Last updated: 2 January 2025", prior)["status"], "source-date-unchanged-review")
        self.assertEqual(run(b"Last updated: 03/01/2025", prior)["status"], "source-date-changed-review")

    def test_no_date_and_ambiguous_dates(self):
        for body in (b"<b>Product</b>", b"Last updated: 01/01/2025 Last updated: 02/01/2025",
                     b"<script>Last updated: 01/01/2025</script>", b"Last updated: 31/02/2025"):
            self.assertEqual(run(body)["status"], "reachable-manual-review")

    def test_pdf_baseline_and_byte_changes(self):
        old = run(b"%PDF-1.7 old", ctype="application/pdf")
        self.assertEqual(old["status"], "document-baseline-captured-review")
        prior = {audit.key(old): old}
        self.assertEqual(run(b"%PDF-1.7 old", prior, "application/pdf")["status"], "document-bytes-unchanged-review")
        self.assertEqual(run(b"%PDF-1.7 new", prior, "application/pdf")["status"], "document-bytes-changed-review")
        self.assertEqual(run(b"not PDF", ctype="application/pdf")["status"], "check-failed")

    def test_linked_spc_document(self):
        record = dict(RECORD, source_url="https://medicines.ie/medicines/example/spc")
        path = "/medicines/example/document/spc/123/file"
        html = ('<div data-pdf-url="' + path + '"></div>').encode()
        def get(url):
            if url == record["source_url"]:
                return html, "text/html", url
            self.assertEqual(url, "https://medicines.ie" + path)
            return b"%PDF-1.7 document", "application/pdf", url
        row = audit.audit_record(record, {}, get)
        self.assertEqual(row["status"], "document-baseline-captured-review")
        self.assertEqual(row["document_url"], "https://medicines.ie" + path)
        self.assertIsNone(audit.linked_spc('<div data-pdf-url="https://other.test/document/spc/123/file"></div>', record["source_url"]))

    def test_failed_or_changed_source_never_compares_stale_baseline(self):
        old = run(b"Last updated: 02/01/2025")
        self.assertEqual(run(b"Last updated: 02/01/2025", {audit.key(old): old},
                             url="https://example.test/other")["status"], "source-redirect-changed-review")
        self.assertEqual(run(b"Last updated: 02/01/2025",
                             {audit.key(old): dict(old, status="check-failed")})["status"], "date-baseline-captured-review")
        changed = dict(RECORD, source_url="https://example.test/new")
        self.assertEqual(audit.audit_record(changed, {audit.key(old): old},
                         response(b"Last updated: 02/01/2025"))["status"], "date-baseline-captured-review")

    def test_fetch_failure_and_missing_url(self):
        def fail(_):
            raise OSError("HTTP 404")
        self.assertEqual(audit.audit_record(RECORD, {}, fail)["status"], "check-failed")
        self.assertEqual(audit.audit_record(dict(RECORD, source_url=None), {}, fail)["status"],
                         "exception-no-current-source")

    def test_snapshot_entry_point_with_previous_report(self):
        class MemoryFile:
            def __init__(self, value):
                self.value = value
            def exists(self):
                return self.value is not None
            def read_text(self):
                return self.value
            def write_text(self, value):
                self.value = value
        master = MemoryFile(json.dumps({"records": [RECORD]}))
        out = MemoryFile(None)
        one = audit.main(master, out, response(b"Last updated: 2/1/2025"))
        self.assertEqual(one["status_counts"], {"date-baseline-captured-review": 1})
        two = audit.main(master, out, response(b"Last updated: 3/1/2025"))
        self.assertEqual(two["status_counts"], {"source-date-changed-review": 1})
        self.assertEqual(json.loads(out.value), two)
        self.assertEqual(json.loads(master.value), {"records": [RECORD]})
        self.assertIn("Never auto-publish", two["policy"])


if __name__ == "__main__":
    unittest.main()
