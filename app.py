import hashlib
import streamlit as st
import mysql.connector
import pandas as pd
from datetime import datetime
from login import cek_login
from config import (
    rupiah,
    validasi_no_hp,
    TIPE_TRANSAKSI_LIST,
    METODE_BAYAR_LIST,
)
from db import get_conn, query, next_id, get_stok, label_varian

st.set_page_config(
    page_title="Olsera POS - Toko Parfum",
    layout="wide",
    initial_sidebar_state="expanded",
)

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


# ---------------------------------------------------------------
# Halaman: Dashboard (Khusus Owner)
# ---------------------------------------------------------------
def page_dashboard():
    st.title("Dashboard Toko Parfum")
    st.caption("Ringkasan penjualan, stok varian, dan data member aktif")

    pj = query("SELECT * FROM penjualan")
    stok = get_stok()
    member = query("SELECT COUNT(*) AS n FROM pelanggan WHERE tipe_pelanggan='member'")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        with st.container(border=True):
            st.metric("Total Penjualan", rupiah(pj["total_nilai"].sum()) if not pj.empty else "Rp 0")
    with c2:
        with st.container(border=True):
            st.metric("Jumlah Transaksi", f"{len(pj)} Transaksi")
    with c3:
        with st.container(border=True):
            st.metric("Pelanggan Member", f"{int(member['n'][0])} Orang")
    with c4:
        with st.container(border=True):
            st.metric("Varian Stok <= 2", f"{int((stok['stok'] <= 2).sum())} Varian")

    if not pj.empty:
        pj["tanggal"] = pd.to_datetime(pj["tanggal_waktu"]).dt.strftime("%Y-%m-%d")
        pj["total_nilai"] = pj["total_nilai"].astype(float)
        col_a, col_b = st.columns(2, gap="medium")
        with col_a:
            with st.container(border=True):
                st.subheader("Penjualan per Hari")
                st.bar_chart(pj.groupby("tanggal")["total_nilai"].sum(), height=260)
        with col_b:
            with st.container(border=True):
                st.subheader("Penjualan per Kanal Transaksi")
                st.bar_chart(pj.groupby("tipe_transaksi")["total_nilai"].sum(), height=260)

    with st.container(border=True):
        st.subheader("Stok Varian Saat Ini")
        tampil = stok.copy()
        tampil["harga_jual"] = tampil["harga_jual"].apply(rupiah)
        st.dataframe(
            tampil,
            use_container_width=True,
            hide_index=True,
            column_config={
                "id_varian": "ID Varian",
                "merek": "Merek",
                "nama_produk": "Nama Produk",
                "tipe_jual": "Tipe",
                "volume": "Volume",
                "harga_jual": "Harga Jual",
                "poin_per_item": "Poin/Item",
                "stok": st.column_config.NumberColumn("Stok", format="%d unit"),
            },
        )


