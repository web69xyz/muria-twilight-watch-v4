import streamlit as st
import requests, bz2, struct, pandas as pd, math, tempfile, os, re, numpy as np
from datetime import datetime, timezone
from xml.etree import ElementTree

st.set_page_config(page_title="Muria Twilight Watch V4.7.4", page_icon="🛰️", layout="wide")
st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.7.4 — PROJECTION-TO-PIXEL RECONCILIATION")
st.info("Audit metadata HSD, rekonsiliasi proyeksi geografis ke indeks raster Satpy, enam landmark, dan baseline V4.6.3.")

NOAA_URL = "https://noaa-himawari9.s3.amazonaws.com/"
REQUEST_TIMEOUT = 180
V463_BASELINE = {
    "date": "2026-12-27", "time": "1630", "latitude": -6.6689, "longitude": 110.90442,
    "global_row": 2756.7429061801054, "global_column": 2723.7533762495937,
    "target_segment": 6, "first_line": 2751
}
LANDMARKS = [
    {"name": "Gunung Muria", "lat": -6.6689, "lon": 110.90442},
    {"name": "Kudus", "lat": -6.8048, "lon": 110.8405},
    {"name": "Jepara", "lat": -6.5889, "lon": 110.6680},
    {"name": "Semarang", "lat": -6.9667, "lon": 110.4167},
    {"name": "Yogyakarta", "lat": -7.7956, "lon": 110.3695},
    {"name": "Surabaya", "lat": -7.2575, "lon": 112.7521}
]

def read_exact(f, n):
    data = f.read(n)
    if len(data) != n:
        raise ValueError(f"Header tidak lengkap: diminta {n} byte, diterima {len(data)}.")
    return data

def unpack_value(endian, fmt, data):
    return struct.unpack(endian + fmt, data)[0]

def safe_text(data):
    return data.decode("ascii", errors="replace").strip(" \x00")

def read_hsd_header(file_path):
    blocks = {}
    with open(file_path, "rb") as f:
        prefix = read_exact(f, 3)
        if prefix[0] != 1:
            raise ValueError("File tidak dimulai dengan HSD Block #1.")
        size = struct.unpack("<H", prefix[1:3])[0]
        if size < 230:
            raise ValueError("Panjang HSD Block #1 tidak valid.")
        b1 = prefix + read_exact(f, size - 3)
        byte_order = b1[5]
        if byte_order == 0:
            endian, endian_name = "<", "Little Endian"
        elif byte_order == 1:
            endian, endian_name = ">", "Big Endian"
        else:
            raise ValueError("Byte order HSD tidak dikenal.")
        total_blocks = unpack_value(endian, "H", b1[3:5])
        if not 7 <= total_blocks <= 20:
            raise ValueError(f"Jumlah block tidak valid: {total_blocks}")
        blocks[1] = b1
        for expected in range(2, total_blocks + 1):
            prefix = read_exact(f, 3)
            number, block_size = prefix[0], unpack_value(endian, "H", prefix[1:3])
            if number != expected:
                raise ValueError(f"Urutan block salah: diharapkan #{expected}, ditemukan #{number}.")
            if block_size < 3:
                raise ValueError(f"Panjang block #{number} tidak valid.")
            blocks[number] = prefix + read_exact(f, block_size - 3)
    for n in (1, 2, 3, 7):
        if n not in blocks:
            raise ValueError(f"HSD Block #{n} tidak ditemukan.")
    b1, b2, b3, b7 = blocks[1], blocks[2], blocks[3], blocks[7]
    if len(b2) < 10 or len(b3) < 83 or len(b7) < 7:
        raise ValueError("Salah satu block header wajib tidak lengkap.")
    nav = {
        "satellite": safe_text(b1[6:22]), "processing_center": safe_text(b1[22:38]),
        "area": safe_text(b1[38:42]), "byte_order": endian_name, "endian": endian,
        "total_blocks": total_blocks, "total_header_length": unpack_value(endian, "I", b1[226:230]),
        "bits_per_pixel": unpack_value(endian, "H", b2[3:5]),
        "columns": unpack_value(endian, "H", b2[5:7]), "lines": unpack_value(endian, "H", b2[7:9]),
        "compression_flag": b2[9], "projection_length": unpack_value(endian, "H", b3[1:3]),
        "sub_lon": unpack_value(endian, "d", b3[3:11]), "cfac": unpack_value(endian, "i", b3[11:15]),
        "lfac": unpack_value(endian, "i", b3[15:19]), "coff": unpack_value(endian, "f", b3[19:23]),
        "loff": unpack_value(endian, "f", b3[23:27]), "rs": unpack_value(endian, "d", b3[27:35]),
        "req": unpack_value(endian, "d", b3[35:43]), "rpol": unpack_value(endian, "d", b3[43:51]),
        "eccentricity_squared": unpack_value(endian, "d", b3[51:59]),
        "polar_ratio_squared": unpack_value(endian, "d", b3[59:67]),
        "equatorial_ratio_squared": unpack_value(endian, "d", b3[67:75]),
        "sd_coefficient": unpack_value(endian, "d", b3[75:83]),
        "segment_length": unpack_value(endian, "H", b7[1:3]), "total_segments": b7[3],
        "segment_sequence": b7[4], "first_line_number": unpack_value(endian, "H", b7[5:7]),
        "blocks": blocks
    }
    if nav["columns"] <= 0 or nav["lines"] <= 0:
        raise ValueError("Dimensi raster tidak valid.")
    if nav["cfac"] == 0 or nav["lfac"] == 0:
        raise ValueError("CFAC/LFAC tidak valid.")
    if not (nav["rs"] > nav["req"] > nav["rpol"] > 0):
        raise ValueError("Parameter radius satelit/Bumi tidak valid.")
    return nav

