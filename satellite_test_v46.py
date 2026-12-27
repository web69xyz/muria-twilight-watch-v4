import streamlit as st
import requests
import bz2
import struct
import pandas as pd
import numpy as np
import math
import tempfile
import os

from datetime import datetime, timezone
from xml.etree import ElementTree
from pyproj import CRS, Transformer


# ============================================================
# MURIA TWILIGHT WATCH
# V4.6.0 - GEOLOCATION ENGINE
# ============================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.6.0",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.6.0 - HSD GEOLOCATION ENGINE")

st.write(
    "Mesin pembacaan navigasi Himawari-9 "
    "berdasarkan parameter asli HSD."
)

st.info(
    "Versi ini menghitung posisi piksel berdasarkan "
    "geometri proyeksi HSD. Konsistensi matematis "
    "tidak sama dengan akurasi geografis absolut."
)


# ============================================================
# KONFIGURASI
# ============================================================

NOAA_URL = "https://noaa-himawari9.s3.amazonaws.com/"

SATELLITE = "Himawari-9"
BAND = "B13"
AREA = "FLDK"

MURIA_LAT = -6.6689
MURIA_LON = 110.90442

EARTH_RADIUS_DEFAULT = 6378137.0


# ============================================================
# PEMBACAAN DATA BINER
# ============================================================

def read_exact(file, length):

    data = file.read(length)

    if len(data) != length:

        raise ValueError(
            f"Data tidak lengkap. "
            f"Dibutuhkan {length} byte, "
            f"diterima {len(data)} byte."
        )

    return data


def unpack_value(endian, fmt, data):

    return struct.unpack(
        endian + fmt,
        data
    )[0]


# ============================================================
# PEMBACAAN BLOK HSD
# ============================================================

