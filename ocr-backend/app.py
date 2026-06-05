import os
os.environ["FLAGS_use_mkldnn"] = "0"

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import numpy as np
import cv2
from paddleocr import PaddleOCR
import urllib.request
import psycopg2
from psycopg2.extras import RealDictCursor
import uuid
import requests



app = FastAPI(title="OCR Backend", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://user:pass@database:5432/sroie")

# ── Chargement au démarrage (pas au premier appel) ──
print("Loading PaddleOCR models...")
ocr = PaddleOCR(use_angle_cls=True, lang="en", use_gpu=False)

# Warm-up : faire un faux appel pour charger tous les modèles en mémoire
print("Warming up OCR engine...")
dummy = np.zeros((100, 300, 3), dtype=np.uint8)
cv2.putText(dummy, "WARM UP TEST", (10, 50),
            cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
ocr.ocr(dummy, cls=True)
print("OCR engine ready!")

# ── Database ──────────────────────────────────────────────
def get_db():
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def save_receipt(file_id: str, filename: str, raw_text: str,
                 nb_lines: int, avg_confidence: float) -> str:
    """Insère le reçu en base, retourne l'UUID"""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO receipts
                (id, filename, raw_text, nb_lines, avg_confidence, status)
            VALUES (%s, %s, %s, %s, %s, 'ocr_done')
            ON CONFLICT (id) DO UPDATE SET
                raw_text       = EXCLUDED.raw_text,
                nb_lines       = EXCLUDED.nb_lines,
                avg_confidence = EXCLUDED.avg_confidence,
                status         = 'ocr_done',
                updated_at     = NOW()
            RETURNING id
        """, (file_id, filename, raw_text, nb_lines, avg_confidence))
        conn.commit()
        return file_id
    finally:
        conn.close()


def read_image_from_bytes(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Cannot decode image")
    return img


@app.get("/")
def root():
    return {"service": "ocr-backend", "status": "ok"}


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/ocr")
async def run_ocr(file: UploadFile = File(...)):

    if not file.content_type.startswith("image/"):
        raise HTTPException(400, f"Expected image, got {file.content_type}")

    data = await file.read()
    if len(data) == 0:
        raise HTTPException(400, "Empty file")

    try:
        img = read_image_from_bytes(data)
    except ValueError as e:
        raise HTTPException(422, f"Image decode error: {e}")

    # ── OCR ──
    try:
        result = ocr.ocr(img, cls=True)
    except Exception as e:
        raise HTTPException(500, f"OCR failed: {e}")

    lines = result[0] if result and result[0] else []

    parsed_lines = []
    for line in lines:
        box        = line[0]
        text       = line[1][0]
        confidence = round(float(line[1][1]), 4)
        parsed_lines.append({
            "text":       text,
            "confidence": confidence,
            "box": {
                "top_left":     [int(box[0][0]), int(box[0][1])],
                "top_right":    [int(box[1][0]), int(box[1][1])],
                "bottom_right": [int(box[2][0]), int(box[2][1])],
                "bottom_left":  [int(box[3][0]), int(box[3][1])],
            }
        })

    full_text   = "\n".join(l["text"] for l in parsed_lines)
    # ── NLP CALL ─────────────────────────────────────
    file_id = str(uuid.uuid4())
    nlp_result = {}

    try:
        nlp_response = requests.post(
            "http://nlp-service:8002/analyze",
            json={"text": full_text, "receipt_id": file_id},
            timeout=30
        )
        nlp_response.raise_for_status()
        nlp_result = nlp_response.json()

    except Exception as e:
        print(f"[WARNING] NLP service failed: {e}")
        nlp_result = {}

    confidences = [l["confidence"] for l in parsed_lines]
    avg_conf    = round(sum(confidences) / len(confidences), 4) if confidences else 0.0

    # ── Sauvegarde en base ──
    
    try:
        save_receipt(
            file_id        = file_id,
            filename       = file.filename,
            raw_text       = full_text,
            nb_lines       = len(parsed_lines),
            avg_confidence = avg_conf,
        )
    except Exception as e:
        print(f"[WARNING] DB save failed: {e}")
        # On ne bloque pas l'OCR si la DB est indisponible

    return {
        "receipt_id":     file_id,
        "text":           full_text,
        "lines":          parsed_lines,
        "nb_lines":       len(parsed_lines),
        "avg_confidence": avg_conf,
        "filename":       file.filename,
        "nlp_result":     nlp_result
    }


@app.get("/receipts")
def list_receipts(limit: int = 20, offset: int = 0):
    """Liste les reçus stockés en base"""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT * FROM receipt_summary
            LIMIT %s OFFSET %s
        """, (limit, offset))
        rows = cur.fetchall()
        cur.execute("SELECT COUNT(*) AS total FROM receipts")
        total = cur.fetchone()["total"]
        return {"total": total, "receipts": [dict(r) for r in rows]}
    finally:
        conn.close()


@app.get("/stats")
def get_stats():
    """Statistiques globales"""
    conn = get_db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM global_stats")
        return dict(cur.fetchone())
    finally:
        conn.close()