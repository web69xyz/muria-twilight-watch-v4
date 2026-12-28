import streamlit as st
import requests
import bz2
import struct
import pandas as pd
import math
import tempfile
import os
import re
import numpy as np

from pathlib import Path
from datetime import datetime, timezone
from xml.etree import ElementTree


# ============================================================
# MURIA TWILIGHT WATCH V4.7.1
# INDEPENDENT GEOLOCATION VALIDATION
# ============================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.7.1",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.7.1 — INDEPENDENT GEOLOCATION VALIDATION")

st.info(
    "Validasi metadata seluruh segmen Himawari-9 B13, "
    "pemeriksaan Block #7, dan perbandingan geolokasi Satpy."
)

NOAA_URL = "https://noaa-himawari9.s3.amazonaws.com/"

MURIA_LAT = -6.6689
MURIA_LON = 110.90442

SCALE = 65536.0

REQUEST_TIMEOUT = 180


# ============================================================
# BASELINE V4.6.3
# ============================================================

V463_BASELINE = {
    "date": "2026-12-27",
    "time": "1630",
    "latitude": -6.6689,
    "longitude": 110.90442,
    "global_row": 2756.7429061801054,
    "global_column": 2723.7533762495937,
    "target_segment": 6,
    "first_line": 2751
}


# ============================================================
# LANDMARKS
# ============================================================

LANDMARKS = [
    {
        "name": "Gunung Muria",
        "lat": -6.6689,
        "lon": 110.90442
    },
    {
        "name": "Kudus",
        "lat": -6.8048,
        "lon": 110.8405
    },
    {
        "name": "Jepara",
        "lat": -6.5889,
        "lon": 110.6680
    },
    {
        "name": "Semarang",
        "lat": -6.9667,
        "lon": 110.4167
    },
    {
        "name": "Yogyakarta",
        "lat": -7.7956,
        "lon": 110.3695
    },
    {
        "name": "Surabaya",
        "lat": -7.2575,
        "lon": 112.7521
    }
]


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
# BERDASARKAN PARSER V4.6.3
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

        "satellite": safe_text(b1[6:22]),

        "processing_center": safe_text(b1[22:38]),

        "area": safe_text(b1[38:42]),

        "byte_order": endian_name,

        "endian": endian,

        "total_blocks": total_blocks,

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
# NOAA S3 LISTING WITH PAGINATION
# ============================================================

def get_noaa_segments(observation_time):

    prefix = (
        f"AHI-L1b-FLDK/"
        f"{observation_time.year:04d}/"
        f"{observation_time.month:02d}/"
        f"{observation_time.day:02d}/"
        f"{observation_time.strftime('%H%M')}/"
    )

    namespace = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    keys = []

    token = None

    session = requests.Session()

    while True:

        params = {
            "list-type": "2",
            "prefix": prefix
        }

        if token:
            params["continuation-token"] = token

        response = session.get(
            NOAA_URL,
            params=params,
            timeout=REQUEST_TIMEOUT
        )

        response.raise_for_status()

        root = ElementTree.fromstring(
            response.content
        )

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

        truncated = root.findtext(
            "s3:IsTruncated",
            default="false",
            namespaces=namespace
        )

        token = root.findtext(
            "s3:NextContinuationToken",
            default=None,
            namespaces=namespace
        )

        if truncated.lower() != "true":
            break

        if not token:
            raise RuntimeError(
                "NOAA S3 menyatakan listing terpotong "
                "tetapi continuation token tidak tersedia."
            )

    return sorted(set(keys))


# ============================================================
# DOWNLOAD AND DECOMPRESS
# ============================================================

def download_hsd(key, folder):

    filename = key.rsplit("/", 1)[-1]

    compressed_path = os.path.join(
        folder,
        filename
    )

    raw_filename = filename.replace(
        ".DAT.bz2",
        ".DAT"
    )

    raw_path = os.path.join(
        folder,
        raw_filename
    )

    response = requests.get(
        NOAA_URL + key,
        timeout=REQUEST_TIMEOUT
    )

    response.raise_for_status()

    with open(compressed_path, "wb") as output:

        output.write(
            response.content
        )

    with bz2.open(
        compressed_path,
        "rb"
    ) as source:

        with open(
            raw_path,
            "wb"
        ) as destination:

            while True:

                chunk = source.read(
                    1024 * 1024
                )

                if not chunk:
                    break

                destination.write(chunk)

    return raw_path, compressed_path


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
# CHECK NAVIGATION CONSISTENCY
# ============================================================