def read_hsd_header(path):

    blocks = {}

    with open(path, "rb") as file:

        # ----------------------------------------------------
        # BLOCK 1
        # ----------------------------------------------------

        first_three = read_exact(file, 3)

        if first_three[0] != 1:

            raise ValueError(
                "Block pertama bukan Block #1."
            )

        basic_length = struct.unpack(
            "<H",
            first_three[1:3]
        )[0]

        basic_rest = read_exact(
            file,
            basic_length - 3
        )

        basic = first_three + basic_rest

        byte_order = basic[5]

        if byte_order == 0:
            endian = "<"
            endian_name = "Little Endian"

        elif byte_order == 1:
            endian = ">"
            endian_name = "Big Endian"

        else:

            raise ValueError(
                "Byte order tidak dikenal."
            )

        blocks[1] = basic

        total_blocks = unpack_value(
            endian,
            "H",
            basic[3:5]
        )

        satellite = basic[6:22].decode(
            "ascii",
            errors="replace"
        ).strip(" \x00")

        processing_center = basic[22:38].decode(
            "ascii",
            errors="replace"
        ).strip(" \x00")

        area = basic[38:42].decode(
            "ascii",
            errors="replace"
        ).strip(" \x00")

        observation_timeline = unpack_value(
            endian,
            "H",
            basic[42:44]
        )

        total_header_length = unpack_value(
            endian,
            "I",
            basic[226:230]
        )

        # ----------------------------------------------------
        # BLOCK 2 - 11
        # ----------------------------------------------------

        for expected_number in range(2, 12):

            prefix = read_exact(file, 3)

            block_number = prefix[0]

            if block_number != expected_number:

                raise ValueError(
                    f"Urutan blok tidak sesuai. "
                    f"Diharapkan #{expected_number}, "
                    f"diterima #{block_number}."
                )

            block_length = unpack_value(
                endian,
                "H",
                prefix[1:3]
            )

            if block_length < 3:

                raise ValueError(
                    f"Panjang Block #{block_number} tidak valid."
                )

            remaining = read_exact(
                file,
                block_length - 3
            )

            blocks[block_number] = (
                prefix + remaining
            )

    # ========================================================
    # BLOCK 2
    # ========================================================

    data_block = blocks[2]

    bits_per_pixel = unpack_value(
        endian,
        "H",
        data_block[3:5]
    )

    columns = unpack_value(
        endian,
        "H",
        data_block[5:7]
    )

    lines = unpack_value(
        endian,
        "H",
        data_block[7:9]
    )

    compression_flag = data_block[9]

    # ========================================================
    # BLOCK 3 - PROJECTION
    # ========================================================

    projection = blocks[3]

    projection_length = unpack_value(
        endian,
        "H",
        projection[1:3]
    )

    sub_lon = unpack_value(
        endian,
        "d",
        projection[3:11]
    )

    cfac = unpack_value(
        endian,
        "i",
        projection[11:15]
    )

    lfac = unpack_value(
        endian,
        "i",
        projection[15:19]
    )

    coff = unpack_value(
        endian,
        "f",
        projection[19:23]
    )

    loff = unpack_value(
        endian,
        "f",
        projection[23:27]
    )

    rs = unpack_value(
        endian,
        "d",
        projection[27:35]
    )

    req = unpack_value(
        endian,
        "d",
        projection[35:43]
    )

    rpol = unpack_value(
        endian,
        "d",
        projection[43:51]
    )

    eccentricity_squared = unpack_value(
        endian,
        "d",
        projection[51:59]
    )

    polar_ratio_squared = unpack_value(
        endian,
        "d",
        projection[59:67]
    )

    equatorial_ratio_squared = unpack_value(
        endian,
        "d",
        projection[67:75]
    )

    sd_coefficient = unpack_value(
        endian,
        "d",
        projection[75:83]
    )

    # ========================================================
    # BLOCK 7 - SEGMENT INFORMATION
    # ========================================================

    segment_block = blocks[7]

    segment_length = unpack_value(
        endian,
        "H",
        segment_block[1:3]
    )

    total_segments = segment_block[3]

    segment_sequence = segment_block[4]

    first_line_number = unpack_value(
        endian,
        "H",
        segment_block[5:7]
    )

    # ========================================================
    # HASIL
    # ========================================================

    return {

        "satellite": satellite,
        "processing_center": processing_center,
        "area": area,

        "byte_order": endian_name,
        "endian": endian,

        "total_blocks": total_blocks,
        "total_header_length": total_header_length,

        "bits_per_pixel": bits_per_pixel,
        "columns": columns,
        "lines": lines,
        "compression_flag": compression_flag,

        "projection_length": projection_length,

        "sub_lon": sub_lon,
        "cfac": cfac,
        "lfac": lfac,
        "coff": coff,
        "loff": loff,

        "rs": rs,
        "req": req,
        "rpol": rpol,

        "eccentricity_squared": eccentricity_squared,
        "polar_ratio_squared": polar_ratio_squared,
        "equatorial_ratio_squared": equatorial_ratio_squared,
        "sd_coefficient": sd_coefficient,

        "total_segments": total_segments,
        "segment_sequence": segment_sequence,
        "first_line_number": first_line_number,
        "segment_length": segment_length,

        "blocks": blocks
    }


# ============================================================
# DOWNLOAD NOAA
# ============================================================

def get_noaa_segments(date_utc, time_utc):

    prefix = (
        f"AHI-L1b-FLDK/"
        f"{date_utc.year:04d}/"
        f"{date_utc.month:02d}/"
        f"{date_utc.day:02d}/"
        f"{time_utc.strftime('%H%M')}/"
    )

    response = requests.get(
        NOAA_URL,
        params={
            "list-type": "2",
            "prefix": prefix
        },
        timeout=60
    )

    response.raise_for_status()

    root = ElementTree.fromstring(
        response.content
    )

    namespace = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    keys = []

    for item in root.findall(
        ".//s3:Contents",
        namespace
    ):

        key = item.findtext(
            "s3:Key",
            namespaces=namespace
        )

        if key and (
            "_B13_FLDK_R20_S" in key
            and key.endswith(".DAT.bz2")
        ):

            keys.append(key)

    return sorted(keys)


# ============================================================
# DOWNLOAD DAN DEKOMPRESI
# ============================================================

def download_hsd(key):

    response = requests.get(
        NOAA_URL + key,
        timeout=180
    )

    response.raise_for_status()

    data = bz2.decompress(
        response.content
    )

    temp = tempfile.NamedTemporaryFile(
        suffix=".DAT",
        delete=False
    )

    temp.write(data)
    temp.close()

    return temp.name


# ============================================================
# GEOLOCATION ENGINE
# ============================================================

