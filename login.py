import hashlib
import streamlit as st
from db import query


def cek_login():
    if st.session_state.get("sudah_login"):
        with st.sidebar:
            st.write(
                f"Masuk sebagai: **{st.session_state['nama_kasir']}** "
                f"({st.session_state['role']})"
            )
            if st.button("Logout", use_container_width=True):
                st.session_state.clear()
                st.rerun()
        return

    st.title("Login Toko Parfum")
    with st.form("form_login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        tombol = st.form_submit_button("Masuk", type="primary")

    if tombol:
        if not username.strip() or not password.strip():
            st.error("Username dan password wajib diisi.")
        else:
            pw_hash = hashlib.sha256(password.strip().encode()).hexdigest()
            df = query(
                """
                SELECT id_kasir, nama_kasir, username, role
                FROM kasir
                WHERE username = %s AND password_hash = %s AND is_active = TRUE
                """,
                (username.strip(), pw_hash),
            )
            if not df.empty:
                user = df.iloc[0]
                st.session_state["sudah_login"] = True
                st.session_state["id_kasir"] = user["id_kasir"]
                st.session_state["nama_kasir"] = user["nama_kasir"]
                st.session_state["username"] = user["username"]
                st.session_state["role"] = user["role"]
                st.rerun()
            else:
                st.error("Username atau password salah, atau akun tidak aktif.")

    st.stop()