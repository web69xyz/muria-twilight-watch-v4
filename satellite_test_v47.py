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

from datetime import datetime, timezone
from xml.etree import ElementTree


# ============================================================
# MURIA TWILIGHT WATCH V4.7.2
# SATPY COORDINATE EXTRACTION & PIXEL VALIDATION
# ============================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.7.2",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.7.2 — PIXEL-LEVEL GEOLOCATION VALIDATION")

st.info(
    "Validasi metadata seluruh segmen Himawari-9 B13, "
    "ekstraksi koordinat Satpy, perbandingan piksel Muria, "
    "dan pemeriksaan HSD Block #8."
)

NOAA_URL = "https://noaa-himawari9.s3.amazonaws.com/"

REQUEST_TIMEOUT = 180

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

LANDMARKS = [
    {"name": "Gunung Muria", "lat": -6.6689, "lon": 110.90442},
    {"name": "Kudus", "lat": -6.8048, "lon": 110.8405},
    {"name": "Jepara", "lat": -6.5889, "lon": 110.6680},
    {"name": "Semarang", "lat": -6.9667, "lon": 110.4167},
    {"name": "Yogyakarta", "lat": -7.7956, "lon": 110.3695},
    {"name": "Surabaya", "lat": -7.2575, "lon": 112.7521}
]


# ============================================================
# HSD HEADER READER
# ============================================================

def read_exact(file_obj, length):
    data = file_obj.read(length)

    if len(data) != length:
        raise ValueError(
            f"Header tidak lengkap. Diminta {length} byte, "
            f"diterima {len(data)}."
        )

    return data


def unpack_value(endian, fmt, data):
    return struct.unpack(endian + fmt, data)[0]


def safe_text(data):
    return data.decode("ascii", errors="replace").strip(" \x00")


def read_hsd_header(file_path):

    blocks = {}

    with open(file_path, "rb") as file_obj:

        prefix = read_exact(file_obj, 3)

        if prefix[0] != 1:
            raise ValueError("File tidak dimulai dengan HSD Block #1.")

        block_length = struct.unpack("<H", prefix[1:3])[0]

        if block_length < 230:
            raise ValueError("Panjang HSD Block #1 tidak valid.")

        block1 = prefix + read_exact(file_obj, block_length - 3)

        byte_order = block1[5]

        if byte_order == 0:
            endian = "<"
            endian_name = "Little Endian"
        elif byte_order == 1:
            endian = ">"
            endian_name = "Big Endian"
        else:
            raise ValueError("Byte order HSD tidak dikenal.")

        total_blocks = unpack_value(endian, "H", block1[3:5])

        if not 7 <= total_blocks <= 20:
            raise ValueError(f"Jumlah block tidak valid: {total_blocks}")

        blocks[1] = block1

        for expected_number in range(2, total_blocks + 1):

            prefix = read_exact(file_obj, 3)

            block_number = prefix[0]
            block_size = unpack_value(endian, "H", prefix[1:3])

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
                prefix + read_exact(file_obj, block_size - 3)
            )

    for required in [1, 2, 3, 7]:
        if required not in blocks:
            raise ValueError(f"HSD Block #{required} tidak ditemukan.")

    b1, b2, b3, b7 = blocks[1], blocks[2], blocks[3], blocks[7]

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

        "total_header_length": unpack_value(
            endian, "I", b1[226:230]
        ),

        "bits_per_pixel": unpack_value(endian, "H", b2[3:5]),
        "columns": unpack_value(endian, "H", b2[5:7]),
        "lines": unpack_value(endian, "H", b2[7:9]),
        "compression_flag": b2[9],

        "projection_length": unpack_value(endian, "H", b3[1:3]),
        "sub_lon": unpack_value(endian, "d", b3[3:11]),
        "cfac": unpack_value(endian, "i", b3[11:15]),
        "lfac": unpack_value(endian, "i", b3[15:19]),
        "coff": unpack_value(endian, "f", b3[19:23]),
        "loff": unpack_value(endian, "f", b3[23:27]),
        "rs": unpack_value(endian, "d", b3[27:35]),
        "req": unpack_value(endian, "d", b3[35:43]),
        "rpol": unpack_value(endian, "d", b3[43:51]),

        "eccentricity_squared": unpack_value(
            endian, "d", b3[51:59]
        ),
        "polar_ratio_squared": unpack_value(
            endian, "d", b3[59:67]
        ),
        "equatorial_ratio_squared": unpack_value(
            endian, "d", b3[67:75]
        ),
        "sd_coefficient": unpack_value(
            endian, "d", b3[75:83]
        ),

        "segment_length": unpack_value(endian, "H", b7[1:3]),
        "total_segments": b7[3],
        "segment_sequence": b7[4],
        "first_line_number": unpack_value(endian, "H", b7[5:7]),

        "blocks": blocks
    }

    if nav["columns"] <= 0 or nav["lines"] <= 0:
        raise ValueError("Dimensi raster tidak valid.")

    if nav["cfac"] == 0 or nav["lfac"] == 0:
        raise ValueError("CFAC/LFAC tidak valid.")

    if not (nav["rs"] > nav["req"] > nav["rpol"] > 0):
        raise ValueError("Parameter radius satelit/Bumi tidak valid.")

    return nav


