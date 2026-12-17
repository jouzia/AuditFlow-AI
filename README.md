Here is a clean, comprehensive `README.md` with zero icons or emojis, reflecting your AuditFlow AI workspace (`project.html`, `style.css`, sample data generation, audit analysis, Q&A, review workflow, and activity trail):

```markdown
# AuditFlow AI

AuditFlow AI is a web-based financial audit and anomaly-review workspace designed to help auditors upload or generate accounting datasets, run automated audit checks, inspect supporting evidence, ask natural-language questions about findings, and track review decisions with a verifiable activity trail.

## Features

- **Project & Workspace Management:** Organize audits by project and client, with a collapsible document and analysis control drawer that stays expanded when no documents are loaded yet and collapses once datasets are present.
- **Multi-Source Document Ingestion:** Upload general ledger files (`.csv`, `.xlsx`), bank statements (`.csv`, `.xlsx`), and supporting invoice files (`multiple`), or load built-in demo/sample data in one click.
- **Automated Audit & Statistical Testing:** Runs exception and anomaly checks across ledger entries, bank records, and invoices—including duplicate entry detection, approval and threshold checks, ledger-to-bank and invoice reconciliation, and Benford's Law analysis.
- **Executive Metrics & Severity Breakdown:** Displays headline KPIs (ledger value, ledger entries, total findings, and percentage supported by invoice), a severity distribution bar chart (`Critical`, `High`, `Medium`, `Low`), and review completion progress.
- **Audit Q&A Assistant:** Query the current audit dataset and findings directly (for example, summaries, top risks, or duplicates) and view formatted answers alongside the workspace.
- **Structured Findings Table-List & Review Controls:** Browse findings in an aligned table-list layout with severity badges, status pills (`Open`, `Confirmed`, `Dismissed`), and numeric risk scores. Expand any row to inspect the rationale, recommended audit procedure, side-by-side evidence tables, and auditor review actions (`Confirm` or `Dismiss` with notes).
- **Draft Report Export:** Open a printable draft audit report view (`Ctrl+P` / `Cmd+P` to save as PDF).
- **Tamper-Evident Activity Trail:** Tracks audit events, actions, actors, and timestamps with integrity status (`intact` or `TAMPERED`).
- **Dual-Theme Glassmorphism UI:** Supports both a dark glassmorphism theme and a light slate/periwinkle theme, paired with theme-matched background video layers and responsive layouts.

## Workflows

### 1. Prepare or Load Audit Data
1. Open a project workspace.
2. In the **Documents & Controls** section, either:
   - Upload your **Ledger**, **Bank statement**, and **Invoices** files and click **Upload**, or
   - Click **Load demo data** to populate sample records (or generate sample fixtures using `sample_data/make_sample_data.py` if present in your environment).

### 2. Run Analysis & Inspect Overview Metrics
1. Click **Run analysis** to execute the audit checks and statistical tests.
2. Review the top KPI cards (**Ledger value**, **Ledger entries**, **Findings**, **Supported by invoice**).
3. Check the **Findings by severity** breakdown and open **Tests performed** to inspect test assertions, exception counts, and the Benford's Law verdict.

### 3. Filter, Search, and Ask Questions
1. Use **Ask about this audit** to search or ask targeted questions about anomalies, vendors, or risk areas.
2. Filter findings using the status tabs (**All**, **To review**, **Confirmed**, **Dismissed**).

### 4. Review Findings & Record Decisions
1. Click a finding row in the findings table-list to expand its details.
2. Read why the item was flagged (**Next step** / audit procedure) and inspect the linked **Evidence** tables.
3. Enter an auditor note (especially when dismissing an item) and select **Confirm** or **Dismiss** to update its status and advance **Review progress**.

### 5. Export Draft Report & Verify Activity Trail
1. Click **Open draft report** to view the consolidated audit report and print or save it as a PDF.
2. Expand **Activity trail** at the bottom of the page to verify trail integrity and review chronological audit events.

## Project Structure

- `templates/base.html` — Base layout, top navigation, theme switcher, and background media/scrim structure.
- `templates/project.html` — Main audit workspace view (document controls, KPIs, severity bars, review progress, Q&A, filterable findings table-list, evidence cards, review forms, and activity trail).
- `templates/home.html`, `templates/login.html` — Landing and authentication templates.
- `static/style.css` — Dark glassmorphism and light theme variables, responsive grids, tables, and structured findings table-list styles.
- `sample_data/` — Sample data generator (`make_sample_data.py`) and sample audit/invoice fixtures.

## Setup & Local Development

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows PowerShell
   .\.venv\Scripts\Activate.ps1
   # macOS / Linux
   source .venv/bin/activate

```

2. Install dependencies from your requirements file (e.g., `pip install -r requirements.txt`).
3. Ensure runtime databases, uploaded files, and local environment variables are excluded via `.gitignore` before committing changes.
4. Start your Flask application and open the project workspace in your browser.

```

To add this to your repo: save it as `README.md` in `C:\Users\jouzi_jqhl8tz\Downloads\auditflow`, then run:

```powershell
git add README.md
git commit -m "Add README documenting AuditFlow AI features and workflows"
git push

```
