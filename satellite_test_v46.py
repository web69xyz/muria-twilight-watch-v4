import streamlit as st
import requests
import bz2
import struct
import pandas as pd
import math
import tempfile
import os
import re
from datetime import datetime, timezone
from xml.etree import ElementTree
from pyproj import Geod

# ============================================================
# MURIA TWILIGHT WATCH V4.6.3
# HSD GEOLOCATION + DIAGNOSTICS EXPORT
# ============================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.6.3",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.6.3 — HSD GEOLOCATION ENGINE")

st.info(
    "Versi ini menyediakan pemeriksaan header HSD, "
    "navigasi geostasioner, validasi segmen, "
    "dan ekspor laporan TXT/CSV."
)

NOAA_URL = "https://noaa-himawari9.s3.amazonaws.com/"

MURIA_LAT = -6.6689
MURIA_LON = 110.90442

SCALE = 65536.0


# ============================================================
# GENERAL FUNCTIONS
# ============================================================

def read_exact(file_obj, length):

    data = file_obj.read(length)

    if len(data) != length:
        raise ValueError(
            f"Header tidak lengkap. "
            f"Diminta {length} byte, diterima {len(data)}."
        )

    return data


def unpack_value(endian, fmt, data):

    return struct.unpack(
        endian + fmt,
        data
    )[0]


def safe_text(data):

    return data.decode(
        "ascii",
        errors="replace"
    ).strip(" \x00")


# ============================================================
# HSD HEADER READER
# ============================================================

def read_hsd_header(file_path):

    blocks = {}

    with open(file_path, "rb") as file_obj:

        prefix = read_exact(file_obj, 3)

        if prefix[0] != 1:
            raise ValueError(
                "File tidak dimulai dengan HSD Block #1."
            )

        block_length = struct.unpack(
            "<H",
            prefix[1:3]
        )[0]

        if block_length < 230:
            raise ValueError(
                "Panjang HSD Block #1 tidak valid."
            )

        block1 = (
            prefix
            + read_exact(
                file_obj,
                block_length - 3
            )
        )

        byte_order = block1[5]

        if byte_order == 0:
            endian = "<"
            endian_name = "Little Endian"

        elif byte_order == 1:
            endian = ">"
            endian_name = "Big Endian"

        else:
            raise ValueError(
                "Byte order HSD tidak dikenal."
            )

        total_blocks = unpack_value(
            endian,
            "H",
            block1[3:5]
        )

        if not 7 <= total_blocks <= 20:
            raise ValueError(
                f"Jumlah block tidak valid: {total_blocks}"
            )

        blocks[1] = block1

        # Membaca seluruh header block
        for expected_number in range(
            2,
            total_blocks + 1
        ):

            prefix = read_exact(
                file_obj,
                3
            )

            block_number = prefix[0]

            block_size = unpack_value(
                endian,
                "H",
                prefix[1:3]
            )

            if block_number != expected_number:

                raise ValueError(
                    f"Urutan block tidak sesuai. "
                    f"Diharapkan #{expected_number}, "
                    f"ditemukan #{block_number}."
                )

            if block_size < 3:

                raise ValueError(
                    f"Panjang block #{block_number} tidak valid."
                )

            blocks[block_number] = (
                prefix
                + read_exact(
                    file_obj,
                    block_size - 3
                )
            )

    # Memastikan block penting tersedia
    for required in [1, 2, 3, 7]:

        if required not in blocks:

            raise ValueError(
                f"HSD Block #{required} tidak ditemukan."
            )

    b1 = blocks[1]
    b2 = blocks[2]
    b3 = blocks[3]
    b7 = blocks[7]

    if len(b1) < 230:
        raise ValueError("Block #1 tidak lengkap.")

    if len(b2) < 10:
        raise ValueError("Block #2 tidak lengkap.")

    if len(b3) < 83:
        raise ValueError("Block #3 tidak lengkap.")

    if len(b7) < 7:
        raise ValueError("Block #7 tidak lengkap.")

    nav = {

        # Identitas satelit
        "satellite": safe_text(b1[6:22]),

        "processing_center": safe_text(b1[22:38]),

        "area": safe_text(b1[38:42]),

        "byte_order": endian_name,

        "endian": endian,

        "total_blocks": total_blocks,

        # Header informasi gambar
        "total_header_length":
            unpack_value(
                endian,
                "I",
                b1[226:230]
            ),

        "bits_per_pixel":
            unpack_value(
                endian,
                "H",
                b2[3:5]
            ),

        "columns":
            unpack_value(
                endian,
                "H",
                b2[5:7]
            ),

        "lines":
            unpack_value(
                endian,
                "H",
                b2[7:9]
            ),

        "compression_flag": b2[9],

        # Projection information block #3
        "projection_length":
            unpack_value(
                endian,
                "H",
                b3[1:3]
            ),

        "sub_lon":
            unpack_value(
                endian,
                "d",
                b3[3:11]
            ),

        "cfac":
            unpack_value(
                endian,
                "i",
                b3[11:15]
            ),

        "lfac":
            unpack_value(
                endian,
                "i",
                b3[15:19]
            ),

        "coff":
            unpack_value(
                endian,
                "f",
                b3[19:23]
            ),

        "loff":
            unpack_value(
                endian,
                "f",
                b3[23:27]
            ),

        "rs":
            unpack_value(
                endian,
                "d",
                b3[27:35]
            ),

        "req":
            unpack_value(
                endian,
                "d",
                b3[35:43]
            ),

        "rpol":
            unpack_value(
                endian,
                "d",
                b3[43:51]
            ),

        "eccentricity_squared":
            unpack_value(
                endian,
                "d",
                b3[51:59]
            ),

        "polar_ratio_squared":
            unpack_value(
                endian,
                "d",
                b3[59:67]
            ),

        "equatorial_ratio_squared":
            unpack_value(
                endian,
                "d",
                b3[67:75]
            ),

        "sd_coefficient":
            unpack_value(
                endian,
                "d",
                b3[75:83]
            ),

        # Segment information block #7
        "segment_length":
            unpack_value(
                endian,
                "H",
                b7[1:3]
            ),

        "total_segments": b7[3],

        "segment_sequence": b7[4],

        "first_line_number":
            unpack_value(
                endian,
                "H",
                b7[5:7]
            ),

        "blocks": blocks
    }

    # Validasi dasar
    if nav["columns"] <= 0:
        raise ValueError("Jumlah kolom tidak valid.")

    if nav["lines"] <= 0:
        raise ValueError("Jumlah baris tidak valid.")

    if nav["cfac"] == 0 or nav["lfac"] == 0:
        raise ValueError("CFAC/LFAC tidak valid.")

    if not (
        nav["rs"] > nav["req"] > nav["rpol"] > 0
    ):
        raise ValueError(
            "Parameter radius satelit/Bumi tidak valid."
        )

    return nav


