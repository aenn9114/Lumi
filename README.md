# Lumi Backend — FastAPI Multi-Provider Router

Backend modular untuk Lumi dengan provider aktif Gemini, Groq, dan OpenRouter.

## Struktur

```text
.
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── lumi_router.py
│   └── settings.py
├── .env.example
├── requirements.txt
└── README.md
```

## Instalasi lokal

Python 3.10+ direkomendasikan.

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

Salin `.env.example` menjadi `.env`, lalu isi minimal satu API key provider.
Jangan commit `.env` ke Git.

Jalankan:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Dokumentasi API: `http://127.0.0.1:8000/docs`

## Endpoint

### POST `/api/chat`

```json
{
  "message": "Jelaskan apa itu FastAPI",
  "history": [
    {"role": "user", "content": "Halo"},
    {"role": "assistant", "content": "Halo! Ada yang bisa dibantu?"}
  ],
  "system_prompt": "Kamu adalah Lumi, asisten yang membantu dan akurat.",
  "task": "chat"
}
```

`task` opsional. Pilihan: `fast`, `chat`, `code`, `reasoning`. Jika tidak dikirim,
router mengklasifikasikan prompt secara otomatis.

Respons sukses:

```json
{
  "reply": "FastAPI adalah ...",
  "provider": "groq",
  "model": "nama-model-aktif",
  "task": "chat",
  "errors": {}
}
```

Jika provider sebelumnya gagal lalu fallback berhasil, `errors` berisi ringkasan
provider/model yang gagal.

### POST `/api/embed`

```json
{
  "texts": ["Lumi adalah asisten AI", "FastAPI adalah framework Python"],
  "dim": 384
}
```

Jika Gemini embedding tidak tersedia, endpoint tetap mengembalikan embedding lokal
deterministik dan `degraded: true`. Embedding lokal feature-hashing bukan embedding
semantik setara model neural; gunakan hanya sebagai jalur degradasi agar pipeline
tidak crash.

### GET `/api/health`

Mengembalikan konfigurasi model (tanpa API key) dan status cooldown/circuit breaker.

Jika `API_ACCESS_TOKEN` diisi, kirim header:
`Authorization: Bearer <token>`.

## Routing

- `fast`: Groq fast → Gemini fast → OpenRouter fast
- `chat`: Groq chat → Gemini chat → OpenRouter chat
- `code`: OpenRouter code → Gemini code → Groq code
- `reasoning`: Gemini reasoning → OpenRouter reasoning → Groq reasoning

Setiap tuple provider/model dapat diubah melalui environment variable. Circuit breaker
menggunakan cooldown 60, 120, 240, lalu maksimum 300 detik. Jika semua provider
cooldown, router tetap mencoba sesuai urutan sebagai last resort.

## Catatan production

1. Nama model pada `.env.example` adalah default contoh, bukan jaminan model masih
   tersedia atau gratis. Periksa dashboard/dokumentasi resmi provider dan ganti model
   sesuai katalog serta kuota akun.
2. Free tier memiliki rate limit, kuota, dan ketentuan yang dapat berubah. Router
   melakukan fallback, bukan menjamin layanan gratis tanpa batas.
3. Jalankan di belakang HTTPS reverse proxy/load balancer pada deployment publik.
4. Atur `API_ACCESS_TOKEN` dengan secret acak panjang; batasi akses `/api/health`
   karena endpoint tersebut mengungkap status konfigurasi provider.
5. Tambahkan monitoring eksternal, log terstruktur, backup, dan pembatasan request
   per pengguna/IP di gateway produksi.
6. Circuit breaker saat ini berada di memori proses. Jika menjalankan beberapa worker,
   setiap worker memiliki status breaker sendiri. Gunakan Redis/shared state bila
   membutuhkan breaker lintas-worker.
7. Embedding local hash deterministic hanya menjaga bentuk vektor dan ketersediaan
   pipeline; jangan mencampur embedding lokal dan Gemini dalam satu index tanpa
   versioning/re-indexing karena ruang vektornya tidak kompatibel.


## Integrasi frontend Streamlit Lumi

Frontend modular menggunakan `lumi/state.py` untuk mengirim chat ke FastAPI.
Pastikan `.env` di root proyek memuat:

```env
LUMI_BACKEND_URL=http://127.0.0.1:8000/api/chat
API_ACCESS_TOKEN=isi_token_yang_sama_dengan_backend
```

Jika `API_ACCESS_TOKEN` pada backend kosong, autentikasi dimatikan untuk penggunaan
lokal. Untuk penggunaan normal, samakan token frontend dan backend.

Jalankan dua terminal dari root proyek:

Terminal 1 — backend:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Terminal 2 — frontend:

```bash
streamlit run app.py
```

Frontend menggunakan `POST /api/chat/stream` dengan Server-Sent Events (SSE).
Saat ini router provider mengembalikan jawaban lengkap terlebih dahulu, kemudian
endpoint SSE mengirimkannya dalam potongan UTF-8 agar teks tampil bertahap. Ini
adalah progressive display, belum native token streaming dari provider.

Endpoint `POST /api/chat` tetap tersedia untuk pemanggilan non-streaming dan
pengujian melalui Swagger.
