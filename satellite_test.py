import streamlit as st
import requests
import bz2
import tempfile
import os
import xml.etree.ElementTree as ET
import numpy as np
import matplotlib.pyplot as plt

from satpy import Scene
from datetime import datetime, timezone
from math import radians, sin, cos, asin, sqrt


# ==========================================================
# MURIA TWILIGHT WATCH V4.2
# Geographic Accuracy Test
# ==========================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.2",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.2 — Geographic Accuracy Test")

st.write(
    "Pengumpulan segmen Himawari-9 kanal B13, "
    "pemrosesan Satpy, dan validasi koordinat Gunung Muria."
)

# ==========================================================
# KONFIGURASI
# ==========================================================

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

MURIA_LAT = -6.66890
MURIA_LON = 110.90442

EXPECTED_SEGMENTS = [
    f"S{i:02d}10" for i in range(1, 11)
]

# Contoh waktu pengamatan:
# 27 Desember 2026, 16:30 UTC = 23:30 WIB

DEFAULT_DATE = datetime(2026, 12, 27).date()
DEFAULT_TIME = datetime.strptime("16:30", "%H:%M").time()


# ==========================================================
# FUNGSI JARAK GEOGRAFIS
# ==========================================================

def haversine(lon1, lat1, lon2, lat2):

    radius = 6371000

    lon1, lat1, lon2, lat2 = map(
        radians,
        [lon1, lat1, lon2, lat2]
    )

    dlon = lon2 - lon1
    dlat = lat2 - lat1

    a = (
        sin(dlat / 2) ** 2
        + cos(lat1)
        * cos(lat2)
        * sin(dlon / 2) ** 2
    )

    return 2 * radius * asin(sqrt(a))


# ==========================================================
# PILIH WAKTU PENGAMATAN
# ==========================================================

st.header("1. Waktu Pengamatan")

col_a, col_b = st.columns(2)

with col_a:
    observation_date = st.date_input(
        "Tanggal UTC",
        value=DEFAULT_DATE
    )

with col_b:
    observation_time = st.time_input(
        "Waktu UTC",
        value=DEFAULT_TIME
    )

observation_datetime = datetime.combine(
    observation_date,
    observation_time
).replace(tzinfo=timezone.utc)

date_path = observation_datetime.strftime("%Y/%m/%d")
time_path = observation_datetime.strftime("%H%M")

PREFIX = f"AHI-L1b-FLDK/{date_path}/{time_path}/"

st.info(
    f"Waktu UTC: {observation_datetime.strftime('%Y-%m-%d %H:%M')} | "
    f"Waktu WIB: {observation_datetime.strftime('%Y-%m-%d %H:%M')} "
    "UTC+7"
)

if not st.button("🚀 Mulai Pengumpulan dan Pemrosesan", type="primary"):
    st.info("Pilih waktu pengamatan, kemudian tekan tombol mulai.")
    st.stop()


# ==========================================================
# 2. INVENTARIS SEGMEN
# ==========================================================

st.header("2. Inventaris Segmen B13")

try:

    response = requests.get(
        BUCKET,
        params={
            "list-type": "2",
            "prefix": PREFIX
        },
        timeout=60
    )

    response.raise_for_status()

    root = ET.fromstring(response.content)

    namespace = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    all_keys = [
        item.text
        for item in root.findall(".//s3:Contents/s3:Key", namespace)
        if item.text
    ]

    segment_keys = {}

    for segment in EXPECTED_SEGMENTS:

        matching = [
            key for key in all_keys
            if f"_B13_FLDK_R20_{segment}.DAT.bz2" in key
        ]

        if matching:
            segment_keys[segment] = matching[0]

    found = len(segment_keys)
    missing = [
        segment
        for segment in EXPECTED_SEGMENTS
        if segment not in segment_keys
    ]

    st.metric("Segmen Ditemukan", found)
    st.metric("Total Segmen", len(EXPECTED_SEGMENTS))
    st.metric("Segmen Hilang", len(missing))

    st.write("Segmen ditemukan:")

    st.write(
        ", ".join(segment_keys.keys())
        if segment_keys
        else "Belum ditemukan."
    )

    if missing:

        st.warning(
            "Segmen belum lengkap: " + ", ".join(missing)
        )

        st.stop()

    st.success("Seluruh 10 segmen B13 ditemukan.")

