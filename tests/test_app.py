import csv
import io
import os
import sys
import types
import unittest

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

try:
    import flask  # noqa: F401
    HAS_FLASK = True
except ModuleNotFoundError:
    HAS_FLASK = False
    flask_stub = types.ModuleType("flask")

    class _FakeFlask:
        def __init__(self, *args, **kwargs):
            self.config = {}

        def route(self, *args, **kwargs):
            return lambda fn: fn

        def errorhandler(self, *args, **kwargs):
            return lambda fn: fn

    flask_stub.Flask = _FakeFlask
    for name in ("flash", "render_template", "request", "send_file", "session"):
        setattr(flask_stub, name, None)
    sys.modules["flask"] = flask_stub

    werkzeug_stub = types.ModuleType("werkzeug")
    exc_stub = types.ModuleType("werkzeug.exceptions")
    exc_stub.RequestEntityTooLarge = type("RequestEntityTooLarge", (Exception,), {})
    sys.modules["werkzeug"] = werkzeug_stub
    sys.modules["werkzeug.exceptions"] = exc_stub

import app  # noqa: E402


class _FakeUpload:
    def __init__(self, data: bytes, filename: str = "upload.csv"):
        self.stream = io.BytesIO(data)
        self.filename = filename


class TestPrototypeFixes(unittest.TestCase):
    def test_sample_csv_matches_sample_rows(self):
        csv_path = os.path.join(PROJECT_DIR, "data", "sample_dataset.csv")
        with open(csv_path, encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows, app.SAMPLE_ROWS)

    def test_regex_rejects_false_positives(self):
        row = {
            "domain": "fp.onion",
            "html": (
                "<p>twittering</p>"
                "<p>telegrams</p>"
                "<p>box.com/file123</p>"
                "<p>export.me/item</p>"
                "<p>not.me/secret</p>"
                '<a href="https://twitter.com/intent/tweet?text=hi">Tweet</a>'
                '<a href="https://x.com/share">Share</a>'
                "<p>Telegram channel is open</p>"
            ),
        }
        rec = app.extract_record(row)
        self.assertEqual(rec["emails"], [])
        self.assertEqual(rec["telegrams"], [])
        self.assertEqual(rec["twitter"], [])

    def test_regex_extracts_valid_identifiers_and_hrefs(self):
        row = {
            "domain": "valid.onion",
            "html": (
                '<a href="mailto:Support@Example.Test">Email</a>'
                '<a href="https://t.me/s/my_group">TG</a>'
                '<a href="https://x.com/real_user">X</a>'
                "<p>Twitter: @Alt_Handle</p>"
                "<p>Telegram = @Help_Desk</p>"
            ),
        }
        rec = app.extract_record(row)
        self.assertEqual(rec["emails"], ["support@example.test"])
        self.assertEqual(rec["telegrams"], ["help_desk", "my_group"])
        self.assertEqual(rec["twitter"], ["alt_handle", "real_user"])

    def test_duplicate_domains_are_merged_without_self_pairs(self):
        rows = [
            {"domain": "dup.onion", "html": "<p>admin@x.test</p><footer>One</footer>"},
            {"domain": "DUP.ONION", "html": "<p>other@y.test</p>"},
            {"domain": "peer.onion", "html": "<p>other@y.test</p><footer>Two</footer>"},
        ]
        records, clusters, evidence, verification, links = app.run_analysis(rows, "S7")
        self.assertEqual(len(records), 2)
        self.assertEqual(clusters, [["dup.onion", "peer.onion"]])
        self.assertEqual(len(verification), 1)
        self.assertNotEqual(verification[0]["a"], verification[0]["b"])
        self.assertEqual(verification[0]["source_hint"], "similar HTML structure (footer tag)")
        self.assertEqual(len(evidence), 1)
        self.assertEqual(links[0]["detail"], "other@y.test")

    def test_similarity_ignores_html_tags_and_scripts(self):
        r1 = app.extract_record(
            {
                "domain": "a.onion",
                "html": "<html><head><style>.foo{color:red}</style></head><body><script>var common=1;</script><p>Alpha one two</p></body></html>",
            }
        )
        r2 = app.extract_record(
            {
                "domain": "b.onion",
                "html": "<html><head><style>.foo{color:red}</style></head><body><script>var common=1;</script><p>Zebra nine ten</p></body></html>",
            }
        )
        self.assertEqual(app.token_similarity(r1["text"], r2["text"]), 0.0)

    def test_footer_detection_is_case_insensitive_and_allows_attrs(self):
        rows = [
            {"domain": "a.onion", "html": "<FOOTER>hi</FOOTER>"},
            {"domain": "b.onion", "html": '<footer class="main">hi</footer>'},
        ]
        _, _, _, verification, _ = app.run_analysis(rows, "S7")
        self.assertEqual(verification[0]["source_hint"], "similar HTML structure (footer tag)")

    def test_invalid_scenario_falls_back_with_warning(self):
        scenario, warned = app.validate_scenario("S99")
        self.assertEqual(scenario, "S7")
        self.assertTrue(warned)

    def test_csv_upload_validation_and_edge_cases(self):
        # Whitespace headers + BOM + skipped empty domain row
        content = "\ufeff domain , html \n,ignored\nsite-a.onion,<p>a@b.test</p>\n".encode("utf-8")
        rows, skipped = app.read_csv_upload(_FakeUpload(content))
        self.assertEqual(len(rows), 1)
        self.assertEqual(skipped, 1)
        self.assertEqual(rows[0]["domain"], "site-a.onion")

        # Non-UTF-8 bytes
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            app.read_csv_upload(_FakeUpload(b"\xff\xfe\x00\x00"))

        # Empty file
        with self.assertRaisesRegex(ValueError, "empty"):
            app.read_csv_upload(_FakeUpload(b""))

        # Missing required columns
        with self.assertRaisesRegex(ValueError, "domain, html"):
            app.read_csv_upload(_FakeUpload(b"site,body\na.onion,hi\n"))

        # Row limit
        over = "domain,html\n" + "".join(f"s{i}.onion,<p>hi</p>\n" for i in range(app.MAX_ROWS + 1))
        with self.assertRaisesRegex(ValueError, "limit"):
            app.read_csv_upload(_FakeUpload(over.encode("utf-8")))


@unittest.skipUnless(HAS_FLASK, "Flask not installed in this Python environment")
class TestFlaskRoutes(unittest.TestCase):
    def setUp(self):
        app.UPLOAD_STORE.clear()
        app.app.testing = True
        self.client = app.app.test_client()

    def test_upload_persists_across_scenario_changes_and_resets(self):
        csv_bytes = (
            b"domain,html\n"
            b'custom-a.onion,"<p>team@custom.test</p><p>Telegram: @cust_tg</p>"\n'
            b'custom-b.onion,"<p>other@custom.test</p><p>Telegram: @cust_tg</p>"\n'
        )
        res = self.client.post(
            "/",
            data={"scenario": "S1", "dataset": (io.BytesIO(csv_bytes), "custom.csv")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"custom-a.onion", res.data)
        self.assertIn(b"2 groups", res.data)

        # Switch scenario to S2 without re-uploading file
        res2 = self.client.post("/", data={"scenario": "S2"})
        self.assertEqual(res2.status_code, 200)
        self.assertIn(b"custom-a.onion", res2.data)
        self.assertIn(b"1 groups", res2.data)

        # Reset back to sample data
        res3 = self.client.post("/", data={"action": "reset"})
        self.assertEqual(res3.status_code, 200)
        self.assertIn(b"market-a.onion", res3.data)


if __name__ == "__main__":
    unittest.main()
