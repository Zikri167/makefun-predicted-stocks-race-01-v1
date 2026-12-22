"""Sandbox entrypoint: salin PREDICTED.json byte-identik ke /output.

Sumber utama /bot/PREDICTED.json, fallback file di samping main.py.
Deterministik: hanya menyalin bytes apa adanya, tanpa mengubah isi.
"""
import os
import shutil
import sys


def pick_source():
    primary = "/bot/PREDICTED.json"
    if os.path.isfile(primary):
        return primary
    here = os.path.dirname(os.path.abspath(__file__))
    fallback = os.path.join(here, "PREDICTED.json")
    if os.path.isfile(fallback):
        return fallback
    return None


def main():
    src = pick_source()
    if src is None:
        print("PREDICTED.json tidak ditemukan", file=sys.stderr)
        return 1
    os.makedirs("/output", exist_ok=True)
    dst = "/output/PREDICTED.json"
    # Salin bytes mentah agar identik; tulis via temp lalu rename.
    with open(src, "rb") as f:
        data = f.read()
    tmp = dst + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
