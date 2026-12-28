# ============================================================
# MURIA TWILIGHT WATCH V4.7.0
# INDEPENDENT GEOLOCATION VALIDATION
#
# Main file: satellite_test_v47.py
# Branch: v4.7-independent-validation
#
# Fitur:
# 1. Mengambil seluruh segmen Himawari-9 B13 dari NOAA S3.
# 2. Membaca metadata Block #7 setiap segmen.
# 3. Memeriksa sequence dan First Line Number.
# 4. Memuat seluruh segmen menggunakan Satpy AHI HSD.
# 5. Menghitung koordinat piksel beberapa landmark.
# 6. Membandingkan koordinat Muria dengan baseline V4.6.3.
# 7. Mengekspor laporan CSV.
#
# CATATAN:
# Hasil Satpy bukan bukti akurasi absolut GNSS.
# Koreksi navigasi Block #8 belum diterapkan manual.
# ============================================================

import bz2
import datetime as dt
import re
import tempfile
import xml.etree.ElementTree as ET

from pathlib import Path

import pandas as pd
import requests
import streamlit as st


# ============================================================
# KONFIGURASI
# ============================================================

APP_VERSION = "4.7.0"

S3_BASE = "https://noaa-himawari9.s3.amazonaws.com/"

BAND_MARKER = "_B13_FLDK_R20_"

REQUEST_TIMEOUT = 120


# ============================================================
# REFERENSI KOORDINAT
# ============================================================

LANDMARKS = [

    {
        "Nama": "Gunung Muria",
        "Latitude": -6.6689,
        "Longitude": 110.90442
    },

    {
        "Nama": "Kudus",
        "Latitude": -6.8048,
        "Longitude": 110.8405
    },

    {
        "Nama": "Jepara",
        "Latitude": -6.5889,
        "Longitude": 110.6680
    },

    {
        "Nama": "Semarang",
        "Latitude": -6.9667,
        "Longitude": 110.4167
    },

    {
        "Nama": "Yogyakarta",
        "Latitude": -7.7956,
        "Longitude": 110.3695
    },

    {
        "Nama": "Surabaya",
        "Latitude": -7.2575,
        "Longitude": 112.7521
    }
]


# ============================================================
# BASELINE V4.6.3
# DATA CSV YANG DIKIRIM PENGGUNA
# ============================================================

V463_BASELINE = {

    "Tanggal": "2026-12-27",

    "Waktu": "1630",

    "Latitude": -6.6689,

    "Longitude": 110.90442,

    "Global_Row": 2756.7429061801054,

    "Global_Column": 2723.7533762495937,

    "Target_Segment": 6,

    "First_Line": 2751,

    "Local_Row": 6.742906180105365

}


# ============================================================
# STREAMLIT CONFIGURATION
# ============================================================

st.set_page_config(

    page_title="Muria Twilight Watch V4.7",

    page_icon="🛰️",

    layout="wide"

)


# ============================================================
# FUNGSI BYTE ORDER
# ============================================================

def get_byte_order(flag):

    if flag == 0:

        return "big"

    elif flag == 1:

        return "little"

    raise ValueError(
        f"Byte order flag tidak dikenal: {flag}"
    )


# ============================================================
# PEMBACA HEADER HSD
# ============================================================

