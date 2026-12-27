import streamlit as st
import requests
import bz2
import tempfile
import os
import xml.etree.ElementTree as ET
import struct
import pandas as pd
from datetime import datetime, timezone

st.set_page_config(
    page_title="Muria Twilight Watch V4.5",
    page_icon="🛰️",
    layout="wide"
)

st.title("MURIA TWILIGHT WATCH")
st.subheader("V4.5 - Independent Navigation Validation")

st.write(
    "Membaca parameter navigasi asli dari header "
    "Himawari Standard Data (HSD)."
)

BUCKET = "https://noaa-himawari9.s3.amazonaws.com/"

SEGMENTS = [
    f"S{i:02d}10" for i in range(1, 11)
]

MURIA_LAT = -6.66890
MURIA_LON = 110.90442


def read_hsd_navigation(path):

    with open(path, "rb") as file:

        basic = file.read(282)

        if len(basic) != 282:
            raise ValueError(
                "Header dasar tidak lengkap."
            )

        byte_order_flag = basic[5]

        if byte_order_flag == 0:
            endian = "<"
            endian_name = "Little Endian"

        elif byte_order_flag == 1:
            endian = ">"
            endian_name = "Big Endian"

        else:
            raise ValueError(
                "Byte order HSD tidak dikenal."
            )

        if basic[0] != 1:
            raise ValueError(
                "Blok informasi dasar tidak valid."
            )

        basic_length = struct.unpack(
            endian + "H",
            basic[1:3]
        )[0]

        if basic_length != 282:
            raise ValueError(
                "Panjang blok dasar tidak sesuai."
            )

        satellite = basic[7:23].decode(
            "ascii",
            errors="replace"
        ).strip()

        observation_area = basic[39:43].decode(
            "ascii",
            errors="replace"
        ).strip()

        data_block = file.read(50)

        if len(data_block) != 50:
            raise ValueError(
                "Blok informasi data tidak lengkap."
            )

        if data_block[0] != 2:
            raise ValueError(
                "Blok informasi data tidak valid."
            )

        columns = struct.unpack(
            endian + "H",
            data_block[5:7]
        )[0]

        lines = struct.unpack(
            endian + "H",
            data_block[7:9]
        )[0]

        projection = file.read(127)

        if len(projection) != 127:
            raise ValueError(
                "Blok proyeksi tidak lengkap."
            )

        if projection[0] != 3:
            raise ValueError(
                "Blok proyeksi tidak valid."
            )

        block_length = struct.unpack(
            endian + "H",
            projection[1:3]
        )[0]

        sub_lon = struct.unpack(
            endian + "d",
            projection[3:11]
        )[0]

        cfac = struct.unpack(
            endian + "i",
            projection[11:15]
        )[0]

        lfac = struct.unpack(
            endian + "i",
            projection[15:19]
        )[0]

        coff = struct.unpack(
            endian + "f",
            projection[19:23]
        )[0]

        loff = struct.unpack(
            endian + "f",
            projection[23:27]
        )[0]

        if block_length != 127:
            raise ValueError(
                "Panjang blok proyeksi tidak sesuai."
            )

        return {
            "satellite": satellite,
            "area": observation_area,
            "byte_order": endian_name,
            "columns": columns,
            "lines": lines,
            "sub_lon": sub_lon,
            "cfac": cfac,
            "lfac": lfac,
            "coff": coff,
            "loff": loff
        }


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

prefix = (
    "AHI-L1b-FLDK/"
    + observation.strftime("%Y/%m/%d/%H%M/")
)

st.info(
    f"Pengamatan UTC: {observation:%Y-%m-%d %H:%M}"
)


st.header("2. Koneksi NOAA")

if not st.button(
    "BACA HEADER NAVIGASI HSD",
    type="primary"
):
    st.stop()

session = requests.Session()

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

    segment_keys = {}

    for segment in SEGMENTS:

        matches = [
            key for key in keys
            if f"_B13_FLDK_R20_{segment}.DAT.bz2" in key
        ]

        if matches:
            segment_keys[segment] = matches[0]

    st.write(
        f"Segmen ditemukan: {len(segment_keys)}/10"
    )

    if not segment_keys:
        st.error(
            "Tidak ditemukan file B13."
        )
        st.stop()

except Exception as error:

    st.error("Koneksi NOAA gagal.")
    st.exception(error)
    st.stop()


st.header("3. Download Header HSD")

temp_dir = tempfile.mkdtemp(
    prefix="muria_v45_"
)

first_segment = SEGMENTS[0]

if first_segment not in segment_keys:

    st.error(
        "Segmen pertama S0110 tidak ditemukan."
    )
    st.stop()

key = segment_keys[first_segment]

compressed_path = os.path.join(
    temp_dir,
    "segment.bz2"
)

raw_path = os.path.join(
    temp_dir,
    "segment.DAT"
)

try:

    with session.get(
        BUCKET + key,
        stream=True,
        timeout=(20, 180)
    ) as response:

        response.raise_for_status()

        with open(
            compressed_path,
            "wb"
        ) as output:

            for chunk in response.iter_content(
                chunk_size=1024 * 1024
            ):

                if chunk:
                    output.write(chunk)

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

    st.success(
        "File segmen S0110 berhasil diunduh."
    )

except Exception as error:

    st.error(
        "Download atau dekompresi gagal."
    )

    st.exception(error)
    st.stop()


st.header("4. Pembacaan Parameter Navigasi")

try:

    navigation = read_hsd_navigation(
        raw_path
    )

    st.success(
        "Header navigasi HSD berhasil dibaca."
    )

    table = pd.DataFrame([
        {
            "Parameter": "Satelit",
            "Nilai": navigation["satellite"]
        },
        {
            "Parameter": "Area",
            "Nilai": navigation["area"]
        },
        {
            "Parameter": "Byte Order",
            "Nilai": navigation["byte_order"]
        },
        {
            "Parameter": "Columns",
            "Nilai": navigation["columns"]
        },
        {
            "Parameter": "Lines",
            "Nilai": navigation["lines"]
        },
        {
            "Parameter": "Sub-satellite longitude",
            "Nilai": navigation["sub_lon"]
        },
        {
            "Parameter": "CFAC",
            "Nilai": navigation["cfac"]
        },
        {
            "Parameter": "LFAC",
            "Nilai": navigation["lfac"]
        },
        {
            "Parameter": "COFF",
            "Nilai": navigation["coff"]
        },
        {
            "Parameter": "LOFF",
            "Nilai": navigation["loff"]
        }
    ])

    st.dataframe(
        table,
        width="stretch",
        hide_index=True
    )

except Exception as error:

    st.error(
        "Pembacaan header HSD gagal."
    )

    st.exception(error)
    st.stop()


st.header("5. Pemeriksaan Parameter")

checks = {
    "Satelit Himawari-9": (
        "Himawari-9" in navigation["satellite"]
    ),
    "Longitude satelit": (
        abs
