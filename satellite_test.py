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

from satpy import Scene
from pyproj import Transformer
from datetime import datetime, timezone, timedelta


st.set_page_config(
    page_title="Muria Twilight Watch",
    page_icon="🛰️",
    layout="wide"
)

st.title("MURIA TWILIGHT WATCH")
st.subheader("V4.4.2 - Geographic Validation")

st.write(
    "Monitoring citra Himawari-9 B13 "
    "dan validasi geografis kawasan Gunung Muria."
)

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

COASTLINE_URL = (
    "https://raw.githubusercontent.com/"
    "nvkelso/natural-earth-vector/master/"
    "geojson/ne_50m_coastline.geojson"
)

MURIA_LAT = -6.66890
MURIA_LON = 110.90442

SEGMENTS = [
    f"S{i:02d}10" for i in range(1, 11)
]

REFERENCE_POINTS = {
    "Gunung Muria": (110.90442, -6.66890),
    "Jepara": (110.6710, -6.5890),
    "Kudus": (110.8405, -6.8048),
    "Semarang": (110.4203, -6.9667),
    "Yogyakarta": (110.3695, -7.7956),
    "Surabaya": (112.7521, -7.2575)
}

session = requests.Session()
session.headers.update({
    "User-Agent": "Muria-Twilight-Watch/4.4.2"
})

display_step = 8


@st.cache_data(ttl=86400)
def load_coastline():
    response = requests.get(
        COASTLINE_URL,
        timeout=120
    )
    response.raise_for_status()
    return response.json()


def download_file(url, path):
    with session.get(
        url,
        stream=True,
        timeout=(20, 180)
    ) as response:

        response.raise_for_status()

        with open(path, "wb") as file:
            for chunk in response.iter_content(
                chunk_size=1024 * 1024
            ):
                if chunk:
                    file.write(chunk)


def get_coordinates(area, lon, lat):
    col, row = area.get_array_indices_from_lonlat(
        np.array([lon]),
        np.array([lat])
    )

    return (
        int(np.asarray(col).ravel()[0]),
        int(np.asarray(row).ravel()[0])
    )


def make_map(
    values,
    area,
    points,
    coastline,
    title,
    zoom=False
):
    xmin, ymin, xmax, ymax = area.area_extent

    fig, ax = plt.subplots(
        figsize=(11, 8),
        constrained_layout=True
    )

    reduced = values[
        ::display_step,
        ::display_step
    ]

    ax.imshow(
        reduced,
        origin="upper",
        cmap="gray",
        extent=(xmin, xmax, ymin, ymax),
        interpolation="nearest"
    )

    del reduced

    for line_x, line_y in coastline:
        ax.plot(
            line_x,
            line_y,
            color="cyan",
            linewidth=0.8
        )

    for point in points:
        if point["inside"]:
            ax.scatter(
                point["x"],
                point["y"],
                color="yellow",
                marker="+",
                s=90
            )

            ax.annotate(
                point["name"],
                (point["x"], point["y"]),
                xytext=(5, 5),
                textcoords="offset points",
                color="white",
                fontsize=8
            )

    if zoom:
        muria = next(
            p for p in points
            if p["name"] == "Gunung Muria"
        )

        radius = 450000

        ax.set_xlim(
            muria["x"] - radius,
            muria["x"] + radius
        )

        ax.set_ylim(
            muria["y"] - radius,
            muria["y"] + radius
        )
    else:
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymin, ymax)

    ax.set_title(title)
    ax.set_xlabel("Projection X (meter)")
    ax.set_ylabel("Projection Y (meter)")

    return fig


st.header("1. Waktu Pengamatan")

col1, col2 = st.columns(2)

with col1:
    selected_date = st.date_input(
        "Tanggal UTC",
        value=datetime(2026, 12, 27).date()
    )

with col2:
    selected_time = st.time_input(
        "Waktu UTC",
        value=datetime.strptime(
            "16:30",
            "%H:%M"
        ).time()
    )

observation = datetime.combine(
    selected_date,
    selected_time
).replace(tzinfo=timezone.utc)

wib = observation + timedelta(hours=7)

st.info(
    f"UTC: {observation:%Y-%m-%d %H:%M} | "
    f"WIB: {wib:%Y-%m-%d %H:%M}"
)

if not st.button(
    "MULAI VALIDASI GEOGRAFIS",
    type="primary"
):
    st.stop()


st.header("2. Menghubungkan NOAA Himawari-9")

