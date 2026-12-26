# Dark Web Network Analysis — Academic Prototype

A local Flask demonstration of external-identifier extraction, scenario-based clustering, simple verification signals, and a relationship graph.

## Safety and scope
- Uses synthetic sample records by default.
- Use only synthetic, public, or otherwise authorized datasets.
- Does not connect to Tor, crawl onion services, exploit websites, or identify real people.
- Shared identifiers and similarity signals are leads for human review, not proof of common ownership or criminal activity.

## Requirements
- Python 3.10 or newer
- Windows 10/11, macOS, or Linux

## Run on Windows (PowerShell)
Open PowerShell in this project folder and run:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

If PowerShell blocks activation, use this command for the current terminal only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.venv\Scripts\Activate.ps1
```

Then open http://127.0.0.1:5000 in your browser. Press Ctrl+C in the terminal to stop the server.

## Upload format
CSV must contain exactly these required column names (additional columns are ignored):

```csv
domain,html
sample-a.onion,"<html><body>Contact team@example.test</body></html>"
sample-b.onion,"<html><body>Telegram: @sample_team</body></html>"
```

A sample file is available at `data/sample_dataset.csv` and from the dashboard's Download sample CSV link.

## What is implemented
1. Regex-based extraction of email, Telegram and Twitter/X identifiers.
2. Normalization and duplicate removal.
3. Union-Find with path compression and union by rank.
4. S1–S3 single-identifier scenarios, S4–S6 alternative processing orders, and S7 combined identifiers.
5. Dashboard metrics, evidence table, and a simple SVG relationship graph.
6. Supporting checks: token-set Jaccard text similarity, common onion prefix length, and a basic HTML markup hint.

## Important implementation limitations
This is a starter prototype, not the complete research implementation:
- The text similarity is a simple token-set Jaccard approximation, **not** 128-dimensional MinHash with Locality Sensitive Hashing (LSH).
- The onion-prefix check is displayed as a supporting signal; it does not establish a relationship.
- The source-code check is a basic markup hint, not deep static/dynamic code analysis.
- S4–S6 are represented as alternative identifier processing orders. Confirm their exact definitions with your approved project synopsis before claiming a particular order.
- The prototype does not yet calculate validated precision, recall, F1, or a verified 94% accuracy result.

## Suggested next development steps
1. Add Pydantic validation and safer upload limits.
2. Implement the exact 128-permutation MinHash + LSH method specified in the synopsis.
3. Add a transparent evidence score with documented weights and human review.
4. Build labelled synthetic test cases and report precision, recall, F1, false-positive rate, and runtime.
5. Add tests for extraction, normalization, clustering, and verification.
