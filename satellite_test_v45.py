import streamlit as st
import requests
import bz2
import struct
import re
import pandas as pd

from datetime import datetime, timezone


# ============================================================
# MURIA TWILIGHT WATCH
# V4.5.1 - HSD HEADER VALIDATION
# ============================================================

st.set_page_config(
    page_title="Muria Twilight Watch V4.5.1",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.5.1 - HSD Header Validation")

st.write(
    "Pemeriksaan identitas satelit dan parameter "
    "navigasi asli dari Himawari Standard Data."
)

st.info(
    "Versi ini berfokus pada validasi header HSD. "
    "Belum mengukur akurasi geolokasi absolut."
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


# ============================================================
# PEMBACAAN HEADER HSD
# ============================================================

def read_exact(response, length):
    data = response.read(length)

    if len(data) != length:
        raise ValueError(
            f"Header tidak lengkap. "
            f"Dibutuhkan {length} byte, "
            f"diterima {len(data)} byte."
        )

    return data


def read_hsd_navigation(path):

    with open(path, "rb") as file:

        # ----------------------------------------------------
        # BLOCK 1 - BASIC INFORMATION
        # ----------------------------------------------------

        basic = read_exact(file, 282)

        if basic[0] != 1:
            raise ValueError(
                "Header block pertama bukan block #1."
            )

        byte_order = basic[5]

        if byte_order == 0:
            endian = "<"
            endian_name = "Little Endian"

        elif byte_order == 1:
            endian = ">"
            endian_name = "Big Endian"

        else:
            raise ValueError(
                f"Byte order tidak dikenal: {byte_order}"
            )

        basic_length = struct.unpack(
            endian + "H",
            basic[1:3]
        )[0]

        total_blocks = struct.unpack(
            endian + "H",
            basic[3:5]
        )[0]

        # POSISI BYTE SESUAI DOKUMENTASI JMA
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

        observation_timeline = struct.unpack(
            endian + "H",
            basic[42:44]
        )[0]

        total_header_length = struct.unpack(
            endian + "I",
            basic[226:230]
        )[0]

        # ----------------------------------------------------
        # BLOCK 2 - DATA INFORMATION
        # ----------------------------------------------------

        data_block = read_exact(file, 50)

        if data_block[0] != 2:
            raise ValueError(
                "Header block kedua bukan block #2."
            )

        data_length = struct.unpack(
            endian + "H",
            data_block[1:3]
        )[0]

        bits_per_pixel = struct.unpack(
            endian + "H",
            data_block[3:5]
        )[0]

        columns = struct.unpack(
            endian + "H",
            data_block[5:7]
        )[0]

        lines = struct.unpack(
            endian + "H",
            data_block[7:9]
        )[0]

        compression_flag = data_block[9]

        # ----------------------------------------------------
        # BLOCK 3 - PROJECTION INFORMATION
        # ----------------------------------------------------

        projection = read_exact(file, 127)

        if projection[0] != 3:
            raise ValueError(
                "Header block ketiga bukan block #3."
            )

        projection_length = struct.unpack(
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

        return {
            "satellite": satellite,
            "processing_center": processing_center,
            "area": area,
            "byte_order": endian_name,
            "total_blocks": total_blocks,
            "basic_length": basic_length,
            "data_length": data_length,
            "projection_length": projection_length,
            "total_header_length": total_header_length,
            "observation_timeline": observation_timeline,
            "bits_per_pixel": bits_per_pixel,
            "columns": columns,
            "lines": lines,
            "compression_flag": compression_flag,
            "sub_lon": sub_lon,
            "cfac": cfac,
            "lfac": lfac,
            "coff": coff,
            "loff": loff
        }


# ============================================================
# DOWNLOAD DATA DARI NOAA S3
# ============================================================

def get_noaa_segments(date_utc, time_utc):

    year = date_utc.year
    month = date_utc.month
    day = date_utc.day

    hour = time_utc.strftime("%H%M")

    prefix = (
        f"AHI-L1b-FLDK/"
        f"{year:04d}/{month:02d}/{day:02d}/"
        f"{hour}/"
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

    from xml.etree import ElementTree

    root = ElementTree.fromstring(response.content)

    namespace = {
        "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
    }

    keys = []

    for item in root.findall(".//s3:Contents", namespace):

        key = item.findtext("s3:Key", namespaces=namespace)

        if key:
            if (
                "_B13_FLDK_R20_S" in key
                and key.endswith(".DAT.bz2")
            ):
                keys.append(key)

    return sorted(keys)


# ============================================================
# DOWNLOAD DAN DEKOMPRESI HEADER
# ============================================================

def download_header(key):

    url = NOAA_URL + key

    response = requests.get(
        url,
        timeout=120
    )

    response.raise_for_status()

    decompressed = bz2.decompress(
        response.content
    )

    import tempfile

    temp_file = tempfile.NamedTemporaryFile(
        suffix=".DAT",
        delete=False
    )

    temp_file.write(decompressed)
    temp_file.close()

    return temp_file.name


# ============================================================
# INPUT WAKTU OBSERVASI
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
).replace(tzinfo=timezone.utc)

st.write(
    "Waktu pengamatan UTC:",
    observation_datetime.strftime(
        "%Y-%m-%d %H:%M UTC"
    )
)


# ============================================================
# EKSEKUSI
# ============================================================

if st.button(
    "JALANKAN PEMERIKSAAN HSD",
    type="primary",
    use_container_width=True
):

    try:

        # ----------------------------------------------------
        # STEP 1
        # ----------------------------------------------------

        st.header("2. Koneksi NOAA")

        with st.spinner(
            "Menghubungkan ke NOAA..."
        ):

            segments = get_noaa_segments(
                observation_date,
                observation_time
            )

        st.write(
            f"Segmen B13 ditemukan: "
            f"{len(segments)}/10"
        )

        if len(segments) == 0:
            st.error(
                "Tidak ditemukan data B13 "
                "pada waktu pengamatan tersebut."
            )
            st.stop()

        if len(segments) != 10:
            st.warning(
                "Jumlah segmen tidak lengkap. "
                "Pemeriksaan header tetap dapat dilanjutkan "
                "menggunakan segmen yang tersedia."
            )

        # ----------------------------------------------------
        # STEP 2
        # ----------------------------------------------------

        st.header("3. Download Header HSD")

        first_segment = segments[0]

        st.write(
            "File yang digunakan:",
            first_segment.split("/")[-1]
        )

        with st.spinner(
            "Mengunduh dan membuka file HSD..."
        ):

            local_file = download_header(
                first_segment
            )

        st.success(
            "Download dan dekompresi berhasil."
        )

        # ----------------------------------------------------
        # STEP 3
        # ----------------------------------------------------

        st.header("4. Pembacaan Parameter Navigasi")

        with st.spinner(
            "Membaca header HSD..."
        ):

            navigation = read_hsd_navigation(
                local_file
            )

        st.success(
            "Header navigasi berhasil dibaca."
        )

        # ----------------------------------------------------
        # STEP 4
        # ----------------------------------------------------

        st.header("5. Identitas Satelit")

        st.write(
            "Nama satelit asli:",
            repr(navigation["satellite"])
        )

        st.write(
            "Pusat pemrosesan:",
            repr(navigation["processing_center"])
        )

        st.write(
            "Area pengamatan:",
            repr(navigation["area"])
        )

        st.write(
            "Byte order:",
            navigation["byte_order"]
        )

        # ----------------------------------------------------
        # STEP 5
        # ----------------------------------------------------

        st.header("6. Parameter Header")

        parameter_data = [
            ["Nama satelit", navigation["satellite"]],
            ["Pusat pemrosesan", navigation["processing_center"]],
            ["Area pengamatan", navigation["area"]],
            ["Byte order", navigation["byte_order"]],
            ["Jumlah header block", navigation["total_blocks"]],
            ["Panjang basic block", navigation["basic_length"]],
            ["Panjang data block", navigation["data_length"]],
            ["Panjang projection block", navigation["projection_length"]],
            ["Total panjang header", navigation["total_header_length"]],
            ["Waktu observasi", navigation["observation_timeline"]],
            ["Bit per pixel", navigation["bits_per_pixel"]],
            ["Jumlah kolom", navigation["columns"]],
            ["Jumlah baris", navigation["lines"]],
            ["Compression flag", navigation["compression_flag"]],
            ["Longitude satelit", navigation["sub_lon"]],
            ["CFAC", navigation["cfac"]],
            ["LFAC", navigation["lfac"]],
            ["COFF", navigation["coff"]],
            ["LOFF", navigation["loff"]]
        ]

        parameter_df = pd.DataFrame(
            parameter_data,
            columns=["Parameter", "Nilai"]
        )

        st.dataframe(
            parameter_df,
            use_container_width=True,
            hide_index=True
        )

        # ----------------------------------------------------
        # STEP 6
        # ----------------------------------------------------

        st.header("7. Pemeriksaan Parameter")

        checks = {

            "Nama satelit Himawari-9":
                navigation["satellite"].strip().lower()
                == "himawari-9",

            "Longitude satelit":
                abs(
                    navigation["sub_lon"] - 140.7
                ) < 0.01,

            "CFAC tersedia":
                navigation["cfac"] != 0,

            "LFAC tersedia":
                navigation["lfac"] != 0,

            "COFF tersedia":
                navigation["coff"] != 0,

            "LOFF tersedia":
                navigation["loff"] != 0,

            "Basic block valid":
                navigation["basic_length"] == 282,

            "Data block valid":
                navigation["data_length"] == 50,

            "Projection block valid":
                navigation["projection_length"] == 127,

            "Dimensi data tersedia":
                navigation["columns"] > 0
                and navigation["lines"] > 0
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
        total = len(checks)

        st.metric(
            "Pemeriksaan berhasil",
            f"{passed}/{total}"
        )

        if passed == total:

            st.success(
                "Seluruh pemeriksaan header berhasil."
            )

        else:

            st.warning(
                "Masih terdapat parameter yang "
                "memerlukan pemeriksaan."
            )

        # ----------------------------------------------------
        # STEP 7
        # ----------------------------------------------------

        st.header("8. Referensi Lokasi Gunung Muria")

        st.write(
            "Latitude:",
            MURIA_LAT
        )

        st.write(
            "Longitude:",
            MURIA_LON
        )

        st.info(
            "Koordinat ini merupakan titik referensi "
            "Gunung Muria. Versi ini belum menghitung "
            "posisi piksel Muria dari navigasi HSD."
        )

        # ----------------------------------------------------
        # STEP 8
        # ----------------------------------------------------

        st.header("9. Status Validasi")

        st.write(
            "Pembacaan header HSD: BERHASIL"
        )

        st.write(
            "Pemeriksaan parameter navigasi:",
            f"{passed}/{total}"
        )

        st.warning(
            """
            CATATAN ILMIAH:

            Keberhasilan membaca header tidak otomatis
            membuktikan akurasi geolokasi.

            Perbandingan parameter HSD dengan Satpy
            juga belum menjadi pengujian independen
            terhadap posisi geografis absolut.

            Tahap berikutnya membutuhkan perhitungan
            navigasi piksel dan pembanding geografis
            eksternal seperti landmark atau garis pantai.
            """
        )

        st.caption(
            "MURIA TWILIGHT WATCH V4.5.1 | "
            "HSD Header Validation"
        )

    except Exception as error:

        st.error(
            "Terjadi kesalahan saat pemeriksaan."
        )

        st.exception(error)

        st.info(
            "Catat pesan kesalahan ini untuk "
            "perbaikan versi berikutnya."
        )
