"""
extract.py  -  STEP 1 of the pipeline: turn raw files into clean tables.

Two jobs:
  1. Invoices (PDF / image / txt)  ->  read text (OCR if needed) -> pull out the key fields
     (invoice number, date, vendor, amount)   [the "Document AI" part of AuditFlow]
  2. Ledger / bank files (CSV / XLSX) -> normalise column names so the rest of the
     engine can rely on fixed names.
"""
import io
import re
import pandas as pd

# ---------------------------------------------------------------- text reading
def read_text(filename: str, data: bytes) -> str:
    """Return the text inside a file. Tries the cheap way first, OCR last."""
    name = filename.lower()
    text = ""

    if name.endswith(".pdf"):
        # Digital PDFs already contain text -> no OCR needed (fast + accurate)
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        # Scanned PDF = pages are pictures, so extracted text is empty -> try OCR
        if len(text.strip()) < 20:
            text = _ocr_pdf(data)
    elif name.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")):
        text = _ocr_image(data)
    else:  # .txt or anything else
        text = data.decode("utf-8", errors="ignore")
    return text


def _ocr_image(data: bytes) -> str:
    """OCR is optional: if Tesseract is not installed we return '' instead of crashing."""
    try:
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(io.BytesIO(data)))
    except Exception:
        return ""


def _ocr_pdf(data: bytes) -> str:
    try:
        import pytesseract
        from pdf2image import convert_from_bytes
        return "\n".join(pytesseract.image_to_string(img) for img in convert_from_bytes(data))
    except Exception:
        return ""

# ---------------------------------------------------------------- field extraction (NLP-lite)
# Regexes are deliberately forgiving: they accept "Invoice No", "Invoice Number", "Invoice #" ...
RE_INV_NO = re.compile(r"Invoice\s*(?:No\.?|Number|#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]+)", re.I)
RE_DATE = re.compile(r"(?:Invoice\s*)?Date\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})", re.I)
RE_VENDOR = re.compile(r"(?:Vendor|Supplier|Bill\s*From|From)\s*[:\-]?\s*([^\n\r]+)", re.I)
RE_TOTAL = re.compile(
    r"(?<![A-Za-z])(?:Grand\s*Total|Total\s*Due|Amount\s*Due|Total)\s*(?:\([^)]*\))?\s*[:\-]?\s*"
    r"(?:INR|Rs\.?|₹|\$)?\s*([\d,]+(?:\.\d{1,2})?)", re.I)


def _iso_date(s: str):
    """Convert 31/12/2026 or 2026-12-31 into ISO 2026-12-31 (so dates compare correctly)."""
    if not s:
        return None
    s = s.strip()
    if re.match(r"\d{4}-\d{2}-\d{2}$", s):
        return s
    m = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})$", s)
    if m:  # assume day-first (Indian format)
        d, mo, y = m.groups()
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    return None


def parse_invoice(filename: str, text: str) -> dict:
    """Pull structured fields out of one invoice's text. Also returns a confidence score."""
    inv = RE_INV_NO.search(text)
    dt = RE_DATE.search(text)
    ven = RE_VENDOR.search(text)
    totals = RE_TOTAL.findall(text)  # the LAST "total" is normally the grand total
    amount = float(totals[-1].replace(",", "")) if totals else None
    rec = {
        "file": filename,
        "invoice_no": inv.group(1).strip() if inv else None,
        "date": _iso_date(dt.group(1)) if dt else None,
        "vendor": ven.group(1).strip() if ven else None,
        "amount": amount,
    }
    found = sum(1 for k in ("invoice_no", "date", "vendor", "amount") if rec[k] is not None)
    rec["confidence"] = round(found / 4, 2)  # 1.0 = all four fields found
    rec["text"] = text[:1500]                # kept so the AI assistant can search it later
    return rec

# ---------------------------------------------------------------- tables (ledger / bank)
# Different companies name columns differently; map the common variants to ONE standard name.
ALIASES = {
    "entry_id": ["entry_id", "id", "voucher", "voucher_no", "journal_id", "entry"],
    "txn_id": ["txn_id", "transaction_id", "id", "utr", "txn"],
    "date": ["date", "posting_date", "txn_date", "value_date", "posted_on"],
    "vendor": ["vendor", "party", "payee", "supplier", "name", "description", "narration"],
    "invoice_no": ["invoice_no", "invoice", "inv_no", "invoice_number", "bill_no"],
    "amount": ["amount", "value", "debit", "total", "amt"],
    "ref": ["ref", "reference", "ref_no", "cheque_no"],
    "posted_by": ["posted_by", "user", "created_by", "entered_by"],
    "approved_by": ["approved_by", "approver", "authorised_by"],
}


def read_table(filename: str, data: bytes, kind: str) -> pd.DataFrame:
    """Load CSV/XLSX and return a DataFrame with standard columns. kind = 'ledger' | 'bank'."""
    if filename.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(data))
    else:
        df = pd.read_csv(io.BytesIO(data))
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]

    wanted = (["entry_id", "date", "vendor", "invoice_no", "amount", "posted_by", "approved_by"]
              if kind == "ledger" else ["txn_id", "date", "vendor", "amount", "ref"])
    out = pd.DataFrame()
    for std in wanted:
        col = next((c for c in ALIASES[std] if c in df.columns), None)
        out[std] = df[col] if col else None  # missing optional column -> empty
    # type clean-up
    out["amount"] = pd.to_numeric(out["amount"], errors="coerce").abs()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    for c in out.columns:
        if c not in ("amount", "date"):
            out[c] = out[c].astype("object").where(out[c].notna(), None)
            out[c] = out[c].map(lambda v: str(v).strip() if v is not None else None)
    return out.dropna(subset=["amount"]).reset_index(drop=True)