def compare_navigation(reference, target):

    comparisons = {

        "Columns": (
            reference["columns"]
            == target["columns"]
        ),

        "CFAC": (
            reference["cfac"]
            == target["cfac"]
        ),

        "LFAC": (
            reference["lfac"]
            == target["lfac"]
        ),

        "COFF": (
            abs(
                reference["coff"]
                - target["coff"]
            ) < 1e-5
        ),

        "LOFF": (
            abs(
                reference["loff"]
                - target["loff"]
            ) < 1e-5
        ),

        "Sub Longitude": (
            abs(
                reference["sub_lon"]
                - target["sub_lon"]
            ) < 1e-8
        ),

        "Satellite": (
            reference["satellite"].strip()
            == target["satellite"].strip()
        ),

        "Area": (
            reference["area"].strip()
            == target["area"].strip()
        )
    }

    return comparisons


# ============================================================
# VALIDATE ALL SEGMENTS
# ============================================================

def validate_all_segments(keys, folder):

    records = []

    raw_paths = []

    errors = []

    reference_nav = None

    progress = st.progress(
        0,
        text="Mengunduh dan memeriksa header segmen..."
    )

    for index, key in enumerate(
        keys,
        start=1
    ):

        filename = key.rsplit("/", 1)[-1]

        try:

            raw_path, compressed_path = download_hsd(
                key,
                folder
            )

            raw_paths.append(raw_path)

            nav = read_hsd_header(
                raw_path
            )

            filename_sequence = (
                segment_sequence_from_key(key)
            )

            if reference_nav is None:
                reference_nav = nav

            nav_checks = compare_navigation(
                reference_nav,
                nav
            )

            navigation_ok = all(
                nav_checks.values()
            )

            sequence_ok = (
                filename_sequence
                == nav["segment_sequence"]
            )

            records.append({

                "Filename": filename,

                "Filename Sequence": filename_sequence,

                "Block #7 Sequence": nav["segment_sequence"],

                "Total Segments": nav["total_segments"],

                "First Line": nav["first_line_number"],

                "Lines Per Segment": nav["lines"],

                "Columns": nav["columns"],

                "Block #7 Length": nav["segment_length"],

                "Total Header Blocks": nav["total_blocks"],

                "Byte Order": nav["byte_order"],

                "Sequence Match": sequence_ok,

                "Navigation Match": navigation_ok,

                "Status": (
                    "OK"
                    if sequence_ok and navigation_ok
                    else "CHECK"
                ),

                "Navigation Checks": nav_checks

            })

        except Exception as error:

            errors.append({

                "Filename": filename,

                "Error": str(error)

            })

        progress.progress(
            int(index * 100 / len(keys)),
            text=f"Memeriksa segmen {index}/{len(keys)}"
        )

    progress.empty()

    return records, raw_paths, errors


# ============================================================
# SATPY VALIDATION
# ============================================================

def run_satpy_validation(raw_paths):

    from satpy import Scene

    if not raw_paths:
        raise RuntimeError(
            "Tidak ada file HSD untuk Satpy."
        )

    scene = Scene(
        filenames=raw_paths,
        reader="ahi_hsd"
    )

    scene.load(["B13"])

    dataset = scene["B13"]

    area = dataset.attrs.get("area")

    if area is None:
        raise RuntimeError(
            "Satpy tidak menyediakan AreaDefinition."
        )

    height = int(dataset.shape[-2])

    width = int(dataset.shape[-1])

    results = []

    for point in LANDMARKS:

        cols, rows = area.get_array_coordinates_from_lonlat(
            point["lon"],
            point["lat"]
        )

        col = float(np.asarray(cols).squeeze())

        row = float(np.asarray(rows).squeeze())

        inside = (
            math.isfinite(col)
            and math.isfinite(row)
            and 0 <= col < width
            and 0 <= row < height
        )

        results.append({

            "Lokasi": point["name"],

            "Latitude": point["lat"],

            "Longitude": point["lon"],

            "Satpy Column 0-based": col,

            "Satpy Row 0-based": row,

            "Column Rounded": (
                int(round(col))
                if math.isfinite(col)
                else None
            ),

            "Row Rounded": (
                int(round(row))
                if math.isfinite(row)
                else None
            ),

            "Dalam Raster": inside

        })

    metadata = {

        "Raster Width": width,

        "Raster Height": height,

        "Area ID": getattr(
            area,
            "area_id",
            "Tidak tersedia"
        ),

        "CRS": str(
            getattr(
                area,
                "crs",
                "Tidak tersedia"
            )
        )

    }

    return metadata, pd.DataFrame(results)