def get_noaa_segments(observation_time):
    prefix = f"AHI-L1b-FLDK/{observation_time.year:04d}/{observation_time.month:02d}/{observation_time.day:02d}/{observation_time.strftime('%H%M')}/"
    ns = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
    keys, token = [], None
    with requests.Session() as session:
        while True:
            params = {"list-type": "2", "prefix": prefix}
            if token:
                params["continuation-token"] = token
            response = session.get(NOAA_URL, params=params, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            root = ElementTree.fromstring(response.content)
            for item in root.findall(".//s3:Contents", ns):
                key = item.findtext("s3:Key", namespaces=ns)
                if key and "_B13_FLDK_R20_S" in key and key.endswith(".DAT.bz2"):
                    keys.append(key)
            truncated = root.findtext("s3:IsTruncated", default="false", namespaces=ns)
            token = root.findtext("s3:NextContinuationToken", default=None, namespaces=ns)
            if truncated.lower() != "true":
                break
            if not token:
                raise RuntimeError("Listing NOAA terpotong tetapi continuation token tidak tersedia.")
    return sorted(set(keys))

def download_hsd(key, folder):
    filename = key.rsplit("/", 1)[-1]
    compressed = os.path.join(folder, filename)
    raw = os.path.join(folder, filename.replace(".DAT.bz2", ".DAT"))
    with requests.get(NOAA_URL + key, timeout=REQUEST_TIMEOUT, stream=True) as response:
        response.raise_for_status()
        with open(compressed, "wb") as out:
            for chunk in response.iter_content(1024 * 1024):
                if chunk:
                    out.write(chunk)
    with bz2.open(compressed, "rb") as src, open(raw, "wb") as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)
    return raw, compressed

def segment_sequence_from_key(key):
    match = re.search(r"_S(\d{2})(\d{2})\.DAT\.bz2$", key)
    return int(match.group(1)) if match else None