prefix = (
    "AHI-L1b-FLDK/"
    + observation.strftime("%Y/%m/%d/%H%M/")
)

try:
    response = session.get(
        BUCKET,
        params={
            "list-type": "2",
            "prefix": prefix
        },
        timeout=60
    )

    response.raise_for_status()

    root = ET.fromstring(response.content)

    namespace = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    keys = [
        item.text
        for item in root.findall(
            ".//s3:Contents/s3:Key",
            namespace
        )
        if item.text
    ]

    segment_files = {}

    for segment in SEGMENTS:
        matches = [
            key for key in keys
            if f"_B13_FLDK_R20_{segment}.DAT.bz2" in key
        ]

        if matches:
            segment_files[segment] = matches[0]

    missing = [
        segment for segment in SEGMENTS
        if segment not in segment_files
    ]

    st.write(
        f"Segmen ditemukan: {len(segment_files)}/10"
    )

    if missing:
        st.error(
            "Segmen tidak ditemukan: "
            + ", ".join(missing)
        )
        st.stop()

except Exception as error:
    st.error("Koneksi NOAA gagal.")
    st.exception(error)
    st.stop()


st.header("3. Download dan Dekompresi")

temp_dir = tempfile.mkdtemp(
    prefix="muria_watch_"
)

downloaded_files = []

progress = st.progress(0)
status = st.empty()

try:
    for index, segment in enumerate(SEGMENTS):

        key = segment_files[segment]
        filename = os.path.basename(key)

        compressed_path = os.path.join(
            temp_dir,
            filename
        )

        raw_path = os.path.join(
            temp_dir,
            filename[:-4]
        )

        status.write(
            f"Mengunduh {segment}..."
        )

        download_file(
            BUCKET + key,
            compressed_path
        )

        status.write(
            f"Mendekompresi {segment}..."
        )

        with bz2.open(
            compressed_path,
            "rb"
        ) as source:

            with open(
                raw_path,
                "wb"
            ) as target:

                while True:
                    chunk = source.read(
                        1024 * 1024
                    )

                    if not chunk:
                        break

                    target.write(chunk)

        downloaded_files.append(raw_path)

        os.remove(compressed_path)

        progress.progress(
            (index + 1) / 10
        )

    status.success(
        "10 segmen berhasil diunduh."
    )

except Exception as error:
    st.error("Download atau dekompresi gagal.")
    st.exception(error)
    st.stop()


st.header("4. Pemrosesan Satpy")

try:
    status = st.status(
        "Memproses citra B13...",
        expanded=True
    )

    scene = Scene(
        filenames=downloaded_files,
        reader="ahi_hsd"
    )

    status.write("Memuat kanal B13...")

    scene.load(["B13"])

    dataset = scene["B13"]

    area = dataset.attrs["area"]

    status.write("Menghitung data citra...")

    values = np.asarray(
        dataset.data.compute(),
        dtype=np.float32
    )

    if tuple(values.shape) != tuple(area.shape):
        raise ValueError(
            "Dimensi citra tidak sesuai dengan metadata area."
        )

    height, width = values.shape

    status.update(
        label="Pemrosesan Satpy berhasil.",
        state="complete"
    )

except Exception as error:
    st.error("Pemrosesan Satpy gagal.")
    st.exception(error)
    st.stop()


st.header("5. Informasi Citra")

valid_count = int(
    np.isfinite(values).sum()
)

valid_percentage = (
    valid_count / values.size * 100
)

c1, c2, c3 = st.columns(3)

c1.metric(
    "Ukuran Citra",
    f"{width:,} x {height:,}"
)

c2.metric(
    "Piksel Valid",
    f"{valid_percentage:.2f}%"
)

c3.metric(
    "Piksel Terisi",
    f"{valid_count:,}"
)

st.write(f"Area ID: {area.area_id}")
st.write(f"CRS: {area.crs}")

st.header("6. Visualisasi Kanal B13")

reduced = values[
    ::display_step,
    ::display_step
]

fig, ax = plt.subplots(
    figsize=(10, 7)
)

image = ax.imshow(
    reduced,
    cmap="inferno",
    origin="upper"
)

ax.set_title("Himawari-9 B13")

fig.colorbar(
    image,
    ax=ax,
    label="Brightness Temperature (K)"
)

st.pyplot(
    fig,
    width="stretch"
)

plt.close(fig)

del reduced
gc.collect()


