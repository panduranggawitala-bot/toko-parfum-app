import hashlib
from datetime import datetime

import mysql.connector
import pandas as pd
import streamlit as st

from config import rupiah, validasi_no_hp, TIPE_TRANSAKSI_LIST, METODE_BAYAR_LIST
from db import db_cursor, query, next_id, get_stok
from login import cek_login
from ui import KOLOM_STOK, box, tabel, nama_varian, label_stok, idx_kasir_login

st.set_page_config(page_title="Olsera POS - Toko Parfum", layout="wide", initial_sidebar_state="expanded")
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
    .stButton > button { border-radius: 8px; font-weight: 600; }
    </style>
    """,
    unsafe_allow_html=True,
)
cek_login()
if "notif" in st.session_state:
    st.success(st.session_state.pop("notif"))


# ---------------------------------------------------------------
# 1. Dashboard (Khusus Owner)
# ---------------------------------------------------------------
def page_dashboard():
    st.title("Dashboard Toko Parfum")
    st.caption("Ringkasan penjualan, stok varian, dan data member aktif")

    pj = query("SELECT * FROM penjualan")
    stok = get_stok()
    n_member = int(query("SELECT COUNT(*) AS n FROM pelanggan WHERE tipe_pelanggan='member'")["n"][0])

    metrik = [
        ("Total Penjualan", rupiah(pj["total_nilai"].sum()) if not pj.empty else "Rp 0"),
        ("Jumlah Transaksi", f"{len(pj)} Transaksi"),
        ("Pelanggan Member", f"{n_member} Orang"),
        ("Varian Stok <= 2", f"{int((stok['stok'] <= 2).sum())} Varian"),
    ]
    for col, (label, nilai) in zip(st.columns(4), metrik):
        with col, box():
            st.metric(label, nilai)

    if not pj.empty:
        pj["tanggal"] = pd.to_datetime(pj["tanggal_waktu"]).dt.strftime("%Y-%m-%d")
        pj["total_nilai"] = pj["total_nilai"].astype(float)
        for col, (judul, kolom) in zip(
            st.columns(2, gap="medium"),
            [("Penjualan per Hari", "tanggal"), ("Penjualan per Kanal Transaksi", "tipe_transaksi")],
        ):
            with col, box():
                st.subheader(judul)
                st.bar_chart(pj.groupby(kolom)["total_nilai"].sum(), height=260)

    with box():
        st.subheader("Stok Varian Saat Ini")
        tabel(stok, {**KOLOM_STOK, "stok": st.column_config.NumberColumn("Stok", format="%d unit")}, ["harga_jual"])


# ---------------------------------------------------------------
# 2. Transaksi Baru (Kasir)
# ---------------------------------------------------------------
def page_transaksi():
    st.title("Transaksi Baru (Kasir)")
    st.caption("Input transaksi penjualan langsung, Shopee, pre-order, maupun penukaran poin")

    cart = st.session_state.setdefault("cart", {})  # {id_varian: jumlah}
    kasir = query("SELECT id_kasir, nama_kasir FROM kasir WHERE is_active=1").set_index("id_kasir")
    pel = query("SELECT * FROM pelanggan ORDER BY id_pelanggan").set_index("id_pelanggan")
    stok = get_stok().set_index("id_varian")

    # =========================================================================
    # FITUR PELUNASAN PRE-ORDER (Otomatis cek stok, potong mutasi_stok & ubah ke 'langsung')
    # =========================================================================
    df_po = query("""
        SELECT pj.id_penjualan, pj.tanggal_waktu, pl.nama_pelanggan,
               dp.id_varian, pr.merek, pr.nama_produk, v.tipe_jual, v.volume,
               dp.jumlah, pj.total_nilai
        FROM penjualan pj
        JOIN pelanggan pl ON pj.id_pelanggan = pl.id_pelanggan
        JOIN detail_penjualan dp ON pj.id_penjualan = dp.id_penjualan
        JOIN varian v ON dp.id_varian = v.id_varian
        JOIN produk pr ON v.id_produk = pr.id_produk
        WHERE pj.tipe_transaksi = 'pre-order'
        ORDER BY pj.tanggal_waktu ASC
    """)

    if not df_po.empty:
        with st.expander(f"Pelunasan Pesanan Pre-Order ({df_po['id_penjualan'].nunique()} nota aktif)", expanded=False):
            # Kelompokkan per id_penjualan agar semua item dalam 1 nota PO dicek & dipotong bersamaan
            nota_list = df_po["id_penjualan"].unique().tolist()
            p1, p2 = st.columns([3, 1], vertical_alignment="bottom")

            def label_nota_po(pid):
                sub = df_po[df_po["id_penjualan"] == pid]
                pel_nama = sub.iloc[0]["nama_pelanggan"]
                tot = int(sub.iloc[0]["total_nilai"])
                items_txt = ", ".join(f"{r['merek']} {r['nama_produk']} ({r['volume']}) x{int(r['jumlah'])}" for _, r in sub.iterrows())
                return f"{pid} | {pel_nama} — {items_txt} ({rupiah(tot)})"

            pilih_pid = p1.selectbox("Pilih Nota Pre-Order", nota_list, format_func=label_nota_po, key="sb_pelunasan_po")
            sub_po = df_po[df_po["id_penjualan"] == pilih_pid]

            if p2.button("Lunasi & Serahkan", type="primary", use_container_width=True, key="btn_lunasi_po"):
                # 1. Validasi stok untuk SEMUA item dalam nota PO tersebut
                kurang = []
                for _, r in sub_po.iterrows():
                    vid_po, qty_po = r["id_varian"], int(r["jumlah"])
                    stok_ada = int(stok.loc[vid_po, "stok"])
                    if stok_ada < qty_po:
                        kurang.append(f"{nama_varian(stok, vid_po)} (ada {stok_ada}, butuh {qty_po})")

                if kurang:
                    st.error("Stok belum mencukupi untuk: " + "; ".join(kurang) + ". Silakan restock dulu.")
                else:
                    try:
                        now_po = datetime.now().replace(microsecond=0)
                        id_kasir_po = kasir.index[idx_kasir_login(kasir.index)]
                        with db_cursor() as cur:
                            # 2. Potong stok semua item di nota PO tersebut
                            for _, r in sub_po.iterrows():
                                id_m = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                                cur.execute(
                                    "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, tanggal_waktu, "
                                    "id_varian, id_kasir, keterangan) VALUES (%s,'penjualan',%s,%s,%s,%s,%s)",
                                    (id_m, -int(r["jumlah"]), now_po, r["id_varian"], id_kasir_po, f"Pelunasan pre-order {pilih_pid}"),
                                )
                            # 3. Ubah status nota dari 'pre-order' menjadi 'langsung'
                            cur.execute(
                                "UPDATE penjualan SET tipe_transaksi = 'langsung' WHERE id_penjualan = %s",
                                (pilih_pid,),
                            )
                        st.session_state["notif"] = f"Nota pre-order **{pilih_pid}** berhasil dilunasi & seluruh item telah diserahkan!"
                        st.rerun()
                    except Exception as e:
                        st.error(f"Gagal memproses pelunasan: {e}")

    col_kiri, col_kanan = st.columns([1.25, 1], gap="large")

    with col_kiri:
        with box():
            st.subheader("1. Informasi Pelanggan & Kanal")
            c1, c2, c3 = st.columns(3)
            id_kasir = c1.selectbox(
                "Kasir", kasir.index, index=idx_kasir_login(kasir.index),
                format_func=lambda i: kasir.loc[i, "nama_kasir"],
            )
            id_pel = c2.selectbox(
                "Pelanggan", pel.index,
                format_func=lambda i: f"{pel.loc[i, 'nama_pelanggan']} ({pel.loc[i, 'tipe_pelanggan']})",
            )
            is_member = pel.loc[id_pel, "tipe_pelanggan"] == "member"
            opsi_tipe_trx = TIPE_TRANSAKSI_LIST if is_member else [t for t in TIPE_TRANSAKSI_LIST if t != "pre-order"]
            tipe_trx = c3.selectbox("Tipe Transaksi", opsi_tipe_trx)
            if not is_member:
                st.caption("Pelanggan non-member (**PL00**) tidak dapat melakukan **pre-order** karena tidak memiliki data kontak.")

            saldo = int(pel.loc[id_pel, "saldo_poin"]) if is_member else 0
            tukar, poin_dipakai, varian_gratis = False, 0, None

            # Semua varian promo di katalog yang poinnya cukup & stok fisiknya tersedia (+1 unit hadiah)
            opsi_tukar = [
                vid for vid in stok.index
                if pd.notna(stok.loc[vid, "poin_tukar"])
                and int(stok.loc[vid, "poin_tukar"]) <= saldo
                and (tipe_trx == "pre-order" or cart.get(vid, 0) + 1 <= int(stok.loc[vid, "stok"]))
            ]

            if is_member:
                st.info(f"Saldo poin member **{pel.loc[id_pel, 'nama_pelanggan']}**: **{saldo} poin**")
                if opsi_tukar:
                    tukar = st.checkbox("Tukar poin (gratis 1 unit varian promo)")
                    if tukar:
                        varian_gratis = st.selectbox(
                            "Pilih Varian Hadiah (Terkunci Syarat Poin)",
                            opsi_tukar,
                            format_func=lambda i: f"{nama_varian(stok, i)} (-{int(stok.loc[i, 'poin_tukar'])} poin | Stok: {int(stok.loc[i, 'stok'])})",
                        )
                        poin_dipakai = int(stok.loc[varian_gratis, "poin_tukar"])
                        st.caption(f"Poin terpakai otomatis: **{poin_dipakai} poin** (sisa saldo: **{saldo - poin_dipakai} poin**).")
                else:
                    st.caption("Saldo poin belum mencukupi atau stok varian promo sedang kosong.")

        with box():
            st.subheader("2. Pilih Varian Parfum")
            id_varian = st.selectbox("Varian", stok.index, format_func=lambda i: label_stok(stok, i))
            harga_satuan = int(stok.loc[id_varian, "harga_jual"])

            a1, a2 = st.columns(2)
            jumlah = a1.number_input("Jumlah Unit", min_value=1, step=1, value=1)
            a2.metric("Harga Satuan (Otomatis)", rupiah(harga_satuan))

            if st.button("Tambah ke Keranjang", use_container_width=True, key="btn_tambah_cart"):
                extra_gratis = 1 if (tukar and id_varian == varian_gratis) else 0
                if tipe_trx != "pre-order" and cart.get(id_varian, 0) + jumlah + extra_gratis > int(stok.loc[id_varian, "stok"]):
                    st.error("Stok tidak mencukupi.")
                else:
                    cart[id_varian] = cart.get(id_varian, 0) + jumlah
                    st.rerun()

    with col_kanan, box():
        st.subheader("3. Ringkasan Keranjang")
        ada_hadiah = tukar and varian_gratis is not None

        if not cart and not ada_hadiah:
            st.info("Keranjang masih kosong. Tambahkan parfum di panel kiri atau aktifkan tukar poin.")
            return

        rows = []
        for vid, qty in cart.items():
            harga = int(stok.loc[vid, "harga_jual"])
            rows.append({
                "produk": nama_varian(stok, vid),
                "jumlah": qty,
                "harga": harga,
                "subtotal": qty * harga,
            })
        if ada_hadiah:
            rows.append({
                "produk": f"{nama_varian(stok, varian_gratis)} (Hadiah Poin)",
                "jumlah": 1,
                "harga": 0,
                "subtotal": 0,
            })

        df = pd.DataFrame(rows)
        tabel(
            df[["produk", "jumlah", "harga", "subtotal"]],
            {"produk": "Item", "jumlah": "Qty", "harga": "Harga", "subtotal": "Subtotal"},
            ["harga", "subtotal"],
        )

        total = int(df["subtotal"].sum())
        st.divider()
        st.markdown(f"### Total Tagihan: {rupiah(total)}")

        if total == 0:
            metode = None
            st.caption("Metode pembayaran dikosongkan (lunas dengan penukaran poin).")
        elif tipe_trx == "pre-order":
            metode = st.selectbox("Metode Pembayaran", ["transfer"])
            st.warning("Pre-order wajib DP transfer dan stok tidak langsung berkurang.")
        else:
            metode = st.selectbox("Metode Pembayaran", METODE_BAYAR_LIST)

        b1, b2 = st.columns(2)
        if b1.button("Kosongkan", use_container_width=True, key="btn_kosongkan_cart"):
            cart.clear()
            st.rerun()

        if b2.button("Simpan Transaksi", type="primary", use_container_width=True, key="btn_simpan_trx"):
            if tipe_trx == "pre-order" and not is_member:
                st.error("Pelanggan non-member tidak dapat melakukan pre-order. Daftarkan sebagai member terlebih dahulu.")
                return

            # Gabungkan item berbayar + item hadiah poin untuk validasi stok & simpan detail
            semua_item = dict(cart)
            if ada_hadiah:
                semua_item[varian_gratis] = semua_item.get(varian_gratis, 0) + 1

            if tipe_trx != "pre-order":
                for vid, total_qty in semua_item.items():
                    if total_qty > int(stok.loc[vid, "stok"]):
                        st.error(f"Stok {nama_varian(stok, vid)} tidak mencukupi.")
                        return

            try:
                now = datetime.now().replace(microsecond=0)
                poin_didapat = 0
                with db_cursor() as cur:
                    id_pj = next_id(cur, "penjualan", "id_penjualan", "PJ", 3)
                    cur.execute(
                        "INSERT INTO penjualan (id_penjualan, tanggal_waktu, tipe_transaksi, metode_pembayaran, "
                        "id_pelanggan, id_kasir, total_nilai, poin_dipakai) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (id_pj, now, tipe_trx, metode, id_pel, id_kasir, total, poin_dipakai),
                    )
                    for vid, total_qty in semua_item.items():
                        qty_gratis = 1 if (ada_hadiah and vid == varian_gratis) else 0
                        qty_berbayar = total_qty - qty_gratis
                        harga_satuan_db = 0 if qty_berbayar == 0 else int(stok.loc[vid, "harga_jual"])
                        cur.execute(
                            "INSERT INTO detail_penjualan VALUES (%s,%s,%s,%s)",
                            (id_pj, vid, total_qty, harga_satuan_db),
                        )
                        poin_didapat += int(stok.loc[vid, "poin_per_item"]) * qty_berbayar
                        if tipe_trx != "pre-order":
                            id_m = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                            ket = id_pj + (f" (tukar {poin_dipakai} poin)" if qty_gratis else "")
                            cur.execute(
                                "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, tanggal_waktu, "
                                "id_varian, id_kasir, keterangan) VALUES (%s,'penjualan',%s,%s,%s,%s,%s)",
                                (id_m, -total_qty, now, vid, id_kasir, ket),
                            )
                    if is_member:
                        delta = -poin_dipakai + poin_didapat
                        cur.execute("UPDATE pelanggan SET saldo_poin = saldo_poin + %s WHERE id_pelanggan=%s", (delta, id_pel))
                cart.clear()
                st.session_state["notif"] = f"Transaksi **{id_pj}** berhasil disimpan!"
                st.rerun()
            except Exception as e:
                st.error(f"Gagal menyimpan transaksi: {e}")


# ---------------------------------------------------------------
# 3. Riwayat Penjualan
# ---------------------------------------------------------------
def page_riwayat():
    st.title("Riwayat Penjualan")
    st.caption("Daftar seluruh transaksi beserta rincian item yang dibeli")

    df = query(
        """
        SELECT pj.id_penjualan, pj.tanggal_waktu, pj.tipe_transaksi,
               COALESCE(pj.metode_pembayaran, 'Tukar Poin') AS metode_pembayaran,
               pl.nama_pelanggan, k.nama_kasir, pj.total_nilai, pj.poin_dipakai
        FROM penjualan pj
        JOIN pelanggan pl ON pl.id_pelanggan = pj.id_pelanggan
        JOIN kasir k ON k.id_kasir = pj.id_kasir
        ORDER BY pj.tanggal_waktu DESC
        """
    )
    if df.empty:
        st.info("Belum ada transaksi.")
        return

    tipe = st.multiselect("Filter Tipe Transaksi", TIPE_TRANSAKSI_LIST, default=TIPE_TRANSAKSI_LIST)
    df = df[df["tipe_transaksi"].isin(tipe)]

    tabel(
        df,
        {
            "id_penjualan": "No. Nota", "tanggal_waktu": "Waktu Transaksi", "tipe_transaksi": "Kanal",
            "metode_pembayaran": "Metode Bayar", "nama_pelanggan": "Pelanggan",
            "nama_kasir": "Kasir", "total_nilai": "Total Nilai", "poin_dipakai": "Poin Dipakai",
        },
        ["total_nilai"],
    )

    if not df.empty:
        with box():
            pilih = st.selectbox("Pilih No. Nota untuk Lihat Detail Item", df["id_penjualan"])
            det = query(
                """
                SELECT d.id_varian, p.merek, p.nama_produk, v.tipe_jual, v.volume,
                       d.jumlah, d.harga_satuan, d.jumlah * d.harga_satuan AS subtotal
                FROM detail_penjualan d
                JOIN varian v ON v.id_varian = d.id_varian
                JOIN produk p ON p.id_produk = v.id_produk
                WHERE d.id_penjualan = %s
                """,
                (pilih,),
            )
            tabel(det, rupiah_cols=["harga_satuan", "subtotal"])


# ---------------------------------------------------------------
# 4. Produk & Varian
# ---------------------------------------------------------------
def page_produk():
    st.title("Produk & Varian Parfum")
    st.caption("Kelola katalog parfum master serta varian kemasan BNIB dan decant")

    tab1, tab2, tab3, tab4 = st.tabs(["Katalog Varian", "Tambah Produk Master", "Tambah Varian", "Ubah Harga & Poin"])

    with tab1:
        tabel(get_stok(), KOLOM_STOK, ["harga_jual"])

    with tab2, box(), st.form("form_produk", clear_on_submit=True):
        c1, c2 = st.columns(2)
        merek = c1.text_input("Merek Parfum", placeholder="contoh: Yves Saint Laurent").strip()
        nama = c2.text_input("Nama Produk", placeholder="contoh: Libre").strip()
        if st.form_submit_button("Simpan Produk", type="primary"):
            if not (nama and merek):
                st.error("Nama dan merek wajib diisi.")
            elif not query(
                "SELECT id_produk FROM produk WHERE LOWER(TRIM(merek))=LOWER(%s) AND LOWER(TRIM(nama_produk))=LOWER(%s)",
                (merek, nama),
            ).empty:
                st.error("Produk dengan merek dan nama tersebut sudah terdaftar.")
            else:
                try:
                    with db_cursor() as cur:
                        new_id = next_id(cur, "produk", "id_produk", "PR", 2)
                        cur.execute("INSERT INTO produk VALUES (%s,%s,%s)", (new_id, nama, merek))
                    st.success(f"Produk **{new_id} ({merek} {nama})** tersimpan.")
                except mysql.connector.Error as e:
                    st.error(f"Gagal menyimpan produk: {e}")

    with tab3:
        if st.session_state.get("role") != "owner":
            st.info("Hanya owner yang dapat menambahkan varian dan menetapkan harga serta poin.")
        else:
            produk = query("SELECT * FROM produk ORDER BY id_produk").set_index("id_produk")
            if produk.empty:
                st.info("Tambahkan produk terlebih dahulu.")
            else:
                with box():
                    pilih = st.selectbox(
                        "Produk Induk", produk.index,
                        format_func=lambda i: f"{produk.loc[i, 'merek']} - {produk.loc[i, 'nama_produk']}",
                        key="var_produk_induk",
                    )
                    c1, c2, c3, c4, c5 = st.columns(5)
                    tipe = c1.selectbox("Tipe Jual", ["decant", "BNIB"], key="var_tipe")
                    volume = c2.text_input("Volume", placeholder="contoh: 10ml", key="var_vol")
                    harga = c3.number_input("Harga Jual (Rp)", min_value=1000, step=10000, value=50000, key="var_harga")
                    poin = c4.number_input("Poin per Item", min_value=0, step=1, key="var_poin")
                    poin_tukar = c5.number_input("Syarat Tukar Poin (0=Tidak)", min_value=0, step=1, value=0, key="var_tukar")

                    if st.button("Simpan Varian", type="primary", key="btn_simpan_varian"):
                        vol_clean = "".join(volume.split()).lower()
                        if vol_clean.isdigit():
                            vol_clean += "ml"
                        if not vol_clean:
                            st.error("Volume wajib diisi.")
                        elif not query(
                            "SELECT id_varian FROM varian WHERE id_produk=%s AND tipe_jual=%s AND REPLACE(LOWER(volume),' ','')=%s",
                            (pilih, tipe, vol_clean),
                        ).empty:
                            st.error("Varian dengan tipe jual dan volume tersebut sudah terdaftar.")
                        else:
                            try:
                                with db_cursor() as cur:
                                    new_id = next_id(cur, "varian", "id_varian", "V", 2)
                                    poin_tukar_val = None if poin_tukar == 0 else int(poin_tukar)
                                    cur.execute(
                                        "INSERT INTO varian (id_varian, tipe_jual, volume, harga_jual, poin_per_item, id_produk, poin_tukar) "
                                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                                        (new_id, tipe, vol_clean, harga, poin, pilih, poin_tukar_val),
                                    )
                                st.session_state["notif"] = f"Varian **{new_id}** tersimpan."
                                st.rerun()
                            except mysql.connector.Error as e:
                                st.error(f"Gagal menyimpan varian: {e}")

    with tab4:
        if st.session_state.get("role") != "owner":
            st.info("Hanya owner yang dapat mengubah harga.")
        else:
            stok_var = get_stok().set_index("id_varian")
            with box():
                pilih_v = st.selectbox(
                    "Pilih Varian yang Akan Diubah", stok_var.index,
                    format_func=lambda i: f"{nama_varian(stok_var, i)} (Harga saat ini: {rupiah(stok_var.loc[i, 'harga_jual'])})",
                )
                harga_lama = int(stok_var.loc[pilih_v, "harga_jual"])
                poin_lama = int(stok_var.loc[pilih_v, "poin_per_item"])
                tukar_lama = int(stok_var.loc[pilih_v, "poin_tukar"]) if pd.notna(stok_var.loc[pilih_v, "poin_tukar"]) else 0
                with st.form("form_ubah_harga"):
                    c1, c2, c3 = st.columns(3)
                    harga_baru = c1.number_input("Harga Jual Baru (Rp)", 1000, step=10000, value=harga_lama, key=f"h_{pilih_v}")
                    poin_baru = c2.number_input("Poin per Item Baru", 0, step=1, value=poin_lama, key=f"p_{pilih_v}")
                    tukar_baru = c3.number_input("Syarat Tukar Poin (0=Tidak)", 0, step=1, value=tukar_lama, key=f"t_{pilih_v}")
                    if st.form_submit_button("Simpan Perubahan Harga", type="primary"):
                        if (harga_baru, poin_baru, tukar_baru) == (harga_lama, poin_lama, tukar_lama):
                            st.warning("Tidak ada perubahan.")
                        else:
                            tukar_val = None if tukar_baru == 0 else int(tukar_baru)
                            try:
                                with db_cursor() as cur:
                                    cur.execute(
                                        "UPDATE varian SET harga_jual=%s, poin_per_item=%s, poin_tukar=%s WHERE id_varian=%s",
                                        (harga_baru, poin_baru, tukar_val, pilih_v),
                                    )
                                st.session_state["notif"] = f"Varian **{pilih_v}** diperbarui: **{rupiah(harga_baru)}** ({poin_baru} poin/item)."
                                st.rerun()
                            except mysql.connector.Error as e:
                                st.error(f"Gagal memperbarui varian: {e}")


# ---------------------------------------------------------------
# 5. Pelanggan
# ---------------------------------------------------------------
def page_pelanggan():
    st.title("Data Pelanggan")
    st.caption("Pendaftaran member baru dan pemantauan saldo poin pelanggan")

    tab1, tab2, tab3 = st.tabs(["Daftar Pelanggan", "Daftar Member Baru", "Edit Data Member"])

    with tab1:
        st.info("Pembeli non-member dicatat terpusat menggunakan akun umum bawaan (**PL00 - Pelanggan**).")
        df = query("SELECT * FROM pelanggan ORDER BY id_pelanggan")
        df["no_hp"] = df["no_hp"].fillna("-")
        df["saldo_poin"] = df["saldo_poin"].apply(lambda x: f"{int(x)} poin" if pd.notna(x) else "-")
        tabel(df, {"id_pelanggan": "ID Pelanggan", "nama_pelanggan": "Nama Pelanggan", "no_hp": "Nomor HP", "tipe_pelanggan": "Status", "saldo_poin": "Saldo Poin"})

    with tab2, box(), st.form("form_pelanggan", clear_on_submit=True):
        c1, c2 = st.columns(2)
        nama = c1.text_input("Nama Lengkap Pelanggan", placeholder="contoh: Dian Maharani").strip()
        hp = c2.text_input("Nomor HP (10-14 digit, diawali 08)", max_chars=14, placeholder="contoh: 081234567890").strip()
        if st.form_submit_button("Simpan Member", type="primary"):
            if not nama:
                st.error("Nama wajib diisi.")
            elif not validasi_no_hp(hp):
                st.error("Nomor HP wajib angka 10-14 digit dan diawali '08'.")
            else:
                try:
                    with db_cursor() as cur:
                        new_id = next_id(cur, "pelanggan", "id_pelanggan", "PL", 2)
                        cur.execute("INSERT INTO pelanggan VALUES (%s,%s,%s,'member',0)", (new_id, nama, hp))
                    st.success(f"Member **{new_id} ({nama})** berhasil didaftarkan.")
                except mysql.connector.Error as e:
                    st.error(f"Gagal menyimpan (nomor HP mungkin sudah terdaftar): {e}")

    with tab3, box():
        df_edit = query("SELECT id_pelanggan, nama_pelanggan, no_hp FROM pelanggan WHERE id_pelanggan <> 'PL00' ORDER BY id_pelanggan")
        if df_edit.empty:
            st.info("Belum ada data member yang dapat diedit.")
        else:
            opsi = {
                f"{r['id_pelanggan']} - {r['nama_pelanggan']} ({r['no_hp'] or '-'})": r
                for _, r in df_edit.iterrows()
            }
            pilihan = st.selectbox("Pilih Member", list(opsi.keys()))
            row_terpilih = opsi[pilihan]

            with st.form("form_edit_pelanggan"):
                c1, c2 = st.columns(2)
                nama_baru = c1.text_input("Nama Lengkap Pelanggan", value=row_terpilih["nama_pelanggan"]).strip()
                hp_baru = c2.text_input("Nomor HP (10-14 digit, diawali 08)", value=row_terpilih["no_hp"] or "", max_chars=14).strip()
                if st.form_submit_button("Simpan Perubahan", type="primary"):
                    if not nama_baru:
                        st.error("Nama wajib diisi.")
                    elif not validasi_no_hp(hp_baru):
                        st.error("Nomor HP wajib angka 10-14 digit dan diawali '08'.")
                    else:
                        try:
                            with db_cursor() as cur:
                                cur.execute(
                                    "UPDATE pelanggan SET nama_pelanggan = %s, no_hp = %s WHERE id_pelanggan = %s",
                                    (nama_baru, hp_baru, row_terpilih["id_pelanggan"]),
                                )
                            st.success(f"Data **{row_terpilih['id_pelanggan']}** berhasil diperbarui menjadi **{nama_baru}**.")
                            st.rerun()
                        except mysql.connector.Error as e:
                            st.error(f"Gagal memperbarui data (nomor HP mungkin sudah terdaftar): {e}")


# ---------------------------------------------------------------
# 6. Mutasi Stok
# ---------------------------------------------------------------
def page_mutasi():
    st.title("Mutasi & Audit Stok")
    st.caption("Pencatatan restock barang, retur Shopee, tester, pelunasan pre-order, maupun barang pecah")

    tab1, tab2 = st.tabs(["Riwayat Mutasi", "Catat Mutasi Baru"])

    with tab1:
        df = query(
            """
            SELECT m.id_mutasi, m.tanggal_waktu, m.jenis_mutasi,
                   CONCAT(p.merek, ' ', p.nama_produk, ' (', v.tipe_jual, ' ', v.volume, ')') AS varian,
                   m.jumlah, k.nama_kasir, m.keterangan
            FROM mutasi_stok m
            JOIN varian v ON m.id_varian = v.id_varian
            JOIN produk p ON v.id_produk = p.id_produk
            JOIN kasir k ON m.id_kasir = k.id_kasir
            ORDER BY m.tanggal_waktu DESC, m.id_mutasi DESC
            """
        )
        cc = st.column_config
        tabel(df, {
            "id_mutasi": cc.TextColumn("ID", width="small"),
            "tanggal_waktu": cc.DatetimeColumn("Waktu", width="medium"),
            "jenis_mutasi": cc.TextColumn("Jenis", width="small"),
            "varian": cc.TextColumn("Varian Parfum", width="medium"),
            "jumlah": cc.NumberColumn("Stok", width="small"),
            "nama_kasir": cc.TextColumn("Kasir", width="small"),
            "keterangan": cc.TextColumn("Keterangan", width="medium"),
        })

    with tab2:
        stok = get_stok().set_index("id_varian")
        kasir = query("SELECT id_kasir, nama_kasir FROM kasir WHERE is_active=1").set_index("id_kasir")
        with box():
            c1, c2 = st.columns(2)
            id_varian = c1.selectbox(
                "Varian Parfum", stok.index,
                format_func=lambda i: f"{nama_varian(stok, i)} (Stok: {int(stok.loc[i, 'stok'])})",
                key="mutasi_varian",
            )
            jenis_pilih = c2.selectbox(
                "Jenis Mutasi",
                ["restock", "retur", "pecah", "kadaluwarsa", "tester", "pelunasan pre-order"],
                key="mutasi_jenis",
            )

            c3, c4 = st.columns(2)
            jumlah = c3.number_input("Jumlah Unit (angka positif)", min_value=1, step=1, key="mutasi_jumlah")
            id_kasir = c4.selectbox(
                "Dicatat Oleh", kasir.index,
                index=idx_kasir_login(kasir.index),
                format_func=lambda i: kasir.loc[i, "nama_kasir"],
                key="mutasi_kasir",
            )
            ket = st.text_input("Keterangan (wajib isi nomor nota/alasan)", key="mutasi_ket").strip()

            if st.button("Simpan Mutasi", type="primary", key="btn_simpan_mutasi"):
                jenis_db = "penjualan" if jenis_pilih == "pelunasan pre-order" else jenis_pilih
                masuk = jenis_db in ("restock", "retur")
                nilai = jumlah if masuk else -jumlah
                if not ket:
                    st.error("Keterangan wajib diisi.")
                elif not masuk and int(stok.loc[id_varian, "stok"]) + nilai < 0:
                    st.error("Stok tidak mencukupi untuk mutasi pengurangan ini.")
                else:
                    try:
                        with db_cursor() as cur:
                            new_id = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                            cur.execute(
                                "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, tanggal_waktu, id_varian, id_kasir, keterangan) "
                                "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                (new_id, jenis_db, nilai, datetime.now().replace(microsecond=0), id_varian, id_kasir, ket),
                            )
                        st.session_state["notif"] = f"Mutasi **{new_id}** ({nama_varian(stok, id_varian)}) berhasil dicatat."
                        st.rerun()
                    except mysql.connector.Error as e:
                        st.error(f"Gagal mencatat mutasi stok: {e}")


# ---------------------------------------------------------------
# 7. Manajemen Kasir (Khusus Owner)
# ---------------------------------------------------------------
def page_kasir():
    st.title("Manajemen Kasir & Karyawan")
    st.caption("Khusus Owner: tambah akun kasir baru, ubah status aktif, atau reset password kasir")

    tab1, tab2 = st.tabs(["Daftar Kasir", "Tambah Kasir Baru"])

    with tab1:
        df = query("SELECT id_kasir, nama_kasir, username, role, is_active FROM kasir ORDER BY id_kasir")
        df["username"] = df["username"].fillna("-")
        df["status"] = df["is_active"].map({1: "Aktif", 0: "Nonaktif"})
        tabel(df.drop(columns="is_active"), {"id_kasir": "ID Kasir", "nama_kasir": "Nama Kasir", "username": "Username", "role": "Role", "status": "Status"})

        data = df.set_index("id_kasir")
        c_kiri, c_kanan = st.columns(2, gap="medium")

        with c_kiri, box():
            st.subheader("Ubah Status Aktif Kasir")
            target = st.selectbox("Pilih Akun Kasir", data.index, format_func=lambda i: f"{i} - {data.loc[i, 'nama_kasir']} ({data.loc[i, 'status']})")
            status_baru = st.radio("Status Akun", ["Aktif", "Nonaktif"], horizontal=True)
            if st.button("Simpan Perubahan Status", use_container_width=True):
                if target == st.session_state.get("id_kasir") and status_baru == "Nonaktif":
                    st.error("Tidak dapat menonaktifkan akun yang sedang Anda gunakan.")
                else:
                    try:
                        with db_cursor() as cur:
                            cur.execute("UPDATE kasir SET is_active = %s WHERE id_kasir = %s", (int(status_baru == "Aktif"), target))
                        st.session_state["notif"] = f"Status akun {target} diperbarui menjadi {status_baru}."
                        st.rerun()
                    except mysql.connector.Error as e:
                        st.error(f"Gagal mengubah status akun: {e}")

        with c_kanan, box():
            st.subheader("Reset Password Kasir")
            target_pw = st.selectbox("Pilih Akun Kasir", data.index, format_func=lambda i: f"{i} - {data.loc[i, 'nama_kasir']}", key="reset_pw_user")
            pw_baru = st.text_input("Password Baru", type="password", key="pw_baru_input").strip()
            if st.button("Simpan Password Baru", use_container_width=True):
                if not pw_baru:
                    st.error("Password baru wajib diisi.")
                else:
                    pw_hash = hashlib.sha256(pw_baru.encode()).hexdigest()
                    try:
                        with db_cursor() as cur:
                            cur.execute("UPDATE kasir SET password_hash = %s WHERE id_kasir = %s", (pw_hash, target_pw))
                        st.success(f"Password untuk akun **{target_pw}** berhasil direset.")
                    except mysql.connector.Error as e:
                        st.error(f"Gagal mereset password: {e}")

    with tab2, box():
        c1, c2 = st.columns(2)
        nama = c1.text_input("Nama Lengkap Kasir", placeholder="contoh: Rina", key="ks_nama").strip()
        username = c2.text_input("Username Login", placeholder="contoh: rina_kasir", key="ks_user").strip()
        c3, c4 = st.columns(2)
        password = c3.text_input("Password", type="password", key="ks_pw").strip()
        role = c4.selectbox("Role", ["kasir", "owner"], key="ks_role")
        if st.button("Simpan Kasir Baru", type="primary", key="btn_simpan_kasir"):
            if not (nama and username and password):
                st.error("Nama, username, dan password wajib diisi.")
            else:
                pw_hash = hashlib.sha256(password.encode()).hexdigest()
                try:
                    with db_cursor() as cur:
                        new_id = next_id(cur, "kasir", "id_kasir", "KS", 2)
                        cur.execute(
                            "INSERT INTO kasir (id_kasir, nama_kasir, username, password_hash, role, is_active) VALUES (%s,%s,%s,%s,%s,TRUE)",
                            (new_id, nama, username, pw_hash, role),
                        )
                    st.session_state["notif"] = f"Akun {new_id} ({nama}) berhasil ditambahkan."
                    st.rerun()
                except mysql.connector.Error as e:
                    st.error(f"Gagal menyimpan (username mungkin sudah digunakan): {e}")


# ---------------------------------------------------------------
# Navigasi Sidebar (Berbasis Role)
# ---------------------------------------------------------------
PAGES = {
    "Transaksi Baru": page_transaksi,
    "Riwayat Penjualan": page_riwayat,
    "Produk & Varian": page_produk,
    "Pelanggan": page_pelanggan,
    "Mutasi Stok": page_mutasi,
}
if st.session_state.get("role") == "owner":
    PAGES = {"Dashboard": page_dashboard, **PAGES, "Manajemen Kasir": page_kasir}

with st.sidebar:
    st.markdown("## Olsera POS")
    st.caption("Sistem Manajemen Toko Parfum")
    st.divider()
    halaman = st.radio("Navigasi Menu", list(PAGES))

try:
    PAGES[halaman]()
except mysql.connector.Error as e:
    st.error(f"Tidak bisa terhubung ke database: {e}")
    st.info("Periksa konfigurasi database dan pastikan MySQL sedang berjalan.")