import streamlit as st
import requests
import bz2
import tempfile
import os
import xml.etree.ElementTree as ET
import json
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from satpy import Scene
from pyproj import Transformer
from datetime import datetime, timezone
from math import radians, sin, cos, asin, sqrt


# ==========================================================
# MURIA TWILIGHT WATCH V4.4
# INDEPENDENT GEOGRAPHIC VALIDATION
# ==========================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.4",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.4 — Independent Geographic Validation")

st.write(
    "Validasi geografis citra Himawari-9 menggunakan "
    "referensi garis pantai independen Natural Earth."
)


# ==========================================================
# 1. KONFIGURASI
# ==========================================================

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

COASTLINE_URL = (
    "https://raw.githubusercontent.com/"
    "nvkelso/natural-earth-vector/master/"
    "geojson/ne_50m_coastline.geojson"
)

MURIA_LAT = -6.66890
MURIA_LON = 110.90442

EXPECTED_SEGMENTS = [
    f"S{i:02d}10" for i in range(1, 11)
]

DEFAULT_DATE = datetime(2026, 12, 27).date()
DEFAULT_TIME = datetime.strptime("16:30", "%H:%M").time()

REFERENCE_POINTS = {
    "Gunung Muria": (110.90442, -6.66890),
    "Jepara": (110.6710, -6.5890),
    "Kudus": (110.8405, -6.8048),
    "Semarang": (110.4203, -6.9667),
    "Yogyakarta": (110.3695, -7.7956),
    "Surabaya": (112.7521, -7.2575),
}


# ==========================================================
# 2. FUNGSI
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
# 3. WAKTU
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

PREFIX = (
    "AHI-L1b-FLDK/"
    + observation_datetime.strftime("%Y/%m/%d/%H%M/")
)

st.info(
    f"Waktu UTC: {observation_datetime:%Y-%m-%d %H:%M} | "
    f"Waktu WIB: {observation_datetime:%Y-%m-%d %H:%M} UTC+7"
)

if not st.button(
    "🚀 Mulai Validasi Geografis",
    type="primary"
):
    st.info("Pilih waktu pengamatan dan tekan tombol mulai.")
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

    st.metric("Segmen ditemukan", len(segment_keys))
    st.metric("Total segmen", len(EXPECTED_SEGMENTS))
    st.metric("Segmen hilang", len(missing))

    st.write(", ".join(segment_keys.keys()))

    if missing:
        st.error("Segmen hilang: " + ", ".join(missing))
        st.stop()

    st.success("Seluruh 10 segmen B13 ditemukan.")

except Exception as e:

    st.error(f"Inventaris gagal: {e}")
    st.stop()


# ==========================================================
# 5. DOWNLOAD
# ==========================================================

st.header("3. Download dan Dekompresi")

downloaded_files = []

progress = st.progress(0)

try:

    temp_dir = tempfile.mkdtemp(
        prefix="muria_twilight_"
    )

    for index, segment in enumerate(EXPECTED_SEGMENTS):

        key = segment_keys[segment]
        filename = os.path.basename(key)

        compressed_path = os.path.join(
            temp_dir,
            filename
        )

        raw_path = os.path.join(
            temp_dir,
            filename[:-4]
        )

        result = requests.get(
            BUCKET + key,
            timeout=180
        )

        result.raise_for_status()

        with open(compressed_path, "wb") as file:
            file.write(result.content)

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

    st.success("Download dan dekompresi berhasil.")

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
        st.error("Metadata area tidak tersedia.")
        st.stop()

    values = np.asarray(
        dataset.values,
        dtype=np.float32
    )

    height, width = values.shape

    if tuple(area.shape) != tuple(values.shape):
        st.error("Dimensi area dan citra berbeda.")
        st.stop()

    st.success("Satpy berhasil memproses B13.")

except Exception as e:

    st.error(f"Satpy error: {e}")
    st.stop()


# ==========================================================
# 7. INFORMASI DATA
# ==========================================================

st.header("5. Informasi Hasil")

valid = np.isfinite(values)

valid_count = int(valid.sum())

st.metric(
    "Dimensi Citra",
    f"{width:,} × {height:,}"
)

st.metric(
    "Piksel Valid",
    f"{valid_count / values.size * 100:.2f}%"
)

st.write(
    f"Area ID: {area.area_id}"
)

st.write(
    f"Proyeksi: {area.crs}"
)


# ==========================================================
# 8. CITRA B13
# ==========================================================