def create_transformers(nav):
def create_transformers(nav):

    satellite_height = (
        nav["rs"] - nav["req"]
    )

    if satellite_height <= 0:
        raise ValueError(
            "Tinggi satelit tidak valid."
        )

    geos = CRS.from_proj4(
        f"+proj=geos "
        f"+h={satellite_height} "
        f"+a={nav['req']} "
        f"+b={nav['rpol']} "
        f"+lon_0={nav['sub_lon']} "
        f"+sweep=y "
        f"+units=m "
        f"+no_defs "
        f"+type=crs"
    )

    geographic = CRS.from_proj4(
        f"+proj=longlat "
        f"+a={nav['req']} "
        f"+b={nav['rpol']} "
        f"+no_defs "
        f"+type=crs"
    )

    forward = Transformer.from_crs(
        geographic,
        geos,
        always_xy=True,
        allow_ballpark=True
    )

    inverse = Transformer.from_crs(
        geos,
        geographic,
        always_xy=True,
        allow_ballpark=True
    )

    return forward, inverse, satellite_height


# ============================================================
# LAT LON KE KOORDINAT PIXEL HSD
# ============================================================

def latlon_to_hsd_pixel(
    latitude,
    longitude,
    nav
):

    forward, inverse, height = (
        create_transformers(nav)
    )

    x_m, y_m = forward.transform(
        longitude,
        latitude
    )

    if not np.isfinite(x_m) or not np.isfinite(y_m):

        raise ValueError(
            "Lokasi berada di luar jangkauan satelit."
        )

    # Koordinat proyeksi menjadi sudut scan.
    x_angle = x_m / height
    y_angle = y_m / height

    # Konversi sudut scan ke koordinat grid HSD.
    column = (
        nav["coff"]
        + x_angle * nav["cfac"] / 65536.0
    )

    line = (
        nav["loff"]
        - y_angle * nav["lfac"] / 65536.0
    )

    # Indeks array 0-based.
    column_index = int(
        round(column - 1.0)
    )

    line_index = int(
        round(line - 1.0)
    )

    return {
        "x_m": x_m,
        "y_m": y_m,

        "column_coordinate": column,
        "line_coordinate": line,

        "column_index": column_index,
        "line_index": line_index,

        "visible": (
            0 <= column_index < nav["columns"]
            and 0 <= line_index < nav["lines"]
        ),

        "height": height
    }


# ============================================================
# PIXEL HSD KE LAT LON
# ============================================================

def hsd_pixel_to_latlon(
    column,
    line,
    nav
):

    forward, inverse, height = (
        create_transformers(nav)
    )

    x_angle = (
        (column - nav["coff"])
        * 65536.0
        / nav["cfac"]
    )

    y_angle = (
        (nav["loff"] - line)
        * 65536.0
        / nav["lfac"]
    )

    x_m = x_angle * height
    y_m = y_angle * height

    longitude, latitude = inverse.transform(
        x_m,
        y_m
    )

    return latitude, longitude


# ============================================================
# RESOLUSI SPASIAL LOKAL
# ============================================================

def calculate_local_resolution(
    latitude,
    longitude,
    nav
):

    # Resolusi dihitung dari jarak geodesik
    # antara pusat piksel dan tetangga piksel.

    forward, inverse, height = (
        create_transformers(nav)
    )

    pixel = latlon_to_hsd_pixel(
        latitude,
        longitude,
        nav
    )

    col = pixel["column_coordinate"]
    line = pixel["line_coordinate"]

    lat0, lon0 = hsd_pixel_to_latlon(
        col,
        line,
        nav
    )

    lat_x, lon_x = hsd_pixel_to_latlon(
        col + 1,
        line,
        nav
    )

    lat_y, lon_y = hsd_pixel_to_latlon(
        col,
        line + 1,
        nav
    )

    from pyproj import Geod

    geod = Geod(
        a=nav["req"],
        b=nav["rpol"]
    )

    az1, az2, distance_x = geod.inv(
        lon0,
        lat0,
        lon_x,
        lat_x
    )

    az1, az2, distance_y = geod.inv(
        lon0,
        lat0,
        lon_y,
        lat_y
    )

    return {
        "east_west_m": abs(distance_x),
        "north_south_m": abs(distance_y)
    }


# ============================================================
# PEMERIKSAAN SEGMENT
# ============================================================