except Exception as e:

    st.error(f"Gagal memeriksa inventaris segmen: {e}")
    st.stop()


# ==========================================================
# 3. DOWNLOAD DAN DEKOMPRESI
# ==========================================================

st.header("3. Mengunduh Segmen")

downloaded_files = []

progress = st.progress(0)

try:

    temp_dir = tempfile.mkdtemp(
        prefix="muria_twilight_"
    )

    for index, segment in enumerate(EXPECTED_SEGMENTS):

        key = segment_keys[segment]

        url = BUCKET + key

        file_name = os.path.basename(key)

        compressed_path = os.path.join(
            temp_dir,
            file_name
        )

        raw_name = file_name[:-4]

        raw_path = os.path.join(
            temp_dir,
            raw_name
        )

        download = requests.get(
            url,
            timeout=180
        )

        download.raise_for_status()

        with open(compressed_path, "wb") as file:
            file.write(download.content)

        with bz2.open(compressed_path, "rb") as source:
            with open(raw_path, "wb") as target:
                while True:
                    chunk = source.read(1024 * 1024)

                    if not chunk:
                        break

                    target.write(chunk)

        downloaded_files.append(raw_path)

        progress.progress(
            (index + 1) / len(EXPECTED_SEGMENTS)
        )

    st.success(
        f"{len(downloaded_files)} segmen berhasil diunduh "
        "dan didekompresi."
    )

except Exception as e:

    st.error(f"Proses download gagal: {e}")
    st.stop()


# ==========================================================
# 4. PEMROSESAN SATPY
# ==========================================================

st.header("4. Pemrosesan Satpy")

try:

    scene = Scene(
        filenames=downloaded_files,
        reader="ahi_hsd"
    )

    scene.load(["B13"])

    dataset = scene["B13"]

    area = dataset.attrs.get("area")

    if area is None:
        st.error("Metadata area tidak tersedia.")
        st.stop()

    full_values = np.asarray(
        dataset.values,
        dtype=np.float32
    )

    st.success("Pemrosesan Satpy berhasil.")

except Exception as e:

    st.error(f"Pemrosesan Satpy gagal: {e}")
    st.stop()


# ==========================================================
# 5. INFORMASI HASIL
# ==========================================================

st.header("5. Informasi Hasil")

height, width = full_values.shape

valid_mask = np.isfinite(full_values)

valid_count = int(valid_mask.sum())

total_count = int(full_values.size)

valid_percentage = (
    valid_count / total_count * 100
    if total_count else 0
)

if valid_count > 0:

    minimum = float(np.nanmin(full_values))
    maximum = float(np.nanmax(full_values))

else:

    minimum = float("nan")
    maximum = float("nan")

col1, col2, col3 = st.columns(3)

col1.metric(
    "Dimensi Asli",
    f"{width:,} × {height:,}"
)

col2.metric(
    "Piksel Valid",
    f"{valid_percentage:.2f}%"
)

col3.metric(
    "Jumlah Piksel Valid",
    f"{valid_count:,}"
)

st.write(f"Minimum: {minimum:.2f} K")
st.write(f"Maksimum: {maximum:.2f} K")


# ==========================================================
# 6. CITRA INFRAMERAH B13
# ==========================================================

st.header("6. Citra Inframerah B13")

display_values = full_values[::4, ::4]

fig, ax = plt.subplots(figsize=(10, 8))

im = ax.imshow(
    display_values,
    cmap="inferno",
    origin="upper"
)

ax.set_title("Himawari-9 B13 Brightness Temperature")
ax.set_xlabel("Column")
ax.set_ylabel("Row")

