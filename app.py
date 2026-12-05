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
            tipe_trx = c3.selectbox("Tipe Transaksi", TIPE_TRANSAKSI_LIST)

            is_member = pel.loc[id_pel, "tipe_pelanggan"] == "member"
            saldo = int(pel.loc[id_pel, "saldo_poin"]) if is_member else 0
            tukar, poin_dipakai = False, 0

            if is_member:
                st.info(f"Saldo poin member **{pel.loc[id_pel, 'nama_pelanggan']}**: **{saldo} poin**")
                if saldo > 0:
                    tukar = st.checkbox("Tukar poin (barang gratis, harga Rp 0)")
                    if tukar:
                        poin_dipakai = st.number_input("Jumlah poin yang dipakai", 1, saldo, min(10, saldo))
                else:
                    st.caption("Poin belum mencukupi untuk ditukar (minimal 1 poin).")

        with box():
            st.subheader("2. Pilih Varian Parfum")
            id_varian = st.selectbox("Varian", stok.index, format_func=lambda i: label_stok(stok, i))
            harga_satuan = 0 if tukar else int(stok.loc[id_varian, "harga_jual"])

            a1, a2 = st.columns(2)
            jumlah = a1.number_input("Jumlah Unit", min_value=1, step=1, value=1)
            a2.metric("Harga Satuan (Otomatis)", rupiah(harga_satuan))

            if st.button("Tambah ke Keranjang", use_container_width=True):
                if tipe_trx != "pre-order" and cart.get(id_varian, 0) + jumlah > int(stok.loc[id_varian, "stok"]):
                    st.error("Stok tidak mencukupi.")
                else:
                    cart[id_varian] = cart.get(id_varian, 0) + jumlah
                    st.rerun()

    with col_kanan, box():
        st.subheader("3. Ringkasan Keranjang")
        if not cart:
            st.info("Keranjang masih kosong. Tambahkan parfum di panel kiri.")
            return

        df = pd.DataFrame({"id_varian": list(cart), "jumlah": list(cart.values())})
        df["produk"] = df["id_varian"].map(lambda i: nama_varian(stok, i))
        df["harga"] = 0 if tukar else df["id_varian"].map(lambda i: int(stok.loc[i, "harga_jual"]))
        df["subtotal"] = df["jumlah"] * df["harga"]

        tabel(
            df[["produk", "jumlah", "harga", "subtotal"]],
            {"produk": "Item", "jumlah": "Qty", "harga": "Harga", "subtotal": "Subtotal"},
            ["harga", "subtotal"],
        )

        total = int(df["subtotal"].sum())
        st.divider()
        st.markdown(f"### Total Tagihan: {rupiah(total)}")

        if tukar:
            metode = None
            st.caption("Metode pembayaran dikosongkan (penukaran poin).")
        elif tipe_trx == "pre-order":
            metode = st.selectbox("Metode Pembayaran", ["transfer"])
            st.warning("Pre-order wajib DP transfer dan stok tidak langsung berkurang.")
        else:
            metode = st.selectbox("Metode Pembayaran", METODE_BAYAR_LIST)

        b1, b2 = st.columns(2)
        if b1.button("Kosongkan", use_container_width=True):
            cart.clear()
            st.session_state["notif"] = f"Transaksi **{id_pj}** berhasil disimpan!"
            st.rerun()

        if b2.button("Simpan Transaksi", type="primary", use_container_width=True):
            if tipe_trx != "pre-order":
                for vid, qty in cart.items():
                    if qty > int(stok.loc[vid, "stok"]):
                        st.error(f"Stok {nama_varian(stok, vid)} tidak mencukupi.")
                        return
            try:
                now = datetime.now().replace(microsecond=0)
                poin_didapat = 0
                with db_cursor() as cur:
                    id_pj = next_id(cur, "penjualan", "id_penjualan", "PJ", 3)
                    cur.execute(
                        "INSERT INTO penjualan VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        (id_pj, now, tipe_trx, metode, id_pel, id_kasir, total),
                    )
                    for vid, qty in cart.items():
                        harga_item = 0 if tukar else int(stok.loc[vid, "harga_jual"])
                        cur.execute("INSERT INTO detail_penjualan VALUES (%s,%s,%s,%s)", (id_pj, vid, qty, harga_item))
                        poin_didapat += int(stok.loc[vid, "poin_per_item"]) * qty
                        if tipe_trx != "pre-order":
                            id_m = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                            ket = id_pj + (" (tukar poin)" if tukar else "")
                            cur.execute(
                                "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, tanggal_waktu, "
                                "id_varian, id_kasir, keterangan) VALUES (%s,'penjualan',%s,%s,%s,%s,%s)",
                                (id_m, -qty, now, vid, id_kasir, ket),
                            )
                    if is_member:
                        delta = -poin_dipakai if tukar else poin_didapat
                        cur.execute("UPDATE pelanggan SET saldo_poin = saldo_poin + %s WHERE id_pelanggan=%s", (delta, id_pel))
                cart.clear()
                st.success(f"Transaksi **{id_pj}** berhasil disimpan!")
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

    tabel(
        df,
        {
            "id_penjualan": "No. Nota", "tanggal_waktu": "Waktu Transaksi", "tipe_transaksi": "Kanal",
            "metode_pembayaran": "Metode Bayar", "nama_pelanggan": "Pelanggan",
            "nama_kasir": "Kasir", "total_nilai": "Total Nilai",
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
        produk = query("SELECT * FROM produk ORDER BY id_produk").set_index("id_produk")
        if produk.empty:
            st.info("Tambahkan produk terlebih dahulu.")
        else:
            with box(), st.form("form_varian", clear_on_submit=True):
                pilih = st.selectbox(
                    "Produk Induk", produk.index,
                    format_func=lambda i: f"{produk.loc[i, 'merek']} - {produk.loc[i, 'nama_produk']}",
                )
                c1, c2, c3, c4 = st.columns(4)
                tipe = c1.selectbox("Tipe Jual", ["decant", "BNIB"])
                volume = c2.text_input("Volume", placeholder="contoh: 10ml")
                harga = c3.number_input("Harga Jual (Rp)", min_value=1000, step=10000, value=50000)
                poin = c4.number_input("Poin per Item", min_value=0, step=1)
                if st.form_submit_button("Simpan Varian", type="primary"):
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
                                cur.execute("INSERT INTO varian VALUES (%s,%s,%s,%s,%s,%s)", (new_id, tipe, vol_clean, harga, poin, pilih))
                            st.success(f"Varian **{new_id}** tersimpan.")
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
                harga_lama, poin_lama = int(stok_var.loc[pilih_v, "harga_jual"]), int(stok_var.loc[pilih_v, "poin_per_item"])
                with st.form("form_ubah_harga"):
                    c1, c2 = st.columns(2)
                    harga_baru = c1.number_input("Harga Jual Baru (Rp)", 1000, step=10000, value=harga_lama, key=f"h_{pilih_v}")
                    poin_baru = c2.number_input("Poin per Item Baru", 0, step=1, value=poin_lama, key=f"p_{pilih_v}")
                    if st.form_submit_button("Simpan Perubahan Harga", type="primary"):
                        if (harga_baru, poin_baru) == (harga_lama, poin_lama):
                            st.warning("Tidak ada perubahan.")
                        else:
                            with db_cursor() as cur:
                                cur.execute("UPDATE varian SET harga_jual=%s, poin_per_item=%s WHERE id_varian=%s", (harga_baru, poin_baru, pilih_v))
                            st.success(f"Varian **{pilih_v}** diperbarui: **{rupiah(harga_baru)}** ({poin_baru} poin/item).")
                            st.session_state["notif"] = f"Varian **{pilih_v}** diperbarui: **{rupiah(harga_baru)}** ({poin_baru} poin/item)."
                            st.rerun()


# ---------------------------------------------------------------
# 5. Pelanggan
# ---------------------------------------------------------------
def page_pelanggan():
    st.title("Data Pelanggan")
    st.caption("Pendaftaran member baru dan pemantauan saldo poin pelanggan")

    tab1, tab2 = st.tabs(["Daftar Pelanggan", "Daftar Member Baru"])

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
        with box(), st.form("form_mutasi", clear_on_submit=True):
            c1, c2 = st.columns(2)
            id_varian = c1.selectbox("Varian Parfum", stok.index, format_func=lambda i: label_stok(stok, i))
            jenis_pilih = c2.selectbox("Jenis Mutasi", ["restock", "retur", "pecah", "kadaluwarsa", "tester", "pelunasan pre-order"])

            c3, c4 = st.columns(2)
            jumlah = c3.number_input("Jumlah Unit (angka positif)", min_value=1, step=1)
            id_kasir = c4.selectbox("Dicatat Oleh", kasir.index, index=idx_kasir_login(kasir.index), format_func=lambda i: kasir.loc[i, "nama_kasir"])
            ket = st.text_input("Keterangan (wajib isi nomor nota/alasan)").strip()

            if st.form_submit_button("Simpan Mutasi", type="primary"):
                jenis_db = "penjualan" if jenis_pilih == "pelunasan pre-order" else jenis_pilih
                masuk = jenis_db in ("restock", "retur")
                nilai = jumlah if masuk else -jumlah
                if not ket:
                    st.error("Keterangan wajib diisi.")
                elif not masuk and int(stok.loc[id_varian, "stok"]) + nilai < 0:
                    st.error("Stok tidak mencukupi untuk mutasi pengurangan ini.")
                else:
                    with db_cursor() as cur:
                        new_id = next_id(cur, "mutasi_stok", "id_mutasi", "M", 3)
                        cur.execute(
                            "INSERT INTO mutasi_stok (id_mutasi, jenis_mutasi, jumlah, tanggal_waktu, id_varian, id_kasir, keterangan) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                            (new_id, jenis_db, nilai, datetime.now().replace(microsecond=0), id_varian, id_kasir, ket),
                        )
                    st.success(f"Mutasi **{new_id}** berhasil dicatat.")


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
                    with db_cursor() as cur:
                        cur.execute("UPDATE kasir SET is_active = %s WHERE id_kasir = %s", (int(status_baru == "Aktif"), target))
                    st.success(f"Status akun {target} diperbarui menjadi {status_baru}.")
                    st.session_state["notif"] = f"Status akun {target} diperbarui menjadi {status_baru}."
                    st.rerun()

        with c_kanan, box():
            st.subheader("Reset Password Kasir")
            target_pw = st.selectbox("Pilih Akun Kasir", data.index, format_func=lambda i: f"{i} - {data.loc[i, 'nama_kasir']}", key="reset_pw_user")
            pw_baru = st.text_input("Password Baru", type="password", key="pw_baru_input").strip()
            if st.button("Simpan Password Baru", use_container_width=True):
                if not pw_baru:
                    st.error("Password baru wajib diisi.")
                else:
                    pw_hash = hashlib.sha256(pw_baru.encode()).hexdigest()
                    with db_cursor() as cur:
                        cur.execute("UPDATE kasir SET password_hash = %s WHERE id_kasir = %s", (pw_hash, target_pw))
                    st.success(f"Password untuk akun **{target_pw}** berhasil direset.")

    with tab2, box(), st.form("form_kasir", clear_on_submit=True):
        c1, c2 = st.columns(2)
        nama = c1.text_input("Nama Lengkap Kasir", placeholder="contoh: Rina").strip()
        username = c2.text_input("Username Login", placeholder="contoh: rina_kasir").strip()
        c3, c4 = st.columns(2)
        password = c3.text_input("Password", type="password").strip()
        role = c4.selectbox("Role", ["kasir", "owner"])
        if st.form_submit_button("Simpan Kasir Baru", type="primary"):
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
                    st.success(f"Akun {new_id} ({nama}) berhasil ditambahkan.")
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

sudah sesuai kan