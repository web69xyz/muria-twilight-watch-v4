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
# MURIA TWILIGHT WATCH V4.6.1
# Direct HSD geostationary navigation
# ============================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.6.1",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.6.1 - HSD GEOLOCATION ENGINE")
st.write(
    "Navigasi Himawari-9 dihitung langsung "
    "dari parameter geometri HSD."
)
st.info(
    "Round-trip matematis bukan bukti akurasi geografis absolut."
)

NOAA_URL = "https://noaa-himawari9.s3.amazonaws.com/"
MURIA_LAT = -6.6689
MURIA_LON = 110.90442
SCALE = 65536.0


# ============================================================
# BASIC FUNCTIONS
# ============================================================

def read_exact(f, n):
    data = f.read(n)

    if len(data) != n:
        raise ValueError(
            f"Header tidak lengkap: perlu {n} byte, "
            f"diterima {len(data)}."
        )

    return data


def unpack(endian, fmt, data):
    return struct.unpack(endian + fmt, data)[0]


# ============================================================
# READ HSD HEADER
# ============================================================

def read_hsd_header(path):

    blocks = {}

    with open(path, "rb") as f:

        p = read_exact(f, 3)

        if p[0] != 1:
            raise ValueError(
                "File tidak dimulai dengan HSD Block #1."
            )

        length = struct.unpack("<H", p[1:3])[0]

        if length < 230:
            raise ValueError(
                f"Panjang Block #1 tidak valid: {length}."
            )

        b1 = p + read_exact(f, length - 3)

        if b1[5] == 0:
            endian = "<"
            endian_name = "Little Endian"

        elif b1[5] == 1:
            endian = ">"
            endian_name = "Big Endian"

        else:
            raise ValueError("Byte order tidak dikenal.")

        total_blocks = unpack(endian, "H", b1[3:5])

        if not 7 <= total_blocks <= 20:
            raise ValueError(
                f"Jumlah header block tidak wajar: {total_blocks}."
            )

        blocks[1] = b1

        for expected in range(2, total_blocks + 1):

            p = read_exact(f, 3)

            number = p[0]
            size = unpack(endian, "H", p[1:3])

            if number != expected or size < 3:
                raise ValueError(
                    f"Urutan/panjang header block "
                    f"#{expected} tidak valid."
                )

            blocks[number] = p + read_exact(f, size - 3)

    b1 = blocks[1]
    b2 = blocks[2]
    b3 = blocks[3]
    b7 = blocks[7]

    if len(b3) < 83 or len(b7) < 7:
        raise ValueError(
            "Block #3 atau #7 terlalu pendek."
        )

    nav = {

        "satellite":
            b1[6:22].decode(
                "ascii", "replace"
            ).strip(" \x00"),

        "processing_center":
            b1[22:38].decode(
                "ascii", "replace"
            ).strip(" \x00"),

        "area":
            b1[38:42].decode(
                "ascii", "replace"
            ).strip(" \x00"),

        "byte_order": endian_name,
        "endian": endian,

        "total_blocks": total_blocks,

        "total_header_length":
            unpack(endian, "I", b1[226:230]),

        "bits_per_pixel":
            unpack(endian, "H", b2[3:5]),

        "columns":
            unpack(endian, "H", b2[5:7]),

        "lines":
            unpack(endian, "H", b2[7:9]),

        "compression_flag": b2[9],

        "projection_length":
            unpack(endian, "H", b3[1:3]),

        "sub_lon":
            unpack(endian, "d", b3[3:11]),

        "cfac":
            unpack(endian, "i", b3[11:15]),

        "lfac":
            unpack(endian, "i", b3[15:19]),

        "coff":
            unpack(endian, "f", b3[19:23]),

        "loff":
            unpack(endian, "f", b3[23:27]),

        "rs":
            unpack(endian, "d", b3[27:35]),

        "req":
            unpack(endian, "d", b3[35:43]),

        "rpol":
            unpack(endian, "d", b3[43:51]),

        "eccentricity_squared":
            unpack(endian, "d", b3[51:59]),

        "polar_ratio_squared":
            unpack(endian, "d", b3[59:67]),

        "equatorial_ratio_squared":
            unpack(endian, "d", b3[67:75]),

        "sd_coefficient":
            unpack(endian, "d", b3[75:83]),

        "segment_length":
            unpack(endian, "H", b7[1:3]),

        "total_segments": b7[3],

        "segment_sequence": b7[4],

        "first_line_number":
            unpack(endian, "H", b7[5:7]),

        "blocks": blocks
    }

    if nav["columns"] <= 0 or nav["lines"] <= 0:
        raise ValueError("Dimensi citra tidak valid.")

    if nav["cfac"] == 0 or nav["lfac"] == 0:
        raise ValueError("CFAC/LFAC bernilai nol.")

    if not (
        nav["rs"] > nav["req"] > nav["rpol"] > 0
    ):
        raise ValueError("Parameter radius HSD tidak valid.")

    return nav


