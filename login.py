import hmac
import streamlit as st

def cek_login():
    if st.session_state.get("sudah_login"):
        with st.sidebar:
            st.write(f"Masuk sebagai: **{st.session_state['username']}**")
            if st.button("Logout"):
                st.session_state.clear()
                st.rerun()
        return

    st.title("Login Toko Parfum")
    with st.form("form_login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        tombol = st.form_submit_button("Masuk")

    if tombol:
        users = st.secrets["users"]
        if username in users and hmac.compare_digest(
            password.encode(), users[username].encode()
        ):
            st.session_state["sudah_login"] = True
            st.session_state["username"] = username
            st.rerun()
        else:
            st.error("Username atau password salah.")

    st.stop()  # halaman lain tidak tampil sebelum login