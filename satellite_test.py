import streamlit as st
import requests
import bz2
import tempfile
import os
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import gc
import json

from satpy import Scene
from pyproj import Transformer
from datetime import datetime, timezone
from math import radians, sin, cos, asin, sqrt

==========================================================

MURIA TWILIGHT WATCH V4.4.1

STABILITY & MEMORY OPTIMIZATION

==========================================================

st.set_page_config(
page_title="Muria Twilight Watch V4.4.1",
page_icon="🛰️",
layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.4.1 — Stability & Memory Optimization")

st.write(
"Validasi geografis citra Himawari-9 menggunakan "
"referensi garis pantai independen Natural Earth."
)

st.caption(
"NOAA Himawari-9 | Satpy | Pyresample | "
"PyProj | Natural Earth"
)

==========================================================

1. KONFIGURASI

==========================================================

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

DISPLAY_STEP = 8

SESSION = requests.Session()
SESSION.headers.update({
"User-Agent": "Muria-Twilight-Watch/4.4.1"
})

==========================================================

2. FUNGSI MATEMATIKA

==========================================================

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

def split_contiguous(indices):

if len(indices) == 0:
    return []

breaks = np.where(np.diff(indices) > 1)[0] + 1

return np.split(indices, breaks)

def download_file(url, destination, timeout=180):

with SESSION.get(
    url,
    stream=True,
    timeout=(20, timeout)
) as response:

    response.raise_for_status()

    with open(destination, "wb") as output:

        for chunk in response.iter_content(
            chunk_size=1024 * 1024
        ):

            if chunk:
                output.write(chunk)

==========================================================

3. DATA GARIS PANTAI

==========================================================

@st.cache_data(ttl=86400, show_spinner=False)
def get_coastline():

response = SESSION.get(
    COASTLINE_URL,
    timeout=(20, 120)
)

response.raise_for_status()

return response.json()

==========================================================

4. WAKTU PENGAMATAN

==========================================================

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

wib_datetime = observation_datetime.replace(
hour=(observation_datetime.hour + 7) % 24
)

Perhitungan tanggal WIB yang benar.

from datetime import timedelta

wib_datetime = observation_datetime + timedelta(hours=7)

st.info(
f"Waktu UTC: {observation_datetime:%Y-%m-%d %H:%M} | "
f"Waktu WIB: {wib_datetime:%Y-%m-%d %H:%M}"
)

if not st.button(
"🚀 Mulai Validasi Geografis",
type="primary"
):

st.info(
    "Pilih waktu pengamatan dan tekan tombol mulai."
)

st.stop()

==========================================================

5. INVENTARIS SEGMEN NOAA

==========================================================

st.header("2. Inventaris Segmen B13")

status = st.status(
"Menghubungkan ke NOAA Himawari-9...",
expanded=True
)

try:

response = SESSION.get(
    BUCKET,
    params={
        "list-type": "2",
        "prefix": PREFIX
    },
    timeout=(20, 60)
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

status.write(
    f"Segmen ditemukan: {len(segment_keys)}/10"
)

if missing:

    status.update(
        label="Inventaris NOAA tidak lengkap",
        state="error"
    )

    st.error(
        "Segmen hilang: " + ", ".join(missing)
    )

    st.stop()

status.update(
    label="Koneksi NOAA berhasil",
    state="complete"
)

st.success("Seluruh 10 segmen B13 ditemukan.")

except Exception as error:

status.update(
    label="Koneksi NOAA gagal",
    state="error"
)

st.exception(error)
st.stop()

==========================================================

6. DOWNLOAD DAN DEKOMPRESI

==========================================================

st.header("3. Download dan Dekompresi")

progress = st.progress(0)

downloaded_files = []

temp_dir = tempfile.mkdtemp(
prefix="muria_twilight_"
)

download_status = st.status(
"Menyiapkan pengunduhan...",
expanded=True
)

try:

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

    download_status.write(
        f"Mengunduh segmen {index + 1}/10: {segment}"
    )

    download_file(
        BUCKET + key,
        compressed_path,
        timeout=180
    )

    download_status.write(
        f"Dekompresi segmen {index + 1}/10"
    )

    with bz2.open(compressed_path, "rb") as source:

        with open(raw_path, "wb") as target:

            while True:

                chunk = source.read(
                    1024 * 1024
                )

                if not chunk:
                    break

                target.write(chunk)

    downloaded_files.append(raw_path)

    # Hapus file terkompresi setelah dekompresi.
    os.remove(compressed_path)

    progress.progress(
        (index + 1) / len(EXPECTED_SEGMENTS)
    )

download_status.update(
    label="Download dan dekompresi berhasil",
    state="complete"
)

except Exception as error:

download_status.update(
    label="Download gagal",
    state="error"
)

st.exception(error)
st.stop()

==========================================================

7. PEMROSESAN SATPY

==========================================================

st.header("4. Pemrosesan Satpy")

satpy_status = st.status(
"Memproses citra Himawari-9 B13...",
expanded=True
)

try:

satpy_status.write(
    "Membaca 10 segmen HSD..."
)

scene = Scene(
    filenames=downloaded_files,
    reader="ahi_hsd"
)

satpy_status.write(
    "Memuat kanal B13..."
)

scene.load(["B13"])

dataset = scene["B13"]

area = dataset.attrs.get("area")

if area is None:

    raise ValueError(
        "Metadata area tidak tersedia."
    )

satpy_status.write(
    "Menghitung array citra..."
)

values = np.asarray(
    dataset.data.compute(),
    dtype=np.float32
)

height, width = values.shape

if tuple(area.shape) != tuple(values.shape):

    raise ValueError(
        "Dimensi area dan citra berbeda."
    )

satpy_status.update(
    label="Pemrosesan Satpy berhasil",
    state="complete"
)

except Exception as error:

satpy_status.update(
    label="Pemrosesan Satpy gagal",
    state="error"
)

st.exception(error)
st.stop()

==========================================================

8. INFORMASI DATA

==========================================================

st.header("5. Informasi Hasil")

valid_count = int(
np.count_nonzero(np.isfinite(values))
)

valid_percentage = (
valid_count / values.size * 100
)

col1, col2, col3 = st.columns(3)

col1.metric(
"Dimensi Citra",
f"{width:,} × {height:,}"
)

col2.metric(
"Piksel Valid",
f"{valid_percentage:.2f}%"
)

col3.metric(
"Piksel Valid",
f"{valid_count:,}"
)

st.write(
f"Area ID: {area.area_id}"
)

st.write(
f"Proyeksi: {area.crs}"
)

st.write(
f"Ukuran array: {values.nbytes / (1024**2):.2f} MB"
)

==========================================================

9. VISUALISASI B13

==========================================================

st.header("6. Citra Inframerah B13")

Hanya visualisasi yang diperkecil.

Array asli tetap digunakan untuk analisis.

display_values = values[
::DISPLAY_STEP,
::DISPLAY_STEP
]

fig, ax = plt.subplots(
figsize=(10, 7),
constrained_layout=True
)

im = ax.imshow(
display_values,
cmap="inferno",
origin="upper"
)

ax.set_title(
"Himawari-9 B13 — Reduced Display Resolution"
)

ax.set_xlabel("Column / 8")
ax.set_ylabel("Row / 8")

fig.colorbar(
im,
ax=ax,
label="Brightness Temperature (K)"
)

st.pyplot(
fig,
width="stretch"
)

plt.close(fig)

del display_values
gc.collect()

==========================================================

10. TRANSFORMASI KOORDINAT

==========================================================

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
    "Transformasi koordinat berhasil."
)

except Exception as error:

st.error(
    f"Transformasi gagal: {error}"
)

st.stop()

==========================================================

11. REFERENSI TITIK GEOGRAFIS

==========================================================

st.header("8. Pemeriksaan Titik Geografis")

points = []

for name, (lon, lat) in REFERENCE_POINTS.items():

x, y = transformer.transform(
    lon,
    lat
)

col, row = area.get_array_indices_from_lonlat(
    np.array([lon]),
    np.array([lat])
)

col = int(
    np.asarray(col).ravel()[0]
)

row = int(
    np.asarray(row).ravel()[0]
)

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
    "Selisih Transformasi (m)": round(
        p["error"], 3
    ),
    "Piksel Valid": p["pixel_valid"],
    "Dalam Area": p["inside"]
}