plt.colorbar(
    im,
    ax=ax,
    label="Brightness Temperature (K)"
)

st.pyplot(fig)
plt.close(fig)


# ==========================================================
# 7. PETA VALIDITAS DATA
# ==========================================================

st.header("7. Peta Validitas Data")

valid_display = valid_mask[::4, ::4]

fig, ax = plt.subplots(figsize=(10, 8))

ax.imshow(
    valid_display,
    cmap="gray",
    origin="upper"
)

ax.set_title("B13 Valid Data Map")
ax.set_xlabel("Column")
ax.set_ylabel("Row")

st.pyplot(fig)
plt.close(fig)


# ==========================================================
# 8. METADATA GEOGRAFIS
# ==========================================================

st.header("8. Metadata Geografis")

st.write(
    f"Area ID: {getattr(area, 'area_id', 'Tidak tersedia')}"
)

st.write(
    f"Deskripsi: {getattr(area, 'description', 'Tidak tersedia')}"
)

st.write(
    f"Dimensi area: {area.shape}"
)

st.write(
    f"Batas proyeksi: {area.area_extent}"
)

st.write(
    f"Dimensi array: {full_values.shape}"
)


# ==========================================================
# 9. MURIA GEOGRAPHIC ACCURACY TEST V4.2
# ==========================================================

st.header("9. 📍 Muria Geographic Accuracy Test V4.2")

st.write("Koordinat referensi Gunung Muria:")

st.write(f"Latitude: {MURIA_LAT}")
st.write(f"Longitude: {MURIA_LON}")

