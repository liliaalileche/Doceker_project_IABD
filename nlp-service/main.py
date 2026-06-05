from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import re
import os
import psycopg2
from psycopg2.extras import RealDictCursor

app = FastAPI(title="NLP Service", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://user:pass@database:5432/sroie")


# ── Modèles Pydantic ──────────────────────────────────────

class TextInput(BaseModel):
    text:       str
    receipt_id: str | None = None

class EvaluateInput(BaseModel):
    text:         str
    ground_truth: dict
    receipt_id:   str | None = None


# ── Database ──────────────────────────────────────────────

def get_db():
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def save_extracted_fields(receipt_id: str, extracted: dict, confidence: dict):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO extracted_fields
                (receipt_id, company, address, date, total,
                 conf_company, conf_address, conf_date, conf_total,
                 conf_global, fields_found)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (receipt_id) DO UPDATE SET
                company      = EXCLUDED.company,
                address      = EXCLUDED.address,
                date         = EXCLUDED.date,
                total        = EXCLUDED.total,
                conf_company = EXCLUDED.conf_company,
                conf_address = EXCLUDED.conf_address,
                conf_date    = EXCLUDED.conf_date,
                conf_total   = EXCLUDED.conf_total,
                conf_global  = EXCLUDED.conf_global,
                fields_found = EXCLUDED.fields_found
        """, (
            receipt_id,
            extracted.get("company"),
            extracted.get("address"),
            extracted.get("date"),
            extracted.get("total"),
            confidence.get("company", 0),
            confidence.get("address", 0),
            confidence.get("date",    0),
            confidence.get("total",   0),
            confidence.get("global",  0),
            extracted.get("fields_found", 0),
        ))
        cur.execute("""
            UPDATE receipts SET status='nlp_done', updated_at=NOW()
            WHERE id = %s
        """, (receipt_id,))
        conn.commit()
    finally:
        conn.close()


def save_evaluation(receipt_id: str, evaluation: dict):
    conn = get_db()
    try:
        cur = conn.cursor()
        scores = evaluation["scores"]
        cur.execute("""
            INSERT INTO evaluation_scores
                (receipt_id, match_company, match_address,
                 match_date, match_total, score)
            VALUES (%s,%s,%s,%s,%s,%s)
            ON CONFLICT (receipt_id) DO UPDATE SET
                match_company = EXCLUDED.match_company,
                match_address = EXCLUDED.match_address,
                match_date    = EXCLUDED.match_date,
                match_total   = EXCLUDED.match_total,
                score         = EXCLUDED.score
        """, (
            receipt_id,
            scores["company"]["exact"],
            scores["address"]["exact"],
            scores["date"]["exact"],
            scores["total"]["exact"],
            evaluation["global_score"],
        ))
        conn.commit()
    finally:
        conn.close()


# ── Extracteurs ───────────────────────────────────────────

def extract_company(lines: list[str]) -> tuple[str | None, float]:
    keywords = r"\b(SDN\.?\s*BHD|BHD|LTD|LLC|CO\.|CORP|INC|PTE|SARL|SAS|GMBH|GROUP)\b"
    for line in lines[:10]:
        if re.search(keywords, line.upper()):
            return line.strip(), 0.92
    for line in lines[:3]:
        if line.strip() and len(line.strip()) > 3:
            return line.strip(), 0.60
    return None, 0.0


def extract_address(lines: list[str]) -> tuple[str | None, float]:
    exclude = r"\b(ROC|GST|REG|TEL|FAX|EMAIL|INVOICE|CASHIER|APPROVAL)\b"
    strong  = r"\b(JALAN|JLN|STREET|ST\.?|ROAD|RD\.?|AVE\.?|BANDAR|TAMAN)\b"
    for line in lines:
        if re.search(strong, line.upper()) and not re.search(exclude, line.upper()):
            return line.strip(), 0.92
    for line in lines:
        if re.search(r"\bNO\.?\s*\d+", line.upper()) and not re.search(exclude, line.upper()):
            return line.strip(), 0.80
    for line in lines:
        if re.search(r"\b\d{5}\b", line) and not re.search(exclude, line.upper()):
            return line.strip(), 0.70
    return None, 0.0


def extract_date(lines: list[str]) -> tuple[str | None, float]:
    patterns = [
        (r"\b(\d{2}/\d{2}/\d{4})\d{1,2}:\d{2}:\d{2}\s*(?:AM|PM)?\b", 0.96),
        (r"\b(\d{2}[/\-]\d{2}[/\-]\d{4})\b",                                                       0.95),
        (r"\b(\d{4}[/\-]\d{2}[/\-]\d{2})\b",                                                       0.95),
        (r"\b(\d{2}[/\-]\d{2}[/\-]\d{4})\d{2}:\d{2}",                                              0.93),
        (r"\b(\d{1,2}\s+(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\.?\s+\d{4})\b", 0.90),
        (r"\b((?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\.?\s+\d{1,2}\s+\d{4})\b", 0.90),
        (r"\b(\d{2}[/\-]\d{2}[/\-]\d{2})\b",                                                       0.75),
    ]
    full_text = "\n".join(lines).upper()
    for pattern, confidence in patterns:
        m = re.search(pattern, full_text)
        if m:
            return m.group(1), confidence
    return None, 0.0


def extract_total(lines: list[str]) -> tuple[str | None, float]:

    # ── 0. nettoyage OCR ─────────────────────────────
    lines = [l.strip().upper() for l in lines if l and l.strip()]

    patterns = [
        (r"TOTAL\s*INCLUDES?\s*G?S?T.*?(\d+[.,]\d{2})", 0.92),
        (r"GRAND\s*TOTAL\s*[:\-]?\s*(\d+[.,]\d{2})", 0.97),
        (r"NET\s*TOTAL\s*[:\-]?\s*(\d+[.,]\d{2})", 0.95),
        (r"AMOUNT\s*DUE\s*[:\-]?\s*(\d+[.,]\d{2})", 0.95),
        (r"TOTAL\s*(?:AMOUNT)?\s*[:\-]?\s*(\d+[.,]\d{2})", 0.90),
        (r"(?:^|\s)TOTAL\s+(\d+[.,]\d{2})", 0.88),
        (r"CASH\s*[:\-]?\s*(\d+[.,]\d{2})", 0.70),
    ]

    full_text = "\n".join(lines)

    # ── 1. regex classique ───────────────────────────
    for pattern, confidence in patterns:
        m = re.search(pattern, full_text)
        if m:
            return m.group(1).replace(",", "."), confidence

    # ── 2. fallback intelligent TOTAL + GST / TAX ────
    for i, line in enumerate(lines):

        if "TOTAL" in line and ("GsT" in line or "TAX" in line):

            # 2.1 montant dans la même ligne
            m = re.search(r"(\d+[.,]\d{2})", line)
            if m:
                return m.group(1).replace(",", "."), 0.90

            # 2.2 montant dans les 3 lignes suivantes
            for j in range(1, 4):
                if i + j < len(lines):
                    m2 = re.search(r"(\d+[.,]\d{2})", lines[i + j])
                    if m2:
                        return m2.group(1).replace(",", "."), 0.88

    # ── 3. fallback global TOTAL (ULTIME) ───────────
    for i, line in enumerate(lines):
        if "TOTAL" in line:
            for j in range(i, min(i + 5, len(lines))):
                m = re.search(r"(\d+[.,]\d{2})", lines[j])
                if m:
                    return m.group(1).replace(",", "."), 0.70

    return None, 0.0


def extract_all(text: str) -> dict:
    lines = [l for l in text.splitlines() if l.strip()]

    company, company_conf = extract_company(lines)
    address, address_conf = extract_address(lines)
    date,    date_conf    = extract_date(lines)
    total,   total_conf   = extract_total(lines)

    scores   = [s for s in [company_conf, address_conf, date_conf, total_conf] if s > 0]
    avg_conf = round(sum(scores) / len(scores), 4) if scores else 0.0

    return {
        "company": company,
        "address": address,
        "date":    date,
        "total":   total,
        "confidence": {
            "company": round(company_conf, 2),
            "address": round(address_conf, 2),
            "date":    round(date_conf,    2),
            "total":   round(total_conf,   2),
            "global":  avg_conf,
        },
        "fields_found": sum(1 for v in [company, address, date, total] if v),
    }


# ── Scoring réel vs ground truth ─────────────────────────

def normalize(text: str) -> str:
    if not text:
        return ""
    text = text.upper().strip()
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def score_exact(predicted: str, gt: str) -> float:
    if not predicted or not gt:
        return 0.0
    return 1.0 if normalize(predicted) == normalize(gt) else 0.0


def score_partial(predicted: str, gt: str) -> float:
    if not predicted or not gt:
        return 0.0
    words_pred = set(normalize(predicted).split())
    words_gt   = set(normalize(gt).split())
    if not words_gt:
        return 0.0
    common = words_pred & words_gt
    return round(len(common) / len(words_gt), 2)


def score_field(predicted: str, gt: str) -> dict:
    exact   = score_exact(predicted, gt)
    partial = score_partial(predicted, gt)

    if exact == 1.0:
        verdict = "exact"
    elif partial >= 0.75:
        verdict = "partial"
    elif partial >= 0.40:
        verdict = "weak"
    else:
        verdict = "miss"

    return {
        "predicted": predicted,
        "expected":  gt,
        "exact":     exact == 1.0,
        "partial":   partial,
        "verdict":   verdict,
    }


def evaluate(extracted: dict, ground_truth: dict) -> dict:
    fields = ["company", "address", "date", "total"]
    scores = {}
    for field in fields:
        scores[field] = score_field(
            extracted.get(field),
            ground_truth.get(field, "")
        )
    partials     = [scores[f]["partial"] for f in fields]
    global_score = round(sum(partials) / len(partials), 4)
    exact_count  = sum(1 for f in fields if scores[f]["exact"])
    return {
        "scores":       scores,
        "global_score": global_score,
        "exact_count":  exact_count,
        "total_fields": len(fields),
        "summary":      f"{exact_count}/{len(fields)} exact matches — {round(global_score*100, 1)}% overall",
    }


####Endpoints 

@app.get("/")
def root():
    return {"service": "nlp-service", "status": "ok"}


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/analyze")
def analyze(payload: TextInput):
    if not payload.text.strip():
        raise HTTPException(400, "Empty text")

    result = extract_all(payload.text)

    if payload.receipt_id:
        try:
            save_extracted_fields(
                receipt_id = payload.receipt_id,
                extracted  = result,
                confidence = result["confidence"],
            )
        except Exception as e:
            print(f"[WARNING] DB save failed: {e}")

    return result


@app.post("/analyze/evaluate")
def analyze_and_evaluate(payload: EvaluateInput):
    if not payload.text.strip():
        raise HTTPException(400, "Empty text")

    extracted   = extract_all(payload.text)
    eval_result = evaluate(extracted, payload.ground_truth)

    if payload.receipt_id:
        try:
            save_extracted_fields(
                receipt_id = payload.receipt_id,
                extracted  = extracted,
                confidence = extracted["confidence"],
            )
            save_evaluation(
                receipt_id = payload.receipt_id,
                evaluation = eval_result,
            )
        except Exception as e:
            print(f"[WARNING] DB save failed: {e}")

    return {**extracted, "evaluation": eval_result}


@app.get("/history")
def get_history(limit: int = 20):
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM receipt_summary LIMIT %s", (limit,))
        return {"history": [dict(r) for r in cur.fetchall()]}
    finally:
        conn.close()