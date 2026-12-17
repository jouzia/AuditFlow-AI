"""
assistant.py  -  STEP 4: the AI Audit Assistant (chat over the uploaded documents + findings).

Works in TWO modes so the project runs for free:
  * OFFLINE (default): rules + TF-IDF search over findings and invoice text. No internet, no key.
  * CLAUDE  (optional): set the environment variable ANTHROPIC_API_KEY and answers become natural language.
It is told to NEVER call anything "fraud" - only "indicators needing investigation".
"""
import os
import re
import requests

# keyword in the question -> which finding types to show
TOPICS = {
    r"duplic|twice|double": ["DUPLICATE_ENTRY", "POSSIBLE_DUPLICATE", "DUPLICATE_PAYMENT"],
    r"mismatch|differ|wrong amount|variance": ["AMOUNT_MISMATCH", "VENDOR_MISMATCH", "BANK_AMOUNT_DIFF"],
    r"split|threshold|limit|below": ["SPLIT_TRANSACTIONS", "JUST_BELOW_THRESHOLD"],
    r"approv|segregation|self": ["SELF_APPROVAL", "NO_APPROVAL"],
    r"benford|digit": ["BENFORD_DEVIATION"],
    r"missing|gap|sequence": ["SEQUENCE_GAP", "UNRECORDED_INVOICE"],
    r"unsupported|no invoice|without invoice|support": ["UNSUPPORTED_ENTRY"],
    r"bank|payment|reconcil": ["NO_BANK_PAYMENT", "UNRECORDED_BANK_TXN", "BANK_AMOUNT_DIFF", "DUPLICATE_PAYMENT"],
    r"weekend": ["WEEKEND_POSTING"],
    r"round": ["ROUND_AMOUNTS"],
    r"outlier|unusual|strange|anomal|machine|ml": ["AMOUNT_OUTLIER", "ML_ANOMALY"],
    r"new vendor|first.?time|ghost": ["FIRST_TIME_VENDOR"],
}
SYSTEM = ("You are the AI audit assistant inside AuditFlow AI. Answer ONLY from the context given. "
          "Findings are indicators for investigation, never conclusions of fraud - do not accuse anyone. "
          "Cite finding ids in brackets like [AMOU-1a2b3c4d]. Be concise. Final decisions belong to the human auditor.")


def _line(f, status):
    tag = {"CONFIRMED": "confirmed", "DISMISSED": "dismissed"}.get(status, "open")
    return f"- **[{f['id']}]** ({f['severity']}, risk {f['risk']}, {tag}) {f['title']}"


