import streamlit as st
import requests
from datetime import datetime, timezone

st.set_page_config(
    page_title="Muria Twilight Watch",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — Himawari-9 Satellite Connection Test")

st.info(
    "Modul eksperimental untuk menguji koneksi "
    "ke penyimpanan data satelit NOAA Himawari-9."
)

BUCKET_URL = (
    "https://noaa-himawari9.s3.amazonaws.com/"
    "?list-type=2&max-keys=5"
)

st.write("### 1. Pemeriksaan koneksi NOAA")

if st.button("UJI KONEKSI SATELIT", type="primary"):

    try:
        response = requests.get(
            BUCKET_URL,
            timeout=30
        )

        if response.status_code == 200:

            st.success("Koneksi ke server NOAA berhasil!")

            st.write("Status HTTP:", response.status_code)

            st.write(
                "Waktu pengujian:",
                datetime.now(timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S UTC"
                )
            )

            st.write("### 2. Respons server NOAA")

            st.code(
                response.text[:3000],
                language="xml"
            )

        else:
            st.error(
                f"Server memberikan HTTP {response.status_code}"
            )

    except requests.exceptions.Timeout:
        st.error("Koneksi mengalami timeout.")

    except requests.exceptions.RequestException as error:
        st.error(f"Koneksi gagal: {error}")

st.divider()

st.caption(
    "MURIA TWILIGHT WATCH | Experimental Satellite Module | V4.0"
)