try:

    # Pyresample mengembalikan COLUMN lalu ROW.

    col_result, row_result = area.get_array_indices_from_lonlat(
        np.array([MURIA_LON]),
        np.array([MURIA_LAT])
    )

    col = int(np.asarray(col_result).ravel()[0])
    row = int(np.asarray(row_result).ravel()[0])

    st.subheader("9A. Hasil Konversi Koordinat")

    st.write(f"Column: {col}")
    st.write(f"Row: {row}")

    inside = (
        0 <= row < height
        and 0 <= col < width
    )

    if not inside:

        st.error(
            "Koordinat Muria berada di luar batas array citra."
        )

    else:

        st.success(
            "Koordinat Muria berada di dalam batas array citra."
        )

        # Konversi ulang posisi piksel menjadi longitude/latitude.
        # colrow2lonlat menerima COLUMN kemudian ROW.

        check_lon, check_lat = area.colrow2lonlat(
            col,
            row
        )

        check_lon = float(np.asarray(check_lon).item())
        check_lat = float(np.asarray(check_lat).item())

        coordinate_error = haversine(
            MURIA_LON,
            MURIA_LAT,
            check_lon,
            check_lat
        )

        st.subheader("9B. Pemeriksaan Koordinat Balik")

        st.write(
            f"Longitude hasil konversi: {check_lon:.6f}"
        )

        st.write(
            f"Latitude hasil konversi: {check_lat:.6f}"
        )

        st.metric(
            "Selisih Koordinat",
            f"{coordinate_error:.2f} meter"
        )

        # Resolusi spasial lokal.
        # Perhitungan hanya untuk perkiraan jarak antar pusat piksel.

        pixel_width = float("nan")
        pixel_height = float("nan")

        if col + 1 < width:

            next_lon, next_lat = area.colrow2lonlat(
                col + 1,
                row
            )

            pixel_width = haversine(
                check_lon,
                check_lat,
                float(np.asarray(next_lon).item()),
                float(np.asarray(next_lat).item())
            )

        if row + 1 < height:

            next_lon, next_lat = area.colrow2lonlat(
                col,
                row + 1
            )

            pixel_height = haversine(
                check_lon,
                check_lat,
                float(np.asarray(next_lon).item()),
                float(np.asarray(next_lat).item())
            )

        st.subheader("9C. Perkiraan Resolusi Piksel")

        st.write(
            f"Jarak antar kolom: {pixel_width:.2f} meter"
        )

        st.write(
            f"Jarak antar baris: {pixel_height:.2f} meter"
        )

        # Pemeriksaan piksel valid.

        st.subheader("9D. Validitas Data Sekitar Muria")

        radius = 10

        r1 = max(0, row - radius)
        r2 = min(height, row + radius + 1)

        c1 = max(0, col - radius)
        c2 = min(width, col + radius + 1)

        neighborhood = full_values[r1:r2, c1:c2]

        local_valid = np.isfinite(neighborhood)

        local_valid_count = int(local_valid.sum())

        local_total_count = int(neighborhood.size)

        local_percentage = (
            local_valid_count / local_total_count * 100
            if local_total_count else 0
        )

        st.metric(
            "Piksel Valid Sekitar",
            f"{local_valid_count}/{local_total_count}"
        )

        st.metric(
            "Persentase Valid Sekitar",
            f"{local_percentage:.2f}%"
        )

        if local_valid_count > 0:

            median_bt = float(
                np.nanmedian(neighborhood)
            )

            st.metric(
                "Median Brightness Temperature",
                f"{median_bt:.2f} K"
            )

        # Citra crop sekitar Muria.

        st.subheader("9E. Citra Detail Sekitar Muria")

        crop_radius = 150

        cr1 = max(0, row - crop_radius)
        cr2 = min(height, row + crop_radius + 1)

        cc1 = max(0, col - crop_radius)
        cc2 = min(width, col + crop_radius + 1)

        crop = full_values[cr1:cr2, cc1:cc2]

        fig, ax = plt.subplots(figsize=(8, 8))

        crop_image = ax.imshow(
            crop,
            cmap="inferno",
            origin="upper"
        )

        ax.scatter(
            col - cc1,
            row - cr1,
            color="lime",
            marker="+",
            s=180,
            linewidths=2
        )

        ax.set_title(
            "Muria Geographic Position — V4.2"
        )

        ax.set_xlabel("Column")
        ax.set_ylabel("Row")

        plt.colorbar(
            crop_image,
            ax=ax,
            label="Brightness Temperature (K)"
        )

        st.pyplot(fig)
        plt.close(fig)

        # Status konsistensi koordinat.

        st.subheader("9F. Status Pemeriksaan")

        if np.isfinite(pixel_width) and np.isfinite(pixel_height):

            pixel_limit = max(
                pixel_width,
                pixel_height
            )

            if coordinate_error <= pixel_limit:

                st.success(
                    "Konsistensi koordinat lolos pemeriksaan "
                    "dalam batas satu piksel."
                )

            else:

                st.warning(
                    "Selisih koordinat lebih besar dari satu piksel."
                )

        else:

            st.warning(
                "Resolusi lokal belum dapat dihitung secara lengkap."
            )

        if local_percentage >= 90:

            st.success(
                "Ketersediaan data lokal sangat baik."
            )

        elif local_percentage >= 50:

            st.warning(
                "Ketersediaan data lokal sedang."
            )

        else:

            st.error(
                "Ketersediaan data lokal rendah."
            )

        st.info(
            "Catatan ilmiah: pemeriksaan ini menguji konsistensi "
            "proyeksi dan indeks piksel. Hasilnya belum membuktikan "
            "akurasi absolut terhadap titik geografis lapangan. "
            "Brightness Temperature B13 juga bukan suhu udara "
            "di Gunung Muria."
        )

except Exception as e:

    st.error(
        f"Geographic validation error: {e}"
    )


# ==========================================================
# 10. RINGKASAN
# ==========================================================

st.divider()

st.success(
    "TAHAP PENGUMPULAN DAN PEMROSESAN SEGMEN SELESAI."
)

st.caption(
    "MURIA TWILIGHT WATCH V4.2 | NOAA Himawari-9 | "
    "B13 | Geographic Accuracy Test"
)
