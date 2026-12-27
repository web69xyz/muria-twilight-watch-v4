import streamlit as st
import requests
import bz2
import tempfile
import os
import xml.etree.ElementTree as ET
import numpy as np
import matplotlib.pyplot as plt

from satpy import Scene

# ==================================================
# KONFIGURASI APLIKASI
# ==================================================

st.set_page_config(
    page_title="Muria Twilight Watch",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.1 — Muria Geographic Validation")

st.write(
    "Pengumpulan 10 segmen Himawari-9 kanal B13 "
    "dan pemeriksaan koordinat geografis Gunung Muria."
)

# ==================================================
# KONFIGURASI DATA
# ==================================================

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

PREFIX = "AHI-L1b-FLDK/2026/12/27/1630/"

EXPECTED_SEGMENTS = [
    f"S{i:02d}10" for i in range(1, 11)
]

MURIA_LAT = -6.66890
MURIA_LON = 110.90442

# ==================================================
# 1. PENCARIAN SEGMEN NOAA
# ==================================================

@st.cache_data(ttl=3600)
def find_segments():

    response = requests.get(
        BUCKET,
        params={
            "list-type": "2",
            "prefix": PREFIX,
            "max-keys": "1000"
        },
        timeout=60
    )

    response.raise_for_status()

    root = ET.fromstring(response.content)

    namespace = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    keys = []

    for item in root.findall("s3:Contents", namespace):

        key = item.findtext(
            "s3:Key",
            namespaces=namespace
        )

        if (
            key
            and "_B13_FLDK_R20_" in key
            and key.endswith(".DAT.bz2")
        ):
            keys.append(key)

    return sorted(keys)


# ==================================================
# 2. PROSES UTAMA
# ==================================================

try:

    # ----------------------------------------------
    # MENCARI SEGMEN
    # ----------------------------------------------

    st.markdown("## 1. Inventaris Segmen B13")

    with st.spinner("Memeriksa direktori NOAA..."):
        segment_keys = find_segments()

    segment_map = {}

    for key in segment_keys:

        filename = key.split("/")[-1]

        for segment in EXPECTED_SEGMENTS:

            if f"_{segment}.DAT.bz2" in filename:
                segment_map[segment] = key

    found = sorted(segment_map.keys())

    missing = [
        segment
        for segment in EXPECTED_SEGMENTS
        if segment not in segment_map
    ]

    col1, col2, col3 = st.columns(3)

    col1.metric("Segmen Ditemukan", len(found))
    col2.metric("Total Segmen", 10)
    col3.metric("Segmen Hilang", len(missing))

    st.write("Daftar segmen:")

    st.code(
        "\n".join(found) if found else "Belum ditemukan"
    )

    if missing:

        st.error(
            "Pengumpulan dihentikan karena masih ada "
            "segmen yang belum ditemukan."
        )

        st.code("\n".join(missing))

        st.stop()

    st.success("Seluruh 10 segmen B13 ditemukan.")

    # ----------------------------------------------
    # DOWNLOAD DAN DEKOMPRESI
    # ----------------------------------------------

    st.markdown("## 2. Mengunduh Segmen")

    progress = st.progress(0)

    downloaded_files = []

    with tempfile.TemporaryDirectory() as temp_dir:

        for index, segment in enumerate(EXPECTED_SEGMENTS):

            key = segment_map[segment]

            filename = key.split("/")[-1]

            compressed_path = os.path.join(
                temp_dir,
                filename
            )

            raw_filename = filename.removesuffix(".bz2")

            raw_path = os.path.join(
                temp_dir,
                raw_filename
            )

            response = requests.get(
                BUCKET + key,
                timeout=180
            )

            response.raise_for_status()

            with open(compressed_path, "wb") as file:
                file.write(response.content)

            with bz2.open(compressed_path, "rb") as source:

                with open(raw_path, "wb") as target:

                    while True:

                        chunk = source.read(1024 * 1024)

                        if not chunk:
                            break

                        target.write(chunk)

            downloaded_files.append(raw_path)

            progress.progress((index + 1) / 10)

        st.success(
            f"{len(downloaded_files)} segmen berhasil diunduh."
        )

        # ------------------------------------------
        # PEMROSESAN SATPY
        # ------------------------------------------

        st.markdown("## 3. Pemrosesan Satpy")

        with st.spinner(
            "Satpy sedang memproses citra satelit..."
        ):

            scene = Scene(
                filenames=downloaded_files,
                reader="ahi_hsd"
            )

            scene.load(["B13"])

            dataset = scene["B13"]

            area = dataset.attrs.get("area")

            original_shape = dataset.shape

            full_values = np.asarray(dataset.values)

        st.success("Pemrosesan Satpy berhasil.")

        # ------------------------------------------
        # VISUALISASI
        # ------------------------------------------

        image_values = np.asarray(
            full_values[::4, ::4],
            dtype=np.float32
        )

        valid = np.isfinite(image_values)

        valid_values = image_values[valid]

        if valid_values.size == 0:

            st.error("Tidak ditemukan piksel valid.")

            st.stop()

        # ------------------------------------------
        # INFORMASI HASIL
        # ------------------------------------------

        st.markdown("## 4. Informasi Hasil")

        col1, col2 = st.columns(2)

        col1.metric(
            "Dimensi Asli",
            f"{original_shape[0]:,} × {original_shape[1]:,}"
        )

        col2.metric(
            "Resolusi Visualisasi",
            f"{image_values.shape[0]:,} × "
            f"{image_values.shape[1]:,}"
        )

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Piksel Valid",
            f"{valid.mean() * 100:.2f}%"
        )

        col2.metric(
            "Minimum",
            f"{np.min(valid_values):.2f} K"
        )

        col3.metric(
            "Maksimum",
            f"{np.max(valid_values):.2f} K"
        )

        # ------------------------------------------
        # CITRA B13
        # ------------------------------------------

        st.markdown("## 5. Citra Inframerah B13")

        vmin = np.percentile(valid_values, 2)
        vmax = np.percentile(valid_values, 98)

        masked = np.ma.masked_invalid(image_values)

        fig, ax = plt.subplots(figsize=(10, 8))

        im = ax.imshow(
            masked,
            cmap="gray_r",
            vmin=vmin,
            vmax=vmax,
            interpolation="nearest"
        )

        ax.set_title("Himawari-9 B13 Full Disk")
        ax.set_xlabel("Kolom")
        ax.set_ylabel("Baris")

        fig.colorbar(
            im,
            ax=ax,
            label="Brightness Temperature (K)"
        )

        st.pyplot(fig)

        plt.close(fig)

        # ------------------------------------------
        # PETA VALIDITAS
        # ------------------------------------------

        st.markdown("## 6. Peta Validitas Data")

        fig2, ax2 = plt.subplots(figsize=(10, 8))

        ax2.imshow(
            valid,
            cmap="gray",
            interpolation="nearest"
        )

        ax2.set_title("B13 Data Coverage")

        st.pyplot(fig2)

        plt.close(fig2)

        # ------------------------------------------
        # METADATA GEOGRAFIS
        # ------------------------------------------

        st.markdown("## 7. Metadata Geografis")

        if area is not None:

            st.write("Area ID:", area.area_id)
            st.write("Deskripsi:", area.description)
            st.write("Dimensi area:", area.shape)

            st.write("Batas proyeksi:")

            st.code(str(area.area_extent))

        else:

            st.warning("Metadata geografis tidak tersedia.")

        # ------------------------------------------
        # VALIDASI GEOGRAFIS MURIA
        # ------------------------------------------

        st.markdown("---")
        st.markdown("## 8. 📍 Muria Geographic Validation")

        st.write("Koordinat pengamatan Gunung Muria:")

        col1, col2 = st.columns(2)

        col1.metric("Latitude", MURIA_LAT)
        col2.metric("Longitude", MURIA_LON)

        if area is None:

            st.error(
                "Validasi tidak dapat dilakukan karena "
                "metadata area tidak tersedia."
            )

        else:

            try:

                # Konversi koordinat ke indeks piksel
                rows, cols = area.get_array_indices_from_lonlat(
                    np.array([MURIA_LON]),
                    np.array([MURIA_LAT])
                )

                row = int(np.asarray(rows).ravel()[0])
                col = int(np.asarray(cols).ravel()[0])

                st.write("Hasil konversi koordinat:")

                col1, col2 = st.columns(2)

                col1.metric("Row", row)
                col2.metric("Column", col)

                # Periksa batas array
                inside = (
                    0 <= row < full_values.shape[0]
                    and 0 <= col < full_values.shape[1]
                )

                if not inside:

                    st.error(
                        "Koordinat berada di luar batas citra."
                    )

                else:

                    pixel_value = full_values[row, col]

                    if np.isfinite(pixel_value):

                        st.success(
                            "Piksel pada koordinat Muria memiliki data valid."
                        )

                        st.metric(
                            "Brightness Temperature",
                            f"{pixel_value:.2f} K"
                        )

                    else:

                        st.warning(
                            "Piksel tepat pada koordinat Muria "
                            "tidak memiliki data valid."
                        )

                    # ----------------------------------
                    # AREA SEKITAR MURIA
                    # ----------------------------------

                    st.markdown(
                        "### 8A. Pemeriksaan Area Sekitar Muria"
                    )

                    radius = 10

                    r1 = max(0, row - radius)
                    r2 = min(full_values.shape[0], row + radius + 1)

                    c1 = max(0, col - radius)
                    c2 = min(full_values.shape[1], col + radius + 1)

                    neighborhood = full_values[r1:r2, c1:c2]

                    neighborhood_valid = neighborhood[
                        np.isfinite(neighborhood)
                    ]

                    if neighborhood_valid.size > 0:

                        st.metric(
                            "Piksel Valid Sekitar",
                            f"{neighborhood_valid.size} / "
                            f"{neighborhood.size}"
                        )

                        st.metric(
                            "Median Suhu B13 Sekitar",
                            f"{np.median(neighborhood_valid):.2f} K"
                        )

                    else:

                        st.warning(
                            "Tidak ada piksel valid di area sekitar."
                        )

                    # ----------------------------------
                    # TITIK MURIA PADA CITRA
                    # ----------------------------------

                    st.markdown(
                        "### 8B. Posisi Muria pada Citra"
                    )

                    display_row = row // 4
                    display_col = col // 4

                    fig3, ax3 = plt.subplots(figsize=(10, 8))

                    ax3.imshow(
                        masked,
                        cmap="gray_r",
                        vmin=vmin,
                        vmax=vmax,
                        interpolation="nearest"
                    )

                    ax3.scatter(
                        display_col,
                        display_row,
                        color="red",
                        marker="+",
                        s=180,
                        linewidths=2,
                        label="Koordinat Muria"
                    )

                    ax3.set_title(
                        "Himawari-9 B13 — Muria Location"
                    )

                    ax3.set_xlabel("Kolom")
                    ax3.set_ylabel("Baris")
                    ax3.legend()

                    st.pyplot(fig3)

                    plt.close(fig3)

                    st.info(
                        "Titik merah menunjukkan posisi hasil "
                        "konversi koordinat menggunakan metadata Satpy. "
                        "Ketelitian geografis masih perlu diverifikasi."
                    )

            except Exception as geo_error:

                st.error(
                    "Validasi geografis gagal: "
                    f"{type(geo_error).__name__}: {geo_error}"
                )

        # ------------------------------------------
        # SELESAI
        # ------------------------------------------

        st.success(
            "TAHAP PENGUMPULAN DAN PEMROSESAN SEGMEN SELESAI."
        )

except Exception as error:

    st.error(
        f"Proses gagal: {type(error).__name__}: {error}"
    )

st.caption(
    "MURIA TWILIGHT WATCH | NOAA Himawari-9 | V4.1"
)
