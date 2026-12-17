"""
report.py  -  STEP 5: draft audit report (HTML, print-ready -> "Save as PDF" from the browser).
Only auditor-CONFIRMED findings go into the findings section. Every finding carries its evidence.
Anything the auditor has not reviewed is counted and clearly marked, so the report can't hide open items.
"""
from datetime import datetime
from html import escape as e


def _evidence(ev):
    cards = ""
    for c in ev:
        rows = "".join(f"<tr><td>{e(str(k))}</td><td>{e(str(v if v is not None else '-'))}</td></tr>" for k, v in c["fields"].items())
        cards += f"<div class='card'><b>{e(c['source'])}</b> <span>{e(str(c['ref']))}</span><table>{rows}</table></div>"
    return f"<div class='cards'>{cards}</div>"


def build_report(project, analysis, findings, chain_head, auditor):
    S = analysis["stats"]
    confirmed = [f for f in findings if f["status"] == "CONFIRMED"]
    dismissed = [f for f in findings if f["status"] == "DISMISSED"]
    open_ = [f for f in findings if f["status"] == "OPEN"]
    b = analysis["benford"]
    tests = "".join(f"<tr><td>{e(t['name'])}</td><td>{e(t['assertion'])}</td><td>{t['exceptions']}</td></tr>" for t in analysis["tests"])
    fhtml = ""
    for n, f in enumerate(sorted(confirmed, key=lambda x: -x["risk"]), 1):
        fhtml += (f"<div class='finding'><h3>Finding {n}: {e(f['title'])}</h3>"
                  f"<p class='meta'>{e(f['severity'].upper())} &middot; risk {f['risk']}/100 &middot; assertion: {e(f['assertion'])} &middot; ref {e(f['id'])}</p>"
                  f"<p>{e(f['why'])}</p><p><b>Amount linked:</b> {f['amount_at_risk']:,.2f}</p>"
                  f"{_evidence(f['evidence'])}"
                  f"<p><b>Recommended action:</b> {e(f['procedure'])}</p>"
                  f"<p><b>Auditor's note:</b> {e(f.get('note_by_auditor') or '-')}</p></div>")
    if not fhtml:
        fhtml = "<p><i>No findings have been confirmed yet.</i></p>"
    warn = (f"<div class='warn'>&#9888; {len(open_)} finding(s) are still unreviewed. This draft must not be finalised until they are confirmed or dismissed.</div>"
            if open_ else "<div class='ok'>All findings have been reviewed.</div>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Audit Report - {e(project['name'])}</title>
<style>
body{{font:14px/1.55 Segoe UI,Arial,sans-serif;color:#1b2430;max-width:900px;margin:30px auto;padding:0 20px}}
h1{{color:#0b3d5c;margin-bottom:0}} h2{{color:#0b3d5c;border-bottom:2px solid #0b3d5c;padding-bottom:4px;margin-top:32px}}
table{{border-collapse:collapse;width:100%}} td,th{{border:1px solid #d5dbe3;padding:5px 8px;text-align:left;font-size:13px}} th{{background:#eaf0f6}}
.kpis{{display:flex;gap:10px;flex-wrap:wrap}} .kpi{{flex:1;min-width:130px;background:#eaf0f6;padding:10px;border-radius:8px}} .kpi b{{font-size:20px;display:block}}
.finding{{border:1px solid #d5dbe3;border-left:5px solid #c0392b;padding:6px 14px;margin:14px 0;border-radius:6px;page-break-inside:avoid}}
.meta{{color:#5b6b7c;font-size:12px}} .cards{{display:flex;gap:10px;flex-wrap:wrap}} .card{{flex:1;min-width:230px;background:#f7f9fb;padding:8px;border-radius:6px}}
.card span{{color:#5b6b7c}} .warn{{background:#fdecea;border:1px solid #e6a19b;padding:10px;border-radius:6px}} .ok{{background:#e8f6ee;border:1px solid #9fd4b2;padding:10px;border-radius:6px}}
.sign{{display:flex;gap:40px;margin-top:50px}} .sign div{{flex:1;border-top:1px solid #333;padding-top:6px}}
.disc{{font-size:12px;color:#5b6b7c;margin-top:30px}}
</style></head><body>
<h1>Draft Audit Report</h1><p><b>{e(project['name'])}</b> &mdash; Client: {e(project.get('client') or '-')}<br>
Prepared {datetime.now().strftime('%d %b %Y %H:%M')} with AuditFlow AI &middot; Auditor: {e(auditor)}</p>
{warn}
<h2>1. Scope and coverage</h2>
<div class="kpis">
<div class="kpi"><b>{S['ledger_entries']}</b>ledger entries</div>
<div class="kpi"><b>{S['invoices_read']}</b>invoices read</div>
<div class="kpi"><b>{S['bank_txns']}</b>bank transactions</div>
<div class="kpi"><b>{S['invoice_supported_pct']}%</b>value supported by invoice</div>
<div class="kpi"><b>{S['bank_reconciled_pct'] if S['bank_reconciled_pct'] is not None else 'n/a'}{'%' if S['bank_reconciled_pct'] is not None else ''}</b>reconciled to bank</div>
</div>
<h2>2. Review status</h2>
<p>{len(findings)} indicators raised &rarr; <b>{len(confirmed)} confirmed</b>, {len(dismissed)} dismissed as explained, {len(open_)} unreviewed.</p>
<h2>3. Procedures performed</h2>
<table><tr><th>Test</th><th>Assertion</th><th>Exceptions</th></tr>{tests}</table>
<p>Benford's Law (first digit, {b['n']} amounts): <b>{e(b['verdict'])}</b>, MAD {b['mad']}.</p>
<h2>4. Confirmed findings</h2>{fhtml}
<h2>5. Dismissed indicators</h2><p>{len(dismissed)} indicator(s) were reviewed and dismissed with an auditor note. Details are kept in the audit trail.</p>
<h2>6. Sign-off</h2>
<div class="sign"><div>Prepared by: {e(auditor)}</div><div>Reviewed by (Partner / Manager)</div><div>Date</div></div>
<p class="disc">Audit-trail integrity code (hash-chain head): <code>{e(chain_head)}</code><br>
AuditFlow AI is a decision-support tool. Detected anomalies are indicators requiring investigation, not conclusions of fraud. Final verification and approval rest with the auditor.</p>
</body></html>"""
