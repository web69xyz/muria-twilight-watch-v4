import streamlit as st
import requests
import tempfile
import os
import bz2
import traceback

from satpy import Scene

st.set_page_config(
    page_title="Muria Twilight Watch V4",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — Himawari-9 Satellite Decoder")

st.info(
    "Pengujian pembacaan data asli NOAA "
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

st.success(
    f"Satpy berhasil dimuat. Versi: "
    f"{__import__('satpy').__version__}"
)

if st.button("JALANKAN DECODER HIMAWARI-9", type="primary"):

    temp_dir = tempfile.mkdtemp()

    try:

        with st.spinner("Mengunduh data NOAA..."):

            response = requests.get(
                FILE_URL,
                timeout=90
            )

            response.raise_for_status()

            compressed_data = response.content

        st.success("Download berhasil.")

        st.write(
            "Ukuran terkompresi:",
            round(len(compressed_data) / 1048576, 2),
            "MB"
        )

        with st.spinner("Mendekompresi file BZ2..."):

            raw_data = bz2.decompress(compressed_data)

        st.success("Dekompresi berhasil.")

        original_name = FILE_KEY.split("/")[-1]

        uncompressed_name = original_name.removesuffix(".bz2")

        temp_file = os.path.join(
            temp_dir,
            uncompressed_name
        )

        with open(temp_file, "wb") as file:
            file.write(raw_data)

        st.write(
            "Ukuran data mentah:",
            round(len(raw_data) / 1048576, 2),
            "MB"
        )

        st.write("### 2. Membaca data dengan Satpy")

        with st.spinner("Satpy sedang membaca metadata HSD..."):

            scene = Scene(
                filenames=[temp_file],
                reader="ahi_hsd"
            )

        st.success("Reader AHI HSD berhasil mengenali file.")

        available = scene.available_dataset_names()

        st.write("Dataset yang dikenali Satpy:")

        st.write([str(item) for item in available])

        st.write("### 3. Memuat kanal inframerah B13")

        with st.spinner("Memuat data kanal 10.4 mikrometer..."):

            scene.load([10.4])

        dataset = scene[10.4]

        st.success("Kanal B13 berhasil dibaca!")

        st.write("### 4. Informasi data")

        col1, col2 = st.columns(2)

        col1.metric(
            "Jumlah baris",
            dataset.shape[0]
        )

        col2.metric(
            "Jumlah kolom",
            dataset.shape[1]
        )

        st.write("Tipe data:", str(dataset.dtype))

        st.write("Metadata:")

        st.write({
            "Platform": str(
                dataset.attrs.get("platform_name")
            ),
            "Sensor": str(
                dataset.attrs.get("sensor")
            ),
            "Waktu awal": str(
                dataset.attrs.get("start_time")
            ),
            "Waktu akhir": str(
                dataset.attrs.get("end_time")
            ),
            "Area": str(
                dataset.attrs.get("area")
            )
        })

        st.success(
            "PENGUJIAN DECODER BERHASIL. "
            "Data belum dipetakan ke wilayah Muria."
        )

    except Exception:

        st.error("Decoder masih mengalami kesalahan.")

        st.code(
            traceback.format_exc(),
            language="text"
        )

    finally:

        import shutil
        shutil.rmtree(temp_dir, ignore_errors=True)

st.divider()

st.caption(
    "MURIA TWILIGHT WATCH | NOAA Himawari-9 | V4.0"
)