def compare_navigation(ref, target):
    return {
        "Columns": ref["columns"] == target["columns"], "CFAC": ref["cfac"] == target["cfac"],
        "LFAC": ref["lfac"] == target["lfac"], "COFF": abs(ref["coff"] - target["coff"]) < 1e-5,
        "LOFF": abs(ref["loff"] - target["loff"]) < 1e-5,
        "Sub Longitude": abs(ref["sub_lon"] - target["sub_lon"]) < 1e-8,
        "Satellite": ref["satellite"].strip() == target["satellite"].strip(),
        "Area": ref["area"].strip() == target["area"].strip()
    }

def validate_all_segments(keys, folder):
    records, raw_paths, errors, reference = [], [], [], None
    progress = st.progress(0, text="Memeriksa header segmen...")
    for i, key in enumerate(keys, 1):
        filename = key.rsplit("/", 1)[-1]
        try:
            raw, _ = download_hsd(key, folder)
            nav = read_hsd_header(raw)
            raw_paths.append(raw)
            filename_seq = segment_sequence_from_key(key)
            if reference is None:
                reference = nav
            checks = compare_navigation(reference, nav)
            seq_ok = filename_seq == nav["segment_sequence"]
            b8 = nav["blocks"].get(8)
            records.append({
                "Filename": filename, "Filename Sequence": filename_seq,
                "Block #7 Sequence": nav["segment_sequence"], "Total Segments": nav["total_segments"],
                "First Line": nav["first_line_number"], "Lines Per Segment": nav["lines"],
                "Columns": nav["columns"], "Block #7 Length": nav["segment_length"],
                "Total Header Blocks": nav["total_blocks"], "Sequence Match": seq_ok,
                "Navigation Match": all(checks.values()), "Block #8 Present": b8 is not None,
                "Block #8 Length": len(b8) if b8 else 0, "Block #8 Hex": b8.hex() if b8 else "",
                "Status": "OK" if seq_ok and all(checks.values()) else "CHECK",
                "Navigation Checks": checks
            })
        except Exception as exc:
            errors.append({"Filename": filename, "Error": str(exc)})
        progress.progress(int(i * 100 / len(keys)), text=f"Memeriksa segmen {i}/{len(keys)}")
    progress.empty()
    return records, raw_paths, errors

def safe_scalar(value):
    array = np.ma.asarray(value)
    if array.size != 1:
        raise ValueError(f"Koordinat bukan scalar: {array.shape}")
    if np.ma.getmaskarray(array).any():
        raise ValueError("Koordinat merupakan masked value.")
    scalar = float(np.asarray(array.data).reshape(-1)[0])
    if not math.isfinite(scalar):
        raise ValueError("Koordinat tidak finite.")
    return scalar