def estimate_segment_position(
    pixel,
    nav
):

    first_line = nav["first_line_number"]

    segment_lines = nav["lines"]

    global_line = (
        pixel["line_coordinate"]
    )

    local_line = (
        global_line - first_line + 1
    )

    current_segment = (
        nav["segment_sequence"]
    )

    estimated_segment = (
        math.floor(
            (global_line - 1)
            / segment_lines
        ) + 1
    )

    return {

        "first_line": first_line,

        "segment_lines": segment_lines,

        "local_line": local_line,

        "current_segment": current_segment,

        "estimated_segment": estimated_segment,

        "inside_current_segment": (
            first_line
            <= global_line
            < first_line + segment_lines
        )
    }


# ============================================================
# ROUND TRIP VALIDATION
# ============================================================

def calculate_roundtrip_error(
    latitude,
    longitude,
    nav
):

    pixel = latlon_to_hsd_pixel(
        latitude,
        longitude,
        nav
    )

    calculated_lat, calculated_lon = (
        hsd_pixel_to_latlon(
            pixel["column_coordinate"],
            pixel["line_coordinate"],
            nav
        )
    )

    latitude_error = (
        calculated_lat - latitude
    )

    longitude_error = (
        calculated_lon - longitude
    )

    from pyproj import Geod

    geod = Geod(
        a=nav["req"],
        b=nav["rpol"]
    )

    az1, az2, distance = geod.inv(
        longitude,
        latitude,
        calculated_lon,
        calculated_lat
    )

    return {

        "latitude": calculated_lat,
        "longitude": calculated_lon,

        "latitude_error": latitude_error,
        "longitude_error": longitude_error,

        "distance_error_m": abs(distance)
    }


# ============================================================
# INPUT OBSERVASI
# ============================================================

st.header("1. Waktu Pengamatan")

col1, col2 = st.columns(2)

with col1:

    observation_date = st.date_input(
        "Tanggal UTC",
        value=datetime(2026, 12, 27).date()
    )

with col2:

    observation_time = st.time_input(
        "Waktu UTC",
        value=datetime.strptime(
            "16:30",
            "%H:%M"
        ).time()
    )

observation_datetime = datetime.combine(
    observation_date,
    observation_time
).replace(
    tzinfo=timezone.utc
)

st.write(
    "Waktu pengamatan:",
    observation_datetime.strftime(
        "%Y-%m-%d %H:%M UTC"
    )
)


# ============================================================
# EKSEKUSI
# ============================================================