st.header("6. Citra Inframerah B13")

fig, ax = plt.subplots(figsize=(10, 8))

im = ax.imshow(
    values[::4, ::4],
    cmap="inferno",
    origin="upper"
)

ax.set_title("Himawari-9 B13")
ax.set_xlabel("Column / 4")
ax.set_ylabel("Row / 4")

plt.colorbar(
    im,
    ax=ax,
    label="Brightness Temperature (K)"
)

st.pyplot(fig)
plt.close(fig)


# ==========================================================
# 9. TRANSFORMASI KOORDINAT
# ==========================================================

st.header("7. Transformasi Geografis")

try:

    transformer = Transformer.from_crs(
        "EPSG:4326",
        area.crs,
        always_xy=True
    )

    reverse_transformer = Transformer.from_crs(
        area.crs,
        "EPSG:4326",
        always_xy=True
    )

    st.success(
        "Transformasi EPSG:4326 ke proyeksi Himawari berhasil."
    )

except Exception as e:

    st.error(f"Transformasi gagal: {e}")
    st.stop()


# ==========================================================
# 10. REFERENSI TITIK GEOGRAFIS
# ==========================================================

st.header("8. Pemeriksaan Titik Geografis")

points = []

for name, (lon, lat) in REFERENCE_POINTS.items():

    x, y = transformer.transform(lon, lat)

    col, row = area.get_array_indices_from_lonlat(
        np.array([lon]),
        np.array([lat])
    )

    col = int(np.asarray(col).ravel()[0])
    row = int(np.asarray(row).ravel()[0])

    inside = (
        0 <= col < width
        and 0 <= row < height
    )

    reverse_lon, reverse_lat = (
        reverse_transformer.transform(x, y)
    )

    error = haversine(
        lon,
        lat,
        reverse_lon,
        reverse_lat
    )

    pixel_valid = (
        bool(np.isfinite(values[row, col]))
        if inside else False
    )

    points.append({
        "name": name,
        "lon": lon,
        "lat": lat,
        "x": x,
        "y": y,
        "col": col,
        "row": row,
        "inside": inside,
        "error": error,
        "pixel_valid": pixel_valid
    })

point_table = pd.DataFrame([
    {
        "Titik": p["name"],
        "Longitude": p["lon"],
        "Latitude": p["lat"],
        "Column": p["col"],
        "Row": p["row"],
        "Selisih Transformasi (m)": round(p["error"], 3),
        "Piksel Valid": p["pixel_valid"],
        "Dalam Area": p["inside"]
    }
    for p in points
])

st.dataframe(
    point_table,
    use_container_width=True,
    hide_index=True
)


# ==========================================================
# 11. GARIS PANTAI INDEPENDEN
# ==========================================================

st.header("9. Referensi Garis Pantai Natural Earth")

try:

    coast_response = requests.get(
        COASTLINE_URL,
        timeout=120
    )

    coast_response.raise_for_status()

    coastline_data = coast_response.json()

    st.success(
        "Data garis pantai Natural Earth berhasil diunduh."
    )

    st.write(
        f"Jumlah fitur garis pantai: "
        f"{len(coastline_data['features'])}"
    )

except Exception as e:

    st.error(
        f"Gagal mengambil garis pantai independen: {e}"
    )

    st.stop()


# ==========================================================
# 12. TRANSFORMASI GARIS PANTAI
# ==========================================================

st.header("10. Overlay Garis Pantai")

xmin, ymin, xmax, ymax = area.area_extent

coast_x = []
coast_y = []

for feature in coastline_data["features"]:

    geometry = feature.get("geometry")

    if not geometry:
        continue

    geom_type = geometry.get("type")
    coordinates = geometry.get("coordinates", [])

    if geom_type == "LineString":
        lines = [coordinates]

    elif geom_type == "MultiLineString":
        lines = coordinates

    else:
        continue

    for line in lines:

        if len(line) < 2:
            continue

        lons = np.array([
            point[0] for point in line
        ])

        lats = np.array([
            point[1] for point in line
        ])

        # Batasi ke area geografis yang relevan.
        mask = (
            (lons >= 104)
            & (lons <= 116)
            & (lats >= -12)
            & (lats <= 2)
        )

        if mask.sum() < 2:
            continue

        selected_lon = lons[mask]
        selected_lat = lats[mask]

        xx, yy = transformer.transform(
            selected_lon,
            selected_lat
        )

        xx = np.asarray(xx)
        yy = np.asarray(yy)

        inside_extent = (
            (xx >= xmin - 200000)
            & (xx <= xmax + 200000)
            & (yy >= ymin - 200000)
            & (yy <= ymax + 200000)
        )

        if inside_extent.sum() >= 2:

            coast_x.append(xx[inside_extent])
            coast_y.append(yy[inside_extent])


