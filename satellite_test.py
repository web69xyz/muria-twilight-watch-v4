import streamlit as st
import requests
import bz2
import tempfile
import os
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from satpy import Scene
from datetime import datetime, timezone
from math import radians, sin, cos, asin, sqrt


# ==========================================================
# MURIA TWILIGHT WATCH V4.3
# MULTI-POINT GEOGRAPHIC VERIFICATION
# ==========================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.3",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.3 — Multi-Point Geographic Verification")

st.write(
    "Pengumpulan Himawari-9 B13, pemrosesan Satpy, "
    "dan pengujian geografis menggunakan beberapa titik "
    "referensi di Jawa."
)


# ==========================================================
# 1. KONFIGURASI
# ==========================================================

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

EXPECTED_SEGMENTS = [
    f"S{i:02d}10" for i in range(1, 11)
]

MURIA_LAT = -6.66890
MURIA_LON = 110.90442

DEFAULT_DATE = datetime(2026, 12, 27).date()
DEFAULT_TIME = datetime.strptime("16:30", "%H:%M").time()

# Koordinat kota sebagai titik uji geografis.
# Ini adalah titik perkiraan pusat kota, bukan titik survei.

REFERENCE_POINTS = {
    "Gunung Muria": (MURIA_LON, MURIA_LAT),
    "Jepara": (110.6710, -6.5890),
    "Kudus": (110.8405, -6.8048),
    "Semarang": (110.4203, -6.9667),
    "Yogyakarta": (110.3695, -7.7956),
    "Surabaya": (112.7521, -7.2575),
}


# ==========================================================
# 2. FUNGSI JARAK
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
        + cos(lat1) * cos(lat2)
        * sin(dlon / 2) ** 2
    )

    return 2 * radius * asin(sqrt(a))


def scalar(value):
    return float(np.asarray(value).item())


# ==========================================================
# 3. WAKTU PENGAMATAN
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
    f"Waktu UTC: {observation_datetime:%Y-%m-%d %H:%M} | "
    f"Waktu WIB: {observation_datetime:%Y-%m-%d %H:%M} UTC+7"
)

if not st.button(
    "🚀 Mulai Pengumpulan dan Verifikasi",
    type="primary"
):
    st.info("Pilih waktu pengamatan, kemudian tekan tombol mulai.")
    st.stop()


# ==========================================================
# 4. INVENTARIS SEGMEN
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
        for item in root.findall(
            ".//s3:Contents/s3:Key",
            namespace
        )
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

    missing = [
        segment for segment in EXPECTED_SEGMENTS
        if segment not in segment_keys
    ]

    st.metric("Segmen Ditemukan", len(segment_keys))
    st.metric("Total Segmen", len(EXPECTED_SEGMENTS))
    st.metric("Segmen Hilang", len(missing))

    st.write(", ".join(segment_keys.keys()))

    if missing:
        st.error("Segmen hilang: " + ", ".join(missing))
        st.stop()

    st.success("Seluruh 10 segmen B13 ditemukan.")

except Exception as e:

    st.error(f"Gagal memeriksa inventaris: {e}")
    st.stop()