# ============================================================
# NOAA DATA LISTING
# ============================================================

def get_noaa_segments(observation_time):

    prefix = (
        f"AHI-L1b-FLDK/"
        f"{observation_time.year:04d}/"
        f"{observation_time.month:02d}/"
        f"{observation_time.day:02d}/"
        f"{observation_time.strftime('%H%M')}/"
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

        if (
            key
            and "_B13_FLDK_R20_S" in key
            and key.endswith(".DAT.bz2")
        ):

            keys.append(key)

    return sorted(keys)


# ============================================================
# NOAA DOWNLOAD
# ============================================================

def download_hsd(key):

    response = requests.get(
        NOAA_URL + key,
        timeout=180
    )

    response.raise_for_status()

    raw_data = bz2.decompress(
        response.content
    )

    temporary = tempfile.NamedTemporaryFile(
        suffix=".DAT",
        delete=False
    )

    try:

        temporary.write(raw_data)
        temporary.flush()

        return temporary.name

    finally:

        temporary.close()


# ============================================================
# SEGMENT NUMBER FROM FILENAME
# ============================================================

def segment_sequence_from_key(key):

    match = re.search(
        r"_S(\d{2})(\d{2})\.DAT\.bz2$",
        key
    )

    if not match:
        return None

    return int(match.group(1))

# ============================================================
# GEOSTATIONARY NAVIGATION ENGINE
# ============================================================

def geodetic_to_scan(lat_deg, lon_deg, nav):

    a = nav["req"]
    b = nav["rpol"]
    rs = nav["rs"]

    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    lon0 = math.radians(nav["sub_lon"])

    e2 = 1.0 - (b * b) / (a * a)

    sin_lat = math.sin(lat)
    cos_lat = math.cos(lat)

    n = a / math.sqrt(
        1.0 - e2 * sin_lat * sin_lat
    )

    radius_x = n * cos_lat

    delta_lon = lon - lon0

    px = radius_x * math.cos(delta_lon)
    py = radius_x * math.sin(delta_lon)

    pz = n * (1.0 - e2) * sin_lat

    vx = rs - px
    vy = -py
    vz = -pz

    # Uji apakah lokasi terlihat oleh satelit
    visibility = (
        vx * px / (a * a)
        + vy * py / (a * a)
        + vz * pz / (b * b)
    )

    if visibility <= 0:

        raise ValueError(
            "Lokasi berada di luar cakupan pandang satelit."
        )

    scan_x = math.atan2(
        -vy,
        vx
    )

    scan_y = math.atan2(
        -vz,
        math.hypot(vx, vy)
    )

    return scan_x, scan_y


# ============================================================
# REVERSE GEOSTATIONARY NAVIGATION
# ============================================================

def scan_to_geodetic(scan_x, scan_y, nav):

    a = nav["req"]
    b = nav["rpol"]
    rs = nav["rs"]

    cos_x = math.cos(scan_x)
    sin_x = math.sin(scan_x)

    cos_y = math.cos(scan_y)
    sin_y = math.sin(scan_y)

    # Vektor arah pandang satelit
    dx = -cos_x * cos_y
    dy = sin_x * cos_y
    dz = sin_y

    aa = (
        (dx * dx + dy * dy) / (a * a)
        + (dz * dz) / (b * b)
    )

    bb = (
        2.0 * rs * dx / (a * a)
    )

    cc = (
        rs * rs / (a * a) - 1.0
    )

    discriminant = (
        bb * bb - 4.0 * aa * cc
    )

    if discriminant < 0:

        raise ValueError(
            "Scan ray tidak memotong ellipsoid Bumi."
        )

    t = (
        -bb - math.sqrt(discriminant)
    ) / (2.0 * aa)

    if t <= 0:

        raise ValueError(
            "Perpotongan ellipsoid tidak valid."
        )

    x = rs + t * dx
    y = t * dy
    z = t * dz

    lon0 = math.radians(
        nav["sub_lon"]
    )

    # Rotasi ke koordinat Bumi
    earth_x = (
        x * math.cos(lon0)
        - y * math.sin(lon0)
    )

    earth_y = (
        x * math.sin(lon0)
        + y * math.cos(lon0)
    )

    e2 = 1.0 - (b * b) / (a * a)

    p = math.hypot(
        earth_x,
        earth_y
    )

    longitude = math.atan2(
        earth_y,
        earth_x
    )

    latitude = math.atan2(
        z,
        p * (1.0 - e2)
    )

    # Iterasi konversi geosentrik ke geodetik
    for _ in range(30):

        sin_lat = math.sin(latitude)

        n = a / math.sqrt(
            1.0 - e2 * sin_lat * sin_lat
        )

        cos_lat = math.cos(latitude)

        if abs(cos_lat) < 1e-14:
            break

        height = (
            p / cos_lat - n
        )

        denominator = n + height

        if abs(denominator) < 1e-12:
            break

        new_latitude = math.atan2(
            z,
            p * (
                1.0
                - e2 * n / denominator
            )
        )

        if abs(new_latitude - latitude) < 1e-13:

            latitude = new_latitude
            break

        latitude = new_latitude

    return (
        math.degrees(latitude),
        math.degrees(longitude)
    )


# ============================================================
# LATITUDE/LONGITUDE TO HSD PIXEL
# ============================================================

def latlon_to_hsd_pixel(
    latitude,
    longitude,
    nav
):

    scan_x, scan_y = geodetic_to_scan(
        latitude,
        longitude,
        nav
    )

    column_coordinate = (
        nav["coff"]
        + scan_x * nav["cfac"] / SCALE
    )

    line_coordinate = (
        nav["loff"]
        - scan_y * nav["lfac"] / SCALE
    )

    column_index = int(
        round(column_coordinate - 1.0)
    )

    line_index = int(
        round(line_coordinate - 1.0)
    )

    return {

        "scan_x_rad": scan_x,

        "scan_y_rad": scan_y,

        "column_coordinate": column_coordinate,

        "line_coordinate": line_coordinate,

        "column_index": column_index,

        "line_index": line_index,

        "visible": (
            0 <= column_index < nav["columns"]
            and 0 <= line_index < nav["lines"]
        )
    }


# ============================================================
# HSD PIXEL TO LATITUDE/LONGITUDE
# ============================================================

def hsd_pixel_to_latlon(
    column_coordinate,
    line_coordinate,
    nav
):

    scan_x = (
        (column_coordinate - nav["coff"])
        * SCALE / nav["cfac"]
    )

    scan_y = (
        (nav["loff"] - line_coordinate)
        * SCALE / nav["lfac"]
    )

    return scan_to_geodetic(
        scan_x,
        scan_y,
        nav
    )


# ============================================================
# ROUND-TRIP TEST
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

    reverse_lat, reverse_lon = hsd_pixel_to_latlon(
        pixel["column_coordinate"],
        pixel["line_coordinate"],
        nav
    )

    geod = Geod(
        a=nav["req"],
        b=nav["rpol"]
    )

    _, _, distance = geod.inv(
        longitude,
        latitude,
        reverse_lon,
        reverse_lat
    )

    return {

        "latitude": reverse_lat,

        "longitude": reverse_lon,

        "latitude_error": (
            reverse_lat - latitude
        ),

        "longitude_error": (
            reverse_lon - longitude
        ),

        "distance_error_m": abs(distance)
    }


# ============================================================
# LOCAL SPATIAL RESOLUTION
# ============================================================

def calculate_local_resolution(
    latitude,
    longitude,
    nav
):

    pixel = latlon_to_hsd_pixel(
        latitude,
        longitude,
        nav
    )

    col = pixel["column_coordinate"]
    row = pixel["line_coordinate"]

    lat0, lon0 = hsd_pixel_to_latlon(
        col,
        row,
        nav
    )

    lat_x, lon_x = hsd_pixel_to_latlon(
        col + 1.0,
        row,
        nav
    )

    lat_y, lon_y = hsd_pixel_to_latlon(
        col,
        row + 1.0,
        nav
    )

    geod = Geod(
        a=nav["req"],
        b=nav["rpol"]
    )

    _, _, dx = geod.inv(
        lon0,
        lat0,
        lon_x,
        lat_x
    )

    _, _, dy = geod.inv(
        lon0,
        lat0,
        lon_y,
        lat_y
    )

    return {

        "east_west_m": abs(dx),

        "north_south_m": abs(dy)
    }


# ============================================================
# FIND TARGET SEGMENT
# ============================================================

def find_segment_for_global_line(
    keys,
    global_line,
    lines_per_segment,
    total_segments
):

    sequence = int(
        math.floor(
            (global_line - 1.0)
            / lines_per_segment
        )
    ) + 1

    sequence = max(
        1,
        min(sequence, total_segments)
    )

    for key in keys:

        if segment_sequence_from_key(key) == sequence:

            return key, sequence

    raise ValueError(
        f"Segmen nomor {sequence} "
        "tidak ditemukan pada daftar NOAA."
    )


# ============================================================
# VALIDATE SEGMENT METADATA
# ============================================================

def validate_segment_metadata(
    target_nav,
    global_line,
    global_column,
    reference_nav
):

    first_line = target_nav["first_line_number"]

    local_line = (
        global_line - first_line + 1.0
    )

    local_row = int(
        round(local_line - 1.0)
    )

    local_column = int(
        round(global_column - 1.0)
    )

    line_valid = (
        first_line <= global_line
        < first_line + target_nav["lines"]
    )

    column_valid = (
        0 <= local_column
        < target_nav["columns"]
    )

    navigation_consistent = (
        target_nav["columns"]
        == reference_nav["columns"]

        and target_nav["cfac"]
        == reference_nav["cfac"]

        and target_nav["lfac"]
        == reference_nav["lfac"]

        and abs(
            target_nav["coff"]
            - reference_nav["coff"]
        ) < 1e-5

        and abs(
            target_nav["loff"]
            - reference_nav["loff"]
        ) < 1e-5

        and abs(
            target_nav["sub_lon"]
            - reference_nav["sub_lon"]
        ) < 1e-8
    )

    return {

        "first_line": first_line,

        "local_line": local_line,

        "local_row": local_row,

        "local_column": local_column,

        "line_valid": line_valid,

        "column_valid": column_valid,

        "navigation_consistent": navigation_consistent,

        "local_valid": (
            line_valid
            and column_valid
            and navigation_consistent
        )
    }

# ============================================================
# STREAMLIT USER INTERFACE
# ============================================================

st.divider()

st.header("1. Waktu Pengamatan Himawari-9")

col1, col2 = st.columns(2)

with col1:

    observation_date = st.date_input(
        "Tanggal UTC",
        value=datetime(2026, 12, 27).date()
    )

with col2:

    observation_time = st.time_input(
        "Jam UTC",
        value=datetime.strptime(
            "16:30",
            "%H:%M"
        ).time()
    )

observation_datetime = datetime.combine(
    observation_date,
    observation_time
).replace(tzinfo=timezone.utc)

st.caption(
    "Waktu pengamatan: "
    + observation_datetime.strftime("%Y-%m-%d %H:%M UTC")
)


# ============================================================
# MAIN PROCESS
# ============================================================

if st.button(
    "🚀 JALANKAN GEOLOCATION ENGINE",
    type="primary",
    use_container_width=True
):

    temporary_files = []

    try:

        # ----------------------------------------------------
        # NOAA DATA SEARCH
        # ----------------------------------------------------

        st.header("2. Pencarian Data NOAA")

        with st.spinner(
            "Menghubungkan ke NOAA Himawari-9..."
        ):

            keys = get_noaa_segments(
                observation_datetime
            )

        st.write(
            f"Segmen B13 ditemukan: {len(keys)}/10"
        )

        if not keys:

            st.error(
                "Data Himawari-9 B13 tidak ditemukan."
            )

            st.stop()

        if len(keys) != 10:

            st.warning(
                "Jumlah segmen tidak lengkap. "
                "Hasil pemeriksaan dapat terbatas."
            )

        # ----------------------------------------------------
        # DOWNLOAD FIRST SEGMENT HEADER
        # ----------------------------------------------------

        st.header("3. Download dan Dekompresi HSD")

        first_key = keys[0]

        st.write(
            "File:",
            first_key.split("/")[-1]
        )

        with st.spinner(
            "Mengunduh data dan membaca header..."
        ):

            first_path = download_hsd(
                first_key
            )

            temporary_files.append(
                first_path
            )

            nav = read_hsd_header(
                first_path
            )

        st.success(
            "Download dan pembacaan header berhasil."
        )

        # ----------------------------------------------------
        # SATELLITE INFORMATION
        # ----------------------------------------------------

        st.header("4. Identitas Satelit")

        satellite_df = pd.DataFrame(
            [
                ["Satelit", nav["satellite"]],
                ["Processing Center", nav["processing_center"]],
                ["Area", nav["area"]],
                ["Byte Order", nav["byte_order"]],
                ["Jumlah Header Block", nav["total_blocks"]],
                ["Panjang Header", nav["total_header_length"]],
                ["Jumlah Kolom", nav["columns"]],
                ["Jumlah Baris", nav["lines"]],
                ["Bits per Pixel", nav["bits_per_pixel"]]
            ],
            columns=[
                "Parameter",
                "Nilai"
            ]
        )

        st.dataframe(
            satellite_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # PROJECTION INFORMATION
        # ----------------------------------------------------

        st.header("5. Parameter Proyeksi HSD")

        projection_df = pd.DataFrame(
            [
                ["Sub Longitude", nav["sub_lon"], "degree"],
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
                ["SD Coefficient", nav["sd_coefficient"], "meter squared"]
            ],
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
        # SEGMENT HEADER
        # ----------------------------------------------------

        st.header("6. Segment Information Block #7")

        segment_df = pd.DataFrame(
            [
                ["Total Segmen", nav["total_segments"]],
                ["Nomor Segmen Header", nav["segment_sequence"]],
                ["First Line Number", nav["first_line_number"]],
                ["Jumlah Baris File", nav["lines"]],
                ["Jumlah Kolom", nav["columns"]],
                ["Panjang Block #7", nav["segment_length"]]
            ],
            columns=[
                "Parameter",
                "Nilai"
            ]
        )

        st.dataframe(
            segment_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # BASIC VALIDATION
        # ----------------------------------------------------

        if nav["area"].strip() != "FLDK":

            raise ValueError(
                "Area bukan FLDK: "
                + nav["area"]
            )

        if nav["total_segments"] <= 0:

            raise ValueError(
                "Metadata total segmen tidak valid."
            )

        # ----------------------------------------------------
        # MURIA GEOLOCATION
        # ----------------------------------------------------

        st.header("7. Geolocation Gunung Muria")

        st.write(
            f"Latitude: {MURIA_LAT}"
        )

        st.write(
            f"Longitude: {MURIA_LON}"
        )

        with st.spinner(
            "Menghitung posisi piksel Muria..."
        ):

            pixel = latlon_to_hsd_pixel(
                MURIA_LAT,
                MURIA_LON,
                nav
            )

        pixel_df = pd.DataFrame(
            [
                ["Scan X", pixel["scan_x_rad"], "radian"],
                ["Scan Y", pixel["scan_y_rad"], "radian"],
                ["Kolom HSD", pixel["column_coordinate"], "pixel"],
                ["Baris HSD", pixel["line_coordinate"], "line"],
                ["Indeks Kolom", pixel["column_index"], "0-based"],
                ["Indeks Baris", pixel["line_index"], "0-based"],
                ["Masuk Grid File", pixel["visible"], ""]
            ],
            columns=[
                "Parameter",
                "Nilai",
                "Satuan"
            ]
        )

        st.dataframe(
            pixel_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # FIND TARGET SEGMENT
        # ----------------------------------------------------

        st.header("8. Pemeriksaan Segmen Muria")

        target_key, target_sequence = (
            find_segment_for_global_line(
                keys,
                pixel["line_coordinate"],
                nav["lines"],
                nav["total_segments"]
            )
        )

        st.write(
            "File segmen target:",
            target_key.split("/")[-1]
        )

        if target_key == first_key:

            target_nav = nav

        else:

            with st.spinner(
                "Mengunduh header segmen target..."
            ):

                target_path = download_hsd(
                    target_key
                )

                temporary_files.append(
                    target_path
                )

                target_nav = read_hsd_header(
                    target_path
                )

        segment_check = validate_segment_metadata(
            target_nav,
            pixel["line_coordinate"],
            pixel["column_coordinate"],
            nav
        )

        segment_df = pd.DataFrame(
            [
                ["Nomor Segmen Target", target_sequence],
                ["Nomor Segmen Block #7", target_nav["segment_sequence"]],
                ["First Line Segmen", segment_check["first_line"]],
                ["Baris Global Muria", pixel["line_coordinate"]],
                ["Baris Lokal Muria", segment_check["local_line"]],
                ["Indeks Baris Lokal", segment_check["local_row"]],
                ["Indeks Kolom Lokal", segment_check["local_column"]],
                ["Baris Masuk Rentang", segment_check["line_valid"]],
                ["Kolom Masuk Rentang", segment_check["column_valid"]],
                ["Navigasi Konsisten", segment_check["navigation_consistent"]],
                ["Indeks Lokal Valid", segment_check["local_valid"]]
            ],
            columns=[
                "Parameter",
                "Nilai"
            ]
        )

        st.dataframe(
            segment_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # ROUND TRIP
        # ----------------------------------------------------

        st.header("9. Reverse Projection / Round-trip")

        roundtrip = calculate_roundtrip_error(
            MURIA_LAT,
            MURIA_LON,
            nav
        )

        roundtrip_df = pd.DataFrame(
            [
                ["Latitude Hasil Balik", roundtrip["latitude"]],
                ["Longitude Hasil Balik", roundtrip["longitude"]],
                ["Selisih Latitude", roundtrip["latitude_error"]],
                ["Selisih Longitude", roundtrip["longitude_error"]],
                ["Round-trip Error", roundtrip["distance_error_m"]]
            ],
            columns=[
                "Parameter",
                "Nilai"
            ]
        )

        st.dataframe(
            roundtrip_df,
            use_container_width=True,
            hide_index=True
        )

        st.info(
            "Round-trip hanya menguji konsistensi matematis. "
            "Nilai kecil bukan bukti akurasi geografis absolut."
        )

        # ----------------------------------------------------
        # SPATIAL RESOLUTION
        # ----------------------------------------------------

        st.header("10. Resolusi Spasial Lokal")

        resolution = calculate_local_resolution(
            MURIA_LAT,
            MURIA_LON,
            nav
        )

        resolution_df = pd.DataFrame(
            [
                ["Timur-Barat", resolution["east_west_m"]],
                ["Utara-Selatan", resolution["north_south_m"]]
            ],
            columns=[
                "Arah",
                "Meter per Piksel"
            ]
        )

        st.dataframe(
            resolution_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # CHECKLIST
        # ----------------------------------------------------

        st.header("11. Pemeriksaan Parameter")

        checks = {

            "Satelit Himawari-9":
                nav["satellite"].strip().lower() == "himawari-9",

            "Area FLDK":
                nav["area"].strip() == "FLDK",

            "Block #7 tersedia":
                7 in nav["blocks"],

            "Projection block 127 byte":
                nav["projection_length"] == 127,

            "Segment block 47 byte":
                nav["segment_length"] == 47,

            "Longitude sekitar 140.7":
                abs(nav["sub_lon"] - 140.7) < 0.01,

            "CFAC valid":
                nav["cfac"] != 0,

            "LFAC valid":
                nav["lfac"] != 0,

            "Radius satelit valid":
                nav["rs"] > nav["req"] > nav["rpol"],

            "Segmen sesuai metadata":
                target_nav["segment_sequence"] == target_sequence,

            "Koordinat lokal valid":
                segment_check["local_valid"],

            "Round-trip dapat dihitung":
                math.isfinite(roundtrip["distance_error_m"])
        }

        passed = sum(
            bool(value)
            for value in checks.values()
        )

        checks_df = pd.DataFrame(
            [
                {
                    "Pemeriksaan": name,
                    "Status": (
                        "OK"
                        if value
                        else "PERLU PEMERIKSAAN"
                    )
                }
                for name, value in checks.items()
            ]
        )

        st.dataframe(
            checks_df,
            use_container_width=True,
            hide_index=True
        )

        st.metric(
            "Pemeriksaan Berhasil",
            f"{passed}/{len(checks)}"
        )

        # ----------------------------------------------------
        # DIAGNOSTIC EXPORT
        # ----------------------------------------------------

        st.header("12. Ekspor Laporan Diagnostik")

        diagnostic_rows = [

            ("Versi Aplikasi", "V4.6.3", ""),

            (
                "Waktu Pengamatan UTC",
                observation_datetime.strftime(
                    "%Y-%m-%d %H:%M UTC"
                ),
                ""
            ),

            ("Latitude Muria", MURIA_LAT, "degree"),
            ("Longitude Muria", MURIA_LON, "degree"),

            ("Satelit", nav["satellite"], ""),
            ("Processing Center", nav["processing_center"], ""),
            ("Area", nav["area"], ""),
            ("Byte Order", nav["byte_order"], ""),

            ("Total Header Block", nav["total_blocks"], ""),
            ("Total Header Length", nav["total_header_length"], "byte"),

            ("Sub Longitude", nav["sub_lon"], "degree"),

            ("CFAC", nav["cfac"], ""),
            ("LFAC", nav["lfac"], ""),

            ("COFF", nav["coff"], "pixel"),
            ("LOFF", nav["loff"], "pixel"),

            ("Rs", nav["rs"], "meter"),
            ("Req", nav["req"], "meter"),
            ("Rpol", nav["rpol"], "meter"),

            ("Eccentricity Squared", nav["eccentricity_squared"], ""),
            ("Polar Ratio Squared", nav["polar_ratio_squared"], ""),
            ("Equatorial Ratio Squared", nav["equatorial_ratio_squared"], ""),

            ("Total Segmen", nav["total_segments"], ""),
            ("Nomor Segmen Header", nav["segment_sequence"], ""),
            ("First Line Header", nav["first_line_number"], "line"),

            ("Jumlah Baris File", nav["lines"], "line"),
            ("Jumlah Kolom", nav["columns"], "pixel"),

            ("Nomor Segmen Target", target_sequence, ""),
            ("Nama File Segmen Target", target_key.split("/")[-1], ""),

            ("First Line Segmen Target", segment_check["first_line"], "line"),

            ("Baris Global Muria", pixel["line_coordinate"], "line"),
            ("Kolom Global Muria", pixel["column_coordinate"], "pixel"),

            ("Baris Lokal Muria", segment_check["local_line"], "line"),
            ("Indeks Baris Lokal", segment_check["local_row"], "pixel"),
            ("Indeks Kolom Lokal", segment_check["local_column"], "pixel"),

            ("Scan X", pixel["scan_x_rad"], "radian"),
            ("Scan Y", pixel["scan_y_rad"], "radian"),

            ("Reverse Latitude", roundtrip["latitude"], "degree"),
            ("Reverse Longitude", roundtrip["longitude"], "degree"),

            ("Round-trip Error", roundtrip["distance_error_m"], "meter"),

            ("Resolusi Timur-Barat", resolution["east_west_m"], "meter/pixel"),
            ("Resolusi Utara-Selatan", resolution["north_south_m"], "meter/pixel"),

            ("Jumlah Pemeriksaan Lolos", f"{passed}/{len(checks)}", "")
        ]

        diagnostic_df = pd.DataFrame(
            diagnostic_rows,
            columns=[
                "Parameter",
                "Nilai",
                "Satuan"
            ]
        )

        # ----------------------------------------------------
        # TXT
        # ----------------------------------------------------

        txt_lines = [

            "MURIA TWILIGHT WATCH V4.6.3",

            "LAPORAN DIAGNOSTIK GEOLOCATION",

            "=" * 60,

            "",

            "Catatan:",
            "Round-trip matematis bukan bukti akurasi absolut.",
            "Belum dilakukan validasi landmark atau coastline.",
            "Belum dilakukan perbandingan Satpy.",
            "Raster DN belum didekodekan.",

            ""
        ]

        for parameter, value, unit in diagnostic_rows:

            txt_lines.append(
                f"{parameter}: {value} {unit}".rstrip()
            )

        txt_report = "\n".join(
            txt_lines
        )

        # ----------------------------------------------------
        # CSV
        # ----------------------------------------------------

        csv_report = diagnostic_df.to_csv(
            index=False
        ).encode("utf-8-sig")

        # ----------------------------------------------------
        # DOWNLOAD BUTTONS
        # ----------------------------------------------------

        col_txt, col_csv = st.columns(2)

        with col_txt:

            st.download_button(
                label="⬇️ DOWNLOAD LAPORAN TXT",

                data=txt_report.encode("utf-8"),

                file_name=(
                    f"muria_v463_"
                    f"{observation_date:%Y%m%d}_"
                    f"{observation_time:%H%M}.txt"
                ),

                mime="text/plain",

                use_container_width=True
            )

        with col_csv:

            st.download_button(
                label="⬇️ DOWNLOAD DATA CSV",

                data=csv_report,

                file_name=(
                    f"muria_v463_"
                    f"{observation_date:%Y%m%d}_"
                    f"{observation_time:%H%M}.csv"
                ),

                mime="text/csv",

                use_container_width=True
            )

        st.subheader("Pratinjau Laporan")

        st.dataframe(
            diagnostic_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # FINAL STATUS
        # ----------------------------------------------------

        st.header("13. Status Validasi")

        if passed == len(checks):

            st.success(
                "Semua pemeriksaan parameter berhasil. "
                "Akurasi absolut belum tervalidasi."
            )

        else:

            st.warning(
                "Sebagian pemeriksaan belum berhasil. "
                "Perlu pemeriksaan lanjutan."
            )

        st.warning(
            """
            BATASAN ILMIAH V4.6.3

            1. Perhitungan menggunakan parameter geometri HSD.
            2. Round-trip tidak membuktikan akurasi absolut.
            3. Penentuan nomor segmen menggunakan asumsi
               jumlah baris per segmen.
            4. Metadata Block #7 segmen target diperiksa,
               tetapi pemetaan semua segmen belum diverifikasi.
            5. Raster DN belum didekodekan.
            6. Belum ada perbandingan hasil Satpy.
            7. Belum ada validasi landmark dan coastline.
            """
        )

    except Exception as error:

        st.error(
            f"PROSES GAGAL: {error}"
        )

        st.exception(error)

    finally:

        # Membersihkan file sementara
        for temporary_path in temporary_files:

            if (
                temporary_path
                and os.path.exists(temporary_path)
            ):

                try:

                    os.remove(
                        temporary_path
                    )

                except OSError:

                    pass


# ============================================================
# FOOTER
# ============================================================

st.divider()

st.caption(
    "MURIA TWILIGHT WATCH V4.6.3 "
    "| Himawari-9 B13 "
    "| HSD Geolocation Diagnostics"
)
