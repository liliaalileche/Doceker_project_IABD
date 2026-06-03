import streamlit as st
import requests

from PIL import Image


OCR_API_URL  = "http://ocr-backend:8001/ocr"
NLP_API_URL  = "http://nlp-service:8002/analyze"


st.set_page_config(page_title="OCR Intelligent", layout="wide")
st.title("OCR Intelligent System")

uploaded_file = st.file_uploader("Upload Image", type=["png", "jpg", "jpeg"])


if uploaded_file is not None:

    col1, col2 = st.columns([1, 1])

    with col1:
        image = Image.open(uploaded_file)
        st.image(image, caption="Uploaded Image", width="stretch")

    if st.button("Run OCR ", use_container_width=True):

        # ── Étape 1 : OCR ──────────────────────────────────
        with st.spinner("Running OCR..."):
            uploaded_file.seek(0)
            files = {"file": (uploaded_file.name, uploaded_file.read(), "image/jpeg")}
            try:
                ocr_response = requests.post(OCR_API_URL, files=files, timeout=120)
                ocr_response.raise_for_status()
            except requests.exceptions.ConnectionError:
                st.error("Cannot reach OCR backend (ocr-backend:8001)")
                st.stop()
            except requests.exceptions.Timeout:
                st.error("OCR service timeout")
                st.stop()

        # ← receipt_id récupéré ici
        ocr_data   = ocr_response.json()
        ocr_text   = ocr_data.get("text", "")
        receipt_id = ocr_data.get("receipt_id")

        with col2:
            st.subheader("Extracted Text")
            st.text_area("Raw OCR output", ocr_text, height=300)
            st.caption(
                f"**{ocr_data.get('nb_lines', 0)} lines** — "
                f"avg confidence **{ocr_data.get('avg_confidence', 0):.0%}** — "
                f"ID: `{receipt_id}`"
            )

        # ── Étape 2 : NLP ───────────────────────────────────
        with st.spinner("Analyzing text (NLP)..."):
            try:
                nlp_response = requests.post(
                    NLP_API_URL,
                    json={
                        "text":       ocr_text,
                        "receipt_id": receipt_id,
                    },
                    timeout=30
                )
                nlp_response.raise_for_status()
            except requests.exceptions.ConnectionError:
                st.error("Cannot reach NLP service (nlp-service:8002)")
                st.stop()

        nlp_result = nlp_response.json()

        # ── Champs extraits ─────────────────────────────────
        st.divider()
        st.subheader("Extracted Fields")

        cols = st.columns(4)
        fields = [
            ("Company", nlp_result.get("company")),
            ("Address", nlp_result.get("address")),
            ("Date",    nlp_result.get("date")),
            ("Total",   nlp_result.get("total")),
        ]
        for label, value in fields:
            st.markdown(f"**{label}**")
            st.write(value or "—")
            st.divider()

        # ── Evaluation vs Ground Truth ──────────────────────
        evaluation = nlp_result.get("evaluation")
        
        st.divider()
        st.subheader("Confidence Scores")
        conf = nlp_result.get("confidence", {})
        score_cols = st.columns(len(conf))
        for col, (field, score) in zip(score_cols, conf.items()):
            with col:
                st.metric(label=field, value=f"{score:.0%}")

        # ── JSON brut ───────────────────────────────────────
        with st.expander("Raw JSON"):
            st.json(nlp_result)