# ============================================================
# V4.6.3 COMPARISON
# ============================================================

def compare_v463(landmark_df, observation_datetime):

    expected_datetime = (
        V463_BASELINE["date"] + " " +
        V463_BASELINE["time"]
    )

    current_datetime = (
        observation_datetime.strftime("%Y-%m-%d %H%M")
    )

    if current_datetime != expected_datetime:
        return None

    muria = landmark_df[
        landmark_df["Lokasi"] == "Gunung Muria"
    ]

    if muria.empty:
        return None

    satpy = muria.iloc[0]

    # Baseline V4.6.3 menggunakan koordinat HSD.
    # Satpy menghasilkan koordinat array 0-based.
    #
    # Pengurangan satu piksel merupakan asumsi konvensi
    # indeks dan harus diperiksa saat interpretasi.

    hsd_col = (
        V463_BASELINE["global_column"] - 1.0
    )

    hsd_row = (
        V463_BASELINE["global_row"] - 1.0
    )

    satpy_col = float(
        satpy["Satpy Column 0-based"]
    )

    satpy_row = float(
        satpy["Satpy Row 0-based"]
    )

    delta_col = satpy_col - hsd_col

    delta_row = satpy_row - hsd_row

    pixel_distance = math.hypot(
        delta_col,
        delta_row
    )

    return pd.DataFrame([{

        "V4.6.3 Column 0-based": hsd_col,

        "Satpy Column 0-based": satpy_col,

        "Delta Column Pixel": delta_col,

        "V4.6.3 Row 0-based": hsd_row,

        "Satpy Row 0-based": satpy_row,

        "Delta Row Pixel": delta_row,

        "Total Pixel Difference": pixel_distance

    }])


# ============================================================
# SEGMENT FIRST LINE VALIDATION
# ============================================================

def validate_first_line(records):

    valid_records = [
        item
        for item in records
        if item["Status"] == "OK"
    ]

    ordered = sorted(
        valid_records,
        key=lambda item: item["Block #7 Sequence"]
    )

    if len(ordered) < 2:
        return None, pd.DataFrame(ordered)

    first_lines = [
        item["First Line"]
        for item in ordered
    ]

    differences = [
        first_lines[i + 1] - first_lines[i]
        for i in range(len(first_lines) - 1)
    ]

    result = all(
        difference > 0
        for difference in differences
    )

    return result, pd.DataFrame(ordered)


# ============================================================
# SIDEBAR
# ============================================================

with st.sidebar:

    st.header("Pengaturan Observasi")

    observation_date = st.date_input(
        "Tanggal UTC",
        value=datetime(2026, 12, 27).date()
    )

    observation_time = st.time_input(
        "Waktu UTC",
        value=datetime.strptime(
            "16:30",
            "%H:%M"
        ).time()
    )

    st.divider()

    st.write("Satellite: Himawari-9")
    st.write("Area: FLDK")
    st.write("Band: B13")
    st.write("Resolution: R20")

    st.divider()

    run_button = st.button(
        "🚀 JALANKAN VALIDASI V4.7.1",
        type="primary",
        use_container_width=True
    )


# ============================================================
# BASELINE
# ============================================================

with st.expander("Baseline V4.6.3 - Gunung Muria"):

    st.json(V463_BASELINE)


# ============================================================
# MAIN PROCESS
# ============================================================

