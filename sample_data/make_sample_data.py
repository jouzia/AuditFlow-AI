"""
make_sample_data.py  -  builds a realistic fake company (Jan-Jun 2026) with KNOWN, PLANTED problems,
so you can demo AuditFlow AI and prove it finds them.

Run:  python make_sample_data.py
Makes: invoices/*.pdf   ledger.csv   bank.csv   answer_key.json (which problem was planted where)
All names and numbers are invented.
"""
import csv, json, os
from datetime import date, timedelta
import numpy as np
from random import Random
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

rng, nrng = Random(2026), np.random.RandomState(2026)   # fixed seeds -> same data every time
HERE = os.path.dirname(os.path.abspath(__file__))
BANK_CUTOFF = date(2026, 7, 10)                          # bank statement ends here

# name, invoice prefix, typical size as log10(rupees)
REGULAR = [("Sri Lakshmi Traders", "SLT", 3.4), ("Metro Office Supplies", "MOS", 3.1), ("Bharat Electricals", "BEL", 3.9),
           ("Kaveri Logistics", "KAV", 3.7), ("Blue Orbit IT Services", "BOI", 4.1), ("Annapoorna Catering", "ANN", 3.3),
           ("Rapid Print Solutions", "RPS", 4.3), ("Greenleaf Stationers", "GLS", 2.8), ("Chola Engineering Works", "CEW", 3.95),
           ("Vista Advertising", "VAD", 4.0), ("Sundaram Hardware", "SUN", 3.5), ("Neptune Water Tech", "NWT", 3.8),
           ("Pioneer Security Services", "PSS", 4.2), ("Coastal Packaging", "CPK", 3.6), ("Madras Tech Solutions", "MTS", 4.05),
           ("Orchid Cleaning Services", "OCS", 3.2), ("Everest Fuel Agencies", "EFA", 3.95), ("Lotus Travels", "LTV", 3.55)]
POSTERS, APPROVERS = ["Anitha", "Karthik", "Meena"], ["Ravi", "Priya"]
rows, seq_next = [], {}


def weekday(d):                       # push Sat/Sun to Monday
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def rand_day(a=date(2026, 1, 5), b=date(2026, 6, 26)):
    return weekday(a + timedelta(days=rng.randint(0, (b - a).days)))


def new_row(vendor, prefix, amount, inv_date, tag=None, inv_no="AUTO"):
    """Create one transaction. inv_no AUTO -> next number in this vendor's series."""
    if inv_no == "AUTO":
        seq_next[prefix] = seq_next.get(prefix, rng.randint(10, 60)) + 1
        inv_no = f"{prefix}-{seq_next[prefix]:04d}"
    led = weekday(inv_date + timedelta(days=rng.randint(0, 3)))
    r = dict(vendor=vendor, prefix=prefix, inv_no=inv_no, inv_date=inv_date, led_date=led, amount=amount, inv_amount=amount,
             bank_amount=amount, poster=rng.choice(POSTERS), approver=rng.choice(APPROVERS), pdf=True, ledger=True,
             bank=True, bank_dup=False, smudge=False, tag=tag, bank_date=weekday(led + timedelta(days=rng.randint(2, 12))))
    if r["bank_date"] > BANK_CUTOFF:
        r["bank"] = False             # not paid yet
    rows.append(r)
    return r


def amt(logc, sigma=0.5):
    a = round(float(np.clip(10 ** (logc + nrng.normal(0, sigma)), 250, 92000)), 2)
    return a + 0.37 if a % 1000 == 0 else a


# ------------------------------------------------------------ 1. normal business
by_vendor = {}
for name, prefix, logc in REGULAR:
    n = 14 if prefix == "MOS" else rng.randint(9, 13)
    sig = 0.3 if prefix == "SLT" else 0.5      # SLT = very regular vendor (so one huge bill really stands out)
    for d in sorted(rand_day() for _ in range(n)):
        by_vendor.setdefault(name, []).append(new_row(name, prefix, amt(logc, sig), d))
