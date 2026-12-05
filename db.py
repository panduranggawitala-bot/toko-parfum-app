import os
import mysql.connector
import pandas as pd
from contextlib import contextmanager


def get_conn():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", 3306)),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "toko_parfum"),
    )


def query(sql: str, params=None) -> pd.DataFrame:
    conn = get_conn()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params or ())
        return pd.DataFrame(cur.fetchall())
    finally:
        conn.close()


def execute(sql: str, params=None) -> None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(sql, params or ())
        conn.commit()
    finally:
        conn.close()


def next_id(cur, table: str, col: str, prefix: str, width: int) -> str:
    """Buat ID berikutnya secara otomatis, contoh: PJ006 -> PJ007."""
    cur.execute(
        f"SELECT {col} FROM {table} WHERE {col} LIKE %s "
        f"ORDER BY LENGTH({col}) DESC, {col} DESC LIMIT 1",
        (prefix + "%",),
    )
    row = cur.fetchone()
    n = int(row[0][len(prefix):]) + 1 if row else 1
    return f"{prefix}{n:0{width}d}"


def get_stok() -> pd.DataFrame:
    return query(
        """
        SELECT v.id_varian, p.merek, p.nama_produk, v.tipe_jual, v.volume,
               v.harga_jual, v.poin_per_item, v.poin_tukar,
               COALESCE(SUM(m.jumlah), 0) AS stok
        FROM varian v
        JOIN produk p ON p.id_produk = v.id_produk
        LEFT JOIN mutasi_stok m ON m.id_varian = v.id_varian
        GROUP BY v.id_varian, p.merek, p.nama_produk, v.tipe_jual, v.volume,
                 v.harga_jual, v.poin_per_item, v.poin_tukar
        ORDER BY v.id_varian
        """
    )


def label_varian(r) -> str:
    return (
        f"{r['id_varian']} - {r['merek']} {r['nama_produk']} "
        f"({r['tipe_jual']} {r['volume']})"
    )

@contextmanager
def db_cursor():
    conn = get_conn()
    try:
        conn.start_transaction()
        yield conn.cursor()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()