def run_satpy_validation(raw_paths):
    from satpy import Scene
    if not raw_paths:
        raise RuntimeError("Tidak ada file HSD untuk Satpy.")
    scene = Scene(filenames=raw_paths, reader="ahi_hsd")
    scene.load(["B13"])
    dataset = scene["B13"]
    area = dataset.attrs.get("area")
    if area is None:
        raise RuntimeError("Satpy tidak menyediakan AreaDefinition.")
    height, width = int(dataset.shape[-2]), int(dataset.shape[-1])
    def attr(name, default="Tidak tersedia"):
        try:
            value = getattr(area, name)
            return str(value) if value is not None else default
        except Exception:
            return default
    # Keep numeric geometry values as well as display strings.  Pixel indices
    # are derived independently from the CRS + area extent, then compared with
    # Satpy's own get_array_coordinates_from_lonlat result.
    extent = tuple(float(v) for v in area.area_extent)
    xmin, ymin, xmax, ymax = extent
    pixel_size_x = float(area.pixel_size_x)
    pixel_size_y = float(area.pixel_size_y)
    metadata = {
        "Raster Width": width, "Raster Height": height, "Dataset Shape": str(dataset.shape),
        "Area ID": attr("area_id"), "CRS": attr("crs"), "Area Extent": str(extent),
        "Pixel Size X (m)": pixel_size_x, "Pixel Size Y (m)": pixel_size_y,
        "Extent Width (m)": xmax - xmin, "Extent Height (m)": ymax - ymin,
        "Extent Width / Raster Width": (xmax - xmin) / width,
        "Extent Height / Raster Height": (ymax - ymin) / height,
        "Projection Dictionary": attr("proj_dict")
    }
    results = []
    for point in LANDMARKS:
        result = {
            "Lokasi": point["name"], "Latitude": point["lat"], "Longitude": point["lon"],
            "Satpy Column 0-based": None, "Satpy Row 0-based": None,
            "Column Rounded": None, "Row Rounded": None, "Dalam Raster": False,
            "Status": "ERROR", "Error": ""
        }
        try:
            cols, rows = area.get_array_coordinates_from_lonlat(point["lon"], point["lat"])
            col, row = safe_scalar(cols), safe_scalar(rows)

            # Independent route: geographic lon/lat -> the AreaDefinition CRS,
            # then projected map coordinates -> array indices from area extent.
            # The -0.5 term expresses pixel-center indexing; we also retain the
            # edge-based alternative so the convention is visible, not hidden.
            from pyproj import Transformer
            transformer = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)
            map_x, map_y = transformer.transform(point["lon"], point["lat"])
            edge_col = (map_x - xmin) / pixel_size_x
            edge_row = (ymax - map_y) / pixel_size_y
            center_col = edge_col - 0.5
            center_row = edge_row - 0.5
            inside = 0 <= col < width and 0 <= row < height
            result.update({
                "Satpy Column 0-based": col, "Satpy Row 0-based": row,
                "Projected X (m)": float(map_x), "Projected Y (m)": float(map_y),
                "Extent Edge Column": float(edge_col), "Extent Edge Row": float(edge_row),
                "Extent Center Column": float(center_col), "Extent Center Row": float(center_row),
                "Delta Satpy-Extent Center Col": float(col - center_col),
                "Delta Satpy-Extent Center Row": float(row - center_row),
                "Column Rounded": int(round(col)), "Row Rounded": int(round(row)),
                "Dalam Raster": inside, "Status": "INSIDE" if inside else "OUTSIDE"
            })
        except Exception as exc:
            result["Error"] = str(exc)
        results.append(result)
    return metadata, pd.DataFrame(results)

def compare_v463(landmark_df, observation_datetime):
    if observation_datetime.strftime("%Y-%m-%d %H%M") != V463_BASELINE["date"] + " " + V463_BASELINE["time"]:
        return None
    muria = landmark_df[landmark_df["Lokasi"] == "Gunung Muria"]
    if muria.empty or muria.iloc[0]["Status"] == "ERROR":
        return None
    satpy = muria.iloc[0]
    satpy_col, satpy_row = float(satpy["Satpy Column 0-based"]), float(satpy["Satpy Row 0-based"])
    candidates = [
        ("A - HSD dikurangi 1", V463_BASELINE["global_column"] - 1, V463_BASELINE["global_row"] - 1),
        ("B - HSD tanpa pengurangan", V463_BASELINE["global_column"], V463_BASELINE["global_row"])
    ]
    rows = []
    for label, hcol, hrow in candidates:
        dc, dr = satpy_col - hcol, satpy_row - hrow
        rows.append({
            "Konvensi": label, "V4.6.3 Column": hcol, "Satpy Column": satpy_col,
            "Delta Column": dc, "V4.6.3 Row": hrow, "Satpy Row": satpy_row,
            "Delta Row": dr, "Selisih Total Pixel": math.hypot(dc, dr)
        })
    return pd.DataFrame(rows)

