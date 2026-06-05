# Doceker_project_IABD
# OCR Intelligent System 

Système de numérisation intelligente de reçus basé sur PaddleOCR, avec extraction automatique des champs clés et persistance en base de données PostgreSQL.

---

## Architecture

```
ocr-project/
├── docker-compose.yml
├── frontend/
│   ├── app.py               
│   ├── requirements.txt
│   └── Dockerfile
├── ocr-backend/
│   ├── main.py              
│   ├── requirements.txt
│   └── Dockerfile
├── nlp-service/
│   ├── main.py              
│   ├── requirements.txt
│   └── Dockerfile
└── database/
    └── init.sql            
```

---

## Services

| Service | Port | Rôle |
|---|---|---|
| `frontend` | 8501 | Interface Streamlit — upload, résultats |
| `ocr-backend` | 8001 | FastAPI + PaddleOCR — extraction texte |
| `nlp-service` | 8002 | FastAPI — extraction champs + scoring |
| `database` | 5432 | PostgreSQL — persistance |

---

## Flux de traitement

```
Image JPG/PNG
     ↓
ocr-backend  →  PaddleOCR  →  texte brut + nb_lines + avg_confidence
     ↓
  Sauvegarde receipts (status: ocr_done)
     ↓
nlp-service  →  regex NLP  →  company, address, date, total
     ↓
  Sauvegarde extracted_fields (status: nlp_done)
     ↓
frontend  →  affichage résultats + confidence scores
```

---

## Champs extraits

| Champ | Description | Exemple |
|---|---|---|
| `company` | Nom du magasin | OJC MARKETING SDN BHD |
| `address` | Adresse | NO2&4 JALAN BAYU4 |
| `date` | Date du reçu | 15/01/2019 |
| `total` | Montant total | 193.00 |

---

## Base de données

### Tables

| Table | Description |
|---|---|
| `receipts` | Reçus bruts (texte OCR, nb lignes, confiance) |
| `extracted_fields` | Champs extraits par le NLP |
