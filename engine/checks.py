"""
checks.py  -  STEP 2: the audit tests (the "brain" of AuditFlow AI).

Every test looks at the data and returns FINDINGS. A finding is NEVER a fraud verdict -
it is an *indicator* with: why it was flagged, which audit assertion it relates to,
the evidence (source records) and the procedure a human auditor should do next.

Tests included
  A. Matching       : ledger<->invoice, ledger<->bank (three-way match)
  B. Duplicates     : exact duplicates, near-duplicates, duplicate payments
  C. Control tests  : split purchases under approval limit, self-approval, missing approval
  D. Statistics     : Benford's Law, vendor-specific outliers, round amounts
  E. Machine Learning: Isolation Forest (unsupervised) for what the rules miss
  F. Completeness   : invoice-number sequence gaps, unrecorded invoices
"""
import hashlib
import math
import re
from difflib import SequenceMatcher

import numpy as np
import pandas as pd
try:
    from sklearn.ensemble import IsolationForest
except ImportError:          # missing, or its DLL is blocked by Windows
    IsolationForest = None

# ------------------------------------------------------------------ catalogue of tests
# type -> (human name, audit assertion, what the auditor should do next)
TESTS = {
    "AMOUNT_MISMATCH":     ("Invoice vs ledger amount", "Accuracy",
                            "Obtain the original invoice, confirm the correct amount, ask finance to explain or correct the posting."),
    "VENDOR_MISMATCH":     ("Invoice vs ledger vendor", "Occurrence",
                            "Confirm who was actually paid; check vendor master data for changes."),
    "UNSUPPORTED_ENTRY":   ("Ledger entry without invoice", "Existence / Occurrence",
                            "Request the supporting invoice. If none exists, treat the entry as unsupported and escalate."),
    "UNRECORDED_INVOICE":  ("Invoice not in ledger", "Completeness",
                            "Check whether the liability was recorded in another period or is missing (cut-off / understatement)."),
    "POSTED_BEFORE_INVOICE": ("Posting date before invoice date", "Cut-off",
                            "Check why the entry was posted before the invoice existed (advance, back-dating, or error)."),
    "EXTRACTION_REVIEW":   ("Low-confidence document extraction", "Accuracy",
                            "Open the document and key-in or correct the missing fields manually."),
    "NO_BANK_PAYMENT":     ("Ledger entry without bank payment", "Existence",
                            "Check if still unpaid (payable) or paid by another route; inspect bank statement for later dates."),
    "BANK_AMOUNT_DIFF":    ("Bank vs ledger amount", "Accuracy",
                            "Reconcile the difference (bank charges, part payment, or wrong payment)."),
    "UNRECORDED_BANK_TXN": ("Bank payment not in ledger", "Completeness",
                            "Ask for the business reason and approval; this money left the bank without a ledger entry."),
    "DUPLICATE_ENTRY":     ("Duplicate ledger entry", "Occurrence",
                            "Confirm whether the same invoice was booked twice; request reversal if so."),
    "POSSIBLE_DUPLICATE":  ("Near-duplicate ledger entries", "Occurrence",
                            "Compare both source invoices; the same bill may have been re-submitted with a new number."),
    "DUPLICATE_PAYMENT":   ("Duplicate bank payment", "Occurrence",
                            "Confirm with the bank/vendor whether money was paid twice and recover the excess."),
    "SPLIT_TRANSACTIONS":  ("Split purchases under approval limit", "Authorization",
                            "Review purchase orders and approvals: was one purchase split to avoid the approval limit?"),
    "JUST_BELOW_THRESHOLD": ("Amount just below approval limit", "Authorization",
                            "Check whether amounts are being kept under the limit on purpose."),
    "SELF_APPROVAL":       ("Same person posted and approved", "Authorization",
                            "Check segregation-of-duties policy and whether an independent review took place."),
    "NO_APPROVAL":         ("High-value entry without approver", "Authorization",
                            "Request the approval evidence for the entry."),
    "BENFORD_DEVIATION":   ("Benford's Law first-digit test", "Occurrence (data integrity)",
                            "Pull the entries for the over-represented digits and test them in detail; numbers may be invented or rounded."),
    "AMOUNT_OUTLIER":      ("Unusual amount for this vendor", "Valuation / Accuracy",
                            "Compare to the vendor's contract or past invoices; confirm quantity and price."),
    "ROUND_AMOUNTS":       ("Repeated round-number payments", "Valuation / Occurrence",
                            "Real invoices rarely end in exact thousands; ask for the underlying quotation or contract."),
    "FIRST_TIME_VENDOR":   ("Large payment to a first-time vendor", "Existence",
                            "Verify the vendor exists (registration, GST/PAN, address, bank details) and who onboarded it."),
    "WEEKEND_POSTING":     ("High-value weekend postings", "Occurrence",
                            "Ask why high-value entries were posted outside working days and by whom."),
    "SEQUENCE_GAP":        ("Missing invoice numbers in a sequence", "Completeness",
                            "Request the missing invoices or a written explanation (cancelled, voided, or never received)."),
    "ML_ANOMALY":          ("Machine-learning outlier (Isolation Forest)", "General risk",
                            "No rule explains this entry; look at it manually and decide if it is normal business."),
}
SEVERITY_BASE = {"critical": 85, "high": 68, "medium": 48, "low": 28}