st.header("7. Validasi Koordinat")

try:
    forward = Transformer.from_crs(
        "EPSG:4326",
        area.crs,
        always_xy=True
    )

    reverse = Transformer.from_crs(
        area.crs,
        "EPSG:4326",
        always_xy=True
    )

    points = []

    for name, coordinates in REFERENCE_POINTS.items():

        lon, lat = coordinates

        x, y = forward.transform(
            lon,
            lat
        )

        col, row = get_coordinates(
            area,
            lon,
            lat
        )

        inside = (
            0 <= col < width
            and 0 <= row < height
        )

        if inside:
            pixel_valid = bool(
                np.isfinite(values[row, col])
            )
        else:
            pixel_valid = False

        reverse_lon, reverse_lat = reverse.transform(
            x,
            y
        )

        error = (
            np.sqrt(
                (reverse_lon - lon) ** 2
                + (reverse_lat - lat) ** 2
            ) * 111000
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
            "pixel_valid": pixel_valid,
            "error": error
        })

    table = pd.DataFrame([
        {
            "Lokasi": p["name"],
            "Longitude": p["lon"],
            "Latitude": p["lat"],
            "Column": p["col"],
            "Row": p["row"],
            "Dalam Area": p["inside"],
            "Piksel Valid": p["pixel_valid"],
            "Round Trip (perkiraan m)": round(
                p["error"], 2
            )
        }
        for p in points
    ])

    st.dataframe(
        table,
        width="stretch",
        hide_index=True
    )

except Exception as error:
    st.error("Validasi koordinat gagal.")
    st.exception(error)
    st.stop()


st.header("8. Referensi Garis Pantai")

try:
    coastline_data = load_coastline()

    coastline_features = coastline_data.get(
        "features",
        []
    )

    coastline = []

    for feature in coastline_features:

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

            coords = np.asarray(
                line,
                dtype=np.float64
            )

            lon = coords[:, 0]
            lat = coords[:, 1]

            mask = (
                (lon >= 104)
                & (lon <= 116)
                & (lat >= -12)
                & (lat <= 2)
            )

            if np.count_nonzero(mask) < 2:
                continue

            x, y = forward.transform(
                lon[mask],
                lat[mask]
            )

            x = np.asarray(x)
            y = np.asarray(y)

            finite = (
                np.isfinite(x)
                & np.isfinite(y)
            )

            if np.count_nonzero(finite) >= 2:
                coastline.append(
                    (x[finite], y[finite])
                )

    if not coastline:
        st.warning(
            "Garis pantai tidak ditemukan pada area ini."
        )

    else:
        st.success(
            f"{len(coastline)} bagian garis pantai berhasil diproses."
        )

except Exception as error:
    st.error("Data garis pantai gagal diproses.")
    st.exception(error)
    st.stop()


st.header("9. Peta Satelit dan Garis Pantai")

if coastline:

    fig = make_map(
        values,
        area,
        points,
        coastline,
        "Himawari-9 B13 - Full Area"
    )

    st.pyplot(
        fig,
        width="stretch"
    )

    plt.close(fig)

    fig = make_map(
        values,
        area,
        points,
        coastline,
        "Central Java - Muria Detail",
        zoom=True
    )

    st.pyplot(
        fig,
        width="stretch"
    )

    plt.close(fig)


st.header("10. Hasil Validasi Gunung Muria")

muria = next(
    p for p in points
    if p["name"] == "Gunung Muria"
)

if muria["inside"] and muria["pixel_valid"]:

    st.success(
        "Piksel Gunung Muria berada di dalam area "
        "dan mempunyai data valid."
    )

else:

    st.error(
        "Piksel Gunung Muria tidak valid atau di luar area."
    )

st.write(
    f"Latitude: {MURIA_LAT}"
)

st.write(
    f"Longitude: {MURIA_LON}"
)

st.write(
    f"Column: {muria['col']}"
)

st.write(
    f"Row: {muria['row']}"
)

st.write(
    f"Transformasi internal: {muria['error']:.2f} meter (perkiraan)"
)

st.warning(
    "Validasi transformasi internal tidak membuktikan "
    "akurasi geografis absolut. Perlu pembandingan "
    "dengan titik referensi independen."
)

st.info(
    "Kanal B13 merupakan inframerah termal, "
    "bukan citra warna visual langit senja."
)

st.success(
    "PENGOLAHAN V4.4.2 SELESAI"
)

del scene
gc.collect()