def answer(question, analysis, statuses):
    q = question.lower().strip()
    F = analysis.get("findings", [])
    docs = analysis.get("documents", [])
    S = analysis.get("stats", {})
    st = lambda f: statuses.get(f["id"], "OPEN")
    src = []

    # ---- 1) explain one finding by id
    m = re.search(r"([a-z_]{4}-[0-9a-f]{8})", q)
    if m:
        f = next((x for x in F if x["id"].lower() == m.group(1)), None)
        if f:
            return {"answer": f"**{f['title']}**\n\n{f['why']}\n\n*Assertion:* {f['assertion']}\n\n*Suggested next step:* {f['procedure']}",
                    "sources": [f["id"]]}

    # ---- 2) overview
    if re.search(r"summary|summar|overview|status|how are we|where are we", q):
        sev = S.get("by_severity", {})
        return {"answer": (f"I reviewed **{S.get('ledger_entries')}** ledger entries (value {S.get('ledger_value'):,.0f}) against "
                           f"**{S.get('invoices_read')}** invoices and **{S.get('bank_txns')}** bank transactions.\n\n"
                           f"There are **{S.get('findings')}** indicators: {sev.get('critical',0)} critical, {sev.get('high',0)} high, "
                           f"{sev.get('medium',0)} medium, {sev.get('low',0)} low. {S.get('invoice_supported_pct')}% of ledger value is supported by a matching invoice.\n\n"
                           f"Reviewed so far: {sum(1 for f in F if st(f) != 'OPEN')} of {len(F)}. These are indicators for you to investigate - not conclusions."),
                "sources": []}

    # ---- 3) riskiest / top
    if re.search(r"top|highest|riskiest|worst|most serious|priorit", q):
        top = F[:5]
        return {"answer": "Start with these five:\n" + "\n".join(_line(f, st(f)) for f in top), "sources": [f["id"] for f in top]}

    # ---- 4) how much money
    if re.search(r"how much|total|amount at risk|exposure", q):
        tot = sum(f["amount_at_risk"] for f in F if st(f) != "DISMISSED")
        return {"answer": f"Amount linked to open or confirmed indicators: **{tot:,.2f}**. "
                          "Note that amounts can overlap when several tests flag the same entry.", "sources": []}

    # ---- 5) a vendor mentioned by name
    names = {f["vendor"] for f in F if f["vendor"]}
    hit = [n for n in names if n.lower() in q or (len(n.split()[0]) > 3 and n.split()[0].lower() in q)]
    if hit:
        rel = [f for f in F if f["vendor"] in hit]
        return {"answer": f"{len(rel)} indicator(s) involve {', '.join(hit)}:\n" + "\n".join(_line(f, st(f)) for f in rel[:8]),
                "sources": [f["id"] for f in rel[:8]]}

    # ---- 6) a topic keyword
    for pat, types in TOPICS.items():
        if re.search(pat, q):
            rel = [f for f in F if f["type"] in types]
            if not rel:
                return {"answer": "The related tests ran and found no exceptions.", "sources": []}
            return {"answer": f"{len(rel)} related indicator(s):\n" + "\n".join(_line(f, st(f)) for f in rel[:8]),
                    "sources": [f["id"] for f in rel[:8]]}

    # ---- 7) an invoice number
    for d in docs:
        if d.get("invoice_no") and d["invoice_no"].lower() in q:
            return {"answer": f"Invoice **{d['invoice_no']}** - vendor {d['vendor']}, date {d['date']}, amount {d['amount']:,.2f} "
                              f"(read from {d['file']}, extraction confidence {int(d['confidence']*100)}%).", "sources": []}

    # ---- 8) fallback: TF-IDF search over every finding + document text
    corpus = [f["title"] + " " + f["why"] for f in F] + [d.get("text", "") for d in docs]
    if corpus and q:
        words = lambda t: set(re.findall(r"[a-z0-9]{3,}", t.lower()))
        asked = words(q) - {"the", "and", "for", "are", "was", "what", "which", "show", "any"}
        scores = [len(asked & words(t)) / max(len(asked), 1) for t in corpus]
        best = sorted(range(len(corpus)), key=lambda i: -scores[i])[:3]
        lines = []
        for i in best:
            if scores[i] > 0.05:
                if i < len(F):
                    lines.append(_line(F[i], st(F[i]))); src.append(F[i]["id"])
                else:
                    d = docs[i - len(F)]
                    lines.append(f"- Document **{d['file']}**: {d.get('vendor')} / {d.get('invoice_no')} / {d.get('amount')}")
        if lines:
            return {"answer": "Closest matches I found:\n" + "\n".join(lines), "sources": src}
    return {"answer": "I could not find that. Try: *summary*, *top risks*, *duplicates*, *bank*, *split payments*, a vendor name, an invoice number or a finding id.",
            "sources": []}


def ask(question, analysis, statuses):
    """Use Claude if a key is configured, otherwise the offline engine."""
    key = os.getenv("ANTHROPIC_API_KEY")
    base = answer(question, analysis, statuses)
    if not key:
        return {**base, "engine": "offline"}
    try:
        ctx = {"stats": analysis.get("stats"), "benford": analysis.get("benford", {}).get("verdict"),
               "findings": [{k: f[k] for k in ("id", "type", "severity", "risk", "title", "why")} | {"status": statuses.get(f["id"], "OPEN")}
                            for f in analysis.get("findings", [])[:40]],
               "documents": [{k: d.get(k) for k in ("file", "invoice_no", "vendor", "date", "amount")} for d in analysis.get("documents", [])[:60]]}
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=40,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": os.getenv("AUDITFLOW_MODEL", "claude-sonnet-5-5"), "max_tokens": 700, "system": SYSTEM,
                                "messages": [{"role": "user", "content": f"Context JSON:\n{ctx}\n\nQuestion: {question}"}]})
        r.raise_for_status()
        return {"answer": r.json()["content"][0]["text"], "sources": base["sources"], "engine": "claude"}
    except Exception as e:          # any problem -> silently fall back to the offline answer
        return {**base, "engine": f"offline (Claude unavailable: {type(e).__name__})"}