# ---------------------------------------------------------------
# Halaman: Transaksi Baru (Kasir - Layout 2 Kolom)
# ---------------------------------------------------------------
def page_transaksi():
    st.title("Transaksi Baru (Kasir)")
    st.caption("Input transaksi penjualan langsung, Shopee, pre-order, maupun penukaran poin")

    if "cart" not in st.session_state:
        st.session_state.cart = []
    cart = st.session_state.cart

    kasir = query("SELECT id_kasir, nama_kasir FROM kasir WHERE is_active=1")
    pel = query("SELECT * FROM pelanggan ORDER BY id_pelanggan")
    stok = get_stok().set_index("id_varian")

    col_kiri, col_kanan = st.columns([1.25, 1], gap="large")

    # --- KOLOM KIRI: INFO TRANSAKSI & PILIH PRODUK ---
    with col_kiri:
        with st.container(border=True):
            st.subheader("1. Informasi Pelanggan & Kanal")
            c1, c2, c3 = st.columns(3)
            default_kasir_idx = 0
            if st.session_state.get("id_kasir") in list(kasir["id_kasir"]):
                default_kasir_idx = list(kasir["id_kasir"]).index(st.session_state["id_kasir"])

            id_kasir = c1.selectbox(
                "Kasir",
                kasir["id_kasir"],
                index=default_kasir_idx,
                format_func=lambda i: kasir.set_index("id_kasir").loc[i, "nama_kasir"],
            )
            pel_idx = pel.set_index("id_pelanggan")
            id_pel = c2.selectbox(
                "Pelanggan",
                pel["id_pelanggan"],
                format_func=lambda i: "{} ({})".format(
                    pel_idx.loc[i, "nama_pelanggan"], pel_idx.loc[i, "tipe_pelanggan"]
                ),
            )
            tipe_trx = c3.selectbox("Tipe Transaksi", TIPE_TRANSAKSI_LIST)

            is_member = pel_idx.loc[id_pel, "tipe_pelanggan"] == "member"
            saldo = int(pel_idx.loc[id_pel, "saldo_poin"]) if is_member else 0

            tukar = False
            poin_dipakai = 0
            if is_member:
                st.info(f"Saldo poin member **{pel_idx.loc[id_pel, 'nama_pelanggan']}**: **{saldo} poin**")
                if saldo > 0:
                    tukar = st.checkbox("Tukar poin (barang gratis, harga Rp 0)")
                    if tukar:
                        poin_dipakai = st.number_input(
                            "Jumlah poin yang dipakai",
                            min_value=1,
                            max_value=saldo,
                            value=min(10, saldo),
                        )
                else:
                    st.caption("Poin belum mencukupi untuk ditukar (minimal 1 poin).")

        with st.container(border=True):
            st.subheader("2. Pilih Varian Parfum")
            id_varian = st.selectbox(
                "Varian",
                stok.index,
                format_func=lambda i: "{} (Stok: {})".format(
                    label_varian({**stok.loc[i].to_dict(), "id_varian": i}),
                    int(stok.loc[i, "stok"]),
                ),
            )

            harga_satuan = 0 if tukar else int(stok.loc[id_varian, "harga_jual"])

            a1, a2 = st.columns(2)
            jumlah = a1.number_input("Jumlah Unit", min_value=1, step=1, value=1)
            a2.metric("Harga Satuan (Otomatis)", rupiah(harga_satuan))

            if st.button("Tambah ke Keranjang", use_container_width=True):
                sudah = sum(x["jumlah"] for x in cart if x["id_varian"] == id_varian)
                if tipe_trx != "pre-order" and sudah + jumlah > int(stok.loc[id_varian, "stok"]):
                    st.error("Stok tidak mencukupi.")
                else:
                    for x in cart:
                        if x["id_varian"] == id_varian:
                            x["jumlah"] += jumlah
                            x["harga"] = harga_satuan
                            break
                    else:
                        cart.append(
                            {
                                "id_varian": id_varian,
                                "produk": label_varian({**stok.loc[id_varian].to_dict(), "id_varian": id_varian}),
                                "jumlah": jumlah,
                                "harga": harga_satuan,
                            }
                        )
                    st.rerun()

    # --- KOLOM KANAN: KERANJANG & PEMBAYARAN ---
    with col_kanan:
        with st.container(border=True):
            st.subheader("3. Ringkasan Keranjang")
            if not cart:
                st.info("Keranjang masih kosong. Tambahkan parfum di panel kiri.")
                return

            df = pd.DataFrame(cart)
            if tukar:
                df["harga"] = 0
            else:
                df["harga"] = df["id_varian"].map(lambda vid: int(stok.loc[vid, "harga_jual"]))
            df["subtotal"] = df["jumlah"] * df["harga"]

            tampil_cart = df[["produk", "jumlah", "harga", "subtotal"]].copy()
            tampil_cart["harga"] = tampil_cart["harga"].apply(rupiah)
            tampil_cart["subtotal"] = tampil_cart["subtotal"].apply(rupiah)

            st.dataframe(
                tampil_cart,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "produk": "Item",
                    "jumlah": "Qty",
                    "harga": "Harga",
                    "subtotal": "Subtotal",
                },
            )

            total = int(df["subtotal"].sum())
            st.divider()
            st.markdown(f"### Total Tagihan: {rupiah(total)}")

            if tukar:
                metode = None
                st.caption("Metode pembayaran dikosongkan (penukaran poin).")
            elif tipe_trx == "pre-order":
                metode = st.selectbox("Metode Pembayaran", ["transfer"])
                st.warning(
                    "Pre-order wajib DP transfer dan stok tidak langsung berkurang. "
                    "Catat pelunasan di menu Mutasi Stok saat barang datang."
                )
            else:
                metode = st.selectbox("Metode Pembayaran", METODE_BAYAR_LIST)

            b1, b2 = st.columns(2)
            with b1:
                if st.button("Kosongkan", use_container_width=True):
                    st.session_state.cart = []
                    st.rerun()
            with b2:
                if st.button("Simpan Transaksi", type="primary", use_container_width=True):
                    if tukar and poin_dipakai > saldo:
                        st.error("Saldo poin tidak cukup.")
                        return
                    if tipe_trx != "pre-order":
                        for it in cart:
                            if it["jumlah"] > int(stok.loc[it["id_varian"], "stok"]):
                                st.error(f"Stok {it['produk']} tidak mencukupi.")
                                return

                    conn = get_conn()
                    try:
                        conn.start_transaction()
                        cur = conn.cursor()
                        id_pj = next_id(cur, "penjualan", "id_penjualan", "PJ", 3)
                        now = datetime.now().replace(microsecond=0)
                        cur.execute(
                            "INSERT INTO penjualan (id_penjualan, tanggal_waktu, tipe_transaksi, "
                            "metode_pembayaran, id_pelanggan, id_kasir, total_nilai) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (id_pj, now, tipe_trx, metode, id_pel, id_kasir, total),
                        )
                        poin_didapat = 0
                        for it in cart:
                            harga_item = 0 if tukar else int(stok.loc[it["id_varian"], "harga_jual"])
                            cur.execute(
                                "INSERT INTO detail_penjualan VALUES (%s,%s,%s,%s)",
                                (id_pj, it["id_varian"], it["jumlah"], harga_item),
                            )
                            poin_didapat += int(stok.loc[it["id_varian"], "poin_per_item"]) * it["jumlah"]
                            if tipe_trx != "pre-order":
                                id_m = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                                ket = id_pj + (" (tukar poin)" if tukar else "")
                                cur.execute(
                                    "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, "
                                    "tanggal_waktu, id_varian, id_kasir, keterangan) "
                                    "VALUES (%s,'penjualan',%s,%s,%s,%s,%s)",
                                    (id_m, -it["jumlah"], now, it["id_varian"], id_kasir, ket),
                                )
                        if is_member:
                            delta = -poin_dipakai if tukar else poin_didapat
                            cur.execute(
                                "UPDATE pelanggan SET saldo_poin = saldo_poin + %s WHERE id_pelanggan=%s",
                                (delta, id_pel),
                            )
                        conn.commit()
                        st.session_state.cart = []
                        st.success(f"Transaksi **{id_pj}** berhasil disimpan!")
                        st.rerun()
                    except Exception as e:
                        conn.rollback()
                        st.error(f"Gagal menyimpan transaksi: {e}")
                    finally:
                        conn.close()