for p in points

])

st.dataframe(
point_table,
width="stretch",
hide_index=True
)

==========================================================

12. GARIS PANTAI NATURAL EARTH

==========================================================

st.header("9. Referensi Garis Pantai Natural Earth")

coast_status = st.status(
"Mengambil referensi garis pantai...",
expanded=True
)

try:

coastline_data = get_coastline()

features = coastline_data.get(
    "features",
    []
)

coast_status.update(
    label="Data Natural Earth berhasil diunduh",
    state="complete"
)

st.success(
    f"Jumlah fitur garis pantai: {len(features):,}"
)

except Exception as error:

coast_status.update(
    label="Pengambilan garis pantai gagal",
    state="error"
)

st.exception(error)
st.stop()

==========================================================

13. TRANSFORMASI GARIS PANTAI

==========================================================

st.header("10. Overlay Garis Pantai")

xmin, ymin, xmax, ymax = area.area_extent

coast_x = []
coast_y = []

processed_lines = 0

for feature in features:

geometry = feature.get("geometry")

if not geometry:
    continue

geom_type = geometry.get("type")

coordinates = geometry.get(
    "coordinates",
    []
)

if geom_type == "LineString":

    lines = [coordinates]

elif geom_type == "MultiLineString":

    lines = coordinates

else:

    continue