def audit_segment_continuity(records):
    ordered = sorted([r for r in records if r["Status"] == "OK"], key=lambda x: x["Block #7 Sequence"])
    audit = []
    for current, nxt in zip(ordered, ordered[1:]):
        for basis, step in (("Block #7 Segment Length", current["Block #7 Length"]),
                            ("Block #2 Lines", current["Lines Per Segment"])):
            expected = current["First Line"] + step
            delta = nxt["First Line"] - expected
            audit.append({
                "Dari Sequence": current["Block #7 Sequence"], "Ke Sequence": nxt["Block #7 Sequence"],
                "First Line Saat Ini": current["First Line"], "First Line Berikutnya": nxt["First Line"],
                "Basis Uji": basis, "Step": step, "First Line Berikutnya Diharapkan": expected,
                "Delta Aktual - Expected": delta,
                "Indikasi": "CONTIGUOUS" if delta == 0 else ("GAP" if delta > 0 else "OVERLAP")
            })
    seqs = [r["Block #7 Sequence"] for r in ordered]
    duplicates = sorted({s for s in seqs if seqs.count(s) > 1})
    return pd.DataFrame(audit), ordered, duplicates

with st.sidebar:
    st.header("Pengaturan Observasi")
    observation_date = st.date_input("Tanggal UTC", value=datetime(2026, 12, 27).date())
    observation_time = st.time_input("Waktu UTC", value=datetime.strptime("16:30", "%H:%M").time())
    st.divider()
    st.write("Satellite: Himawari-9")
    st.write("Area: FLDK | Band: B13 | Resolution: R20")
    run_button = st.button("🚀 JALANKAN VALIDASI V4.7.4", type="primary", use_container_width=True)

with st.expander("Baseline V4.6.3 - Gunung Muria"):
    st.json(V463_BASELINE)