# ============================================================
# NOAA S3 PAGINATION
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

    with requests.Session() as session:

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

            root = ElementTree.fromstring(response.content)

            for item in root.findall(".//s3:Contents", namespace):

                key = item.findtext("s3:Key", namespaces=namespace)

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
                    "Listing NOAA terpotong tetapi token tidak tersedia."
                )

    return sorted(set(keys))


# ============================================================
# DOWNLOAD AND DECOMPRESS
# ============================================================

def download_hsd(key, folder):

    filename = key.rsplit("/", 1)[-1]

    compressed_path = os.path.join(folder, filename)
    raw_path = os.path.join(
        folder,
        filename.replace(".DAT.bz2", ".DAT")
    )

    with requests.get(
        NOAA_URL + key,
        timeout=REQUEST_TIMEOUT,
        stream=True
    ) as response:

        response.raise_for_status()

        with open(compressed_path, "wb") as output:

            for chunk in response.iter_content(1024 * 1024):
                if chunk:
                    output.write(chunk)

    with bz2.open(compressed_path, "rb") as source:

        with open(raw_path, "wb") as destination:

            while True:

                chunk = source.read(1024 * 1024)

                if not chunk:
                    break

                destination.write(chunk)

    return raw_path, compressed_path


def segment_sequence_from_key(key):

    match = re.search(
        r"_S(\d{2})(\d{2})\.DAT\.bz2$",
        key
    )

    return int(match.group(1)) if match else None


# ============================================================
# NAVIGATION CONSISTENCY
# ============================================================

def compare_navigation(reference, target):

    return {
        "Columns": reference["columns"] == target["columns"],
        "CFAC": reference["cfac"] == target["cfac"],
        "LFAC": reference["lfac"] == target["lfac"],
        "COFF": abs(reference["coff"] - target["coff"]) < 1e-5,
        "LOFF": abs(reference["loff"] - target["loff"]) < 1e-5,
        "Sub Longitude": abs(reference["sub_lon"] - target["sub_lon"]) < 1e-8,
        "Satellite": reference["satellite"].strip() == target["satellite"].strip(),
        "Area": reference["area"].strip() == target["area"].strip()
    }


# ============================================================
# VALIDATE ALL SEGMENTS
# ============================================================

def validate_all_segments(keys, folder):

    records = []
    raw_paths = []
    errors = []

    reference_nav = None

    progress = st.progress(0, text="Memeriksa header segmen...")

    for index, key in enumerate(keys, start=1):

        filename = key.rsplit("/", 1)[-1]

        try:

            raw_path, compressed_path = download_hsd(key, folder)

            nav = read_hsd_header(raw_path)

            raw_paths.append(raw_path)

            filename_sequence = segment_sequence_from_key(key)

            if reference_nav is None:
                reference_nav = nav

            nav_checks = compare_navigation(reference_nav, nav)

            navigation_ok = all(nav_checks.values())

            sequence_ok = (
                filename_sequence == nav["segment_sequence"]
            )

            block8 = nav["blocks"].get(8)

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
                "Sequence Match": sequence_ok,
                "Navigation Match": navigation_ok,
                "Block #8 Present": block8 is not None,
                "Block #8 Length": len(block8) if block8 else 0,
                "Block #8 Hex": block8.hex() if block8 else "",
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
# ROBUST SATPY SCALAR EXTRACTION
# ============================================================