# ============================================================
# NOAA DATA SEARCH
# ============================================================

def get_noaa_segments(date_utc, time_utc):

    prefix = (
        f"AHI-L1b-FLDK/"
        f"{date_utc.year:04d}/"
        f"{date_utc.month:02d}/"
        f"{date_utc.day:02d}/"
        f"{time_utc.strftime('%H%M')}/"
    )

    r = requests.get(
        NOAA_URL,
        params={
            "list-type": "2",
            "prefix": prefix
        },
        timeout=60
    )

    r.raise_for_status()

    root = ElementTree.fromstring(r.content)

    ns = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    keys = []

    for item in root.findall(".//s3:Contents", ns):

        key = item.findtext(
            "s3:Key",
            namespaces=ns
        )

        if (
            key
            and "_B13_FLDK_R20_S" in key
            and key.endswith(".DAT.bz2")
        ):
            keys.append(key)

    return sorted(keys)


# ============================================================
# DOWNLOAD AND DECOMPRESS
# ============================================================

def download_hsd(key):

    r = requests.get(
        NOAA_URL + key,
        timeout=180
    )

    r.raise_for_status()

    raw = bz2.decompress(r.content)

    f = tempfile.NamedTemporaryFile(
        suffix=".DAT",
        delete=False
    )

    try:
        f.write(raw)
        f.flush()

    finally:
        f.close()

    return f.name


def segment_sequence_from_key(key):

    m = re.search(
        r"_S(\d{2})(\d{2})\.DAT\.bz2$",
        key
    )

    return int(m.group(1)) if m else None


# ============================================================
# GEOSTATIONARY NAVIGATION
# ============================================================

def geodetic_to_scan(lat_deg, lon_deg, nav):

    a = nav["req"]
    b = nav["rpol"]
    rs = nav["rs"]

    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)

    lon0 = math.radians(nav["sub_lon"])

    e2 = 1.0 - (b * b) / (a * a)

    sl = math.sin(lat)
    cl = math.cos(lat)

    n = a / math.sqrt(
        1.0 - e2 * sl * sl
    )

    r = n * cl

    dlon = lon - lon0

    px = r * math.cos(dlon)
    py = r * math.sin(dlon)
    pz = n * (1.0 - e2) * sl

    vx = rs - px
    vy = -py
    vz = -pz

    visibility = (
        vx * px / (a * a)
        + vy * py / (a * a)
        + vz * pz / (b * b)
    )

    if visibility <= 0:
        raise ValueError(
            "Koordinat berada di sisi Bumi "
            "yang tidak terlihat satelit."
        )

    sx = math.atan2(-vy, vx)

    sy = math.atan2(
        -vz,
        math.hypot(vx, vy)
    )

    return sx, sy


# ============================================================
# REVERSE GEOSTATIONARY NAVIGATION
# ============================================================

