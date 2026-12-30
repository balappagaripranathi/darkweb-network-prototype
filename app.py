import time
import statistics
import math
import csv
import html as html_lib
import io
import os
import re
import secrets
import uuid
from collections import defaultdict
from html.parser import HTMLParser
from itertools import combinations
from flask import Flask, flash, render_template, request, send_file, session
from werkzeug.exceptions import RequestEntityTooLarge

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024  # 5 MB upload limit

MAX_ROWS = 500
MAX_HTML_CHARS = 200_000
MAX_STORED_DATASETS = 20

# Bounded in-memory store for uploaded CSVs so switching scenarios preserves
# the user's dataset without cramming large HTML payloads into session cookies.
UPLOAD_STORE = {}

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)

TELEGRAM_URL_RE = re.compile(
    r"(?<![A-Za-z0-9.-])(?:https?://)?(?:www\.)?t\.me/(?:s/)?@?([A-Za-z0-9_]{5,32})(?=$|[^A-Za-z0-9_])",
    re.I,
)
TELEGRAM_LABEL_RE = re.compile(
    r"\btelegram\s*[:=]\s*@?([A-Za-z0-9_]{5,32})(?=$|[^A-Za-z0-9_])",
    re.I,
)

TWITTER_URL_RE = re.compile(
    r"(?<![A-Za-z0-9.-])(?:https?://)?(?:www\.|mobile\.)?(?:twitter\.com|x\.com)/@?([A-Za-z0-9_]{2,15})(?=$|[^A-Za-z0-9_])",
    re.I,
)
TWITTER_LABEL_RE = re.compile(
    r"\btwitter(?:\s*/\s*x)?\s*[:=]\s*@?([A-Za-z0-9_]{2,15})(?=$|[^A-Za-z0-9_])",
    re.I,
)
X_AT_LABEL_RE = re.compile(
    r"\bx\s*[:=]\s*@([A-Za-z0-9_]{2,15})(?=$|[^A-Za-z0-9_])",
    re.I,
)

TELEGRAM_STOPWORDS = {
    "telegram",
    "channel",
    "share",
    "joinchat",
    "addstickers",
    "proxy",
    "socks",
    "login",
    "contact",
    "iv",
    "s",
}
TWITTER_STOPWORDS = {
    "twitter",
    "x",
    "share",
    "intent",
    "home",
    "explore",
    "search",
    "settings",
    "i",
    "hashtag",
    "status",
    "login",
    "signup",
    "tos",
    "privacy",
    "compose",
    "notifications",
    "messages",
    "bookmarks",
    "lists",
}

FOOTER_TAG_RE = re.compile(r"<footer\b[^>]*>", re.I)

SCENARIO_FIELDS = {
    "S1": [("emails", "Email")],
    "S2": [("telegrams", "Telegram")],
    "S3": [("twitter", "Twitter/X")],
    "S4": [("emails", "Email"), ("telegrams", "Telegram"), ("twitter", "Twitter/X")],
    "S5": [("telegrams", "Telegram"), ("twitter", "Twitter/X"), ("emails", "Email")],
    "S6": [("twitter", "Twitter/X"), ("emails", "Email"), ("telegrams", "Telegram")],
    "S7": [("emails", "Email"), ("telegrams", "Telegram"), ("twitter", "Twitter/X")],
}

SCENARIO_LABELS = {
    "S1": "S1 — Email only",
    "S2": "S2 — Telegram only",
    "S3": "S3 — Twitter/X only",
    "S4": "S4 — Combined order: Email → Telegram → Twitter/X",
    "S5": "S5 — Combined order: Telegram → Twitter/X → Email",
    "S6": "S6 — Combined order: Twitter/X → Email → Telegram",
    "S7": "S7 — All identifiers combined",
}

SAMPLE_ROWS = [
    {"domain": "market-a.onion", "html": "<html><body><h1>Market A</h1><p>Welcome to our marketplace. Contact admin@samplemail.test</p><p>Telegram: @market_help</p><p>Twitter: @market_news</p><footer>Secure marketplace support</footer></body></html>"},
    {"domain": "market-b.onion", "html": "<html><body><h1>Market B</h1><p>Welcome to our marketplace. Contact admin@samplemail.test</p><p>Telegram: @market_help</p><p>Twitter: @market_updates</p><footer>Secure marketplace support</footer></body></html>"},
    {"domain": "forum-c.onion", "html": "<html><body><h1>Forum C</h1><p>Community discussion board. Contact forum@samplemail.test</p><p>Telegram: @forum_chat</p><p>Twitter: @forum_posts</p></body></html>"},
    {"domain": "market-d.onion", "html": "<html><body><h1>Market D</h1><p>Welcome to our marketplace. Contact seller@samplemail.test</p><p>Telegram: @market_help</p><p>Secure marketplace support</p></body></html>"},
]


