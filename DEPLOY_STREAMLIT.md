# Lumi — Streamlit Only

Versi ini menjalankan router Gemini/Groq/OpenRouter langsung dari proses Streamlit. FastAPI dan Uvicorn tidak diperlukan untuk menjalankan chat.

## Jalankan lokal

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
streamlit run app.py
```

Untuk lokal, isi variabel provider di `.env` (jangan commit file ini). Untuk Streamlit Community Cloud, masukkan variabel ke **App → Settings → Secrets**. Lihat `.streamlit/secrets.toml.example`.

## Deploy

1. Pastikan `.env`, `.venv`, dan `__pycache__` tidak masuk GitHub.
2. Push folder proyek ini ke repository GitHub.
3. Di Streamlit Community Cloud, pilih repository, branch, dan `app.py` sebagai Main file path.
4. Masukkan API keys di App settings → Secrets.
5. Deploy.

## Catatan teknis

- Multi-provider routing, model selection, fallback, circuit breaker, dan embedding router dipertahankan dari `app/lumi_router.py`.
- Respons model tetap dihasilkan utuh oleh provider. Efek progressive reveal pada UI hanya animasi tampilan, bukan token streaming asli.
- Riwayat chat tersimpan di `st.session_state` selama sesi browser aktif; belum menjadi penyimpanan permanen lintas sesi/perangkat.
- `app/main.py` (FastAPI) tidak disertakan di versi ini.