def scan_to_geodetic(scan_x, scan_y, nav):

    a = nav["req"]
    b = nav["rpol"]
    rs = nav["rs"]

    cx = math.cos(scan_x)
    sx = math.sin(scan_x)

    cy = math.cos(scan_y)
    sy = math.sin(scan_y)

    dx = -cx * cy
    dy = sx * cy
    dz = sy

    aa = (
        (dx * dx + dy * dy) / (a * a)
        + dz * dz / (b * b)
    )

    bb = 2.0 * rs * dx / (a * a)

    cc = rs * rs / (a * a) - 1.0

    disc = bb * bb - 4.0 * aa * cc

    if disc < 0:
        raise ValueError(
            "Scan ray tidak memotong ellipsoid Bumi."
        )

    t = (
        -bb - math.sqrt(disc)
    ) / (2.0 * aa)

    if t <= 0:
        raise ValueError(
            "Perpotongan ellipsoid tidak valid."
        )

    x = rs + t * dx
    y = t * dy
    z = t * dz

    lon0 = math.radians(nav["sub_lon"])

    ex = (
        x * math.cos(lon0)
        - y * math.sin(lon0)
    )

    ey = (
        x * math.sin(lon0)
        + y * math.cos(lon0)
    )

    e2 = 1.0 - (b * b) / (a * a)

    p = math.hypot(ex, ey)

    lon = math.atan2(ey, ex)

    lat = math.atan2(
        z,
        p * (1.0 - e2)
    )

    for _ in range(30):

        sl = math.sin(lat)

        n = a / math.sqrt(
            1.0 - e2 * sl * sl
        )

        h = p / max(
            math.cos(lat),
            1e-15
        ) - n

        new_lat = math.atan2(
            z,
            p * (1.0 - e2 * n / (n + h))
        )

        if abs(new_lat - lat) < 1e-13:
            lat = new_lat
            break

        lat = new_lat

    return (
        math.degrees(lat),
        math.degrees(lon)
    )


# ============================================================
# LATITUDE LONGITUDE TO HSD PIXEL
# ============================================================

def latlon_to_hsd_pixel(latitude, longitude, nav):

    scan_x, scan_y = geodetic_to_scan(
        latitude,
        longitude,
        nav
    )

    col = (
        nav["coff"]
        + scan_x * nav["cfac"] / SCALE
    )

    line = (
        nav["loff"]
        - scan_y * nav["lfac"] / SCALE
    )

    col_idx = int(round(col - 1.0))
    line_idx = int(round(line - 1.0))

    return {

        "scan_x_rad": scan_x,
        "scan_y_rad": scan_y,

        "column_coordinate": col,
        "line_coordinate": line,

        "column_index": col_idx,
        "line_index": line_idx,

        "visible": (
            0 <= col_idx < nav["columns"]
            and 0 <= line_idx < nav["lines"]
        ),

        "x_m": scan_x * (
            nav["rs"] - nav["req"]
        ),

        "y_m": scan_y * (
            nav["rs"] - nav["req"]
        )
    }


# ============================================================
# HSD PIXEL TO LATITUDE LONGITUDE
# ============================================================

def hsd_pixel_to_latlon(
    column_coordinate,
    line_coordinate,
    nav
):

    sx = (
        column_coordinate - nav["coff"]
    ) * SCALE / nav["cfac"]

    sy = (
        nav["loff"] - line_coordinate
    ) * SCALE / nav["lfac"]

    return scan_to_geodetic(
        sx,
        sy,
        nav
    )


# ============================================================
# ROUND TRIP VALIDATION
# ============================================================