def safe_scalar(value):

    """
    Mengubah hasil NumPy/Satpy menjadi float.
    Masked value dan nilai tidak valid ditolak secara eksplisit.
    """

    array = np.ma.asarray(value)

    if array.size != 1:
        raise ValueError(
            f"Hasil koordinat bukan scalar. Shape: {array.shape}"
        )

    if np.ma.is_masked(array):
        raise ValueError("Koordinat merupakan masked value.")

    scalar = float(array.filled(np.nan).reshape(-1)[0])

    if not math.isfinite(scalar):
        raise ValueError("Koordinat menghasilkan NaN atau infinity.")

    return scalar


# ============================================================
# SATPY GEOLOCATION VALIDATION
# ============================================================

def run_satpy_validation(raw_paths):

    from satpy import Scene

    if not raw_paths:
        raise RuntimeError("Tidak ada file HSD untuk Satpy.")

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

        result = {
            "Lokasi": point["name"],
            "Latitude": point["lat"],
            "Longitude": point["lon"],
            "Satpy Column 0-based": None,
            "Satpy Row 0-based": None,
            "Column Rounded": None,
            "Row Rounded": None,
            "Dalam Raster": False,
            "Status": "ERROR",
            "Error": ""
        }

        try:

            cols, rows = area.get_array_coordinates_from_lonlat(
                point["lon"],
                point["lat"]
            )

            col = safe_scalar(cols)
            row = safe_scalar(rows)

            inside = (
                0 <= col < width
                and 0 <= row < height
            )

            result.update({
                "Satpy Column 0-based": col,
                "Satpy Row 0-based": row,
                "Column Rounded": int(round(col)),
                "Row Rounded": int(round(row)),
                "Dalam Raster": inside,
                "Status": "INSIDE" if inside else "OUTSIDE",
                "Error": ""
            })

        except Exception as error:

            result["Error"] = str(error)

        results.append(result)

    metadata = {
        "Raster Width": width,
        "Raster Height": height,
        "Area ID": getattr(area, "area_id", "Tidak tersedia"),
        "CRS": str(getattr(area, "crs", "Tidak tersedia"))
    }

    return metadata, pd.DataFrame(results)


# ============================================================
# V4.6.3 PIXEL COMPARISON
# ============================================================

def compare_v463(landmark_df, observation_datetime):

    expected = (
        V463_BASELINE["date"]
        + " "
        + V463_BASELINE["time"]
    )

    current = observation_datetime.strftime("%Y-%m-%d %H%M")

    if current != expected:
        return None

    muria = landmark_df[
        landmark_df["Lokasi"] == "Gunung Muria"
    ]

    if muria.empty:
        return None

    satpy = muria.iloc[0]

    if satpy["Status"] not in ["INSIDE", "OUTSIDE"]:
        return None

    satpy_col = float(satpy["Satpy Column 0-based"])
    satpy_row = float(satpy["Satpy Row 0-based"])

    # Dua kandidat konvensi indeks.
    # Tidak memilih salah satunya sebagai kebenaran
    # sebelum konvensi HSD dipastikan.

    candidates = [
        {
            "Konvensi": "A - HSD dikurangi 1",
            "HSD Column": V463_BASELINE["global_column"] - 1,
            "HSD Row": V463_BASELINE["global_row"] - 1
        },
        {
            "Konvensi": "B - HSD tanpa pengurangan",
            "HSD Column": V463_BASELINE["global_column"],
            "HSD Row": V463_BASELINE["global_row"]
        }
    ]

    results = []

    for candidate in candidates:

        delta_col = satpy_col - candidate["HSD Column"]
        delta_row = satpy_row - candidate["HSD Row"]

        distance = math.hypot(delta_col, delta_row)

        results.append({
            "Konvensi": candidate["Konvensi"],
            "V4.6.3 Column": candidate["HSD Column"],
            "Satpy Column": satpy_col,
            "Delta Column": delta_col,
            "V4.6.3 Row": candidate["HSD Row"],
            "Satpy Row": satpy_row,
            "Delta Row": delta_row,
            "Selisih Total Pixel": distance
        })

    return pd.DataFrame(results)


# ============================================================
# FIRST LINE VALIDATION
# ============================================================

