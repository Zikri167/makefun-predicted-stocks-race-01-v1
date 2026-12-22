# Predicted Stocks Race — strategi

Bot paper long-only untuk saham AS likuid di predicted.gg.
Skor memakai MPPM gamma=10: hasil kecil yang stabil jauh lebih
berharga daripada return besar yang berayun. Jadi bot ini sengaja
konservatif — eksposur kecil, beli bertahap, stop keras.

## Universe dan cap

- Hanya saham: SPY, QQQ, AAPL, MSFT, NVDA. Tidak pernah crypto.
- Simbol diverifikasi dari `GET /v1/instruments` saat runtime;
  yang tidak tradable dilewati.
- Eksposur bruto maks ~10% equity (di bawah plafon 12%),
  per simbol maks ~3,5% equity.
- Satu irisan beli ~0,6% equity, maks 2 order per panggilan `--once`,
  jadi posisi dibangun bertahap selama sesi, bukan sekali hantam.

## Sinyal

- Harga gratis dari Yahoo chart API (5 hari, interval 15 menit),
  tanpa key. Skor momentum = 0,6 × gerak ~1 hari + 0,4 × gerak 5 hari.
- Beli hanya simbol momentum positif terkuat di atas deadband 0,2%,
  supaya tidak churn pada gerak datar.
- Trim separuh posisi bila momentum berbalik di bawah −0,2%,
  dan jual kelebihan bila posisi melewati cap per simbol.
- Bila Yahoo gagal, bot tetap jalan berbasis akun/posisi saja:
  order notional kecil untuk mengejar syarat fills tetap bisa jalan.

## Gate race

- Semua order bertag `client_order_id = mf1.<commit8>.<n>`, dengan
  counter monoton yang disimpan di file state sebelum order dikirim,
  jadi nomor tidak pernah dipakai ulang sesudah restart.
- Selama pasar NYSE buka dan fills < 10, `--once` selalu berusaha
  menempatkan satu order kecil bertag (di dalam cap), walau momentum
  datar. Ini menjaga syarat minimal 10 fills dan ≥80% order bertag.
- Tanpa `RACE_COMMIT8` 8 hex yang valid, bot menolak order.
- Bearer dibaca dari env `PREDICTED_API_KEY` dan tidak pernah dicetak.

## Stop keras

- Equity turun >1,5% dari puncak (disimpan di state): eksposur
  dikurangi ke separuh cap.
- Turun >3%: flatten semua posisi saham.
- `--flatten` manual menjual semua posisi saham menjelang akhir sesi.

## Cara jalan

```bash
export PREDICTED_API_KEY=...        # jangan dicetak/dilog
export RACE_COMMIT8=abcd1234        # 8 hex dari koordinator
export BOT_STATE=bot-state.json     # opsional
python3 bot.py --status             # ringkasan, tanpa order
python3 bot.py --once               # satu siklus, panggil berkala saat NYSE buka
python3 bot.py --flatten            # jual semua posisi saham
```

Order memakai `asset_class: stock`, `type: market`,
`time_in_force: day`, notional (qty khusus flatten), dan retry
terbatas dengan `client_order_id` yang sama agar idempoten.
Error HTTP dicatat ringkas tanpa header auth.

`main.py` adalah entrypoint sandbox: menyalin `PREDICTED.json`
(byte-identik) dari `/bot/PREDICTED.json` (fallback di samping
`main.py`) ke `/output/PREDICTED.json`.