if st.button(
    "JALANKAN GEOLOCATION ENGINE",
    type="primary",
    use_container_width=True
):

    local_file = None

    try:

        # ----------------------------------------------------
        # STEP 1
        # ----------------------------------------------------

        st.header("2. Koneksi NOAA")

        with st.spinner(
            "Mencari data Himawari-9 B13..."
        ):

            segments = get_noaa_segments(
                observation_date,
                observation_time
            )

        st.write(
            f"Segmen ditemukan: {len(segments)}/10"
        )

        if not segments:

            st.error(
                "Data NOAA tidak ditemukan."
            )

            st.stop()

        if len(segments) != 10:

            st.warning(
                "Jumlah segmen tidak lengkap. "
                "Metadata yang dibaca berasal dari "
                "segmen yang tersedia."
            )

        # ----------------------------------------------------
        # STEP 2
        # ----------------------------------------------------

        st.header("3. Download HSD")

        selected_file = segments[0]

        st.write(
            "File:",
            selected_file.split("/")[-1]
        )

        with st.spinner(
            "Download dan dekompresi..."
        ):

            local_file = download_hsd(
                selected_file
            )

        st.success(
            "Download dan dekompresi berhasil."
        )

        # ----------------------------------------------------
        # STEP 3
        # ----------------------------------------------------

        st.header("4. Pembacaan HSD")

        with st.spinner(
            "Membaca seluruh header HSD..."
        ):

            nav = read_hsd_header(
                local_file
            )

        st.success(
            "Block #1 sampai #11 berhasil dibaca."
        )

        # ----------------------------------------------------
        # STEP 4
        # ----------------------------------------------------

        st.header("5. Identitas Satelit")

        identity = pd.DataFrame(
            [
                ["Satelit", nav["satellite"]],
                ["Processing Center", nav["processing_center"]],
                ["Area", nav["area"]],
                ["Byte Order", nav["byte_order"]],
                ["Jumlah Header Block", nav["total_blocks"]],
                ["Total Header Length", nav["total_header_length"]]
            ],
            columns=["Parameter", "Nilai"]
        )

        st.dataframe(
            identity,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # STEP 5
        # ----------------------------------------------------

        st.header("6. Geometri Proyeksi")

        projection_data = [

            ["Sub Satellite Longitude", nav["sub_lon"], "degree"],

            ["CFAC", nav["cfac"], "integer"],

            ["LFAC", nav["lfac"], "integer"],

            ["COFF", nav["coff"], "pixel"],

            ["LOFF", nav["loff"], "pixel"],

            ["Rs", nav["rs"], "meter"],

            ["Req", nav["req"], "meter"],

            ["Rpol", nav["rpol"], "meter"],

            ["Eccentricity Squared", nav["eccentricity_squared"], "ratio"],

            ["Polar Ratio Squared", nav["polar_ratio_squared"], "ratio"],

            ["Equatorial Ratio Squared", nav["equatorial_ratio_squared"], "ratio"],

            ["Sd Coefficient", nav["sd_coefficient"], "meter squared"]
        ]

        projection_df = pd.DataFrame(
            projection_data,
            columns=[
                "Parameter",
                "Nilai",
                "Satuan"
            ]
        )

        st.dataframe(
            projection_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # STEP 6
        # ----------------------------------------------------

        st.header("7. Segment Information Block #7")

        segment_data = [

            ["Total Segmen", nav["total_segments"]],

            ["Nomor Segmen", nav["segment_sequence"]],

            ["Baris Pertama Segmen", nav["first_line_number"]],

            ["Jumlah Baris File", nav["lines"]],

            ["Jumlah Kolom File", nav["columns"]]

        ]

        st.dataframe(
            pd.DataFrame(
                segment_data,
                columns=["Parameter", "Nilai"]
            ),
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # STEP 7
        # ----------------------------------------------------

        st.header("8. Geolocation Gunung Muria")

        st.write(
            "Latitude referensi:",
            MURIA_LAT
        )

        st.write(
            "Longitude referensi:",
            MURIA_LON
        )

        with st.spinner(
            "Menghitung posisi piksel..."
        ):

            pixel = latlon_to_hsd_pixel(
                MURIA_LAT,
                MURIA_LON,
                nav
            )

        if not pixel["visible"]:

            st.error(
                "Koordinat hasil perhitungan "
                "berada di luar dimensi file."
            )

        else:

            st.success(
                "Koordinat berada dalam batas grid citra."
            )

        pixel_data = [

            ["Kolom koordinat HSD", pixel["column_coordinate"]],

            ["Baris koordinat HSD", pixel["line_coordinate"]],

            ["Indeks kolom 0-based", pixel["column_index"]],

            ["Indeks baris 0-based", pixel["line_index"]],

            ["Jarak proyeksi X", pixel["x_m"]],

            ["Jarak proyeksi Y", pixel["y_m"]],

            ["Tinggi satelit di atas ellipsoid", pixel["height"]]

        ]

        st.dataframe(
            pd.DataFrame(
                pixel_data,
                columns=["Parameter", "Nilai"]
            ),
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # STEP 8
        # ----------------------------------------------------

        st.header("9. Pemeriksaan Posisi Segmen")

        segment_position = estimate_segment_position(
            pixel,
            nav
        )

        segment_df = pd.DataFrame(
            [
                ["Segmen metadata saat ini", segment_position["current_segment"]],

                ["Perkiraan segmen lokasi Muria", segment_position["estimated_segment"]],

                ["Baris pertama segmen saat ini", segment_position["first_line"]],

                ["Perkiraan baris lokal", segment_position["local_line"]],

                ["Muria berada dalam segmen yang dibaca",
                 segment_position["inside_current_segment"]]

            ],
            columns=["Parameter", "Nilai"]
        )

        st.dataframe(
            segment_df,
            use_container_width=True,
            hide_index=True
        )

        if not segment_position["inside_current_segment"]:

            st.warning(
                "Lokasi Muria diperkirakan berada "
                "di segmen lain. Perhitungan koordinat "
                "global tetap dilakukan, tetapi piksel "
                "aktual belum diverifikasi dari file "
                "segmen target."
            )

        # ----------------------------------------------------
        # STEP 9
        # ----------------------------------------------------

        st.header("10. Reverse Projection")

        with st.spinner(
            "Menghitung proyeksi balik..."
        ):

            roundtrip = calculate_roundtrip_error(
                MURIA_LAT,
                MURIA_LON,
                nav
            )

        roundtrip_data = [

            ["Latitude hasil balik", roundtrip["latitude"]],

            ["Longitude hasil balik", roundtrip["longitude"]],

            ["Selisih latitude", roundtrip["latitude_error"]],

            ["Selisih longitude", roundtrip["longitude_error"]],

            ["Kesalahan round-trip", roundtrip["distance_error_m"]]

        ]

        st.dataframe(
            pd.DataFrame(
                roundtrip_data,
                columns=["Parameter", "Nilai"]
            ),
            use_container_width=True,
            hide_index=True
        )

        st.info(
            "Round-trip menguji konsistensi matematis "
            "transformasi, bukan akurasi geografis "
            "absolut citra satelit."
        )

        # ----------------------------------------------------
        # STEP 10
        # ----------------------------------------------------

        st.header("11. Resolusi Spasial Lokal")

        resolution = calculate_local_resolution(
            MURIA_LAT,
            MURIA_LON,
            nav
        )

        resolution_df = pd.DataFrame(
            [
                [
                    "Timur-Barat",
                    resolution["east_west_m"]
                ],
                [
                    "Utara-Selatan",
                    resolution["north_south_m"]
                ]
            ],
            columns=[
                "Arah",
                "Resolusi Meter per Piksel"
            ]
        )

        st.dataframe(
            resolution_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # STEP 11
        # ----------------------------------------------------

        st.header("12. Pemeriksaan Parameter")

        checks = {

            "Identitas Himawari-9":
                nav["satellite"].strip().lower()
                == "himawari-9",

            "Area Full Disk":
                nav["area"].strip() == "FLDK",

            "Jumlah header block":
                nav["total_blocks"] == 11,

            "Projection block":
                nav["projection_length"] == 127,

            "Segment block":
                nav["segment_length"] == 47,

            "Longitude satelit":
                abs(nav["sub_lon"] - 140.7) < 0.01,

            "CFAC valid":
                nav["cfac"] != 0,

            "LFAC valid":
                nav["lfac"] != 0,

            "Rs lebih besar dari Req":
                nav["rs"] > nav["req"],

            "Req lebih besar dari Rpol":
                nav["req"] > nav["rpol"],

            "Eccentricity tersedia":
                nav["eccentricity_squared"] > 0,

            "Posisi Muria dalam grid":
                pixel["visible"]
        }

        check_df = pd.DataFrame(
            [
                {
                    "Pemeriksaan": name,
                    "Status": (
                        "OK" if result
                        else "PERLU PEMERIKSAAN"
                    )
                }
                for name, result in checks.items()
            ]
        )

        st.dataframe(
            check_df,
            use_container_width=True,
            hide_index=True
        )

        passed = sum(checks.values())

        st.metric(
            "Pemeriksaan berhasil",
            f"{passed}/{len(checks)}"
        )

        # ----------------------------------------------------
        # STEP 12
        # ----------------------------------------------------

        st.header("13. Status Validasi")

        if passed == len(checks):

            st.success(
                "Pemeriksaan parameter utama berhasil."
            )

        else:

            st.warning(
                "Masih terdapat parameter yang "
                "memerlukan pemeriksaan."
            )

        st.warning(
            """
            BATASAN VALIDASI V4.6.0:

            1. Koordinat piksel dihitung menggunakan
               parameter navigasi HSD.

            2. Reverse projection menguji konsistensi
               matematis transformasi.

            3. Perkiraan nomor segmen bukan pengganti
               pembacaan header segmen target.

            4. Belum dilakukan pembandingan independen
               dengan Satpy.

            5. Belum dilakukan pengujian akurasi absolut
               menggunakan landmark atau garis pantai.

            Karena itu, hasil ini belum boleh disebut
            sebagai pengukuran akurasi geolokasi absolut.
            """
        )

        st.caption(
            "MURIA TWILIGHT WATCH V4.6.0 | "
            "HSD Geolocation Engine"
        )

    except Exception as error:

        st.error(
            "Terjadi kesalahan saat menjalankan "
            "Geolocation Engine."
        )

        st.exception(error)

        st.info(
            "Simpan pesan kesalahan untuk pemeriksaan "
            "dan perbaikan versi berikutnya."
        )

    finally:

        if local_file and os.path.exists(local_file):

            try:
                os.remove(local_file)

            except OSError:
                pass
