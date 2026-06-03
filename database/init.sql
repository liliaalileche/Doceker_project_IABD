-- ─────────────────────────────────────────
-- Base de données : sroie
-- ─────────────────────────────────────────

CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─────────────────────────────────────────
-- TABLE 1 : reçus bruts
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS receipts (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    filename        VARCHAR(255)    NOT NULL,
    raw_text        TEXT,
    nb_lines        INTEGER         DEFAULT 0,
    avg_confidence  NUMERIC(5,4)    DEFAULT 0,
    status          VARCHAR(50)     DEFAULT 'pending',
    created_at      TIMESTAMP       DEFAULT NOW(),
    updated_at      TIMESTAMP       DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- TABLE 2 : champs extraits par le NLP
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS extracted_fields (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    receipt_id      UUID NOT NULL UNIQUE
                    REFERENCES receipts(id) ON DELETE CASCADE,
    company         VARCHAR(255),
    address         TEXT,
    date            VARCHAR(50),
    total           VARCHAR(50),
    conf_company    NUMERIC(4,2)    DEFAULT 0,
    conf_address    NUMERIC(4,2)    DEFAULT 0,
    conf_date       NUMERIC(4,2)    DEFAULT 0,
    conf_total      NUMERIC(4,2)    DEFAULT 0,
    conf_global     NUMERIC(4,2)    DEFAULT 0,
    fields_found    INTEGER         DEFAULT 0,
    created_at      TIMESTAMP       DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- TABLE 3 : vérité terrain SROIE
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS ground_truth (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    filename        VARCHAR(255)    NOT NULL UNIQUE,
    gt_company      VARCHAR(255),
    gt_address      TEXT,
    gt_date         VARCHAR(50),
    gt_total        VARCHAR(50),
    created_at      TIMESTAMP       DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- TABLE 4 : scores de précision
-- ─────────────────────────────────────────
CREATE TABLE IF NOT EXISTS evaluation_scores (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    receipt_id      UUID NOT NULL UNIQUE
                    REFERENCES receipts(id) ON DELETE CASCADE,
    filename        VARCHAR(255),
    match_company   BOOLEAN         DEFAULT FALSE,
    match_address   BOOLEAN         DEFAULT FALSE,
    match_date      BOOLEAN         DEFAULT FALSE,
    match_total     BOOLEAN         DEFAULT FALSE,
    score           NUMERIC(4,2)    DEFAULT 0,
    created_at      TIMESTAMP       DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- INDEX
-- ─────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_receipts_status
    ON receipts(status);

CREATE INDEX IF NOT EXISTS idx_receipts_created
    ON receipts(created_at DESC);

CREATE INDEX IF NOT EXISTS idx_extracted_receipt
    ON extracted_fields(receipt_id);

CREATE INDEX IF NOT EXISTS idx_gt_filename
    ON ground_truth(filename);

CREATE INDEX IF NOT EXISTS idx_eval_receipt
    ON evaluation_scores(receipt_id);

-- ─────────────────────────────────────────
-- VUE : résumé complet par reçu
-- ─────────────────────────────────────────
CREATE OR REPLACE VIEW receipt_summary AS
SELECT
    r.id,
    r.filename,
    r.status,
    r.avg_confidence,
    r.nb_lines,
    e.company,
    e.address,
    e.date,
    e.total,
    e.conf_global,
    e.fields_found,
    ev.match_company,
    ev.match_address,
    ev.match_date,
    ev.match_total,
    ev.score         AS precision_score,
    r.created_at
FROM receipts r
LEFT JOIN extracted_fields  e  ON e.receipt_id = r.id
LEFT JOIN evaluation_scores ev ON ev.receipt_id = r.id
ORDER BY r.created_at DESC;

-- ─────────────────────────────────────────
-- VUE : statistiques globales
-- ─────────────────────────────────────────
CREATE OR REPLACE VIEW global_stats AS
SELECT
    COUNT(*)                                        AS total_receipts,
    COUNT(*) FILTER (WHERE r.status = 'nlp_done')   AS processed,
    COUNT(*) FILTER (WHERE r.status = 'error')       AS errors,
    ROUND(AVG(r.avg_confidence) * 100, 1)            AS avg_ocr_confidence_pct,
    ROUND(AVG(ev.score) * 100, 1)                    AS avg_precision_pct,
    ROUND(AVG(e.fields_found), 2)                    AS avg_fields_found
FROM receipts r
LEFT JOIN extracted_fields  e  ON e.receipt_id = r.id
LEFT JOIN evaluation_scores ev ON ev.receipt_id = r.id;