V = lambda name, i: by_vendor[name][i]      # shortcut: i-th normal row of a vendor

# ------------------------------------------------------------ 2. planted problems
key = {}
r = V("Kaveri Logistics", 4);  r.update(inv_amount=48250.00, amount=84250.00, bank_amount=48250.00, tag="AMOUNT_MISMATCH (digits swapped; bank paid the invoice amount)")
r = V("Vista Advertising", 3); r.update(inv_amount=12400.00, amount=12940.00, bank_amount=12940.00, tag="AMOUNT_MISMATCH (small)")
r = V("Bharat Electricals", 5)                       # duplicate booking + duplicate payment
d = dict(r); d.update(led_date=weekday(r["led_date"] + timedelta(days=6)), pdf=False, bank_date=weekday(r["bank_date"] + timedelta(days=6)),
                      tag="DUPLICATE_ENTRY + DUPLICATE_PAYMENT"); rows.append(d)
r = V("Blue Orbit IT Services", 4)                   # same bill re-submitted with a new number
d = new_row(r["vendor"], r["prefix"], r["amount"], r["inv_date"] + timedelta(days=3), "POSSIBLE_DUPLICATE")
for i, (dd, a) in enumerate([(date(2026, 4, 14), 24480.50), (date(2026, 4, 15), 22815.00), (date(2026, 4, 16), 23990.75)]):
    new_row("Rapid Print Solutions", "RPS", a, dd, "SPLIT_TRANSACTIONS")
new_row("Madras Tech Solutions", "MTS", 49750.25, date(2026, 5, 11), "JUST_BELOW_THRESHOLD")
V("Sundaram Hardware", 2).update(pdf=False, tag="UNSUPPORTED_ENTRY (invoice file missing)")
V("Coastal Packaging", 3).update(pdf=False, tag="UNSUPPORTED_ENTRY (invoice file missing)")
r = new_row("Local Cartage & Labour", "LCL", 18640.40, date(2026, 3, 9), "UNSUPPORTED_ENTRY (no invoice number)", inv_no="")
r.update(pdf=False)
r = new_row("Greenleaf Stationers", "GLS", 4310.20, date(2026, 5, 20), "UNRECORDED_INVOICE"); r.update(ledger=False, bank=False)
V("Chola Engineering Works", 2).update(bank_amount=V("Chola Engineering Works", 2)["amount"] + 3500, tag="BANK_AMOUNT_DIFF")
for v in ["Annapoorna Catering", "Orchid Cleaning Services", "Everest Fuel Agencies", "Lotus Travels"]:
    V(v, 1).update(poster="Karthik", approver="Karthik", tag="SELF_APPROVAL")
new_row("Chola Engineering Works", "CEW", 78300.00, date(2026, 5, 27), "NO_APPROVAL").update(approver="")
new_row("Zenith Global Ventures", "ZGV", 41300.00, date(2026, 6, 3), "FIRST_TIME_VENDOR")
slt = V("Sri Lakshmi Traders", 6); med = float(np.median([x["amount"] for x in by_vendor["Sri Lakshmi Traders"]]))
big = round(min(med * 30, 91000) + 0.55, 2); slt.update(amount=big, inv_amount=big, bank_amount=big, approver="Ravi", tag="AMOUNT_OUTLIER")
for a, d in [(15000.00, date(2026, 2, 10)), (20000.00, date(2026, 3, 17)), (25000.00, date(2026, 5, 5))]:
    new_row("Sunrise Consultancy", "SRC", a, d, "ROUND_AMOUNTS")
for d in sorted(rand_day() for _ in range(30)):      # invented numbers: all start with 7 or 8 -> Benford
    new_row("Apex Facility Services", "APX", round(rng.uniform(7000, 8999), 2), d, "BENFORD (fabricated-looking amounts)")
cand = [x for x in rows if x["tag"] is None and x["amount"] >= 20000 and x["ledger"]]
for x in rng.sample(cand, 4):                        # high-value postings on Saturdays by one user
    x.update(poster="Meena", led_date=x["led_date"] + timedelta(days=(5 - x["led_date"].weekday()) % 7 or 7), tag="WEEKEND_POSTING")
    x["bank_date"] = max(x["bank_date"], x["led_date"] + timedelta(days=3))
