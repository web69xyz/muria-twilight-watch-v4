import streamlit as st
import requests
import bz2
import tempfile
import os
import numpy as np
import matplotlib.pyplot as plt

from satpy import Scene

st.set_page_config(
    page_title="Muria Twilight Watch",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — Visualisasi Citra Himawari-9")

st.info(
    "Visualisasi diagnostik kanal inframerah B13 "
    "menggunakan data asli NOAA Himawari-9."
)

FILE_URL = (
    "https://noaa-himawari9.s3.amazonaws.com/"
    "AHI-L1b-FLDK/2026/12/27/1630/"
    "HS_H09_20261227_1630_B13_FLDK_R20_S0910.DAT.bz2"
)

@st.cache_data(ttl=3600)
def load_satellite_data():
    response = requests.get(FILE_URL, timeout=180)
    response.raise_for_status()

    raw_data = bz2.decompress(response.content)

    filename = (
        "HS_H09_20261227_1630_B13_FLDK_R20_S0910.DAT"
    )

    with tempfile.TemporaryDirectory() as temp_dir:
        file_path = os.path.join(temp_dir, filename)

        with open(file_path, "wb") as f:
            f.write(raw_data)

        scene = Scene(
            filenames=[file_path],
            reader="ahi_hsd"
        )

        scene.load([10.4])

        dataset = scene[10.4]

        values = np.asarray(dataset.values)

        area = dataset.attrs.get("area")

        return values, str(dataset.dtype), str(area)

try:
    with st.spinner("Mengunduh dan memproses citra satelit..."):
        values, data_type, area_info = load_satellite_data()

    st.success("Kanal B13 berhasil dimuat!")

    st.markdown("## 1. Informasi Citra")

    col1, col2, col3 = st.columns(3)

    col1.metric("Jumlah Baris", f"{values.shape[0]:,}")
    col2.metric("Jumlah Kolom", f"{values.shape[1]:,}")
    col3.metric("Tipe Data", data_type)

    # Validasi piksel
    valid = np.isfinite(values)
    valid_values = values[valid]

    if valid_values.size == 0:
        st.error("Tidak ditemukan piksel valid.")
        st.stop()

    valid_percent = valid.mean() * 100

    st.markdown("## 2. Statistik Temperatur Kecerahan")

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Minimum",
        f"{np.percentile(valid_values, 0):.2f} K"
    )

    c2.metric(
        "Median",
        f"{np.median(valid_values):.2f} K"
    )

    c3.metric(
        "Maksimum",
        f"{np.percentile(valid_values, 100):.2f} K"
    )

    st.metric(
        "Persentase Piksel Valid",
        f"{valid_percent:.2f}%"
    )

    # Mengurangi resolusi tampilan agar lebih ringan
    step = 4

    image_data = values[::step, ::step]
    image_mask = np.isfinite(image_data)

    # Batas warna berdasarkan persentil
    vmin = np.percentile(valid_values, 2)
    vmax = np.percentile(valid_values, 98)

    st.markdown("## 3. Citra Inframerah B13")

    st.caption(
        "Tampilan diagnostik. Area terang menunjukkan "
        "nilai temperatur kecerahan lebih rendah; "
        "interpretasi awan tetap memerlukan pemeriksaan lanjutan."
    )

    fig, ax = plt.subplots(figsize=(10, 8))

    masked_image = np.ma.masked_invalid(image_data)

    im = ax.imshow(
        masked_image,
        cmap="gray_r",
        vmin=vmin,
        vmax=vmax,
        interpolation="nearest"
    )

    ax.set_title("Himawari-9 B13 — Brightness Temperature")
    ax.set_xlabel("Kolom piksel")
    ax.set_ylabel("Baris piksel")

    fig.colorbar(
        im,
        ax=ax,
        label="Brightness Temperature (Kelvin)"
    )

    st.pyplot(fig)
    plt.close(fig)

    st.markdown("## 4. Peta Validitas Data")

    st.caption(
        "Putih = piksel valid. Hitam = piksel tidak valid."
    )

    fig2, ax2 = plt.subplots(figsize=(10, 8))

    ax2.imshow(
        np.isfinite(image_data),
        cmap="gray",
        interpolation="nearest"
    )

    ax2.set_title("Peta Validitas Piksel B13")
    ax2.set_xlabel("Kolom piksel")
    ax2.set_ylabel("Baris piksel")

    st.pyplot(fig2)
    plt.close(fig2)

    st.markdown("## 5. Metadata Area")

    st.code(area_info)

    st.warning(
        "Metadata area masih perlu diverifikasi. "
        "Visualisasi ini belum merupakan peta geografis "
        "dan belum membuktikan cakupan Gunung Muria."
    )

    st.success("VISUALISASI DATA B13 BERHASIL")

except Exception as e:
    st.error(f"Terjadi kesalahan: {e}")

st.caption(
    "MURIA TWILIGHT WATCH | NOAA Himawari-9 | V4.0"
)
