import streamlit as st
import requests
import bz2
import tempfile
import os
import numpy as np
from satpy import Scene

st.set_page_config(
    page_title="Muria Twilight Watch",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — Pemeriksaan Cakupan Geografis")
st.write("Pemeriksaan posisi segmen Himawari-9 terhadap wilayah Gunung Muria.")

# Koordinat referensi Gunung Muria
MURIA_LAT = -6.66890
MURIA_LON = 110.90442

st.markdown("### 1. Koordinat Referensi")
st.write(f"Latitude: {MURIA_LAT}")
st.write(f"Longitude: {MURIA_LON}")

# File sampel yang sebelumnya berhasil dibaca
file_url = (
    "https://noaa-himawari9.s3.amazonaws.com/"
    "AHI-L1b-FLDK/2026/12/27/1630/"
    "HS_H09_20261227_1630_B13_FLDK_R20_S0910.DAT.bz2"
)

try:
    with st.spinner("Mengunduh data NOAA..."):
        response = requests.get(file_url, timeout=120)
        response.raise_for_status()

    raw_data = bz2.decompress(response.content)

    filename = (
        "HS_H09_20261227_1630_B13_FLDK_R20_S0910.DAT"
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        file_path = os.path.join(temp_dir, filename)

        with open(file_path, "wb") as f:
            f.write(raw_data)

        st.success("Data berhasil diunduh dan didekompresi.")

        scene = Scene(
            filenames=[file_path],
            reader="ahi_hsd"
        )

        scene.load([10.4])
        dataset = scene[10.4]

        st.markdown("### 2. Informasi Dataset")

        st.write("Dimensi:", dataset.shape)
        st.write("Tipe data:", str(dataset.dtype))

        area = dataset.attrs.get("area")

        if area is None:
            st.error("Metadata area tidak ditemukan.")
        else:
            st.write("Nama area:", area.area_id)
            st.write("Deskripsi:", area.description)
            st.write("Ukuran area:", area.shape)
            st.write("Batas proyeksi:", area.area_extent)

            st.markdown("### 3. Pemeriksaan Koordinat Muria")

            try:
                x, y = area.get_xy_from_lonlat(
                    MURIA_LON,
                    MURIA_LAT
                )

                st.write(f"Posisi X: {x}")
                st.write(f"Posisi Y: {y}")

                height, width = area.shape

                if (
                    np.isfinite(x)
                    and np.isfinite(y)
                    and 0 <= x < width
                    and 0 <= y < height
                ):
                    st.success(
                        "Koordinat Muria berada dalam batas area segmen."
                    )
                else:
                    st.warning(
                        "Koordinat Muria berada di luar batas area segmen."
                    )

            except Exception as e:
                st.error(f"Gagal menghitung koordinat: {e}")

        st.markdown("### 4. Pemeriksaan Nilai Data")

        values = np.asarray(dataset.values)

        valid = np.isfinite(values)

        st.write("Jumlah piksel:", values.size)
        st.write("Piksel valid:", int(valid.sum()))
        st.write("Piksel tidak valid:", int((~valid).sum()))

        if valid.any():
            st.write(
                "Nilai minimum:",
                float(np.nanmin(values))
            )
            st.write(
                "Nilai maksimum:",
                float(np.nanmax(values))
            )

        st.success("PEMERIKSAAN SEGMEN SELESAI")

except Exception as e:
    st.error(f"Pengujian gagal: {e}")

st.caption(
    "MURIA TWILIGHT WATCH | NOAA Himawari-9 | V4.0"
)
