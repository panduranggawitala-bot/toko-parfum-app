import re

# Aturan bisnis toko parfum
PHONE_REGEX = r"^08\d{8,12}$"  # Wajib awalan 08, panjang 10–14 digit
JENIS_MUTASI_LIST = ["restock", "retur", "pecah", "kadaluwarsa", "tester", "penjualan"]
TIPE_TRANSAKSI_LIST = ["langsung", "shopee", "pre-order"]
METODE_BAYAR_LIST = ["QRIS", "transfer", "tunai"]


def rupiah(x) -> str:
    return "Rp {:,.0f}".format(float(x)).replace(",", ".")


def validasi_no_hp(hp: str) -> bool:
    return bool(re.fullmatch(PHONE_REGEX, hp.strip()))