# ------------------------------------------------------------------ small helpers
def money(x):                      # 1234.5 -> "1,234.50"
    return f"{x:,.2f}"

def clean(v):                      # turn '', 'nan', None into None
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    v = str(v).strip()
    return None if v.lower() in ("", "nan", "none", "null", "nat") else v

def dstr(v):                       # Timestamp -> '2026-03-14'
    return None if v is None or pd.isna(v) else pd.Timestamp(v).strftime("%Y-%m-%d")

def norm_vendor(v):
    """'Sri Lakshmi Traders Pvt. Ltd.' -> 'sri lakshmi traders'  (so spellings can be compared)"""
    v = (clean(v) or "").lower()
    v = re.sub(r"[^a-z0-9 ]", " ", v)
    v = re.sub(r"\b(pvt|private|ltd|limited|llp|inc|co|company)\b", " ", v)
    return re.sub(r"\s+", " ", v).strip()

def sim(a, b):                     # 0..1 text similarity
    return SequenceMatcher(None, norm_vendor(a), norm_vendor(b)).ratio()

def make_finding(ftype, severity, title, why, evidence, amount=0.0, vendor=None, entry_ids=(), key=""):
    """Build one finding dict. The id is a hash of type+key, so re-running keeps the SAME id
    (this is what lets the backend remember the auditor's earlier decisions)."""
    name, assertion, procedure = TESTS[ftype]
    fid = ftype[:4] + "-" + hashlib.md5((ftype + key).encode()).hexdigest()[:8]
    bonus = min(15, max(0.0, (math.log10(amount + 1) - 3) * 5)) if amount else 0   # bigger money = more risk
    return {
        "id": fid, "type": ftype, "test": name, "severity": severity,
        "risk": int(min(100, SEVERITY_BASE[severity] + bonus)),
        "title": title, "why": why, "assertion": assertion, "procedure": procedure,
        "amount_at_risk": round(float(amount), 2), "vendor": vendor,
        "entry_ids": list(entry_ids), "evidence": evidence,
        "note": "Indicator for investigation - not a conclusion of fraud.",
    }

# evidence builders: each returns a small card the UI shows side-by-side
def ev_ledger(r):
    return {"source": "Ledger", "ref": r["entry_id"], "fields": {
        "Vendor": clean(r["vendor"]), "Invoice no": clean(r["invoice_no"]), "Date": dstr(r["date"]),
        "Amount": money(r["amount"]), "Posted by": clean(r.get("posted_by")), "Approved by": clean(r.get("approved_by"))}}

def ev_invoice(i):
    return {"source": "Invoice", "ref": i["invoice_no"] or i["file"], "fields": {
        "File": i["file"], "Vendor": i["vendor"], "Invoice no": i["invoice_no"],
        "Date": i["date"], "Amount": money(i["amount"]) if i["amount"] is not None else None}}

def ev_bank(b):
    return {"source": "Bank", "ref": b["txn_id"], "fields": {
        "Narration": b["vendor"], "Reference": b["ref"], "Date": dstr(b["date"]), "Amount": money(b["amount"])}}