# ---------------------------------------------------------------
# Halaman: Riwayat Penjualan
# ---------------------------------------------------------------
def page_riwayat():
    st.title("Riwayat Penjualan")
    st.caption("Daftar seluruh transaksi beserta rincian item yang dibeli")

    df = query(
        """
        SELECT pj.id_penjualan, pj.tanggal_waktu, pj.tipe_transaksi,
               COALESCE(pj.metode_pembayaran, 'Tukar Poin') AS metode_pembayaran,
               pl.nama_pelanggan, k.nama_kasir, pj.total_nilai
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

    tampil_pj = df.copy()
    tampil_pj["total_nilai"] = tampil_pj["total_nilai"].apply(rupiah)
    st.dataframe(
        tampil_pj,
        use_container_width=True,
        hide_index=True,
        column_config={
            "id_penjualan": "No. Nota",
            "tanggal_waktu": "Waktu Transaksi",
            "tipe_transaksi": "Kanal",
            "metode_pembayaran": "Metode Bayar",
            "nama_pelanggan": "Pelanggan",
            "nama_kasir": "Kasir",
            "total_nilai": "Total Nilai",
        },
    )

    if not df.empty:
        with st.container(border=True):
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
            det["harga_satuan"] = det["harga_satuan"].apply(rupiah)
            det["subtotal"] = det["subtotal"].apply(rupiah)
            st.dataframe(det, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------
# Halaman: Produk & Varian
# ---------------------------------------------------------------
def page_produk():
    st.title("Produk & Varian Parfum")
    st.caption("Kelola katalog parfum master serta varian kemasan BNIB dan decant")

    tab1, tab2, tab3 = st.tabs(["Katalog Varian", "Tambah Produk Master", "Tambah Varian"])

    with tab1:
        df = get_stok()
        df["harga_jual"] = df["harga_jual"].apply(rupiah)
        st.dataframe(
            df,
            use_container_width=True,
            hide_index=True,
            column_config={
                "id_varian": "ID Varian",
                "merek": "Merek",
                "nama_produk": "Nama Produk",
                "tipe_jual": "Tipe",
                "volume": "Volume",
                "harga_jual": "Harga Jual",
                "poin_per_item": "Poin/Item",
                "stok": "Stok",
            },
        )

    with tab2:
        with st.container(border=True):
            with st.form("form_produk", clear_on_submit=True):
                c1, c2 = st.columns(2)
                merek = c1.text_input("Merek Parfum", placeholder="contoh: Yves Saint Laurent")
                nama = c2.text_input("Nama Produk", placeholder="contoh: Libre")
                if st.form_submit_button("Simpan Produk", type="primary"):
                    if not nama.strip() or not merek.strip():
                        st.error("Nama dan merek wajib diisi.")
                    else:
                        conn = get_conn()
                        try:
                            cur = conn.cursor()
                            new_id = next_id(cur, "produk", "id_produk", "PR", 2)
                            cur.execute(
                                "INSERT INTO produk VALUES (%s,%s,%s)",
                                (new_id, nama.strip(), merek.strip()),
                            )
                            conn.commit()
                            st.success(f"Produk **{new_id} ({merek.strip()} {nama.strip()})** tersimpan.")
                        finally:
                            conn.close()

    with tab3:
        produk = query("SELECT * FROM produk ORDER BY id_produk")
        if produk.empty:
            st.info("Tambahkan produk terlebih dahulu.")
        else:
            with st.container(border=True):
                with st.form("form_varian", clear_on_submit=True):
                    pilih = st.selectbox(
                        "Produk Induk",
                        produk["id_produk"],
                        format_func=lambda i: "{} - {}".format(
                            produk.set_index("id_produk").loc[i, "merek"],
                            produk.set_index("id_produk").loc[i, "nama_produk"],
                        ),
                    )
                    c1, c2, c3, c4 = st.columns(4)
                    tipe = c1.selectbox("Tipe Jual", ["decant", "BNIB"])
                    volume = c2.text_input("Volume", placeholder="contoh: 10ml")
                    harga = c3.number_input("Harga Jual (Rp)", min_value=1000, step=10000, value=50000)
                    poin = c4.number_input("Poin per Item", min_value=0, step=1)
                    if st.form_submit_button("Simpan Varian", type="primary"):
                        if not volume.strip():
                            st.error("Volume wajib diisi.")
                        else:
                            cek_dup = query(
                                "SELECT id_varian FROM varian WHERE id_produk = %s AND tipe_jual = %s AND LOWER(volume) = LOWER(%s)",
                                (pilih, tipe, volume.strip()),
                            )
                            if not cek_dup.empty:
                                st.error("Varian dengan tipe jual dan volume tersebut sudah terdaftar.")
                            else:
                                conn = get_conn()
                                try:
                                    cur = conn.cursor()
                                    new_id = next_id(cur, "varian", "id_varian", "V", 2)
                                    cur.execute(
                                        "INSERT INTO varian VALUES (%s,%s,%s,%s,%s,%s)",
                                        (new_id, tipe, volume.strip(), harga, poin, pilih),
                                    )
                                    conn.commit()
                                    st.success(f"Varian **{new_id}** tersimpan.")
                                finally:
                                    conn.close()


# ---------------------------------------------------------------
# Halaman: Pelanggan (Khusus Member Baru)
# ---------------------------------------------------------------
def page_pelanggan():
    st.title("Data Pelanggan")
    st.caption("Pendaftaran member baru dan pemantauan saldo poin pelanggan")

    tab1, tab2 = st.tabs(["Daftar Pelanggan", "Daftar Member Baru"])

    with tab1:
        st.info("Pembeli non-member dicatat terpusat menggunakan akun umum bawaan (**PL00 - Pelanggan**).")
        df_pl = query("SELECT * FROM pelanggan ORDER BY id_pelanggan")
        df_pl["no_hp"] = df_pl["no_hp"].fillna("-")
        df_pl["saldo_poin"] = df_pl["saldo_poin"].apply(lambda x: f"{int(x)} poin" if pd.notna(x) else "-")
        st.dataframe(
            df_pl,
            use_container_width=True,
            hide_index=True,
            column_config={
                "id_pelanggan": "ID Pelanggan",
                "nama_pelanggan": "Nama Pelanggan",
                "no_hp": "Nomor HP",
                "tipe_pelanggan": "Status",
                "saldo_poin": "Saldo Poin",
            },
        )

    with tab2:
        with st.container(border=True):
            with st.form("form_pelanggan", clear_on_submit=True):
                c1, c2 = st.columns(2)
                nama = c1.text_input("Nama Lengkap Pelanggan", placeholder="contoh: Dian Maharani")
                hp = c2.text_input(
                    "Nomor HP (10-14 digit, diawali 08)",
                    max_chars=14,
                    placeholder="contoh: 081234567890",
                )
                if st.form_submit_button("Simpan Member", type="primary"):
                    if not nama.strip():
                        st.error("Nama wajib diisi.")
                    elif not validasi_no_hp(hp):
                        st.error("Nomor HP wajib angka 10-14 digit dan diawali '08'.")
                    else:
                        conn = get_conn()
                        try:
                            cur = conn.cursor()
                            new_id = next_id(cur, "pelanggan", "id_pelanggan", "PL", 2)
                            cur.execute(
                                "INSERT INTO pelanggan VALUES (%s,%s,%s,'member',0)",
                                (new_id, nama.strip(), hp.strip()),
                            )
                            conn.commit()
                            st.success(f"Member **{new_id} ({nama.strip()})** berhasil didaftarkan.")
                        except mysql.connector.Error as e:
                            conn.rollback()
                            st.error(f"Gagal menyimpan (nomor HP mungkin sudah terdaftar): {e}")
                        finally:
                            conn.close()


# ---------------------------------------------------------------
# Halaman: Mutasi Stok
# ---------------------------------------------------------------
def page_mutasi():
    st.title("Mutasi & Audit Stok")
    st.caption("Pencatatan restock barang, retur Shopee, tester, pelunasan pre-order, maupun barang pecah")

    tab1, tab2 = st.tabs(["Riwayat Mutasi", "Catat Mutasi Baru"])

    with tab1:
        df_mut = query(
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
        st.dataframe(
            df_mut,
            use_container_width=True,
            hide_index=True,
            column_config={
                "id_mutasi": "ID Mutasi",
                "tanggal_waktu": "Waktu",
                "jenis_mutasi": "Jenis",
                "varian": "Varian Parfum",
                "jumlah": "Perubahan Stok",
                "nama_kasir": "Dicatat Oleh",
                "keterangan": "Keterangan",
            },
        )

    with tab2:
        stok = get_stok().set_index("id_varian")
        kasir = query("SELECT id_kasir, nama_kasir FROM kasir WHERE is_active=1").set_index("id_kasir")
        opsi_jenis_manual = ["restock", "retur", "pecah", "kadaluwarsa", "tester", "pelunasan pre-order"]

        with st.container(border=True):
            with st.form("form_mutasi", clear_on_submit=True):
                c1, c2 = st.columns(2)
                id_varian = c1.selectbox(
                    "Varian Parfum",
                    stok.index,
                    format_func=lambda i: "{} (Stok: {})".format(
                        label_varian({**stok.loc[i].to_dict(), "id_varian": i}),
                        int(stok.loc[i, "stok"]),
                    ),
                )
                jenis_pilih = c2.selectbox("Jenis Mutasi", opsi_jenis_manual)

                c3, c4 = st.columns(2)
                jumlah = c3.number_input("Jumlah Unit (angka positif)", min_value=1, step=1)
                default_k_idx = 0
                if st.session_state.get("id_kasir") in list(kasir.index):
                    default_k_idx = list(kasir.index).index(st.session_state["id_kasir"])
                id_kasir = c4.selectbox(
                    "Dicatat Oleh",
                    kasir.index,
                    index=default_k_idx,
                    format_func=lambda i: kasir.loc[i, "nama_kasir"],
                )
                ket = st.text_input("Keterangan (wajib isi nomor nota/alasan)")

                if st.form_submit_button("Simpan Mutasi", type="primary"):
                    if not ket.strip():
                        st.error("Keterangan wajib diisi.")
                    else:
                        jenis_db = "penjualan" if jenis_pilih == "pelunasan pre-order" else jenis_pilih
                        masuk = jenis_db in ("restock", "retur")
                        nilai = jumlah if masuk else -jumlah
                        if not masuk and int(stok.loc[id_varian, "stok"]) + nilai < 0:
                            st.error("Stok tidak mencukupi untuk mutasi pengurangan ini.")
                        else:
                            conn = get_conn()
                            try:
                                cur = conn.cursor()
                                new_id = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                                cur.execute(
                                    "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, "
                                    "tanggal_waktu, id_varian, id_kasir, keterangan) "
                                    "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                    (
                                        new_id,
                                        jenis_db,
                                        nilai,
                                        datetime.now().replace(microsecond=0),
                                        id_varian,
                                        id_kasir,
                                        ket.strip(),
                                    ),
                                )
                                conn.commit()
                                st.success(f"Mutasi **{new_id}** berhasil dicatat.")
                            finally:
                                conn.close()


# ---------------------------------------------------------------
# Halaman: Manajemen Kasir (Khusus Owner)
# ---------------------------------------------------------------
def page_kasir():
    st.title("Manajemen Kasir & Karyawan")
    st.caption("Khusus Owner: tambah akun kasir baru atau aktifkan/nonaktifkan akses kasir")

    tab1, tab2 = st.tabs(["Daftar Kasir", "Tambah Kasir Baru"])

    with tab1:
        df_k = query("SELECT id_kasir, nama_kasir, username, role, is_active FROM kasir ORDER BY id_kasir")
        df_k["username"] = df_k["username"].fillna("-")
        df_k["is_active"] = df_k["is_active"].apply(lambda x: "Aktif" if x else "Nonaktif")
        st.dataframe(
            df_k,
            use_container_width=True,
            hide_index=True,
            column_config={
                "id_kasir": "ID Kasir",
                "nama_kasir": "Nama Kasir",
                "username": "Username",
                "role": "Role",
                "is_active": "Status",
            },
        )

        with st.container(border=True):
            st.subheader("Ubah Status Aktif Kasir")
            df_all_k = query("SELECT id_kasir, nama_kasir, is_active FROM kasir ORDER BY id_kasir")
            opsi_k = {
                f"{r['id_kasir']} - {r['nama_kasir']} ({'Aktif' if r['is_active'] else 'Nonaktif'})": r
                for _, r in df_all_k.iterrows()
            }
            pilih_k = st.selectbox("Pilih Akun Kasir", list(opsi_k.keys()))
            status_baru = st.radio("Status Akun", ["Aktif", "Nonaktif"], horizontal=True)
            if st.button("Simpan Perubahan Status"):
                target_id = opsi_k[pilih_k]["id_kasir"]
                if target_id == st.session_state.get("id_kasir") and status_baru == "Nonaktif":
                    st.error("Tidak dapat menonaktifkan akun yang sedang Anda gunakan.")
                else:
                    val_active = 1 if status_baru == "Aktif" else 0
                    conn = get_conn()
                    try:
                        cur = conn.cursor()
                        cur.execute("UPDATE kasir SET is_active = %s WHERE id_kasir = %s", (val_active, target_id))
                        conn.commit()
                        st.success(f"Status akun {target_id} diperbarui menjadi {status_baru}.")
                        st.rerun()
                    finally:
                        conn.close()

    with tab2:
        with st.container(border=True):
            with st.form("form_kasir", clear_on_submit=True):
                c1, c2 = st.columns(2)
                nama = c1.text_input("Nama Lengkap Kasir", placeholder="contoh: Rina")
                username = c2.text_input("Username Login", placeholder="contoh: rina_kasir")

                c3, c4 = st.columns(2)
                password = c3.text_input("Password", type="password")
                role = c4.selectbox("Role", ["kasir", "owner"])

                if st.form_submit_button("Simpan Kasir Baru", type="primary"):
                    if not nama.strip() or not username.strip() or not password.strip():
                        st.error("Nama, username, dan password wajib diisi.")
                    else:
                        pw_hash = hashlib.sha256(password.strip().encode()).hexdigest()
                        conn = get_conn()
                        try:
                            cur = conn.cursor()
                            new_id = next_id(cur, "kasir", "id_kasir", "KS", 2)
                            cur.execute(
                                "INSERT INTO kasir (id_kasir, nama_kasir, username, password_hash, role, is_active) "
                                "VALUES (%s,%s,%s,%s,%s,TRUE)",
                                (new_id, nama.strip(), username.strip(), pw_hash, role),
                            )
                            conn.commit()
                            st.success(f"Akun {new_id} ({nama.strip()}) berhasil ditambahkan.")
                        except mysql.connector.Error as e:
                            conn.rollback()
                            st.error(f"Gagal menyimpan (username mungkin sudah digunakan): {e}")
                        finally:
                            conn.close()


# ---------------------------------------------------------------
# Navigasi Sidebar (Berbasis Role: Owner vs Kasir)
# ---------------------------------------------------------------
if st.session_state.get("role") == "owner":
    PAGES = {
        "Dashboard": page_dashboard,
        "Transaksi Baru": page_transaksi,
        "Riwayat Penjualan": page_riwayat,
        "Produk & Varian": page_produk,
        "Pelanggan": page_pelanggan,
        "Mutasi Stok": page_mutasi,
        "Manajemen Kasir": page_kasir,
    }
else:
    PAGES = {
        "Transaksi Baru": page_transaksi,
        "Riwayat Penjualan": page_riwayat,
        "Produk & Varian": page_produk,
        "Pelanggan": page_pelanggan,
        "Mutasi Stok": page_mutasi,
    }

with st.sidebar:
    st.markdown("## Olsera POS")
    st.caption("Sistem Manajemen Toko Parfum")
    st.divider()
    halaman = st.radio("Navigasi Menu", list(PAGES.keys()))

try:
    PAGES[halaman]()
except mysql.connector.Error as e:
    st.error(f"Tidak bisa terhubung ke database: {e}")
    st.info("Periksa konfigurasi database dan pastikan MySQL sedang berjalan.")