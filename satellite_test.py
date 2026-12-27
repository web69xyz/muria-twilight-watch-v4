import streamlit as st
import requests
import xml.etree.ElementTree as ET

from datetime import datetime, timedelta, timezone

st.set_page_config(
    page_title="Muria Twilight Watch V4",
    page_icon="🛰️",
    layout="wide"
)

st.title("🛰️ MURIA TWILIGHT WATCH")
st.subheader("V4.0 — Himawari-9 Data Discovery")

st.info(
    "Pencarian arsip citra satelit NOAA "
    "Himawari-9 kanal B13."
)

BUCKET_URL = "https://noaa-himawari9.s3.amazonaws.com/"

NAMESPACE = {
    "s3": "http://s3.amazonaws.com/doc/2006-03-01/"
}


def get_satellite_data():

    session = requests.Session()
    all_files = []

    now = datetime.now(timezone.utc)

    for day_offset in range(3):

        target_date = now - timedelta(days=day_offset)

        prefix = (
            "AHI-L1b-FLDK/"
            + target_date.strftime("%Y/%m/%d/")
        )

        continuation_token = None

        while True:

            params = {
                "list-type": "2",
                "prefix": prefix,
                "max-keys": "1000"
            }

            if continuation_token:
                params["continuation-token"] = continuation_token

            response = session.get(
                BUCKET_URL,
                params=params,
                timeout=30
            )

            response.raise_for_status()

            root = ET.fromstring(response.content)

            for item in root.findall("s3:Contents", NAMESPACE):

                key = item.findtext("s3:Key", default="", namespaces=NAMESPACE)

                modified = item.findtext(
                    "s3:LastModified",
                    default="",
                    namespaces=NAMESPACE
                )

                size = item.findtext(
                    "s3:Size",
                    default="0",
                    namespaces=NAMESPACE
                )

                if "_B13_FLDK_" in key and key.endswith(".DAT.bz2"):

                    all_files.append({
                        "Key": key,
                        "Last Modified": modified,
                        "Size (MB)": round(int(size) / 1048576, 2)
                    })

            truncated = root.findtext(
                "s3:IsTruncated",
                default="false",
                namespaces=NAMESPACE
            )

            if truncated.lower() != "true":
                break

            continuation_token = root.findtext(
                "s3:NextContinuationToken",
                default="",
                namespaces=NAMESPACE
            )

            if not continuation_token:
                break

    return sorted(
        all_files,
        key=lambda x: x["Key"],
        reverse=True
    )


if st.button("CARI CITRA HIMAWARI TERBARU", type="primary"):

    with st.spinner("Menghubungi NOAA dan mencari data..."):

        try:

            files = get_satellite_data()

            if files:

                st.success(
                    f"Ditemukan {len(files)} file kanal B13."
                )

                st.write("### Data satelit terbaru")

                for index, item in enumerate(files[:20], start=1):

                    st.write(f"**{index}. File NOAA**")

                    st.code(item["Key"])

                    col1, col2 = st.columns(2)

                    col1.metric(
                        "Ukuran",
                        f'{item["Size (MB)"]} MB'
                    )

                    col2.write(
                        "Last Modified: "
                        + item["Last Modified"]
                    )

                    st.divider()

            else:

                st.warning(
                    "Belum ditemukan file B13 "
                    "dalam pencarian tiga hari terakhir."
                )

        except requests.exceptions.RequestException as error:

            st.error(f"Kesalahan koneksi NOAA: {error}")

        except Exception as error:

            st.error(f"Kesalahan pemrosesan data: {error}")


st.caption(
    "Data source: NOAA Himawari-9 Open Data | "
    "Experimental Module V4.0"
)