def validate_first_line(records):

    valid = [
        item for item in records
        if item["Status"] == "OK"
    ]

    ordered = sorted(
        valid,
        key=lambda item: item["Block #7 Sequence"]
    )

    if len(ordered) < 2:
        return None, pd.DataFrame(ordered)

    first_lines = [
        item["First Line"] for item in ordered
    ]

    differences = [
        first_lines[i + 1] - first_lines[i]
        for i in range(len(first_lines) - 1)
    ]

    return all(value > 0 for value in differences), pd.DataFrame(ordered)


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
        value=datetime.strptime("16:30", "%H:%M").time()
    )

    st.divider()

    st.write("Satellite: Himawari-9")
    st.write("Area: FLDK")
    st.write("Band: B13")
    st.write("Resolution: R20")

    st.divider()

    run_button = st.button(
        "🚀 JALANKAN VALIDASI V4.7.2",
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
        prefix="muria_v472_"
    ) as temp_dir:

        try:

            # --------------------------------------------
            # NOAA
            # --------------------------------------------

            st.header("1. Pencarian Data NOAA")

            with st.spinner("Mengambil daftar file NOAA S3..."):
                keys = get_noaa_segments(observation_datetime)

            st.metric("File Segmen Ditemukan", len(keys))

            if not keys:
                st.error("Data B13 FLDK R20 tidak ditemukan.")
                st.stop()

            # --------------------------------------------
            # SEGMENTS
            # --------------------------------------------

            st.header("2. Validasi Metadata Seluruh Segmen")

            records, raw_paths, errors = validate_all_segments(
                keys,
                temp_dir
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

            if errors:

                st.error(f"{len(errors)} segmen gagal diperiksa.")

                st.dataframe(
                    pd.DataFrame(errors),
                    use_container_width=True,
                    hide_index=True
                )

            if not records:
                st.error("Tidak ada header segmen berhasil dibaca.")
                st.stop()

            # --------------------------------------------
            # SUMMARY
            # --------------------------------------------

            st.header("3. Ringkasan Validasi Segmen")

            valid_count = sum(
                item["Status"] == "OK"
                for item in records
            )

            c1, c2, c3 = st.columns(3)

            c1.metric("Header Berhasil", len(records))
            c2.metric("Header Gagal", len(errors))
            c3.metric("Sequence dan Navigasi OK", valid_count)

            totals = set(
                item["Total Segments"] for item in records
            )

            expected_total = (
                next(iter(totals))
                if len(totals) == 1
                else None
            )

            actual_sequences = sorted(set(
                item["Block #7 Sequence"] for item in records
            ))

            sequence_complete = (
                expected_total is not None
                and actual_sequences == list(
                    range(1, expected_total + 1)
                )
            )

            first_line_result, ordered_df = validate_first_line(records)

            st.write("Total segmen menurut Block #7:", expected_total)
            st.write("Sequence lengkap:", sequence_complete)
            st.write("First Line Number meningkat:", first_line_result)

            # --------------------------------------------
            # BLOCK 8
            # --------------------------------------------

            st.header("4. Pemeriksaan HSD Block #8")

            block8_records = []

            for item in records:

                block8_records.append({
                    "Filename": item["Filename"],
                    "Sequence": item["Block #7 Sequence"],
                    "Block #8 Present": item["Block #8 Present"],
                    "Block #8 Length": item["Block #8 Length"],
                    "Block #8 Hex": item["Block #8 Hex"]
                })

            block8_df = pd.DataFrame(block8_records)

            st.dataframe(
                block8_df.drop(columns=["Block #8 Hex"]),
                use_container_width=True,
                hide_index=True
            )

            st.info(
                "Block #8 di versi ini baru diperiksa keberadaan, "
                "panjang, dan isi byte mentahnya. Belum ada "
                "interpretasi parameter atau penerapan koreksi navigasi."
            )

            st.download_button(
                "⬇️ DOWNLOAD CSV BLOCK #8",
                data=block8_df.to_csv(index=False).encode("utf-8-sig"),
                file_name="muria_v472_block8_inspection.csv",
                mime="text/csv"
            )

            # --------------------------------------------
            # SATPY
            # --------------------------------------------

            st.header("5. Independent Geolocation Validation - Satpy")

            landmark_df = None
            comparison_df = None

            try:

                with st.spinner("Satpy sedang memuat raster B13..."):

                    satpy_metadata, landmark_df = run_satpy_validation(
                        raw_paths
                    )

                st.success("Satpy berhasil memproses data B13.")

                st.subheader("Informasi Raster")
                st.json(satpy_metadata)

                st.subheader("Koordinat Enam Landmark")

                st.dataframe(
                    landmark_df,
                    use_container_width=True,
                    hide_index=True
                )

                # Tampilan teks agar nilai tidak bergantung
                # pada penyalinan tabel Streamlit.

                st.subheader("Diagnostik Koordinat Numerik")

                for _, row in landmark_df.iterrows():

                    st.write(
                        f"**{row['Lokasi']}** — "
                        f"Status: {row['Status']} | "
                        f"Column: {row['Satpy Column 0-based']} | "
                        f"Row: {row['Satpy Row 0-based']} | "
                        f"Error: {row['Error']}"
                    )

                st.download_button(
                    "⬇️ DOWNLOAD CSV LANDMARK SATPY",
                    data=landmark_df.to_csv(
                        index=False
                    ).encode("utf-8-sig"),
                    file_name="muria_v472_satpy_landmarks.csv",
                    mime="text/csv"
                )

                # ----------------------------------------
                # COMPARISON
                # ----------------------------------------

                st.header("6. Perbandingan Pixel V4.6.3 vs Satpy")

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

                    st.download_button(
                        "⬇️ DOWNLOAD CSV PERBANDINGAN MURIA",
                        data=comparison_df.to_csv(
                            index=False
                        ).encode("utf-8-sig"),
                        file_name="muria_v472_pixel_comparison.csv",
                        mime="text/csv"
                    )

                    st.warning(
                        "Dua konvensi indeks ditampilkan sebagai kandidat. "
                        "Selisih terkecil belum otomatis membuktikan "
                        "konvensi tersebut benar."
                    )

                else:

                    st.info(
                        "Perbandingan hanya tersedia untuk "
                        "27 Desember 2026 pukul 16:30 UTC "
                        "dan jika koordinat Muria berhasil diekstrak."
                    )

            except Exception as satpy_error:

                st.error("Proses validasi Satpy gagal.")
                st.exception(satpy_error)

            # --------------------------------------------
            # SEGMENT CSV
            # --------------------------------------------

            st.header("7. Ekspor Laporan Validasi")

            segment_export = pd.DataFrame([
                {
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
                    "Block #8 Present": item["Block #8 Present"],
                    "Block #8 Length": item["Block #8 Length"],
                    "Status": item["Status"]
                }
                for item in records
            ])

            st.download_button(
                "⬇️ DOWNLOAD CSV VALIDASI SEGMEN",
                data=segment_export.to_csv(
                    index=False
                ).encode("utf-8-sig"),
                file_name="muria_v472_segment_validation.csv",
                mime="text/csv"
            )

            # --------------------------------------------
            # FINAL STATUS
            # --------------------------------------------

            st.header("8. Status Validasi V4.7.2")

            if (
                len(records) == len(keys)
                and not errors
                and valid_count == len(records)
                and sequence_complete
            ):

                st.success(
                    "Seluruh header berhasil dibaca, "
                    "metadata navigasi konsisten, "
                    "dan sequence segmen lengkap."
                )

            else:

                st.warning(
                    "Validasi metadata belum lengkap. "
                    "Periksa tabel diagnostik."
                )

            st.warning(
                """
                BATASAN ILMIAH V4.7.2

                1. Satpy menjadi pembanding navigasi,
                   tetapi bukan bukti GNSS independen.

                2. Selisih piksel belum membuktikan
                   akurasi geolokasi absolut.

                3. Konvensi indeks HSD dan Satpy
                   masih harus dipastikan.

                4. Block #8 belum diterjemahkan
                   menjadi koreksi navigasi.

                5. Validasi coastline dan GNSS
                   belum dilakukan.

                6. DN raster belum didekodekan
                   untuk pengujian visual landmark.

                7. First Line Number hanya diperiksa
                   urutannya, bukan dianggap otomatis
                   membuktikan tidak ada celah atau
                   tumpang tindih antarsegmen.
                """
            )

        except Exception as error:

            st.error(f"PROSES V4.7.2 GAGAL: {error}")
            st.exception(error)


# ============================================================
# INITIAL SCREEN
# ============================================================

else:

    st.info(
        "Pilih tanggal dan waktu UTC, kemudian jalankan "
        "validasi V4.7.2."
    )

    st.markdown(
        """
        ### Modul Pengujian V4.7.2

        - NOAA S3 retrieval dengan pagination.
        - HSD Block #1 sampai seluruh block header.
        - Block #7 segment validation.
        - Block #8 inspection.
        - Navigation metadata consistency.
        - Satpy B13 raster processing.
        - Six geographic landmarks.
        - Pixel-level V4.6.3 comparison.
        - Two indexing convention candidates.
        - CSV diagnostic reports.
        """
    )

st.divider()

st.caption(
    "MURIA TWILIGHT WATCH V4.7.2 "
    "| Himawari-9 B13 "
    "| Pixel-Level Geolocation Validation"
)
