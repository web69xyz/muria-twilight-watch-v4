import streamlit as st
import requests
import tempfile
import os
import traceback

from satpy import Scene

st.set_page_config(
    page_title="Muria Twilight Watch V4",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — Himawari-9 Decoder Test")

st.info(
    "Pengujian pembacaan data mentah "
    "Himawari-9 menggunakan Satpy."
)

FILE_KEY = (
    "AHI-L1b-FLDK/2026/12/27/1630/"
    "HS_H09_20261227_1630_B13_FLDK_R20_"
    "S0910.DAT.bz2"
)

FILE_URL = (
    "https://noaa-himawari9.s3.amazonaws.com/"
    + FILE_KEY
)

st.write("### 1. Pemeriksaan Satpy")

try:
    import satpy
    st.success(f"Satpy berhasil dimuat. Versi: {satpy.__version__}")
except Exception as error:
    st.error(f"Satpy gagal dimuat: {error}")
    st.stop()

st.write("### 2. Pengujian decoder")

if st.button("UJI DECODER HIMAWARI-9", type="primary"):

    temp_file = None

    try:
        with st.spinner("Mengunduh sampel dan membaca data..."):

            response = requests.get(
                FILE_URL,
                timeout=90
            )

            response.raise_for_status()

            import tempfile
import os

temp_dir = tempfile.mkdtemp()

original_filename = FILE_KEY.split("/")[-1]

temp_file = os.path.join(
    temp_dir,
    original_filename
)

with open(temp_file, "wb") as file:
    file.write(response.content)

            st.success("File sampel berhasil diunduh.")

            scene = Scene(
                filenames=[temp_file],
                reader="ahi_hsd"
            )

            st.success("Reader AHI HSD berhasil dibuat.")

            available = scene.available_dataset_names()

            st.write("Dataset yang dikenali:")
            st.write(available)

            if "B13" not in available:
                st.error("Kanal B13 tidak ditemukan.")
                st.stop()

            scene.load(["B13"])

            data = scene["B13"]

            st.success("Kanal B13 berhasil dibaca!")

            st.write("### 3. Informasi data")

            st.write("Dimensi data:", data.shape)

            st.write("Tipe data:", str(data.dtype))

            st.write("Metadata pengamatan:")

            st.json({
                "start_time": str(data.attrs.get("start_time")),
                "end_time": str(data.attrs.get("end_time")),
                "platform_name": str(
                    data.attrs.get("platform_name")
                ),
                "sensor": str(data.attrs.get("sensor")),
                "area": str(data.attrs.get("area"))
            })

            st.write("### 4. Status decoder")

            st.success(
                "Decoder berhasil membaca data B13. "
                "Citra belum dipotong ke wilayah Muria."
            )

    except Exception as error:

        st.error("Pengujian decoder gagal.")

        st.code(
            traceback.format_exc(),
            language="text"
        )

    finally:

        if temp_file and os.path.exists(temp_file):
            os.remove(temp_file)

st.divider()

st.caption(
    "MURIA TWILIGHT WATCH | NOAA Himawari-9 | V4.0"
)