if run_button:
    obs = datetime.combine(observation_date, observation_time).replace(tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory(prefix="muria_v474_") as temp_dir:
        try:
            st.header("1. Pencarian Data NOAA")
            with st.spinner("Mengambil daftar file NOAA S3..."):
                keys = get_noaa_segments(obs)
            st.metric("File Segmen Ditemukan", len(keys))
            if not keys:
                st.error("Data B13 FLDK R20 tidak ditemukan.")
                st.stop()

            st.header("2. Validasi Metadata Seluruh Segmen")
            records, raw_paths, errors = validate_all_segments(keys, temp_dir)
            if records:
                segment_df = pd.DataFrame(records)
                display_cols = ["Filename", "Filename Sequence", "Block #7 Sequence", "Total Segments",
                                "First Line", "Lines Per Segment", "Columns", "Block #7 Length",
                                "Total Header Blocks", "Sequence Match", "Navigation Match", "Status"]
                st.dataframe(segment_df[display_cols], use_container_width=True, hide_index=True)
            if errors:
                st.error(f"{len(errors)} segmen gagal diperiksa.")
                st.dataframe(pd.DataFrame(errors), use_container_width=True, hide_index=True)
            if not records:
                st.error("Tidak ada header segmen berhasil dibaca.")
                st.stop()

            st.header("3. Ringkasan Validasi dan Audit Block #7")
            valid_count = sum(r["Status"] == "OK" for r in records)
            totals = {r["Total Segments"] for r in records}
            expected_total = next(iter(totals)) if len(totals) == 1 else None
            audit_df, ordered, duplicates = audit_segment_continuity(records)
            actual_sequences = sorted(r["Block #7 Sequence"] for r in ordered)
            sequence_complete = expected_total is not None and actual_sequences == list(range(1, expected_total + 1))
            c1, c2, c3 = st.columns(3)
            c1.metric("Header Berhasil", len(records))
            c2.metric("Header Gagal", len(errors))
            c3.metric("Sequence + Navigasi OK", valid_count)
            st.write("Total segmen menurut Block #7:", expected_total)
            st.write("Sequence lengkap:", sequence_complete)
            st.write("Sequence duplikat:", duplicates if duplicates else "Tidak terdeteksi")
            st.subheader("Audit First Line Number — dua basis uji")
            if not audit_df.empty:
                st.dataframe(audit_df, use_container_width=True, hide_index=True)
                st.download_button("⬇️ DOWNLOAD CSV AUDIT BLOCK #7",
                                   audit_df.to_csv(index=False).encode("utf-8-sig"),
                                   "muria_v474_block7_continuity.csv", "text/csv")
            else:
                st.info("Belum cukup dua segmen valid untuk audit kesinambungan.")

            st.header("4. Pemeriksaan HSD Block #8")
            block8_df = pd.DataFrame([{
                "Filename": r["Filename"], "Sequence": r["Block #7 Sequence"],
                "Block #8 Present": r["Block #8 Present"], "Block #8 Length": r["Block #8 Length"],
                "Block #8 Hex": r["Block #8 Hex"]
            } for r in records])
            st.dataframe(block8_df.drop(columns=["Block #8 Hex"]), use_container_width=True, hide_index=True)
            st.info("Block #8 masih berupa pemeriksaan keberadaan, panjang, dan byte mentah; belum diterjemahkan atau diterapkan sebagai koreksi navigasi.")
            st.download_button("⬇️ DOWNLOAD CSV BLOCK #8", block8_df.to_csv(index=False).encode("utf-8-sig"),
                               "muria_v474_block8_inspection.csv", "text/csv")

            st.header("5. Satpy Geolocation dan Rekonsiliasi Proyeksi")
            try:
                with st.spinner("Satpy sedang memuat raster B13..."):
                    satpy_metadata, landmark_df = run_satpy_validation(raw_paths)
                st.success("Satpy berhasil memproses data B13.")
                st.subheader("Diagnostik Raster / AreaDefinition")
                st.json(satpy_metadata)
                st.subheader("Koordinat Enam Landmark")
                st.dataframe(landmark_df, use_container_width=True, hide_index=True)
                st.subheader("Diagnostik Koordinat Numerik")
                for _, r in landmark_df.iterrows():
                    st.write(f"**{r['Lokasi']}** — Status: {r['Status']} | Column: {r['Satpy Column 0-based']} | Row: {r['Satpy Row 0-based']} | Error: {r['Error']}")
                st.download_button("⬇️ DOWNLOAD CSV LANDMARK SATPY",
                                   landmark_df.to_csv(index=False).encode("utf-8-sig"),
                                   "muria_v474_satpy_landmarks.csv", "text/csv")

                st.subheader("Uji Konsistensi Satpy vs Transformasi CRS + Area Extent")
                st.caption(
                    "Kolom/row Extent Center dihitung dari proyeksi EPSG:4326 ke CRS AreaDefinition, "
                    "lalu dipetakan melalui area_extent dan pixel size. Ini menguji konsistensi "
                    "geometri raster, bukan validasi GNSS atau kebenaran absolut navigasi satelit."
                )
                reconciliation_cols = [
                    "Lokasi", "Satpy Column 0-based", "Extent Center Column",
                    "Delta Satpy-Extent Center Col", "Satpy Row 0-based",
                    "Extent Center Row", "Delta Satpy-Extent Center Row",
                    "Projected X (m)", "Projected Y (m)", "Status", "Error"
                ]
                st.dataframe(landmark_df[reconciliation_cols], use_container_width=True, hide_index=True)
                st.download_button(
                    "⬇️ DOWNLOAD CSV REKONSILIASI PROYEKSI",
                    landmark_df.to_csv(index=False).encode("utf-8-sig"),
                    "muria_v474_projection_reconciliation.csv", "text/csv"
                )

                st.header("6. Perbandingan Pixel V4.6.3 vs Satpy")
                comparison_df = compare_v463(landmark_df, obs)
                if comparison_df is not None:
                    st.dataframe(comparison_df, use_container_width=True, hide_index=True)
                    st.download_button("⬇️ DOWNLOAD CSV PERBANDINGAN MURIA",
                                       comparison_df.to_csv(index=False).encode("utf-8-sig"),
                                       "muria_v474_pixel_comparison.csv", "text/csv")
                    st.warning("Dua konvensi indeks hanya kandidat. Selisih terkecil tidak membuktikan konvensi yang benar.")
                else:
                    st.info("Perbandingan hanya tersedia untuk 27 Desember 2026 pukul 16:30 UTC dan jika koordinat Muria berhasil diekstrak.")
            except Exception as exc:
                st.error("Proses validasi Satpy gagal.")
                st.exception(exc)

            st.header("7. Ekspor Laporan Validasi")
            segment_export = pd.DataFrame([{
                "Filename": r["Filename"], "Filename Sequence": r["Filename Sequence"],
                "Block #7 Sequence": r["Block #7 Sequence"], "Total Segments": r["Total Segments"],
                "First Line": r["First Line"], "Lines Per Segment": r["Lines Per Segment"],
                "Columns": r["Columns"], "Block #7 Length": r["Block #7 Length"],
                "Sequence Match": r["Sequence Match"], "Navigation Match": r["Navigation Match"],
                "Block #8 Present": r["Block #8 Present"], "Block #8 Length": r["Block #8 Length"],
                "Status": r["Status"]
            } for r in records])
            st.download_button("⬇️ DOWNLOAD CSV VALIDASI SEGMEN",
                               segment_export.to_csv(index=False).encode("utf-8-sig"),
                               "muria_v474_segment_validation.csv", "text/csv")

            st.header("8. Status Validasi V4.7.4")
            if len(records) == len(keys) and not errors and valid_count == len(records) and sequence_complete:
                st.success("Seluruh header terbaca, metadata konsisten, dan sequence lengkap. Audit kesinambungan First Line tetap perlu ditinjau terpisah.")
            else:
                st.warning("Validasi metadata belum lengkap. Periksa tabel diagnostik.")
            st.warning("""
BATASAN ILMIAH V4.7.4

1. Rekonsiliasi CRS + area_extent menguji konsistensi pemetaan raster, bukan bukti GNSS independen.
2. Selisih piksel tidak membuktikan akurasi geolokasi absolut.
3. Konvensi indeks HSD dan Satpy belum dipastikan.
4. Block #8 belum diterjemahkan menjadi koreksi navigasi.
5. Validasi coastline dan GNSS belum dilakukan.
6. DN raster belum didekodekan untuk uji visual landmark.
7. Audit First Line menampilkan dua hipotesis langkah; hasilnya diagnostik, bukan keputusan standar.\n8. Transformasi CRS + area_extent memakai konvensi pixel-center (-0.5); delta ditampilkan agar asumsi ini dapat diperiksa.
""")
        except Exception as exc:
            st.error(f"PROSES V4.7.4 GAGAL: {exc}")
            st.exception(exc)
else:
    st.info("Pilih tanggal dan waktu UTC, kemudian jalankan validasi V4.7.4.")
    st.markdown("""
### Modul V4.7.4
- NOAA S3 retrieval dengan pagination.
- HSD Block #1 sampai seluruh block header.
- Validasi Block #7 dan audit kesinambungan First Line.
- Pemeriksaan mentah Block #8.
- Konsistensi metadata navigasi antarsegmen.
- Satpy B13 dan enam geographic landmarks.
- Diagnostik CRS, area extent, pixel size, shape, dan projection dictionary.\n- Rekonsiliasi koordinat Satpy dengan proyeksi CRS + area extent secara terpisah.
- Perbandingan pixel baseline V4.6.3 dengan dua kandidat indeks.
- Ekspor CSV diagnostik.
""")
st.divider()
st.caption("MURIA TWILIGHT WATCH V4.7.4 | Himawari-9 B13 | Projection-to-Pixel Reconciliation")