V("Pioneer Security Services", 2).update(smudge=True, tag="EXTRACTION_REVIEW (smudged scan)")
# gap in invoice series: remove 3 invoices in the middle of Metro Office Supplies
mos = by_vendor["Metro Office Supplies"]
gone = [mos[3], mos[7], mos[8]]
for g in gone:
    rows.remove(g)
key["SEQUENCE_GAP"] = [g["inv_no"] for g in gone]

# ------------------------------------------------------------ 3. write ledger + bank + PDFs
led = sorted([x for x in rows if x["ledger"]], key=lambda x: (x["led_date"], x["inv_no"]))
for i, x in enumerate(led, 1):
    x["entry_id"] = f"JV-{i:04d}"
    if x["tag"]:
        key.setdefault(x["tag"], []).append(x["entry_id"])
with open(f"{HERE}/ledger.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["entry_id", "date", "vendor", "invoice_no", "amount", "account", "posted_by", "approved_by"])
    for x in led:
        w.writerow([x["entry_id"], x["led_date"], x["vendor"], x["inv_no"], f"{x['amount']:.2f}", "Purchases", x["poster"], x["approver"]])

bank = []
for x in rows:
    if x["bank"] and x["ledger"]:
        bank.append((x["bank_date"], "NEFT " + x["vendor"].upper(), x["bank_amount"], x["inv_no"]))
bank.append((date(2026, 5, 19), "CASH WITHDRAWAL SELF", 35000.00, "CASH-WD-01"))
key["UNRECORDED_BANK_TXN"] = ["CASH-WD-01"]
bank.sort()
with open(f"{HERE}/bank.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["txn_id", "date", "description", "amount", "reference"])
    for i, (d, desc, a, ref) in enumerate(bank, 1):
        w.writerow([f"TXN-{i:05d}", d, desc, f"{a:.2f}", ref])

os.makedirs(f"{HERE}/invoices", exist_ok=True)
for fn in os.listdir(f"{HERE}/invoices"):
    os.remove(f"{HERE}/invoices/{fn}")
done = set()
for x in rows:
    if not x["pdf"] or x["inv_no"] in done:
        continue
    done.add(x["inv_no"])
    s = sum(map(ord, x["prefix"])) % 3                    # 3 layouts so the reader sees variety
    no_l, ven_l, tot_l = [("Invoice No", "Vendor", "Total (INR)"), ("Invoice Number", "Bill From", "Grand Total"), ("Invoice #", "Supplier", "Amount Due")][s]
    d = x["inv_date"]; ds = [d.isoformat(), d.strftime("%d/%m/%Y"), d.strftime("%d-%m-%Y")][s]
    base = x["inv_amount"] / 1.18
    c = canvas.Canvas(f"{HERE}/invoices/{x['inv_no']}.pdf", pagesize=A4)
    y = 800
    for line, size in [("TAX INVOICE", 18), (f"{ven_l}: {x['vendor']}", 12), (f"{no_l}: {x['inv_no']}", 12),
                       ("" if x["smudge"] else f"Date: {ds}", 12), ("Bill To: Demo Manufacturing Pvt Ltd, Cuddalore", 10),
                       ("Description: Goods / services as per order", 10), (f"Subtotal: {base:,.2f}", 11),
                       (f"GST 18%: {x['inv_amount'] - base:,.2f}", 11), ("" if x["smudge"] else f"{tot_l}: {x['inv_amount']:,.2f}", 14)]:
        c.setFont("Helvetica-Bold" if size > 12 else "Helvetica", size)
        c.drawString(60, y, line); y -= size + 14
    c.save()

json.dump(key, open(f"{HERE}/answer_key.json", "w"), indent=1)
print("ledger entries:", len(led), "| bank txns:", len(bank), "| invoice PDFs:", len(done))