class _HTMLContentExtractor(HTMLParser):
    """Extract visible text and link targets while ignoring tags, scripts, and styles."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.text_parts = []
        self.href_parts = []

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        if tag_lower in {"script", "style"}:
            self._skip_depth += 1
        elif tag_lower == "a":
            for key, value in attrs:
                if key.lower() == "href" and value:
                    self.href_parts.append(value)

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style"} and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data):
        if self._skip_depth == 0 and data.strip():
            self.text_parts.append(data)


def extract_html_content(raw_html):
    """Return (visible_text, link_hrefs) extracted safely from an HTML snippet."""
    if not raw_html:
        return "", ""
    parser = _HTMLContentExtractor()
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        # Fallback for severely broken HTML
        stripped = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", raw_html)
        stripped = re.sub(r"<[^>]+>", " ", stripped)
        return html_lib.unescape(stripped), ""
    return " ".join(parser.text_parts), " ".join(parser.href_parts)


def normalize(items, stopwords=None):
    cleaned = {x.strip().lower().lstrip("@") for x in items if x and x.strip()}

    if stopwords:
        cleaned = {x for x in cleaned if x not in stopwords}

    return sorted(cleaned)


def extract_record(row):
    html = (row.get("html") or "")[:MAX_HTML_CHARS]
    text, hrefs = extract_html_content(html)
    searchable = f"{text}\n{hrefs}"

    emails = normalize(EMAIL_RE.findall(searchable))
    telegrams = normalize(
        TELEGRAM_URL_RE.findall(searchable) + TELEGRAM_LABEL_RE.findall(searchable),
        stopwords=TELEGRAM_STOPWORDS,
    )
    twitter = normalize(
        TWITTER_URL_RE.findall(searchable)
        + TWITTER_LABEL_RE.findall(searchable)
        + X_AT_LABEL_RE.findall(searchable),
        stopwords=TWITTER_STOPWORDS,
    )
    return {
        "domain": (row.get("domain") or "unknown.onion").strip().lower(),
        "html": html,
        "text": text,
        "emails": emails,
        "telegrams": telegrams,
        "twitter": twitter,
    }


def merge_records(raw_records):
    """Merge duplicate domain rows so each domain appears exactly once."""
    merged = {}
    duplicate_count = 0
    for rec in raw_records:
        domain = rec["domain"]
        if domain not in merged:
            merged[domain] = {
                "domain": domain,
                "html": rec["html"],
                "text": rec["text"],
                "emails": list(rec["emails"]),
                "telegrams": list(rec["telegrams"]),
                "twitter": list(rec["twitter"]),
            }
        else:
            duplicate_count += 1
            existing = merged[domain]
            if rec["html"] and rec["html"] not in existing["html"]:
                existing["html"] = f"{existing['html']}\n{rec['html']}"[:MAX_HTML_CHARS]
            if rec["text"] and rec["text"] not in existing["text"]:
                existing["text"] = f"{existing['text']} {rec['text']}".strip()
            existing["emails"] = sorted(set(existing["emails"]) | set(rec["emails"]))
            existing["telegrams"] = sorted(set(existing["telegrams"]) | set(rec["telegrams"]))
            existing["twitter"] = sorted(set(existing["twitter"]) | set(rec["twitter"]))
    return list(merged.values()), duplicate_count


class UnionFind:
    def __init__(self, items):
        self.parent = {x: x for x in items}
        self.rank = {x: 0 for x in items}

    def find(self, x):
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        if self.rank[ra] < self.rank[rb]:
            ra, rb = rb, ra
        self.parent[rb] = ra
        if self.rank[ra] == self.rank[rb]:
            self.rank[ra] += 1


def token_similarity(text_a, text_b):
    """Lightweight token-set Jaccard similarity on visible text (not MinHash/LSH)."""
    words_a = set(re.findall(r"[a-z0-9]{3,}", (text_a or "").lower()))
    words_b = set(re.findall(r"[a-z0-9]{3,}", (text_b or "").lower()))
    if not words_a and not words_b:
        return 0.0
    return len(words_a & words_b) / len(words_a | words_b)


def common_prefix(a, b):
    a, b = a.split(".")[0], b.split(".")[0]
    count = 0
    for x, y in zip(a, b):
        if x != y:
            break
        count += 1
    return count


def validate_scenario(raw_scenario):
    candidate = (raw_scenario or "S7").strip().upper()
    if candidate in SCENARIO_FIELDS:
        return candidate, False
    return "S7", True


def run_analysis(rows, scenario="S7"):
    scenario, _ = validate_scenario(scenario)
    raw_records = [extract_record(r) for r in rows if (r.get("domain") or "").strip()]
    records, _ = merge_records(raw_records)
    domains = [r["domain"] for r in records]
    uf = UnionFind(domains)
    evidence = []

    def connect_by(field, label):
        owners = defaultdict(list)
        for rec in records:
            for identifier in rec[field]:
                owners[identifier].append(rec["domain"])
        for identifier, sites in owners.items():
            for a, b in combinations(sorted(set(sites)), 2):
                uf.union(a, b)
                evidence.append({"a": a, "b": b, "type": label, "detail": identifier})

    for field, label in SCENARIO_FIELDS[scenario]:
        connect_by(field, label)

    clusters = defaultdict(list)
    for d in domains:
        clusters[uf.find(d)].append(d)
    cluster_list = [sorted(v) for v in clusters.values()]
    cluster_list.sort(key=lambda x: (-len(x), x[0]))

    verification = []
    by_domain = {r["domain"]: r for r in records}
    for a, b in combinations(domains, 2):
        ra, rb = by_domain[a], by_domain[b]
        sim = token_similarity(ra["text"], rb["text"])
        prefix = common_prefix(a, b)
        has_footer_a = bool(FOOTER_TAG_RE.search(ra["html"]))
        has_footer_b = bool(FOOTER_TAG_RE.search(rb["html"]))
        source_hint = (
            "similar HTML structure (footer tag)"
            if (has_footer_a and has_footer_b)
            else "no obvious shared markup hint"
        )
        verification.append({
            "a": a,
            "b": b,
            "similarity": sim,
            "prefix": prefix,
            "source_hint": source_hint,
            "similarity_pass": sim >= 0.70,
            "prefix_pass": prefix >= 5,
        })

    node_links = [
        {"source": item["a"], "target": item["b"], "label": item["type"], "detail": item["detail"]}
        for item in evidence
    ]
    return records, cluster_list, evidence, verification, node_links


def read_csv_upload(file_storage):
    raw_bytes = file_storage.stream.read()
    if not raw_bytes:
        raise ValueError("The uploaded CSV file is empty.")
    try:
        content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be UTF-8 encoded.") from exc

    try:
        reader = csv.DictReader(io.StringIO(content))
        if not reader.fieldnames:
            raise ValueError("CSV must contain the columns: domain, html")
        header_map = {}
        for name in reader.fieldnames:
            if name is not None:
                cleaned = name.strip().lower()
                if cleaned not in header_map:
                    header_map[cleaned] = name
        if not {"domain", "html"}.issubset(header_map.keys()):
            raise ValueError("CSV must contain the columns: domain, html")

        rows = []
        skipped_empty = 0
        for row in reader:
            if len(rows) >= MAX_ROWS:
                raise ValueError(f"CSV exceeds the {MAX_ROWS}-row prototype limit.")
            domain = (row.get(header_map["domain"]) or "").strip()
            html = (row.get(header_map["html"]) or "")[:MAX_HTML_CHARS]
            if not domain:
                skipped_empty += 1
                continue
            rows.append({"domain": domain, "html": html})
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV file: {exc}") from exc

    if not rows:
        raise ValueError("The CSV file has no valid data rows with a non-empty domain.")
    return rows, skipped_empty


def store_dataset(filename, rows):
    while len(UPLOAD_STORE) >= MAX_STORED_DATASETS:
        oldest_key = next(iter(UPLOAD_STORE))
        del UPLOAD_STORE[oldest_key]
    dataset_id = uuid.uuid4().hex
    UPLOAD_STORE[dataset_id] = {"name": filename, "rows": rows}
    return dataset_id


def get_active_dataset():
    dataset_id = session.get("dataset_id")
    if dataset_id and dataset_id in UPLOAD_STORE:
        entry = UPLOAD_STORE[dataset_id]
        return entry["rows"], entry["name"], True
    session.pop("dataset_id", None)
    return SAMPLE_ROWS, "Built-in synthetic sample", False


@app.errorhandler(RequestEntityTooLarge)
def handle_large_upload(_err):
    flash("Uploaded file is too large (maximum allowed size is 5 MB).", "error")
    rows, dataset_name, is_custom = get_active_dataset()
    return _render_dashboard(rows, "S7", dataset_name, is_custom), 413


def benchmark_analysis(rows, scenario):
    times = []
    for _ in range(50):
        start = time.perf_counter()
        run_analysis(rows, scenario)
        times.append((time.perf_counter() - start) * 1000)
    times.sort()
    return {
        "minimum": times[0],
        "median": statistics.median(times),
        "p95": times[math.ceil(0.95 * len(times)) - 1],
        "maximum": times[-1],
        "runs": len(times),
    }


def _render_dashboard(rows, scenario, dataset_name, is_custom):
    records, clusters, evidence, verification, links = run_analysis(rows, scenario)
    performance = benchmark_analysis(rows, scenario)
    return render_template(
        "index.html",
        performance=performance,
        records=records,
        clusters=clusters,
        evidence=evidence,
        verification=verification,
        links=links,
        scenario=scenario,
        scenario_labels=SCENARIO_LABELS,
        dataset_name=dataset_name,
        is_custom_dataset=is_custom,
        total_sites=len(records),
        total_identifiers=sum(len(r["emails"]) + len(r["telegrams"]) + len(r["twitter"]) for r in records),
        total_clusters=len(clusters),
        connected_sites=sum(len(c) for c in clusters if len(c) > 1),
    )


@app.route("/", methods=["GET", "POST"])
def index():
    rows, dataset_name, is_custom = get_active_dataset()
    scenario = "S7"

    if request.method == "POST":
        if request.form.get("action") == "reset":
            dataset_id = session.pop("dataset_id", None)
            if dataset_id:
                UPLOAD_STORE.pop(dataset_id, None)
            rows, dataset_name, is_custom = SAMPLE_ROWS, "Built-in synthetic sample", False
            flash("Reset to the built-in synthetic sample dataset.", "success")
            return _render_dashboard(rows, scenario, dataset_name, is_custom)

        scenario, warned = validate_scenario(request.form.get("scenario", "S7"))
        if warned:
            flash("Unknown scenario requested; defaulting to S7.", "error")

        uploaded = request.files.get("dataset")
        if uploaded and uploaded.filename:
            try:
                parsed_rows, skipped_empty = read_csv_upload(uploaded)
                _, dup_count = merge_records([extract_record(r) for r in parsed_rows])
                old_id = session.pop("dataset_id", None)
                if old_id:
                    UPLOAD_STORE.pop(old_id, None)
                safe_name = os.path.basename(uploaded.filename)
                session["dataset_id"] = store_dataset(safe_name, parsed_rows)
                rows, dataset_name, is_custom = parsed_rows, safe_name, True

                notes = []
                if skipped_empty:
                    notes.append(f"skipped {skipped_empty} empty-domain row(s)")
                if dup_count:
                    notes.append(f"merged {dup_count} duplicate domain row(s)")
                suffix = f" ({', '.join(notes)})" if notes else ""
                flash(f"Loaded {len(parsed_rows)} records from {safe_name}{suffix}.", "success")
            except ValueError as exc:
                flash(str(exc), "error")

    return _render_dashboard(rows, scenario, dataset_name, is_custom)


@app.route("/sample.csv")
def sample_csv():
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["domain", "html"])
    writer.writeheader()
    writer.writerows(SAMPLE_ROWS)
    return send_file(
        io.BytesIO(output.getvalue().encode("utf-8")),
        mimetype="text/csv",
        as_attachment=True,
        download_name="sample_dataset.csv",
    )

if __name__ == "__main__":
    debug_enabled = os.environ.get("FLASK_DEBUG", "").lower() in {"1", "true", "yes"}
    app.run(
        debug=debug_enabled,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000))
    )
