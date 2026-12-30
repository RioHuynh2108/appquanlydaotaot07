# appquanlydaotaot07 — Hệ thống Quản lý Phân công & Khối lượng Giảng viên (v5.6)

Bản hoàn chỉnh **gộp Frontend + Backend + cấu hình triển khai online** (1 link HTTPS duy nhất).

## Đã tích hợp sẵn
- Giao diện đồng bộ (Sidebar xanh rêu, Topbar xanh lá, khung logo `/assets/cand_logo.png`).
- 2 tab **Danh mục TK / HP / Phòng** và **Cập nhật trực tiếp** nằm ngay trong `index.html`.
- `backend/app/main.py` phục vụ luôn cả `frontend/` trên cùng cổng FastAPI (không cần cổng `5500`).
- `frontend/index.html` tự động gọi API theo `window.location.origin` (không hardcode `127.0.0.1:8000`).
- `backend/requirements.txt` đã có `psycopg2-binary` để kết nối PostgreSQL trên cloud.
- Cấu hình deploy đầy đủ: `Dockerfile`, `.dockerignore`, `render.yaml`, `Procfile`, `.env.example`.

## Chạy thử local (chỉ 1 cửa sổ PowerShell)
```powershell
cd backend
python seed_data.py
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Mở thẳng **`http://127.0.0.1:8000/`** (tài khoản mẫu: `phongdaotao` / `123456`).

## Triển khai online (Render Blueprint)
1. Push thư mục này lên GitHub.
2. Trên Render.com: **New +** → **Blueprint** → chọn repo → **Apply**.
3. Khi dịch vụ đã **Live**, mở **Shell** trên Render và chạy 1 lần:
   ```bash
   cd backend && python seed_data.py
   ```
