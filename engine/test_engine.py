"""
test_engine.py - proves the engine finds the problems PLANTED in sample_data.
Run:  python test_engine.py
"""
import json, os, glob
import checks, extract, sampling

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sample_data")


def run():
    inv = []
    for p in sorted(glob.glob(f"{D}/invoices/*.pdf")):          # read every invoice PDF
        inv.append(extract.parse_invoice(os.path.basename(p), extract.read_text(p, open(p, "rb").read())))
    L = extract.read_table("ledger.csv", open(f"{D}/ledger.csv", "rb").read(), "ledger")
    B = extract.read_table("bank.csv", open(f"{D}/bank.csv", "rb").read(), "bank")
    return inv, L, B, checks.run_all(inv, L, B, 50000.0)


if __name__ == "__main__":
    inv, L, B, res = run()
    key = json.load(open(f"{D}/answer_key.json"))
    found = {}
    for f in res["findings"]:
        found.setdefault(f["type"], []).append(f)
    print(f"invoices read: {len(inv)} (avg confidence {res['stats']['avg_extraction_confidence']}%)")
    print(f"findings: {len(res['findings'])}  by type:", {t: len(v) for t, v in found.items()})
    print("benford:", res["benford"]["verdict"], res["benford"]["mad"])
    # every planted problem type must appear at least once
    expect = ["AMOUNT_MISMATCH", "DUPLICATE_ENTRY", "DUPLICATE_PAYMENT", "POSSIBLE_DUPLICATE", "SPLIT_TRANSACTIONS",
              "JUST_BELOW_THRESHOLD", "UNSUPPORTED_ENTRY", "UNRECORDED_INVOICE", "UNRECORDED_BANK_TXN", "BANK_AMOUNT_DIFF",
              "SELF_APPROVAL", "NO_APPROVAL", "FIRST_TIME_VENDOR", "AMOUNT_OUTLIER", "ROUND_AMOUNTS", "BENFORD_DEVIATION",
              "WEEKEND_POSTING", "EXTRACTION_REVIEW", "SEQUENCE_GAP"]
    missing = [t for t in expect if t not in found]
    print("NOT DETECTED:", missing or "none - all planted problems found")
    print("sample:", sampling.mus_sample(L.to_dict("records"))["n"], "entries")
    for f in res["findings"][:12]:
        print(f"  {f['risk']:3} {f['severity']:8} {f['id']}  {f['title']}")
