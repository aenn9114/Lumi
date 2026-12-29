# Lumi Traffic Protection Patch

Patch ini menambahkan antrean request, pembatas concurrency, retry/backoff, dan pencegahan pengiriman ganda. Patch hanya mengganti `backend.py` dan `lumi/state.py`; CSS, tema, switch, sidebar, dan layout tidak diubah.

## 1. File yang diganti

Salin file dari ZIP dengan struktur yang sama:

- `backend.py` → folder utama `E:\Lumi\backend.py`
- `lumi/state.py` → `E:\Lumi\lumi\state.py`

Jangan mengganti `app.py`, `lumi/chat.py`, `lumi/theme.py`, `lumi/sidebar.py`, `styles/`, atau `assets/`.

Buat backup kedua file lama terlebih dahulu.

## 2. Tambahkan konfigurasi ke `.env`

Gabungkan baris di `.env.rate-limit.example` ke `.env` yang sekarang. Jangan menghapus tiga variabel FreeLLMAPI yang telah ada (`FREELLMAPI_BASE_URL`, `FREELLMAPI_API_KEY`, `FREELLMAPI_MODEL`).

Nilai default:

- Maksimal 2 request AI aktif pada satu waktu.
- Maksimal 10 request menunggu dalam antrean.
- Waktu tunggu antrean maksimal 60 detik.
- Maksimal 3 percobaan AI (percobaan awal + 2 retry).
- Exponential backoff dengan jeda awal 1,5 detik dan maksimum 8 detik.
- Timeout frontend dihitung otomatis agar lebih panjang daripada gabungan batas antrean dan percobaan AI. Anda dapat menimpanya dengan `LUMI_FRONTEND_TIMEOUT` jika perlu.

## 3. Jalankan

Terminal 1 (satu worker agar antrean in-memory konsisten):

```powershell
cd E:\Lumi
python -m uvicorn backend:app --host 127.0.0.1 --port 8000 --reload
```

Terminal 2:

```powershell
cd E:\Lumi
streamlit run app.py
```

## 4. Periksa antrean

Buka endpoint berikut di browser:

- `http://127.0.0.1:8000/health`
- `http://127.0.0.1:8000/health/traffic`
- `http://127.0.0.1:8000/health/freellmapi`

`/health/traffic` menampilkan jumlah request aktif, menunggu, diterima, dan ditolak tanpa membocorkan prompt atau API key.

## 5. Cara kerja dan batasan

- Queue dan deduplikasi bersifat in-memory per satu proses Uvicorn. Jalankan satu worker seperti perintah di atas.
- Permintaan identik dengan `request_id` yang sama akan menerima hasil tersimpan, bukan mengirim panggilan AI kedua.
- Retry terbatas untuk HTTP 429, 5xx sementara, timeout, dan gangguan koneksi. Kesalahan API key atau input tidak di-retry.
- Jika provider mengirim `Retry-After` yang lebih panjang dari batas retry otomatis, backend mengembalikan 429 beserta header tersebut dan tidak mencoba terlalu cepat.
- Fallback antarprovider tetap dikelola FreeLLMAPI. Backend tidak mengganti provider secara manual.
- Patch ini mengurangi lonjakan permintaan, tetapi tidak menambah kuota gratis atau menghilangkan batas RPM/TPM dari Gemini, Groq, maupun OpenRouter.