# ================================================================== A. MATCHING
def test_ledger_vs_invoice(L, inv_map, invoices):
    out = []
    ledger_nos = {clean(r["invoice_no"]) for r in L}
    for r in L:
        no = clean(r["invoice_no"])
        inv = inv_map.get(no) if no else None
        if inv is None:
            out.append(make_finding(
                "UNSUPPORTED_ENTRY", "high", f"No invoice found for ledger entry {r['entry_id']}",
                f"Ledger entry {r['entry_id']} ({r['vendor']}, {money(r['amount'])}) refers to invoice "
                f"'{no or 'nothing'}' but no matching invoice document was uploaded.",
                [ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
            continue
        # --- amount check (accuracy)
        if inv["amount"] is not None and abs(inv["amount"] - r["amount"]) > 0.01:
            diff = r["amount"] - inv["amount"]
            pct = abs(diff) / max(inv["amount"], 1)
            sev = "critical" if pct >= 0.20 else "high" if pct >= 0.05 else "medium"
            out.append(make_finding(
                "AMOUNT_MISMATCH", sev, f"Amount differs on {no}: ledger {money(r['amount'])} vs invoice {money(inv['amount'])}",
                f"Invoice {no} states {money(inv['amount'])} but the ledger records {money(r['amount'])} - "
                f"a difference of {money(abs(diff))} ({pct:.1%}), ledger {'higher' if diff > 0 else 'lower'}.",
                [ev_invoice(inv), ev_ledger(r)], abs(diff), r["vendor"], [r["entry_id"]], r["entry_id"]))
        # --- vendor check (occurrence)
        if inv["vendor"] and sim(inv["vendor"], r["vendor"]) < 0.75:
            out.append(make_finding(
                "VENDOR_MISMATCH", "high", f"Vendor name differs on {no}",
                f"Invoice says '{inv['vendor']}' but ledger says '{r['vendor']}'.",
                [ev_invoice(inv), ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
        # --- cut-off check
        if inv["date"] and pd.notna(r["date"]) and pd.Timestamp(r["date"]) < pd.Timestamp(inv["date"]) - pd.Timedelta(days=1):
            out.append(make_finding(
                "POSTED_BEFORE_INVOICE", "medium", f"Entry {r['entry_id']} posted before invoice date",
                f"Ledger date {dstr(r['date'])} is earlier than invoice date {inv['date']}.",
                [ev_invoice(inv), ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
    # invoices that never reached the ledger (completeness)
    for no, inv in inv_map.items():
        if no not in ledger_nos:
            out.append(make_finding(
                "UNRECORDED_INVOICE", "medium", f"Invoice {no} is not in the ledger",
                f"Invoice {no} ({inv['vendor']}, {money(inv['amount'] or 0)}) was uploaded but no ledger entry uses it.",
                [ev_invoice(inv)], inv["amount"] or 0, inv["vendor"], [], no))
    # documents the reader was not sure about -> human check (human-in-the-loop)
    for inv in invoices:
        if inv["confidence"] < 0.75:
            out.append(make_finding(
                "EXTRACTION_REVIEW", "low", f"Please verify extraction of {inv['file']}",
                f"Only {int(inv['confidence']*4)} of 4 key fields could be read from this document.",
                [ev_invoice(inv)], 0, inv["vendor"], [], inv["file"]))
    return out


def three_way_bank_match(L, B):
    """Match every ledger entry to at most ONE bank transaction.
    Pass 1: bank reference == invoice number.  Pass 2: same vendor + same amount + close date."""
    used, match = set(), {}
    for pass_no in (1, 2):
        for r in L:
            if r["entry_id"] in match:
                continue
            best = None
            for bi, b in enumerate(B):
                if bi in used:
                    continue
                if pass_no == 1:
                    ok = clean(b["ref"]) and clean(r["invoice_no"]) and clean(b["ref"]) == clean(r["invoice_no"])
                else:
                    days = abs((pd.Timestamp(b["date"]) - pd.Timestamp(r["date"])).days) if pd.notna(b["date"]) and pd.notna(r["date"]) else 999
                    ok = abs(b["amount"] - r["amount"]) < 0.01 and sim(b["vendor"], r["vendor"]) >= 0.6 and days <= 15
                if ok:
                    best = bi
                    break
            if best is not None:
                used.add(best)
                match[r["entry_id"]] = best
    return match, used


def test_bank(L, B):
    out = []
    if not B:
        return out
    match, used = three_way_bank_match(L, B)
    last_bank_date = max((b["date"] for b in B if pd.notna(b["date"])), default=None)
    for r in L:
        bi = match.get(r["entry_id"])
        if bi is None:
            old = last_bank_date is not None and pd.notna(r["date"]) and (last_bank_date - r["date"]).days > 30
            out.append(make_finding(
                "NO_BANK_PAYMENT", "medium" if old else "low", f"No bank payment found for {r['entry_id']}",
                f"Ledger entry {r['entry_id']} ({r['vendor']}, {money(r['amount'])}, {dstr(r['date'])}) has no matching bank transaction"
                f"{' even though it is more than 30 days old' if old else ' (may simply be unpaid)'}.",
                [ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
        else:
            b = B[bi]
            if abs(b["amount"] - r["amount"]) > 0.01:
                out.append(make_finding(
                    "BANK_AMOUNT_DIFF", "high", f"Bank paid {money(b['amount'])} but ledger says {money(r['amount'])}",
                    f"Entry {r['entry_id']} and bank transaction {b['txn_id']} differ by {money(abs(b['amount']-r['amount']))}.",
                    [ev_ledger(r), ev_bank(b)], abs(b["amount"] - r["amount"]), r["vendor"], [r["entry_id"]], r["entry_id"]))
    for bi, b in enumerate(B):
        if bi not in used:
            out.append(make_finding(
                "UNRECORDED_BANK_TXN", "high", f"Bank payment {b['txn_id']} has no ledger entry",
                f"{money(b['amount'])} left the bank on {dstr(b['date'])} to '{b['vendor']}' (ref {b['ref']}) but is not in the ledger.",
                [ev_bank(b)], b["amount"], b["vendor"], [], b["txn_id"]))
    # duplicate payments (same reference paid twice)
    seen = {}
    for b in B:
        k = clean(b["ref"])
        if k:
            seen.setdefault(k, []).append(b)
    for k, rows in seen.items():
        if len(rows) > 1:
            out.append(make_finding(
                "DUPLICATE_PAYMENT", "critical", f"Reference {k} was paid {len(rows)} times",
                f"The bank statement shows {len(rows)} payments with reference {k}, total {money(sum(x['amount'] for x in rows))}.",
                [ev_bank(x) for x in rows], sum(x["amount"] for x in rows[1:]), rows[0]["vendor"], [], k))
    return out


# ================================================================== B. DUPLICATES
def test_duplicates(L):
    out, exact_pairs = [], set()
    groups = {}
    for r in L:
        no = clean(r["invoice_no"])
        if no:
            groups.setdefault((norm_vendor(r["vendor"]), no), []).append(r)
    for (v, no), rows in groups.items():
        if len(rows) > 1:
            ids = [x["entry_id"] for x in rows]
            exact_pairs.update(tuple(sorted((a, b))) for a in ids for b in ids if a != b)
            out.append(make_finding(
                "DUPLICATE_ENTRY", "critical", f"Invoice {no} booked {len(rows)} times",
                f"Entries {', '.join(ids)} all record invoice {no} for the same vendor - possible double booking of {money(rows[0]['amount'])}.",
                [ev_ledger(x) for x in rows], sum(x["amount"] for x in rows[1:]), rows[0]["vendor"], ids, no))
    # near duplicates: same vendor, same amount, within 7 days, different invoice number
    by = {}
    for r in L:
        by.setdefault((norm_vendor(r["vendor"]), round(r["amount"], 2)), []).append(r)
    for rows in by.values():
        rows = sorted((x for x in rows if pd.notna(x["date"])), key=lambda x: x["date"])
        for a, b in zip(rows, rows[1:]):
            if (b["date"] - a["date"]).days <= 7 and clean(a["invoice_no"]) != clean(b["invoice_no"]) \
                    and tuple(sorted((a["entry_id"], b["entry_id"]))) not in exact_pairs:
                out.append(make_finding(
                    "POSSIBLE_DUPLICATE", "high", f"Same amount twice for {a['vendor']} within {(b['date']-a['date']).days} days",
                    f"{a['entry_id']} and {b['entry_id']} have the same vendor and amount ({money(a['amount'])}) but different invoice numbers.",
                    [ev_ledger(a), ev_ledger(b)], b["amount"], a["vendor"], [a["entry_id"], b["entry_id"]], a["entry_id"] + b["entry_id"]))
    return out


# ================================================================== C. CONTROL TESTS
def test_controls(L, threshold):
    out = []
    # --- split purchases: several small entries, same vendor, within 3 days, together above the limit
    by = {}
    for r in L:
        if pd.notna(r["date"]) and 0.4 * threshold <= r["amount"] < threshold:   # each piece is "big but legal"
            by.setdefault(norm_vendor(r["vendor"]), []).append(r)
    for rows in by.values():
        rows.sort(key=lambda x: x["date"])
        i = 0
        while i < len(rows):
            win = [x for x in rows[i:] if (x["date"] - rows[i]["date"]).days <= 4]   # same vendor, within 4 days
            if len(win) >= 2 and sum(x["amount"] for x in win) >= threshold:
                ids = [x["entry_id"] for x in win]
                out.append(make_finding(
                    "SPLIT_TRANSACTIONS", "high", f"{len(win)} entries for {win[0]['vendor']} add up to {money(sum(x['amount'] for x in win))}",
                    f"Each entry is below the approval limit of {money(threshold)}, but together they total "
                    f"{money(sum(x['amount'] for x in win))} within {(win[-1]['date']-win[0]['date']).days + 1} days.",
                    [ev_ledger(x) for x in win], sum(x["amount"] for x in win), win[0]["vendor"], ids, "".join(ids)))
                i += len(win)
            else:
                i += 1
    # --- just below the limit (90%-99.99%)
    for r in L:
        if 0.90 * threshold <= r["amount"] < threshold:
            out.append(make_finding(
                "JUST_BELOW_THRESHOLD", "medium", f"{r['entry_id']} is {money(threshold - r['amount'])} below the approval limit",
                f"Amount {money(r['amount'])} sits just under the approval limit {money(threshold)}.",
                [ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
    # --- self approval (segregation of duties), grouped per person
    me = {}
    for r in L:
        p, a = clean(r.get("posted_by")), clean(r.get("approved_by"))
        if p and a and p.lower() == a.lower():
            me.setdefault(p, []).append(r)
    for person, rows in me.items():
        out.append(make_finding(
            "SELF_APPROVAL", "high", f"{person} posted and approved {len(rows)} entr{'y' if len(rows)==1 else 'ies'}",
            f"{person} is both the poster and the approver on {len(rows)} entries worth {money(sum(x['amount'] for x in rows))}. "
            "One person should not control both steps.",
            [ev_ledger(x) for x in rows[:6]], sum(x["amount"] for x in rows), None, [x["entry_id"] for x in rows], person))
    # --- high-value entries with no approver recorded
    for r in L:
        if r["amount"] >= threshold and not clean(r.get("approved_by")) and any(clean(x.get("approved_by")) for x in L):
            out.append(make_finding(
                "NO_APPROVAL", "high", f"{r['entry_id']} ({money(r['amount'])}) has no approver",
                f"Amount is above the approval limit {money(threshold)} but 'approved by' is empty.",
                [ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
    return out


# ================================================================== D. STATISTICS
def _chi2_p(x):
    """Chi-square p-value for 8 degrees of freedom (nine first digits)."""
    h = x / 2
    return math.exp(-h) * sum(h ** k / math.factorial(k) for k in range(4))


def benford(L):
    """First-digit analysis. Returns (chart data, finding-or-None).
    MAD thresholds are Nigrini's published guide:  <0.006 close, <0.012 acceptable, <0.015 marginal, else non-conforming."""
    digits = [int(str(int(a))[0]) for a in (r["amount"] for r in L) if a >= 10]
    n = len(digits)
    expected = np.array([math.log10(1 + 1 / d) for d in range(1, 10)])
    observed = np.array([digits.count(d) for d in range(1, 10)]) / max(n, 1)
    mad = float(np.mean(np.abs(observed - expected))) if n else 0.0
    chi_p = _chi2_p(float(n * np.sum((observed - expected) ** 2 / expected))) if n >= 30 else None
    # z-score per digit tells WHICH digits are too common / too rare
    z = [(abs(observed[i] - expected[i]) - 1 / (2 * max(n, 1))) / math.sqrt(expected[i] * (1 - expected[i]) / max(n, 1)) for i in range(9)] if n else [0] * 9
    verdict = "too few entries" if n < 100 else "close" if mad < 0.006 else "acceptable" if mad < 0.012 else "marginal" if mad < 0.015 else "non-conforming"
    data = {"n": n, "mad": round(mad, 4), "chi_square_p": None if chi_p is None else round(chi_p, 4), "verdict": verdict,
            "digits": [{"digit": d + 1, "expected": round(float(expected[d]), 4), "observed": round(float(observed[d]), 4),
                        "z": round(float(z[d]), 2), "flag": bool(z[d] > 1.96 and observed[d] > expected[d])} for d in range(9)]}
    finding = None
    if n >= 100 and mad >= 0.012:
        hot = [d["digit"] for d in data["digits"] if d["flag"]]
        rows = [r for r in L if r["amount"] >= 10 and int(str(int(r["amount"]))[0]) in hot]
        counts = {}
        for r in rows:
            counts[r["vendor"]] = counts.get(r["vendor"], 0) + 1
        top_v, top_n = max(counts.items(), key=lambda kv: kv[1]) if counts else (None, 0)
        focus = [r for r in rows if r["vendor"] == top_v] if top_n >= 5 else rows   # concentrated in one vendor?
        focus.sort(key=lambda x: -x["amount"])
        extra = (f" {top_n} of the {len(rows)} entries with those digits belong to one vendor: {top_v}." if top_n >= 5 else "")
        finding = make_finding(
            "BENFORD_DEVIATION", "medium" if mad >= 0.015 else "low",
            f"First digits {', '.join(map(str, hot)) or '-'} appear more often than Benford's Law predicts",
            f"Across {n} ledger amounts the first-digit pattern is '{verdict}' (MAD {mad:.4f}). Digits {hot} are over-represented - "
            f"invented or manipulated numbers often cause this.{extra}",
            [ev_ledger(x) for x in focus[:6]], sum(x["amount"] for x in focus), top_v if top_n >= 5 else None,
            [x["entry_id"] for x in focus[:30]], "benford")
    return data, finding


def test_outliers_and_rounding(L, threshold):
    out = []
    by = {}
    for r in L:
        by.setdefault(norm_vendor(r["vendor"]), []).append(r)
    for rows in by.values():
        # --- first-time vendor with a big payment
        if len(rows) == 1 and rows[0]["amount"] >= 0.5 * threshold:
            r = rows[0]
            out.append(make_finding(
                "FIRST_TIME_VENDOR", "medium", f"First and only payment to {r['vendor']} is large",
                f"{r['vendor']} appears only once in the ledger, for {money(r['amount'])}.",
                [ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
        # --- robust outlier inside the vendor's own history (median + MAD, not fooled by the outlier itself)
        if len(rows) >= 6:
            lx = np.log10([r["amount"] for r in rows])        # money is skewed -> work on the log scale
            med_l = np.median(lx)
            mad_l = max(np.median(np.abs(lx - med_l)), 0.05)  # floor so tiny spreads don't explode
            med = 10 ** med_l
            for r in rows:
                rz = 0.6745 * (math.log10(r["amount"]) - med_l) / mad_l   # robust z-score
                if rz > 3.5 and r["amount"] >= 5 * med:
                    out.append(make_finding(
                        "AMOUNT_OUTLIER", "high" if rz > 6 else "medium",
                        f"{r['entry_id']}: {money(r['amount'])} is {r['amount']/med:.1f}x this vendor's typical amount",
                        f"{r['vendor']}'s typical entry is about {money(med)}; this one is {r['amount']/med:.1f} times larger.",
                        [ev_ledger(r)], r["amount"] - med, r["vendor"], [r["entry_id"]], r["entry_id"]))
        # --- repeated exact-thousand amounts
        rnd = [r for r in rows if r["amount"] >= 5000 and r["amount"] % 1000 == 0]
        if len(rnd) >= 2:
            out.append(make_finding(
                "ROUND_AMOUNTS", "medium" if sum(x["amount"] for x in rnd) >= threshold else "low",
                f"{len(rnd)} round-number payments to {rnd[0]['vendor']}",
                f"{len(rnd)} entries are exact multiples of 1,000 (total {money(sum(x['amount'] for x in rnd))}). Real invoices rarely look like this.",
                [ev_ledger(x) for x in rnd[:6]], sum(x["amount"] for x in rnd), rnd[0]["vendor"], [x["entry_id"] for x in rnd], norm_vendor(rnd[0]["vendor"])))
    return out


def test_weekend(L):
    out = []
    if not L:
        return out
    p75 = float(np.percentile([r["amount"] for r in L], 75))
    by = {}
    for r in L:
        if pd.notna(r["date"]) and r["date"].weekday() >= 5 and r["amount"] >= p75:
            by.setdefault(clean(r.get("posted_by")) or "unknown user", []).append(r)
    for user, rows in by.items():
        if len(rows) >= 3:  # one weekend entry is normal; a habit is worth a look
            out.append(make_finding(
                "WEEKEND_POSTING", "low", f"{len(rows)} high-value weekend postings by {user}",
                f"{user} posted {len(rows)} entries above {money(p75)} (top quarter) on Saturdays/Sundays.",
                [ev_ledger(x) for x in rows[:6]], sum(x["amount"] for x in rows), None, [x["entry_id"] for x in rows], user))
    return out


# ================================================================== F. COMPLETENESS
def test_sequence_gaps(L, invoices):
    out = []
    nums = {}
    for no in {clean(r["invoice_no"]) for r in L} | {i["invoice_no"] for i in invoices}:
        m = re.match(r"^(.*?)(\d+)$", no or "")
        if m:
            nums.setdefault(m.group(1), []).append((int(m.group(2)), len(m.group(2))))
    for prefix, items in nums.items():
        vals = sorted({v for v, _ in items})
        width = max(w for _, w in items)
        if len(vals) >= 5:
            missing = sorted(set(range(vals[0], vals[-1] + 1)) - set(vals))
            if 0 < len(missing) <= 10:
                names = [f"{prefix}{str(m).zfill(width)}" for m in missing]
                out.append(make_finding(
                    "SEQUENCE_GAP", "medium" if len(missing) >= 3 else "low",
                    f"{len(missing)} invoice number(s) missing in series '{prefix}'",
                    f"Series {prefix}{vals[0]}..{vals[-1]} has gaps: {', '.join(names)}. Gaps can mean deleted, voided or hidden documents.",
                    [{"source": "Sequence", "ref": prefix, "fields": {"Missing": ", ".join(names), "Range": f"{vals[0]}-{vals[-1]}"}}],
                    0, None, [], prefix))
    return out


# ================================================================== E. MACHINE LEARNING
def test_ml(L, existing):
    """Isolation Forest = unsupervised: nobody tells it what 'bad' looks like. It isolates entries
    that are easy to separate from the crowd. We feed it simple, explainable features."""
    if IsolationForest is None or len(L) < 30:
        return []
    df = pd.DataFrame(L)
    vend_med = df.groupby(df["vendor"].map(norm_vendor))["amount"].transform("median")
    X = pd.DataFrame({
        "amount (log)": np.log1p(df["amount"]),
        "vs vendor median": np.log1p(df["amount"]) - np.log1p(vend_med),
        "weekday": df["date"].dt.weekday.fillna(0),
        "day of month": df["date"].dt.day.fillna(15),
        "round number": (df["amount"] % 1000 == 0).astype(int),
        "vendor entries": df.groupby(df["vendor"].map(norm_vendor))["amount"].transform("count"),
    })
    model = IsolationForest(n_estimators=200, contamination=0.03, random_state=42).fit(X)
    score = -model.score_samples(X)                          # higher = stranger
    flagged = np.argsort(-score)[: max(3, int(0.03 * len(L)))]
    z = (X - X.median()) / (X.std().replace(0, 1))           # which feature is the strangest for each entry?
    already = {e for f in existing for e in f["entry_ids"]}
    out = []
    for i in flagged:
        r = L[i]
        top = z.iloc[i].abs().sort_values(ascending=False).index[:2]
        reason = " and ".join(f"unusual '{c}'" for c in top)
        strength = int(min(100, (score[i] - score.min()) / (score.max() - score.min() + 1e-9) * 100))
        if r["entry_id"] in already:       # rules already caught it -> ML only corroborates
            for f in existing:
                if r["entry_id"] in f["entry_ids"]:
                    f["risk"] = min(100, f["risk"] + 4)
                    f["ml_corroborated"] = True
            continue
        out.append(make_finding(
            "ML_ANOMALY", "low", f"Statistical outlier: {r['entry_id']} ({r['vendor']})",
            f"No fixed rule fired, but the Isolation Forest model isolates this entry quickly ({reason}). Strangeness score {strength}/100.",
            [ev_ledger(r)], r["amount"], r["vendor"], [r["entry_id"]], r["entry_id"]))
    return out


# ================================================================== ORCHESTRATOR
def run_all(invoices, ledger_df, bank_df, threshold=50000.0):
    """Run every test and build the full analysis package."""
    L = ledger_df.to_dict("records")
    B = bank_df.to_dict("records") if bank_df is not None else []
    inv_map = {}
    for i in invoices:                       # first copy of each invoice number wins
        if i["invoice_no"] and i["invoice_no"] not in inv_map:
            inv_map[i["invoice_no"]] = i

    findings = []
    findings += test_ledger_vs_invoice(L, inv_map, invoices)
    findings += test_bank(L, B)
    findings += test_duplicates(L)
    findings += test_controls(L, threshold)
    findings += test_outliers_and_rounding(L, threshold)
    findings += test_weekend(L)
    findings += test_sequence_gaps(L, invoices)
    bdata, bfinding = benford(L)
    if bfinding:
        findings.append(bfinding)
    findings += test_ml(L, findings)         # runs last so it can corroborate earlier findings

    # same id twice (rare) -> keep the first
    seen, uniq = set(), []
    for f in findings:
        if f["id"] not in seen:
            seen.add(f["id"]); uniq.append(f)
    findings = sorted(uniq, key=lambda f: -f["risk"])

    # ---- vendor risk ranking (explainable: top finding + 5 points per extra finding)
    vr = {}
    for f in findings:
        if f["vendor"]:
            v = vr.setdefault(norm_vendor(f["vendor"]), {"vendor": f["vendor"], "findings": 0, "risk": 0, "amount_at_risk": 0.0})
            v["findings"] += 1
            v["risk"] = min(100, max(v["risk"], f["risk"]) + 5 * (v["findings"] - 1))
            v["amount_at_risk"] = round(v["amount_at_risk"] + f["amount_at_risk"], 2)
    vendor_risk = sorted(vr.values(), key=lambda v: -v["risk"])[:12]

    # ---- coverage / completion metrics
    total_val = float(sum(r["amount"] for r in L)) or 1.0
    supported = sum(r["amount"] for r in L if clean(r["invoice_no"]) in inv_map and
                    inv_map[clean(r["invoice_no"])]["amount"] is not None and
                    abs(inv_map[clean(r["invoice_no"])]["amount"] - r["amount"]) <= 0.01) if L else 0
    bank_match, _ = three_way_bank_match(L, B) if B else ({}, set())
    stats_ = {
        "ledger_entries": len(L), "ledger_value": round(total_val, 2), "invoices_read": len(invoices),
        "bank_txns": len(B), "findings": len(findings),
        "by_severity": {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITY_BASE},
        "invoice_supported_pct": round(100 * supported / total_val, 1),
        "bank_reconciled_pct": round(100 * len(bank_match) / max(len(L), 1), 1) if B else None,
        "avg_extraction_confidence": round(100 * float(np.mean([i["confidence"] for i in invoices])), 1) if invoices else 0,
        "overall_risk": int(np.mean([f["risk"] for f in findings[:10]])) if findings else 0,
        "threshold": threshold,
    }
    tests_run = [{"type": t, "name": v[0], "assertion": v[1], "exceptions": sum(1 for f in findings if f["type"] == t)}
                 for t, v in TESTS.items()]
    return {"findings": findings, "benford": bdata, "vendor_risk": vendor_risk, "stats": stats_, "tests": tests_run}