def read_hsd_header(file_path):

    """
    Membaca header HSD.

    Fokus utama:
    - Block #1
    - Block #2
    - Block #7
    - Block #8

    Block #7 digunakan untuk validasi segment sequence
    dan First Line Number.
    """

    result = {}

    with bz2.open(file_path, "rb") as stream:

        block1 = stream.read(282)

        if len(block1) != 282:

            raise ValueError(
                "Block #1 tidak lengkap."
            )

        if block1[0] != 1:

            raise ValueError(
                "Header pertama bukan Block #1."
            )

        byte_order = get_byte_order(block1[5])

        block1_length = int.from_bytes(

            block1[1:3],

            byteorder=byte_order

        )

        total_blocks = int.from_bytes(

            block1[3:5],

            byteorder=byte_order

        )

        if block1_length < 282:

            raise ValueError(
                "Panjang Block #1 tidak valid."
            )

        if total_blocks < 7 or total_blocks > 20:

            raise ValueError(
                f"Jumlah header block tidak wajar: {total_blocks}"
            )

        if block1_length > 282:

            extra = stream.read(
                block1_length - 282
            )

            if len(extra) != block1_length - 282:

                raise ValueError(
                    "Ekstensi Block #1 tidak lengkap."
                )

        result["Byte Order"] = byte_order

        result["Total Header Block"] = total_blocks

        result["Block #1 Length"] = block1_length

        blocks = {}

        for _ in range(total_blocks - 1):

            prefix = stream.read(3)

            if len(prefix) != 3:

                raise ValueError(
                    "Header block terpotong."
                )

            block_number = prefix[0]

            block_length = int.from_bytes(

                prefix[1:3],

                byteorder=byte_order

            )

            if block_length < 3:

                raise ValueError(
                    f"Block #{block_number} memiliki panjang tidak valid."
                )

            payload = stream.read(
                block_length - 3
            )

            if len(payload) != block_length - 3:

                raise ValueError(
                    f"Block #{block_number} tidak lengkap."
                )

            blocks[block_number] = prefix + payload

    # --------------------------------------------------------
    # BLOCK #2
    # --------------------------------------------------------

    if 2 in blocks:

        block = blocks[2]

        if len(block) >= 11:

            result["Columns"] = int.from_bytes(

                block[3:7],

                byteorder=byte_order

            )

            result["Lines Per Segment"] = int.from_bytes(

                block[7:11],

                byteorder=byte_order

            )

    # --------------------------------------------------------
    # BLOCK #7
    # --------------------------------------------------------

    if 7 in blocks:

        block = blocks[7]

        result["Block 7 Length"] = int.from_bytes(

            block[1:3],

            byteorder=byte_order

        )

        if len(block) >= 7:

            result["Total Segments"] = block[3]

            result["Sequence"] = block[4]

            result["First Line"] = int.from_bytes(

                block[5:7],

                byteorder=byte_order

            )

    # --------------------------------------------------------
    # BLOCK #8
    # --------------------------------------------------------

    if 8 in blocks:

        block = blocks[8]

        result["Block 8 Length"] = int.from_bytes(

            block[1:3],

            byteorder=byte_order

        )

        result["Block 8 Available"] = True

    else:

        result["Block 8 Available"] = False

    return result


# ============================================================
# NOAA S3 LISTING
# ============================================================

def get_noaa_segments(observation_date, observation_time):

    prefix = (

        "AHI-L1b-FLDK/"

        f"{observation_date:%Y/%m/%d}/"

        f"{observation_time}/"

    )

    namespace = {

        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"

    }

    all_keys = []

    continuation_token = None

    session = requests.Session()

    while True:

        params = {

            "list-type": "2",

            "prefix": prefix

        }

        if continuation_token:

            params["continuation-token"] = continuation_token

        response = session.get(

            S3_BASE,

            params=params,

            timeout=REQUEST_TIMEOUT

        )

        response.raise_for_status()

        root = ET.fromstring(response.content)

        contents = root.findall(

            "s3:Contents",

            namespace

        )

        for item in contents:

            key = item.findtext(

                "s3:Key",

                default="",

                namespaces=namespace

            )

            if (

                key.endswith(".DAT.bz2")

                and BAND_MARKER in key

            ):

                all_keys.append(key)

        truncated = root.findtext(

            "s3:IsTruncated",

            default="false",

            namespaces=namespace

        )

        continuation_token = root.findtext(

            "s3:NextContinuationToken",

            default=None,

            namespaces=namespace

        )

        if truncated.lower() != "true":

            break

        if not continuation_token:

            break

    return sorted(set(all_keys))


# ============================================================
# DOWNLOAD SEGMENT
# ============================================================

def download_segment(key, folder):

    filename = key.rsplit("/", 1)[-1]

    destination = Path(folder) / filename

    if not destination.exists():

        response = requests.get(

            S3_BASE + key,

            timeout=180

        )

        response.raise_for_status()

        destination.write_bytes(
            response.content
        )

    return str(destination)


# ============================================================
# AMBIL NOMOR SEGMENT DARI NAMA FILE
# ============================================================

def get_filename_sequence(filename):

    match = re.search(

        r"_S(\d{2})(\d{2})\.DAT\.bz2$",

        filename

    )

    if not match:

        return None

    return (

        int(match.group(1)) * 100

        + int(match.group(2))

    )


# ============================================================
# VALIDASI SELURUH SEGMENT
# ============================================================

