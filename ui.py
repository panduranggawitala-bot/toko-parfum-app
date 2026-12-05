import streamlit as st
from config import rupiah
from db import label_varian

KOLOM_STOK = {
    "id_varian": "ID Varian",
    "merek": "Merek",
    "nama_produk": "Nama Produk",
    "tipe_jual": "Tipe",
    "volume": "Volume",
    "harga_jual": "Harga Jual",
    "poin_per_item": "Poin/Item",
    "poin_tukar": "Syarat Tukar Poin",
    "stok": "Stok",
}


def box():
    return st.container(border=True)


def tabel(df, labels=None, rupiah_cols=()):
    df = df.copy()
    for c in rupiah_cols:
        df[c] = df[c].apply(rupiah)
    st.dataframe(df, use_container_width=True, hide_index=True, column_config=labels)


def nama_varian(stok, i):
    return label_varian({**stok.loc[i].to_dict(), "id_varian": i})


def label_stok(stok, i):
    return f"{nama_varian(stok, i)} (Stok: {int(stok.loc[i, 'stok'])})"


def idx_kasir_login(ids):
    ids = list(ids)
    return ids.index(st.session_state["id_kasir"]) if st.session_state.get("id_kasir") in ids else 0