for line in lines:

    if len(line) < 2:
        continue

    coords = np.asarray(
        line,
        dtype=np.float64
    )

    lons = coords[:, 0]
    lats = coords[:, 1]

    # Batas geografis Indonesia dan sekitarnya.
    mask = (
        (lons >= 104)
        & (lons <= 116)
        & (lats >= -12)
        & (lats <= 2)
    )

    selected_indices = np.flatnonzero(mask)

    if len(selected_indices) < 2:
        continue

    # Pisahkan segmen yang tidak berurutan
    # agar tidak membuat garis penghubung palsu.
    for group in split_contiguous(selected_indices):

        if len(group) < 2:
            continue

        selected_lon = lons[group]
        selected_lat = lats[group]

        xx, yy = transformer.transform(
            selected_lon,
            selected_lat
        )

        xx = np.asarray(xx)
        yy = np.asarray(yy)

        finite = (
            np.isfinite(xx)
            & np.isfinite(yy)
        )

        inside_extent = (
            finite
            & (xx >= xmin - 200000)
            & (xx <= xmax + 200000)
            & (yy >= ymin - 200000)
            & (yy <= ymax + 200000)
        )

        if np.count_nonzero(inside_extent) >= 2:

            coast_x.append(
                xx[inside_extent]
            )

            coast_y.append(
                yy[inside_extent]
            )

    processed_lines += 1

if not coast_x:

st.error(
    "Tidak ditemukan garis pantai dalam area citra."
)

st.stop()

st.success(
f"Segmen garis pantai diproses: {processed_lines:,}"
)

==========================================================

14. FUNGSI VISUALISASI PETA

==========================================================

def draw_map(
values,
area,
points,
coast_x,
coast_y,
title,
xlim=None,
ylim=None
):

xmin, ymin, xmax, ymax = area.area_extent

fig, ax = plt.subplots(
    figsize=(12, 9),
    constrained_layout=True
)

# Downsampling hanya untuk tampilan.
display = values[
    ::DISPLAY_STEP,
    ::DISPLAY_STEP
]

ax.imshow(
    display,
    cmap="gray",
    origin="upper",
    extent=(xmin, xmax, ymin, ymax),
    interpolation="nearest"
)

del display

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
        s=100,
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

if xlim is not None:
    ax.set_xlim(*xlim)

else:
    ax.set_xlim(xmin, xmax)

if ylim is not None:
    ax.set_ylim(*ylim)

else:
    ax.set_ylim(ymin, ymax)

ax.set_title(title)

ax.set_xlabel("Projection X (meter)")
ax.set_ylabel("Projection Y (meter)")

return fig

==========================================================

15. PETA SATELIT DAN GARIS PANTAI

==========================================================

st.header("11. Peta Satelit dan Garis Pantai")

fig = draw_map(
values,
area,
points,
coast_x,
coast_y,
"Himawari-9 B13 + Natural Earth Coastline"
)

st.pyplot(
fig,
width="stretch"
)

plt.close(fig)

gc.collect()

==========================================================

16. ZOOM JAWA TENGAH

==========================================================

st.header("12. Detail Jawa Tengah dan Gunung Muria")

center_x, center_y = transformer.transform(
MURIA_LON,
MURIA_LAT
)

zoom_radius = 450000

fig = draw_map(
values,
area,
points,
coast_x,
coast_y,
"Central Java — Independent Coastline Overlay",
xlim=(
center_x - zoom_radius,
center_x + zoom_radius
),
ylim=(
center_y - zoom_radius,
center_y + zoom_radius
)
)

st.pyplot(
fig,
width="stretch"
)

plt.close(fig)

gc.collect()

==========================================================

17. STATUS VALIDASI

==========================================================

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

st.write(
f"Koordinat referensi: "
f"{MURIA_LAT}, {MURIA_LON}"
)

st.write(
f"Column: {muria['col']} | Row: {muria['row']}"
)

st.write(
f"Selisih transformasi internal: "
f"{muria['error']:.3f} meter"
)

st.info(
"Overlay garis pantai merupakan pemeriksaan visual "
"menggunakan referensi geografis independen. "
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
"TAHAP V4.4.1 SELESAI."
)

st.caption(
"MURIA TWILIGHT WATCH V4.4.1 | "
"NOAA Himawari-9 | Natural Earth | "
"Independent Geographic Validation"
)

Membersihkan objek sementara.

del scene
gc.collect()
