import streamlit as st
import requests
import bz2
import hashlib
from datetime import datetime, timezone

st.set_page_config(
    page_title="Muria Twilight Watch V4",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — NOAA Satellite Download Test")

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

FILE_KEY = (
    "AHI-L1b-FLDK/2026/12/27/1630/"
    "HS_H09_20261227_1630_B13_FLDK_R20_S0910.DAT.bz2"
)

st.info("Pengujian pengunduhan satu sampel data satelit NOAA.")

if st.button("DOWNLOAD DATA SATELIT", type="primary"):

    try:
        with st.spinner("Mengunduh data dari NOAA..."):

            response = requests.get(
                BUCKET + FILE_KEY,
                timeout=60
            )

            response.raise_for_status()

            compressed_data = response.content

            st.success("Download berhasil!")

            st.metric(
                "Ukuran file terunduh",
                f"{len(compressed_data) / 1048576:.2f} MB"
            )

            st.write(
                "HTTP Status:",
                response.status_code
            )

            st.write(
                "SHA-256:",
                hashlib.sha256(compressed_data).hexdigest()
            )

            st.write("### Pemeriksaan format")

            decompressed_data = bz2.decompress(compressed_data)

            st.success("File BZ2 berhasil didekompresi!")

            st.metric(
                "Ukuran data setelah dekompresi",
                f"{len(decompressed_data) / 1048576:.2f} MB"
            )

            st.write(
                "Waktu pengujian:",
                datetime.now(timezone.utc).strftime(
                    "%Y-%m-%d %H:%M:%S UTC"
                )
            )

            st.download_button(
                "UNDUH DATA MENTAH",
                data=compressed_data,
                file_name="himawari_B13_sample.DAT.bz2",
                mime="application/octet-stream"
            )

    except requests.exceptions.RequestException as error:
        st.error(f"Download gagal: {error}")

    except (OSError, EOFError) as error:
        st.error(f"Dekompresi gagal: {error}")

    except Exception as error:
        st.error(f"Kesalahan: {error}")

st.divider()

st.caption("MURIA TWILIGHT WATCH | V4.0")