def validate_all_segments(paths):

    records = []

    errors = []

    for path in paths:

        try:

            metadata = read_hsd_header(path)

            metadata["Filename"] = Path(path).name

            metadata["Filename Sequence"] = (
                get_filename_sequence(
                    Path(path).name
                )
            )

            records.append(metadata)

        except Exception as error:

            errors.append(

                f"{Path(path).name}: {error}"

            )

    if not records:

        raise RuntimeError(
            "Tidak ada header segmen berhasil dibaca."
        )

    frame = pd.DataFrame(records)

    sequences = [

        int(x)

        for x in frame.get(

            "Sequence",

            pd.Series(dtype="float")

        ).dropna()

    ]

    first_lines = [

        int(x)

        for x in frame.get(

            "First Line",

            pd.Series(dtype="float")

        ).dropna()

    ]

    total_segments = [

        int(x)

        for x in frame.get(

            "Total Segments",

            pd.Series(dtype="float")

        ).dropna()

    ]

    expected = (

        max(total_segments)

        if total_segments

        else None

    )

    sequence_complete = False

    if expected is not None:

        sequence_complete = (

            sorted(set(sequences))

            == list(range(1, expected + 1))

        )

    summary = {

        "File ditemukan": len(paths),

        "Header berhasil dibaca": len(records),

        "Sequence unik": len(set(sequences)),

        "Total segmen Block #7": expected,

        "First Line tersedia": len(first_lines),

        "First Line berurutan": (

            first_lines == sorted(first_lines)

            if len(first_lines) > 1

            else None

        ),

        "Sequence lengkap": sequence_complete

    }

    return frame, summary, errors


# ============================================================
# SATPY GEOLOCATION ENGINE
# ============================================================