def calculate_roundtrip_error(lat, lon, nav):

    p = latlon_to_hsd_pixel(
        lat,
        lon,
        nav
    )

    lat2, lon2 = hsd_pixel_to_latlon(
        p["column_coordinate"],
        p["line_coordinate"],
        nav
    )

    geod = Geod(
        a=nav["req"],
        b=nav["rpol"]
    )

    _, _, dist = geod.inv(
        lon,
        lat,
        lon2,
        lat2
    )

    return {

        "latitude": lat2,
        "longitude": lon2,

        "latitude_error": lat2 - lat,
        "longitude_error": lon2 - lon,

        "distance_error_m": abs(dist)
    }


# ============================================================
# LOCAL SPATIAL RESOLUTION
# ============================================================

def calculate_local_resolution(lat, lon, nav):

    p = latlon_to_hsd_pixel(
        lat,
        lon,
        nav
    )

    c = p["column_coordinate"]
    r = p["line_coordinate"]

    lat0, lon0 = hsd_pixel_to_latlon(
        c,
        r,
        nav
    )

    latx, lonx = hsd_pixel_to_latlon(
        c + 1.0,
        r,
        nav
    )

    laty, lony = hsd_pixel_to_latlon(
        c,
        r + 1.0,
        nav
    )

    geod = Geod(
        a=nav["req"],
        b=nav["rpol"]
    )

    _, _, dx = geod.inv(
        lon0,
        lat0,
        lonx,
        latx
    )

    _, _, dy = geod.inv(
        lon0,
        lat0,
        lony,
        laty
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

    seq = int(
        math.floor(
            (global_line - 1.0) / lines_per_segment
        )
    ) + 1

    seq = max(
        1,
        min(seq, total_segments)
    )

    for key in keys:

        if segment_sequence_from_key(key) == seq:
            return key, seq

    raise ValueError(
        f"Segmen #{seq} tidak ditemukan pada daftar NOAA."
    )


# ============================================================
# USER INPUT
# ============================================================

st.header("1. Waktu Pengamatan")

c1, c2 = st.columns(2)

with c1:

    obs_date = st.date_input(
        "Tanggal UTC",
        value=datetime(2026, 12, 27).date()
    )

with c2:

    obs_time = st.time_input(
        "Waktu UTC",
        value=datetime.strptime(
            "16:30",
            "%H:%M"
        ).time()
    )

obs_dt = datetime.combine(
    obs_date,
    obs_time
).replace(tzinfo=timezone.utc)

st.write(
    "Waktu pengamatan:",
    obs_dt.strftime("%Y-%m-%d %H:%M UTC")
)


# ============================================================
# MAIN ENGINE
# ============================================================

if st.button(
    "JALANKAN GEOLOCATION ENGINE",
    type="primary",
    use_container_width=True
):

    temp_paths = []

    try:

        # ----------------------------------------------------
        # NOAA CONNECTION
        # ----------------------------------------------------

        st.header("2. Koneksi NOAA")

        with st.spinner(
            "Mencari data Himawari-9 B13..."
        ):

            keys = get_noaa_segments(
                obs_date,
                obs_time
            )

        st.write(
            f"Segmen ditemukan: {len(keys)}/10"
        )

        if not keys:

            st.error(
                "Data NOAA tidak ditemukan."
            )

            st.stop()

        if len(keys) != 10:

            st.warning(
                "Jumlah segmen tidak lengkap; "
                "hasil perlu dianggap sementara."
            )

        # ----------------------------------------------------
        # DOWNLOAD HSD
        # ----------------------------------------------------

        st.header("3. Download HSD")

        first_key = keys[0]

        st.write(
            "File header navigasi:",
            first_key.split("/")[-1]
        )

        with st.spinner(
            "Download dan dekompresi..."
        ):

            first_path = download_hsd(
                first_key
            )

            temp_paths.append(first_path)

        st.success(
            "Download dan dekompresi berhasil."
        )

        # ----------------------------------------------------
        # READ HEADER
        # ----------------------------------------------------

        st.header("4. Pembacaan HSD")

        nav = read_hsd_header(
            first_path
        )

        st.success(
            f"Block #1 sampai #{nav['total_blocks']} "
            "berhasil dibaca."
        )

        # ----------------------------------------------------
        # SATELLITE INFORMATION
        # ----------------------------------------------------

        st.header("5. Identitas Satelit")

        st.dataframe(

            pd.DataFrame([

                ["Satelit", nav["satellite"]],

                [
                    "Processing Center",
                    nav["processing_center"]
                ],

                ["Area", nav["area"]],

                ["Byte Order", nav["byte_order"]],

                [
                    "Jumlah Header Block",
                    nav["total_blocks"]
                ],

                [
                    "Total Header Length",
                    nav["total_header_length"]
                ]

            ], columns=["Parameter", "Nilai"]),

            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # PROJECTION PARAMETERS
        # ----------------------------------------------------

        st.header("6. Geometri Proyeksi")

        st.dataframe(

            pd.DataFrame([

                [
                    "Sub Satellite Longitude",
                    nav["sub_lon"],
                    "degree"
                ],

                ["CFAC", nav["cfac"], "integer"],

                ["LFAC", nav["lfac"], "integer"],

                ["COFF", nav["coff"], "pixel"],

                ["LOFF", nav["loff"], "pixel"],

                ["Rs", nav["rs"], "meter"],

                ["Req", nav["req"], "meter"],

                ["Rpol", nav["rpol"], "meter"],

                [
                    "Eccentricity Squared",
                    nav["eccentricity_squared"],
                    "ratio"
                ],

                [
                    "Polar Ratio Squared",
                    nav["polar_ratio_squared"],
                    "ratio"
                ],

                [
                    "Equatorial Ratio Squared",
                    nav["equatorial_ratio_squared"],
                    "ratio"
                ],

                [
                    "Sd Coefficient",
                    nav["sd_coefficient"],
                    "meter squared"
                ]

            ], columns=[
                "Parameter",
                "Nilai",
                "Satuan"
            ]),

            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # SEGMENT INFORMATION
        # ----------------------------------------------------

        st.header(
            "7. Segment Information Block #7"
        )

        st.dataframe(

            pd.DataFrame([

                [
                    "Total Segmen",
                    nav["total_segments"]
                ],

                [
                    "Nomor Segmen header",
                    nav["segment_sequence"]
                ],

                [
                    "Baris pertama segmen",
                    nav["first_line_number"]
                ],

                [
                    "Jumlah baris file",
                    nav["lines"]
                ],

                [
                    "Jumlah kolom file",
                    nav["columns"]
                ],

                [
                    "Panjang Block #7",
                    nav["segment_length"]
                ]

            ], columns=[
                "Parameter",
                "Nilai"
            ]),

            use_container_width=True,
            hide_index=True
        )

        if nav["area"].strip() != "FLDK":

            raise ValueError(
                f"Area HSD bukan FLDK: {nav['area']}"
            )

        if nav["total_segments"] <= 0:

            raise ValueError(
                "Metadata total segmen tidak valid."
            )

        # ----------------------------------------------------
        # MURIA GEOLOCATION
        # ----------------------------------------------------

        st.header(
            "8. Geolocation Gunung Muria"
        )

        st.write(
            "Latitude referensi:",
            MURIA_LAT
        )

        st.write(
            "Longitude referensi:",
            MURIA_LON
        )

        with st.spinner(
            "Menghitung koordinat dari geometri HSD..."
        ):

            pixel = latlon_to_hsd_pixel(
                MURIA_LAT,
                MURIA_LON,
                nav
            )

        st.success(
            "Perhitungan geostasioner selesai; "
            "Transformer CRS tidak digunakan."
        )

        st.dataframe(

            pd.DataFrame([

                [
                    "Koordinat kolom HSD",
                    pixel["column_coordinate"]
                ],

                [
                    "Koordinat baris global HSD",
                    pixel["line_coordinate"]
                ],

                [
                    "Indeks kolom 0-based",
                    pixel["column_index"]
                ],

                [
                    "Indeks baris 0-based dalam grid segmen",
                    pixel["line_index"]
                ],

                [
                    "Sudut scan X (rad)",
                    pixel["scan_x_rad"]
                ],

                [
                    "Sudut scan Y (rad)",
                    pixel["scan_y_rad"]
                ],

                [
                    "Koordinat X pendekatan (meter)",
                    pixel["x_m"]
                ],

                [
                    "Koordinat Y pendekatan (meter)",
                    pixel["y_m"]
                ],

                [
                    "Dalam batas grid segmen yang dibaca",
                    pixel["visible"]
                ]

            ], columns=[
                "Parameter",
                "Nilai"
            ]),

            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # TARGET SEGMENT VALIDATION
        # ----------------------------------------------------

        st.header(
            "9. Pemeriksaan Segmen Lokasi Muria"
        )

        target_key, target_seq = find_segment_for_global_line(

            keys,

            pixel["line_coordinate"],

            nav["lines"],

            nav["total_segments"]
        )

        st.write(
            "File segmen target:",
            target_key.split("/")[-1]
        )

        with st.spinner(
            "Mengunduh dan memeriksa header segmen target..."
        ):

            if target_key == first_key:

                target_nav = nav

            else:

                target_path = download_hsd(
                    target_key
                )

                temp_paths.append(
                    target_path
                )

                target_nav = read_hsd_header(
                    target_path
                )

        local_line = (
            pixel["line_coordinate"]
            - target_nav["first_line_number"]
            + 1.0
        )

        in_target = (

            target_nav["first_line_number"]
            <= pixel["line_coordinate"]

            < target_nav["first_line_number"]
            + target_nav["lines"]
        )

        same_nav = (

            target_nav["columns"] == nav["columns"]

            and target_nav["cfac"] == nav["cfac"]

            and target_nav["lfac"] == nav["lfac"]

            and abs(
                target_nav["coff"] - nav["coff"]
            ) < 1e-5

            and abs(
                target_nav["loff"] - nav["loff"]
            ) < 1e-5

            and abs(
                target_nav["sub_lon"] - nav["sub_lon"]
            ) < 1e-8
        )

        local_row = int(
            round(local_line - 1.0)
        )

        local_col = pixel["column_index"]

        local_valid = (

            in_target

            and same_nav

            and 0 <= local_row < target_nav["lines"]

            and 0 <= local_col < target_nav["columns"]
        )

        st.dataframe(

            pd.DataFrame([

                [
                    "Nomor segmen target",
                    target_seq
                ],

                [
                    "First line segmen target",
                    target_nav["first_line_number"]
                ],

                [
                    "Baris global Muria",
                    pixel["line_coordinate"]
                ],

                [
                    "Baris lokal Muria",
                    local_line
                ],

                [
                    "Indeks baris lokal 0-based",
                    local_row
                ],

                [
                    "Indeks kolom lokal 0-based",
                    local_col
                ],

                [
                    "Muria masuk rentang segmen",
                    in_target
                ],

                [
                    "Parameter navigasi konsisten",
                    same_nav
                ],

                [
                    "Indeks lokal dalam dimensi file",
                    local_valid
                ]

            ], columns=[
                "Parameter",
                "Nilai"
            ]),

            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # ROUND TRIP
        # ----------------------------------------------------

        st.header(
            "10. Reverse Projection / Round-trip"
        )

        rt = calculate_roundtrip_error(
            MURIA_LAT,
            MURIA_LON,
            nav
        )

        st.dataframe(

            pd.DataFrame([

                [
                    "Latitude hasil balik",
                    rt["latitude"]
                ],

                [
                    "Longitude hasil balik",
                    rt["longitude"]
                ],

                [
                    "Selisih latitude",
                    rt["latitude_error"]
                ],

                [
                    "Selisih longitude",
                    rt["longitude_error"]
                ],

                [
                    "Kesalahan round-trip (meter)",
                    rt["distance_error_m"]
                ]

            ], columns=[
                "Parameter",
                "Nilai"
            ]),

            use_container_width=True,
            hide_index=True
        )

        st.info(
            "Round-trip hanya menguji konsistensi matematis, "
            "bukan akurasi absolut."
        )

        # ----------------------------------------------------
        # LOCAL RESOLUTION
        # ----------------------------------------------------

        st.header(
            "11. Resolusi Spasial Lokal"
        )

        res = calculate_local_resolution(
            MURIA_LAT,
            MURIA_LON,
            nav
        )

        st.dataframe(

            pd.DataFrame([

                [
                    "Timur-Barat",
                    res["east_west_m"]
                ],

                [
                    "Utara-Selatan",
                    res["north_south_m"]
                ]

            ], columns=[
                "Arah",
                "Resolusi Meter per Piksel"
            ]),

            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # PARAMETER CHECK
        # ----------------------------------------------------

        st.header(
            "12. Pemeriksaan Parameter"
        )

        checks = {

            "Identitas Himawari-9":
                nav["satellite"].strip().lower()
                == "himawari-9",

            "Area Full Disk":
                nav["area"].strip() == "FLDK",

            "Header memuat Block #7":
                7 in nav["blocks"],

            "Projection block 127 byte":
                nav["projection_length"] == 127,

            "Segment block 47 byte":
                nav["segment_length"] == 47,

            "Longitude satelit sekitar 140.7":
                abs(nav["sub_lon"] - 140.7) < 0.01,

            "CFAC valid":
                nav["cfac"] != 0,

            "LFAC valid":
                nav["lfac"] != 0,

            "Rs > Req > Rpol":
                nav["rs"] > nav["req"] > nav["rpol"],

            "Koordinat Muria masuk grid file segmen target":
                local_valid
        }

        st.dataframe(

            pd.DataFrame([

                {
                    "Pemeriksaan": k,

                    "Status": (
                        "OK"
                        if v
                        else "PERLU PEMERIKSAAN"
                    )
                }

                for k, v in checks.items()

            ]),

            use_container_width=True,
            hide_index=True
        )

        passed = sum(
            bool(v)
            for v in checks.values()
        )

        st.metric(
            "Pemeriksaan berhasil",
            f"{passed}/{len(checks)}"
        )

        # ----------------------------------------------------
        # VALIDATION STATUS
        # ----------------------------------------------------

        st.header(
            "13. Status Validasi"
        )

        if passed == len(checks):

            st.success(
                "Pemeriksaan parameter dan indeks segmen lolos. "
                "Akurasi absolut belum tervalidasi."
            )

        else:

            st.warning(
                "Masih ada parameter yang perlu diperiksa; "
                "jangan menganggap posisi piksel tervalidasi."
            )

        st.warning("""
BATASAN V4.6.1

1. Menggunakan persamaan geostasioner langsung dengan parameter HSD.
2. Round-trip menguji konsistensi matematis saja.
3. Nomor segmen ditentukan dari baris global,
   lalu header segmen target diperiksa.
4. Raster/piksel belum didekodekan atau diperiksa nilai DN-nya.
5. Belum dibandingkan dengan Satpy.
6. Belum diuji terhadap landmark atau garis pantai
   untuk akurasi absolut.
""")

        st.caption(
            "MURIA TWILIGHT WATCH V4.6.1 | Direct HSD Geolocation"
        )

    except Exception as error:

        st.error(
            "Terjadi kesalahan saat menjalankan Geolocation Engine."
        )

        st.exception(error)

        st.info(
            "Simpan pesan kesalahan lengkap untuk pemeriksaan berikutnya."
        )

    finally:

        for path in temp_paths:

            if path and os.path.exists(path):

                try:
                    os.remove(path)

                except OSError:
                    pass