if run_button:

    observation_datetime = datetime.combine(
        observation_date,
        observation_time
    ).replace(tzinfo=timezone.utc)

    with tempfile.TemporaryDirectory(
        prefix="muria_v471_"
    ) as temp_dir:

        try:

            # ------------------------------------------------
            # NOAA LISTING
            # ------------------------------------------------

            st.header("1. Pencarian Data NOAA")

            with st.spinner(
                "Mengambil daftar file dari NOAA S3..."
            ):

                keys = get_noaa_segments(
                    observation_datetime
                )

            st.metric(
                "File Segmen Ditemukan",
                len(keys)
            )

            if not keys:

                st.error(
                    "Tidak ditemukan file Himawari-9 B13 FLDK R20."
                )

                st.stop()

            # ------------------------------------------------
            # SEGMENT VALIDATION
            # ------------------------------------------------

            st.header(
                "2. Validasi Metadata Seluruh Segmen"
            )

            records, raw_paths, errors = (
                validate_all_segments(
                    keys,
                    temp_dir
                )
            )

            if records:

                segment_df = pd.DataFrame(records)

                display_columns = [

                    "Filename",

                    "Filename Sequence",

                    "Block #7 Sequence",

                    "Total Segments",

                    "First Line",

                    "Lines Per Segment",

                    "Columns",

                    "Block #7 Length",

                    "Total Header Blocks",

                    "Sequence Match",

                    "Navigation Match",

                    "Status"

                ]

                st.dataframe(
                    segment_df[display_columns],
                    use_container_width=True,
                    hide_index=True
                )

            else:

                st.error(
                    "Belum ada header segmen berhasil dibaca."
                )

            # ------------------------------------------------
            # ERROR DIAGNOSTICS
            # ------------------------------------------------

            if errors:

                st.error(
                    f"{len(errors)} segmen gagal diperiksa."
                )

                error_df = pd.DataFrame(errors)

                st.dataframe(
                    error_df,
                    use_container_width=True,
                    hide_index=True
                )

            # ------------------------------------------------
            # SEGMENT SUMMARY
            # ------------------------------------------------

            st.header(
                "3. Ringkasan Validasi Segmen"
            )

            valid_count = sum(
                item["Status"] == "OK"
                for item in records
            )

            col1, col2, col3 = st.columns(3)

            col1.metric(
                "Header Berhasil",
                len(records)
            )

            col2.metric(
                "Header Gagal",
                len(errors)
            )

            col3.metric(
                "Sequence dan Navigasi OK",
                valid_count
            )

            expected_total = None

            if records:

                totals = set(
                    item["Total Segments"]
                    for item in records
                )

                if len(totals) == 1:
                    expected_total = next(iter(totals))

            sequence_complete = False

            if expected_total is not None:

                actual_sequences = sorted(
                    set(
                        item["Block #7 Sequence"]
                        for item in records
                    )
                )

                sequence_complete = (
                    actual_sequences
                    == list(
                        range(1, expected_total + 1)
                    )
                )

            st.write(
                "Total segmen menurut Block #7:",
                expected_total
            )

            st.write(
                "Sequence lengkap:",
                sequence_complete
            )

            first_line_result, ordered_df = (
                validate_first_line(records)
            )

            st.write(
                "First Line Number meningkat:",
                first_line_result
            )

            if not records:

                st.stop()

            # ------------------------------------------------
            # NAVIGATION CONSISTENCY
            # ------------------------------------------------

            st.header(
                "4. Konsistensi Metadata Navigasi"
            )

            reference = records[0]

            nav_summary = []

            for item in records:

                nav_summary.append({

                    "File": item["Filename"],

                    "Sequence Match": item["Sequence Match"],

                    "Navigation Match": item["Navigation Match"],

                    "Status": item["Status"]

                })

            st.dataframe(
                pd.DataFrame(nav_summary),
                use_container_width=True,
                hide_index=True
            )

            # ------------------------------------------------
            # SATPY
            # ------------------------------------------------

            st.header(
                "5. Independent Geolocation Validation - Satpy"
            )

            try:

                with st.spinner(
                    "Satpy sedang memuat data B13..."
                ):

                    satpy_metadata, landmark_df = (
                        run_satpy_validation(raw_paths)
                    )

                st.success(
                    "Satpy berhasil memproses data B13."
                )

                st.write(
                    "Informasi Raster"
                )

                st.json(satpy_metadata)

                st.write(
                    "Koordinat Landmark"
                )

                st.dataframe(
                    landmark_df,
                    use_container_width=True,
                    hide_index=True
                )

                st.download_button(
                    "⬇️ DOWNLOAD CSV LANDMARK SATPY",

                    data=landmark_df.to_csv(
                        index=False
                    ).encode("utf-8-sig"),

                    file_name="muria_v471_satpy_landmarks.csv",

                    mime="text/csv"
                )

                # --------------------------------------------
                # V463 COMPARISON
                # --------------------------------------------

                st.header(
                    "6. Perbandingan Koordinat V4.6.3"
                )

                comparison_df = compare_v463(
                    landmark_df,
                    observation_datetime
                )

                if comparison_df is not None:

                    st.dataframe(
                        comparison_df,
                        use_container_width=True,
                        hide_index=True
                    )

                    st.info(
                        "Perbandingan ini menggunakan asumsi "
                        "konversi indeks HSD 1-based ke indeks "
                        "array Satpy 0-based. Periksa konvensi "
                        "pusat piksel sebelum menilai selisih."
                    )

                else:

                    st.info(
                        "Baseline V4.6.3 tersedia untuk "
                        "27 Desember 2026 pukul 16:30 UTC."
                    )

            except Exception as satpy_error:

                landmark_df = None
                comparison_df = None

                st.error(
                    "Proses validasi Satpy gagal."
                )

                st.exception(satpy_error)

            # ------------------------------------------------
            # CSV SEGMENT REPORT
            # ------------------------------------------------

            st.header(
                "7. Ekspor Laporan Segmen"
            )

            export_records = []

            for item in records:

                export_records.append({

                    "Filename": item["Filename"],

                    "Filename Sequence": item["Filename Sequence"],

                    "Block #7 Sequence": item["Block #7 Sequence"],

                    "Total Segments": item["Total Segments"],

                    "First Line": item["First Line"],

                    "Lines Per Segment": item["Lines Per Segment"],

                    "Columns": item["Columns"],

                    "Block #7 Length": item["Block #7 Length"],

                    "Sequence Match": item["Sequence Match"],

                    "Navigation Match": item["Navigation Match"],

                    "Status": item["Status"]

                })

            segment_export = pd.DataFrame(
                export_records
            )

            st.download_button(
                "⬇️ DOWNLOAD CSV VALIDASI SEMUA SEGMEN",

                data=segment_export.to_csv(
                    index=False
                ).encode("utf-8-sig"),

                file_name="muria_v471_segment_validation.csv",

                mime="text/csv"
            )

            # ------------------------------------------------
            # FINAL STATUS
            # ------------------------------------------------

            st.header(
                "8. Status Validasi"
            )

            if (
                len(records) == len(keys)
                and not errors
                and valid_count == len(records)
                and sequence_complete
            ):

                st.success(
                    "Seluruh header berhasil dibaca dan "
                    "metadata sequence konsisten."
                )

            else:

                st.warning(
                    "Validasi metadata belum lengkap. "
                    "Periksa tabel diagnostik."
                )

            st.warning(
                """
                BATASAN ILMIAH V4.7.1

                1. Validasi Block #7 tidak membuktikan
                   akurasi geolokasi absolut.

                2. Satpy digunakan sebagai pembanding
                   independen terhadap rumus V4.6.3.

                3. Perbandingan indeks harus memperhatikan
                   konvensi pusat piksel dan indeks array.

                4. Block #8 belum diterapkan sebagai koreksi
                   navigasi manual.

                5. Validasi GNSS dan coastline belum dilakukan.

                6. Raster DN belum didekodekan untuk
                   pemeriksaan visual landmark.

                7. First Line Number diperiksa berdasarkan
                   metadata aktual, bukan hanya asumsi
                   jumlah baris per segmen.
                """
            )

        except Exception as error:

            st.error(
                f"PROSES V4.7.1 GAGAL: {error}"
            )

            st.exception(error)


# ============================================================
# INITIAL SCREEN
# ============================================================

else:

    st.info(
        "Pilih tanggal dan waktu UTC, kemudian jalankan "
        "validasi V4.7.1."
    )

    st.markdown(
        """
        ### Modul Pengujian

        - NOAA S3 segment retrieval.
        - HSD Block #1 sampai Block #11/12.
        - Block #7 validation.
        - Segment sequence comparison.
        - First Line Number inspection.
        - Navigation metadata consistency.
        - Satpy geolocation.
        - Six geographic landmarks.
        - V4.6.3 coordinate comparison.
        - CSV diagnostic export.
        """
    )

st.divider()

st.caption(
    "MURIA TWILIGHT WATCH V4.7.1 "
    "| Himawari-9 B13 "
    "| Independent Geolocation Validation"
)