def run_satpy_validation(paths):

    from satpy import Scene

    scene = Scene(

        filenames=paths,

        reader="ahi_hsd"

    )

    scene.load(["B13"])

    dataset = scene["B13"]

    area = dataset.attrs.get("area")

    if area is None:

        raise RuntimeError(
            "Satpy tidak menyediakan AreaDefinition."
        )

    height = dataset.shape[-2]

    width = dataset.shape[-1]

    results = []

    for point in LANDMARKS:

        cols, rows = area.get_array_coordinates_from_lonlat(

            point["Longitude"],

            point["Latitude"]

        )

        col = float(cols)

        row = float(rows)

        inside = (

            0 <= col < width

            and 0 <= row < height

        )

        results.append({

            "Lokasi": point["Nama"],

            "Latitude": point["Latitude"],

            "Longitude": point["Longitude"],

            "Satpy Column 0-based": col,

            "Satpy Row 0-based": row,

            "Column Rounded": int(round(col)),

            "Row Rounded": int(round(row)),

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
# PERBANDINGAN DENGAN BASELINE V4.6.3
# ============================================================

def compare_v463_with_satpy(

    landmark_frame,

    observation_date,

    observation_time

):

    if (

        observation_date.strftime("%Y-%m-%d")

        != V463_BASELINE["Tanggal"]

        or observation_time != V463_BASELINE["Waktu"]

    ):

        return None

    muria = landmark_frame[

        landmark_frame["Lokasi"] == "Gunung Muria"

    ]

    if muria.empty:

        return None

    satpy = muria.iloc[0]

    # V4.6.3 CSV menggunakan indeks piksel HSD 1-based.
    # Satpy mengembalikan koordinat array 0-based.
    #
    # Konversi ini adalah asumsi konvensi indeks yang harus
    # diverifikasi sebelum menyimpulkan akurasi.

    hsd_col = (

        V463_BASELINE["Global_Column"] - 1

    )

    hsd_row = (

        V463_BASELINE["Global_Row"] - 1

    )

    satpy_col = float(

        satpy["Satpy Column 0-based"]

    )

    satpy_row = float(

        satpy["Satpy Row 0-based"]

    )

    delta_col = satpy_col - hsd_col

    delta_row = satpy_row - hsd_row

    delta_distance = (

        delta_col ** 2

        + delta_row ** 2

    ) ** 0.5

    return pd.DataFrame([{

        "V4.6.3 Column 0-based": hsd_col,

        "Satpy Column 0-based": satpy_col,

        "Delta Column Pixel": delta_col,

        "V4.6.3 Row 0-based": hsd_row,

        "Satpy Row 0-based": satpy_row,

        "Delta Row Pixel": delta_row,

        "Total Pixel Difference": delta_distance

    }])


# ============================================================
# DASHBOARD
# ============================================================

st.title(

    "🛰️ MURIA TWILIGHT WATCH V4.7.0"

)

st.caption(

    "Independent Geolocation Validation"

)

st.markdown(

    """

    **Himawari-9 B13 Satellite Navigation Validation**

    Pengujian metadata HSD, segment sequence, dan koordinat
    geografis menggunakan Satpy/Pyresample.

    """

)


# ============================================================
# SIDEBAR
# ============================================================

with st.sidebar:

    st.header("Pengaturan Observasi")

    selected_date = st.date_input(

        "Tanggal UTC",

        value=dt.date(2026, 12, 27)

    )

    time_options = [

        f"{hour:02d}{minute:02d}"

        for hour in range(24)

        for minute in (0, 10, 20, 30, 40, 50)

    ]

    selected_time = st.selectbox(

        "Waktu UTC",

        time_options,

        index=99

    )

    st.markdown("---")

    st.write("Satellite: Himawari-9")

    st.write("Area: FLDK")

    st.write("Band: B13")

    st.write("Resolution: R20")

    st.markdown("---")

    start = st.button(

        "JALANKAN VALIDASI V4.7",

        type="primary",

        use_container_width=True

    )


# ============================================================
# INFORMASI BASELINE
# ============================================================

with st.expander("Baseline V4.6.3 - Gunung Muria"):

    st.json({

        "Latitude": V463_BASELINE["Latitude"],

        "Longitude": V463_BASELINE["Longitude"],

        "Global Row": V463_BASELINE["Global_Row"],

        "Global Column": V463_BASELINE["Global_Column"],

        "Target Segment": V463_BASELINE["Target_Segment"],

        "First Line": V463_BASELINE["First_Line"]

    })


# ============================================================
# PROSES VALIDASI
# ============================================================

if start:

    try:

        observation_label = (

            f"{selected_date:%Y-%m-%d} "

            f"{selected_time[:2]}:"

            f"{selected_time[2:]} UTC"

        )

        st.subheader("1. Pencarian Data NOAA")

        with st.spinner(

            "Mengambil daftar segmen B13 dari NOAA S3..."

        ):

            keys = get_noaa_segments(

                selected_date,

                selected_time

            )

        if not keys:

            st.error(

                "Tidak ditemukan file B13 FLDK R20."

            )

            st.stop()

        st.success(

            f"File segmen ditemukan: {len(keys)}"

        )

        # ----------------------------------------------------
        # TEMPORARY DOWNLOAD
        # ----------------------------------------------------

        with tempfile.TemporaryDirectory(

            prefix="muria_v47_"

        ) as temp_dir:

            paths = []

            progress = st.progress(

                0,

                text="Mengunduh segmen HSD..."

            )

            for index, key in enumerate(

                keys,

                start=1

            ):

                path = download_segment(

                    key,

                    temp_dir

                )

                paths.append(path)

                progress.progress(

                    int(index * 100 / len(keys)),

                    text=(

                        f"Mengunduh segmen "

                        f"{index}/{len(keys)}"

                    )

                )

            progress.empty()

            # ------------------------------------------------
            # HEADER VALIDATION
            # ------------------------------------------------

            st.subheader(

                "2. Validasi Metadata Seluruh Segmen"

            )

            with st.spinner(

                "Membaca Block #7 seluruh segmen..."

            ):

                segment_frame, summary, errors = (

                    validate_all_segments(paths)

                )

            col1, col2, col3 = st.columns(3)

            col1.metric(

                "File ditemukan",

                summary["File ditemukan"]

            )

            col2.metric(

                "Header berhasil dibaca",

                summary["Header berhasil dibaca"]

            )

            col3.metric(

                "Sequence unik",

                summary["Sequence unik"]

            )

            st.json(summary)

            display_columns = [

                column

                for column in [

                    "Filename",

                    "Filename Sequence",

                    "Sequence",

                    "Total Segments",

                    "First Line",

                    "Lines Per Segment",

                    "Columns",

                    "Block 7 Length",

                    "Block 8 Length",

                    "Byte Order"

                ]

                if column in segment_frame.columns

            ]

            st.dataframe(

                segment_frame[display_columns],

                use_container_width=True,

                hide_index=True

            )

            if errors:

                with st.expander(

                    f"Kesalahan Header ({len(errors)})"

                ):

                    st.code(

                        "\n".join(errors)

                    )

            complete = (

                summary["Total segmen Block #7"] is not None

                and summary["Header berhasil dibaca"]

                == summary["Total segmen Block #7"]

                and summary["Sequence lengkap"]

            )

            if complete:

                st.success(

                    "Pemeriksaan jumlah segmen dan sequence konsisten."

                )

            else:

                st.warning(

                    "Kelengkapan seluruh segmen belum dapat dipastikan."

                )

            # ------------------------------------------------
            # SATPY VALIDATION
            # ------------------------------------------------

            st.subheader(

                "3. Validasi Geolokasi Menggunakan Satpy"

            )

            try:

                with st.spinner(

                    "Memuat seluruh segmen menggunakan Satpy..."

                ):

                    satpy_metadata, landmark_frame = (

                        run_satpy_validation(paths)

                    )

                st.success(

                    "Satpy berhasil memuat data B13."

                )

                st.write("Informasi Raster Satpy")

                st.json(satpy_metadata)

                st.write("Koordinat Landmark")

                st.dataframe(

                    landmark_frame,

                    use_container_width=True,

                    hide_index=True

                )

                # ------------------------------------------------
                # CSV EXPORT
                # ------------------------------------------------

                st.download_button(

                    "UNDUH CSV KOORDINAT LANDMARK",

                    landmark_frame.to_csv(

                        index=False

                    ).encode("utf-8-sig"),

                    file_name="muria_v47_landmarks.csv",

                    mime="text/csv"

                )

                # ------------------------------------------------
                # V4.6.3 COMPARISON
                # ------------------------------------------------

                st.subheader(

                    "4. Perbandingan Dengan V4.6.3"

                )

                comparison = compare_v463_with_satpy(

                    landmark_frame,

                    selected_date,

                    selected_time

                )

                if comparison is not None:

                    st.dataframe(

                        comparison,

                        use_container_width=True,

                        hide_index=True

                    )

                    st.caption(

                        "Selisih dihitung dengan asumsi koordinat global "

                        "V4.6.3 adalah 1-based dan koordinat array Satpy "

                        "adalah 0-based. Konvensi pusat piksel tetap harus "

                        "diverifikasi sebelum menyimpulkan hasil."

                    )

                else:

                    st.info(

                        "Perbandingan V4.6.3 hanya tersedia untuk "

                        "observasi 27 Desember 2026 pukul 16:30 UTC."

                    )

            except Exception as satpy_error:

                st.error(

                    "Validasi Satpy gagal."

                )

                st.exception(satpy_error)

                st.warning(

                    "Pastikan Satpy, Pyresample, dan reader ahi_hsd "

                    "tersedia pada environment aplikasi."

                )

            # ------------------------------------------------
            # LIMITATIONS
            # ------------------------------------------------

            st.subheader(

                "5. Status Validasi"

            )

            st.warning(

                """

                V4.7 melakukan pemeriksaan metadata seluruh segmen

                dan menggunakan Satpy sebagai mesin navigasi pembanding.

                Namun:

                1. Block #8 belum diterapkan sebagai koreksi manual.

                2. Validasi GNSS atau titik kontrol survei belum dilakukan.

                3. Validasi garis pantai belum dilakukan.

                4. Selisih piksel perlu diperiksa terhadap konvensi indeks

                   dan pusat piksel.

                5. Round-trip matematis bukan bukti akurasi absolut.

                """

            )

    except requests.RequestException as error:

        st.error(

            "Koneksi atau pengunduhan NOAA S3 gagal."

        )

        st.exception(error)

    except Exception as error:

        st.error(

            "Terjadi kesalahan pada proses V4.7."

        )

        st.exception(error)


# ============================================================
# HALAMAN AWAL
# ============================================================

else:

    st.info(

        "Pilih tanggal dan waktu UTC, kemudian tekan "

        "JALANKAN VALIDASI V4.7."

    )

    st.markdown(

        """

        ### Modul V4.7

        - NOAA Himawari-9 B13 data retrieval.
        - HSD Block #7 segment validation.
        - First Line Number inspection.
        - Satpy independent geolocation.
        - Six geographic landmark tests.
        - V4.6.3 coordinate comparison.
        - CSV diagnostic export.

        """

    )

    st.markdown(

        """

        **Versi pembanding:**

        V4.6.3 - HSD Geolocation Engine

        **Versi pengujian:**

        V4.7.0 - Independent Validation

        """

    )