if not coast_x:

    st.error(
        "Tidak ditemukan garis pantai dalam area citra."
    )

    st.stop()


# ==========================================================
# 13. VISUALISASI OVERLAY
# ==========================================================

st.header("11. Peta Satelit dan Garis Pantai")

fig, ax = plt.subplots(figsize=(13, 10))

ax.imshow(
    values,
    cmap="gray",
    origin="upper",
    extent=(xmin, xmax, ymin, ymax)
)

for xx, yy in zip(coast_x, coast_y):

    ax.plot(
        xx,
        yy,
        color="cyan",
        linewidth=0.8
    )

for p in points:

    if not p["inside"]:
        continue

    marker_color = (
        "lime"
        if p["name"] == "Gunung Muria"
        else "yellow"
    )

    ax.scatter(
        p["x"],
        p["y"],
        color=marker_color,
        marker="+",
        s=120,
        linewidths=2
    )

    ax.annotate(
        p["name"],
        (p["x"], p["y"]),
        xytext=(5, 5),
        textcoords="offset points",
        color="white",
        fontsize=8
    )

ax.set_xlim(xmin, xmax)
ax.set_ylim(ymin, ymax)

ax.set_title(
    "Himawari-9 B13 + Natural Earth Coastline"
)

ax.set_xlabel("Projection X (meter)")
ax.set_ylabel("Projection Y (meter)")

st.pyplot(fig)
plt.close(fig)


# ==========================================================
# 14. ZOOM JAWA TENGAH
# ==========================================================

st.header("12. Detail Jawa Tengah dan Gunung Muria")

center_x, center_y = transformer.transform(
    MURIA_LON,
    MURIA_LAT
)

zoom_radius = 450000

fig, ax = plt.subplots(figsize=(12, 9))

ax.imshow(
    values,
    cmap="gray",
    origin="upper",
    extent=(xmin, xmax, ymin, ymax)
)

for xx, yy in zip(coast_x, coast_y):

    ax.plot(
        xx,
        yy,
        color="cyan",
        linewidth=1
    )

for p in points:

    if not p["inside"]:
        continue

    ax.scatter(
        p["x"],
        p["y"],
        color=(
            "lime"
            if p["name"] == "Gunung Muria"
            else "yellow"
        ),
        marker="+",
        s=120,
        linewidths=2
    )

    ax.annotate(
        p["name"],
        (p["x"], p["y"]),
        xytext=(5, 5),
        textcoords="offset points",
        color="white",
        fontsize=8
    )

ax.set_xlim(
    center_x - zoom_radius,
    center_x + zoom_radius
)

ax.set_ylim(
    center_y - zoom_radius,
    center_y + zoom_radius
)

ax.set_title(
    "Central Java — Independent Coastline Overlay"
)

ax.set_xlabel("Projection X (meter)")
ax.set_ylabel("Projection Y (meter)")

st.pyplot(fig)
plt.close(fig)


# ==========================================================
# 15. STATUS
# ==========================================================

st.header("13. Status Validasi")

muria = next(
    p for p in points
    if p["name"] == "Gunung Muria"
)

if muria["inside"] and muria["pixel_valid"]:

    st.success(
        "Piksel referensi Muria berada di dalam citra "
        "dan mempunyai data B13 valid."
    )

else:

    st.error(
        "Piksel referensi Muria berada di luar area "
        "atau tidak mempunyai data valid."
    )

st.info(
    "Overlay garis pantai adalah pemeriksaan visual "
    "terhadap referensi geografis independen. "
    "Natural Earth 1:50m memiliki generalisasi kartografis "
    "dan tidak dapat digunakan untuk menyatakan akurasi "
    "posisi tingkat ratusan meter."
)

st.warning(
    "B13 merupakan kanal inframerah termal. "
    "Citra ini belum menunjukkan warna visual langit senja."
)

st.divider()

st.success(
    "TAHAP V4.4 SELESAI."
)

st.caption(
    "MURIA TWILIGHT WATCH V4.4 | NOAA Himawari-9 | "
    "Natural Earth | Independent Geographic Validation"
)