# ==========================================================
# 5. DOWNLOAD DAN DEKOMPRESI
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

        file_name = os.path.basename(key)

        compressed_path = os.path.join(
            temp_dir,
            file_name
        )

        raw_path = os.path.join(
            temp_dir,
            file_name[:-4]
        )

        download = requests.get(
            BUCKET + key,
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

    st.error(f"Download gagal: {e}")
    st.stop()


# ==========================================================
# 6. PEMROSESAN SATPY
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
        st.error("Metadata geografis tidak tersedia.")
        st.stop()

    full_values = np.asarray(
        dataset.values,
        dtype=np.float32
    )

    height, width = full_values.shape

    if tuple(area.shape) != tuple(full_values.shape):
        st.error(
            f"Dimensi area {area.shape} berbeda dengan "
            f"dimensi data {full_values.shape}."
        )
        st.stop()

    st.success("Pemrosesan Satpy berhasil.")

except Exception as e:

    st.error(f"Pemrosesan Satpy gagal: {e}")
    st.stop()


# ==========================================================
# 7. INFORMASI DATA
# ==========================================================

st.header("5. Informasi Hasil")

valid_mask = np.isfinite(full_values)

valid_count = int(valid_mask.sum())
total_count = int(full_values.size)

valid_percentage = (
    valid_count / total_count * 100
    if total_count else 0
)

c1, c2, c3 = st.columns(3)

c1.metric(
    "Dimensi",
    f"{width:,} × {height:,}"
)

c2.metric(
    "Piksel Valid",
    f"{valid_percentage:.2f}%"
)

c3.metric(
    "Jumlah Piksel Valid",
    f"{valid_count:,}"
)

if valid_count:

    st.write(
        f"Minimum: {float(np.nanmin(full_values)):.2f} K"
    )

    st.write(
        f"Maksimum: {float(np.nanmax(full_values)):.2f} K"
    )


# ==========================================================
# 8. CITRA B13
# ==========================================================

st.header("6. Citra Inframerah B13")

fig, ax = plt.subplots(figsize=(10, 8))

im = ax.imshow(
    full_values[::4, ::4],
    cmap="inferno",
    origin="upper"
)

ax.set_title("Himawari-9 B13")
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
# 9. METADATA GEOGRAFIS
# ==========================================================

st.header("7. Metadata Geografis")

st.write(f"Area ID: {area.area_id}")
st.write(f"Deskripsi: {area.description}")
st.write(f"Dimensi area: {area.shape}")
st.write(f"Batas proyeksi: {area.area_extent}")

st.write("Parameter proyeksi:")

st.code(str(area.crs))


# ==========================================================
# 10. MULTI-POINT GEOGRAPHIC VERIFICATION
# ==========================================================

st.header("8. Multi-Point Geographic Verification")

st.warning(
    "Titik kota berikut merupakan koordinat perkiraan. "
    "Pengujian ini memeriksa konsistensi transformasi "
    "geografis, bukan survei akurasi lapangan."
)

names = list(REFERENCE_POINTS.keys())

longitudes = np.array([
    REFERENCE_POINTS[name][0]
    for name in names
])

latitudes = np.array([
    REFERENCE_POINTS[name][1]
    for name in names
])

try:

    # Dokumentasi Pyresample:
    # hasil get_array_indices_from_lonlat = columns, rows

    columns_result, rows_result = (
        area.get_array_indices_from_lonlat(
            longitudes,
            latitudes
        )
    )

    columns_result = np.ma.asarray(columns_result)
    rows_result = np.ma.asarray(rows_result)

    records = []

    valid_points = []

    for i, name in enumerate(names):

        lon = float(longitudes[i])
        lat = float(latitudes[i])

        col_value = columns_result[i]
        row_value = rows_result[i]

        if (
            np.ma.is_masked(col_value)
            or np.ma.is_masked(row_value)
        ):

            records.append({
                "Titik": name,
                "Column": None,
                "Row": None,
                "Longitude Balik": None,
                "Latitude Balik": None,
                "Selisih (m)": None,
                "Status": "Di luar area"
            })

            continue

        col = int(col_value)
        row = int(row_value)

        inside = (
            0 <= col < width
            and 0 <= row < height
        )

        if not inside:

            records.append({
                "Titik": name,
                "Column": col,
                "Row": row,
                "Longitude Balik": None,
                "Latitude Balik": None,
                "Selisih (m)": None,
                "Status": "Di luar array"
            })

            continue

        # Konversi balik.
        # colrow2lonlat menerima COLUMN kemudian ROW.

        reverse_lon, reverse_lat = area.colrow2lonlat(
            col,
            row
        )

        reverse_lon = scalar(reverse_lon)
        reverse_lat = scalar(reverse_lat)

        error_m = haversine(
            lon,
            lat,
            reverse_lon,
            reverse_lat
        )

        local_valid = bool(
            np.isfinite(full_values[row, col])
        )

        records.append({
            "Titik": name,
            "Column": col,
            "Row": row,
            "Longitude Balik": round(reverse_lon, 6),
            "Latitude Balik": round(reverse_lat, 6),
            "Selisih (m)": round(error_m, 2),
            "Status": (
                "Valid"
                if local_valid
                else "Piksel tidak valid"
            )
        })

        valid_points.append({
            "name": name,
            "lon": lon,
            "lat": lat,
            "col": col,
            "row": row,
            "error": error_m,
            "pixel_valid": local_valid
        })

    result_df = pd.DataFrame(records)

    st.dataframe(
        result_df,
        use_container_width=True,
        hide_index=True
    )

    st.metric(
        "Titik Dalam Area",
        len(valid_points)
    )

    st.metric(
        "Total Titik Pengujian",
        len(names)
    )

    # ======================================================
    # 11. PEMERIKSAAN MURIA
    # ======================================================

    st.header("9. Pemeriksaan Khusus Gunung Muria")

    muria = next(
        (
            point for point in valid_points
            if point["name"] == "Gunung Muria"
        ),
        None
    )

    if muria is None:

        st.error(
            "Koordinat Gunung Muria tidak berhasil "
            "dipetakan ke dalam area citra."
        )

    else:

        col = muria["col"]
        row = muria["row"]

        st.write(f"Latitude referensi: {MURIA_LAT}")
        st.write(f"Longitude referensi: {MURIA_LON}")

        st.write(f"Column: {col}")
        st.write(f"Row: {row}")

        st.write(
            f"Selisih koordinat balik: "
            f"{muria['error']:.2f} meter"
        )

        st.write(
            f"Brightness Temperature: "
            f"{full_values[row, col]:.2f} K"
            if np.isfinite(full_values[row, col])
            else "Brightness Temperature: tidak tersedia"
        )

        # Resolusi lokal

        center_lon, center_lat = area.colrow2lonlat(
            col,
            row
        )

        center_lon = scalar(center_lon)
        center_lat = scalar(center_lat)

        pixel_width = float("nan")
        pixel_height = float("nan")

        if col + 1 < width:

            lon2, lat2 = area.colrow2lonlat(
                col + 1,
                row
            )

            pixel_width = haversine(
                center_lon,
                center_lat,
                scalar(lon2),
                scalar(lat2)
            )

        if row + 1 < height:

            lon2, lat2 = area.colrow2lonlat(
                col,
                row + 1
            )

            pixel_height = haversine(
                center_lon,
                center_lat,
                scalar(lon2),
                scalar(lat2)
            )

        st.subheader("Resolusi Spasial Lokal")

        rc1, rc2 = st.columns(2)

        rc1.metric(
            "Jarak Antar Kolom",
            f"{pixel_width:.2f} m"
        )

        rc2.metric(
            "Jarak Antar Baris",
            f"{pixel_height:.2f} m"
        )

        # Validitas lingkungan sekitar

        radius = 10

        r1 = max(0, row - radius)
        r2 = min(height, row + radius + 1)

        c1 = max(0, col - radius)
        c2 = min(width, col + radius + 1)

        neighborhood = full_values[r1:r2, c1:c2]

        local_count = int(
            np.isfinite(neighborhood).sum()
        )

        local_total = int(neighborhood.size)

        st.subheader("Validitas Data Lokal")

        st.metric(
            "Piksel Valid",
            f"{local_count}/{local_total}"
        )

        if local_count:

            st.metric(
                "Median Brightness Temperature",
                f"{float(np.nanmedian(neighborhood)):.2f} K"
            )

        # Citra detail

        st.subheader("Citra Detail Gunung Muria")

        crop_radius = 150

        cr1 = max(0, row - crop_radius)
        cr2 = min(height, row + crop_radius + 1)

        cc1 = max(0, col - crop_radius)
        cc2 = min(width, col + crop_radius + 1)

        crop = full_values[cr1:cr2, cc1:cc2]

        fig, ax = plt.subplots(figsize=(8, 8))

        im = ax.imshow(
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

        ax.set_title("Gunung Muria — B13 Detail")
        ax.set_xlabel("Column")
        ax.set_ylabel("Row")

        plt.colorbar(
            im,
            ax=ax,
            label="Brightness Temperature (K)"
        )

        st.pyplot(fig)
        plt.close(fig)

    # ======================================================
    # 12. PETA POSISI TITIK UJI
    # ======================================================

    st.header("10. Peta Posisi Titik Referensi")

    fig, ax = plt.subplots(figsize=(12, 9))

    ax.imshow(
        full_values[::4, ::4],
        cmap="inferno",
        origin="upper"
    )

    for point in valid_points:

        display_col = point["col"] / 4
        display_row = point["row"] / 4

        marker_color = (
            "lime"
            if point["name"] == "Gunung Muria"
            else "cyan"
        )

        ax.scatter(
            display_col,
            display_row,
            color=marker_color,
            marker="+",
            s=100,
            linewidths=2
        )

        ax.annotate(
            point["name"],
            (display_col, display_row),
            xytext=(5, 5),
            textcoords="offset points",
            fontsize=8,
            color="white"
        )

    ax.set_title("Geographic Reference Points — Himawari-9")
    ax.set_xlabel("Column / 4")
    ax.set_ylabel("Row / 4")

    st.pyplot(fig)
    plt.close(fig)

    # ======================================================
    # 13. STATUS
    # ======================================================

    st.header("11. Status Pemeriksaan")

    if muria is not None:

        if muria["pixel_valid"]:

            st.success(
                "Piksel pada indeks Gunung Muria "
                "memiliki data B13 yang valid."
            )

        else:

            st.warning(
                "Piksel pada indeks Gunung Muria "
                "tidak memiliki data valid."
            )

        st.info(
            "Konversi maju dan balik menunjukkan "
            "konsistensi internal proyeksi."
        )

    st.warning(
        "PENTING: hasil ini belum membuktikan akurasi "
        "absolut geografis terhadap peta referensi independen. "
        "Visualisasi juga masih berupa indeks citra, bukan "
        "peta dasar geografis. Brightness Temperature B13 "
        "bukan suhu udara permukaan."
    )

except Exception as e:

    st.error(
        f"Geographic verification error: {e}"
    )


# ==========================================================
# 14. RINGKASAN
# ==========================================================

st.divider()

st.success(
    "TAHAP PENGUMPULAN DAN PEMROSESAN SELESAI."
)

st.caption(
    "MURIA TWILIGHT WATCH V4.3 | NOAA Himawari-9 | "
    "B13 | Multi-Point Geographic Verification"
)
