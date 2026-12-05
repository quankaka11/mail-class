# Tri des mails — Menuiserie Ghezzi

🇻🇳 Tiếng Việt (trang này) · 🇫🇷 [Français](README.fr.md) · 🇬🇧 [English](README.en.md)

Ứng dụng web giúp mỗi người dùng phân loại mail công trình của chính mình.

1. Người dùng đăng nhập bằng **Microsoft (Outlook)** hoặc **Google (Gmail)**, rồi tự kết nối hộp thư của mình.
2. Hệ thống đọc mail chưa đọc và đề xuất **công trình + thư mục** cho từng tệp đính kèm, theo quy tắc trong [docs/rule.md](docs/rule.md). Bản này chưa dùng LLM.
3. Người dùng vào màn hình **Cần duyệt**: xem trước tệp, sửa nếu sai, rồi duyệt.
4. Người dùng tải **ZIP** giữ nguyên cây thư mục (`HOTEL MERCURE_ME/060_CORRESPONDANCES/PV/…`) và giải nén vào thư mục Chantiers trên máy họ.
5. Chứng từ kế toán chỉ được chuyển cho kế toán **sau khi duyệt**, và gửi từ chính hộp thư của người dùng.

**Máy chạy hệ thống không lưu tài liệu.** Nó chỉ lưu kết quả phân loại và token đã mã hoá. Khi người dùng xem trước hoặc tải về, tệp được đọc lại từ hộp thư của họ. Mỗi người chỉ thấy tài liệu của mình; admin chỉ quản lý cấu hình và xem số liệu tổng.

---

## A. Dành cho dev: chuẩn bị một lần

Mọi bước dưới đây dùng **tài khoản của dev**. Không cần quyền admin của công ty người dùng.

### A1. Google (tuỳ chọn, cho người dùng Gmail)

1. Vào <https://console.cloud.google.com/> → tạo project → **APIs & Services → Library** → bật **Gmail API**.
2. Cấu hình **OAuth consent screen**:
   - Chọn External.
   - Thêm scope `openid`, `userinfo.email`, `userinfo.profile`, `gmail.modify`.
   - Bấm **Publish app**. Nếu để ở *Testing*, token sẽ hết hạn sau 7 ngày.
3. Vào **Credentials → OAuth client ID (Web application)** và thêm redirect URI `https://<NGROK_DOMAIN>/auth/callback`.
4. Copy client ID và secret vào `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`, hoặc đặt file JSON tải về vào `data/credentials.json`.

### A2. Microsoft (cho người dùng Outlook / Microsoft 365)

1. Đăng nhập <https://entra.microsoft.com> bằng **bất kỳ tài khoản Microsoft nào của dev**. Nếu tài khoản chưa có "tenant", đăng ký Azure miễn phí là được tạo tự động.
2. Vào **App registrations → New registration**:
   - Name: `Tri des mails Ghezzi`.
   - Supported account types: **Accounts in any organizational directory and personal Microsoft accounts**.
   - Redirect URI, loại *Web*: `https://<NGROK_DOMAIN>/auth/microsoft/callback`.
3. Vào **Certificates & secrets → New client secret**. Copy cột **Value** (không phải *Secret ID*) vào `MS_CLIENT_SECRET`, và ghi lại ngày hết hạn (tối đa 24 tháng).
4. Vào **Overview** và copy *Application (client) ID* vào `MS_CLIENT_ID`. Giữ `MS_TENANT=common`.
5. Vào **API permissions → Microsoft Graph → Delegated** và thêm `User.Read`, `Mail.ReadWrite`, `Mail.Send`, `offline_access`, `openid`, `profile`, `email`.

**Admin consent là gì?** Đây không phải việc của dev. Admin Microsoft 365 của **mỗi công ty** quyết định nhân viên có được tự cho ứng dụng bên ngoài đọc mail công ty hay không.
- Nếu được, người dùng tự đồng ý và dùng ngay.
- Nếu màn hình hiện *"Need admin approval"*, admin của công ty đó duyệt **một lần cho cả công ty** bằng link `https://login.microsoftonline.com/<tenant-id-công-ty>/adminconsent?client_id=<MS_CLIENT_ID>`.

Muốn chỉ cho một số công ty đăng nhập thì điền ID tenant của họ vào `MS_ALLOWED_TENANT_IDS`. ID tenant được ghi trong log ở lần đăng nhập đầu tiên.

> Microsoft 365 đã tắt đăng nhập bằng mật khẩu (IMAP/SMTP) cho ứng dụng bên ngoài. Người dùng gõ mật khẩu trên trang của Microsoft; ứng dụng **không bao giờ** thấy mật khẩu.

### A3. ngrok

1. Tạo tài khoản tại <https://dashboard.ngrok.com>.
2. Vào **Domains** và copy domain mà ngrok **tự cấp**, ví dụ `xxxx-yyyy.ngrok-free.dev`. Gói Free không cho tự đặt tên (sẽ lỗi `ERR_NGROK_313`).
3. Dùng domain đó cho `NGROK_DOMAIN`, cho `APP_BASE_URL=https://…`, và cho cả hai redirect URI ở A1/A2.
4. Authtoken:
   - Nếu máy chạy đã đăng nhập ngrok (`ngrok config add-authtoken …`), để trống `NGROK_AUTHTOKEN`. `start.bat` sẽ tự lấy token đó.
   - Nếu chưa, dán token vào `.env`. Trường hợp này cũng là điều kiện để chạy được bằng `docker compose up -d` trực tiếp.

### A4. Danh sách công trình (quy tắc chung của hệ thống)

- Sửa `rules/chantiers.yaml`: mỗi dòng một công trình, viết đúng tên thư mục OneDrive (kèm `_MI` / `_ME`).
- Bí danh và stop-word nằm trong `rules/aliases.yaml`.
- Hệ thống đọc lại hai file này ở mỗi lượt phân loại, nên không cần khởi động lại.

---

## B. Chạy hệ thống

1. Cài **Docker Desktop**, mở lên và chờ *Engine running*. Bật *Settings → General → Start Docker Desktop when you sign in* để hệ thống tự chạy khi bật máy.
2. Lần đầu: nhấp đúp **`start.bat`**. Script tạo file `.env` để bạn điền, kiểm tra cấu hình, build rồi chạy.
3. Các lần sau thường **không cần làm gì**: container tự bật lại cùng Docker Desktop. Nếu đã tắt hệ thống, hoặc vừa sửa `.env`, chạy `docker compose up -d` (hoặc `start.bat`).

| Việc | Lệnh |
|---|---|
| Bật | `docker compose up -d` hoặc `start.bat` |
| Tắt | `docker compose down` hoặc `stop.bat` |
| Xem log | `docker compose logs -f` hoặc `logs.bat` |
| Cập nhật code | `update.bat` (`git pull` rồi `docker compose up -d --build`) |
| Tạo 15 mail mẫu (với `MAIL_SOURCE=local`) | `demo.bat` |

### Người dùng làm gì

1. Mở `https://<NGROK_DOMAIN>`, bấm **Se connecter avec Microsoft** (hoặc Google).
2. Vào **Boîtes mail → Connecter une boîte Outlook/Gmail** và cấp quyền. Mỗi người chỉ kết nối được hộp thư của chính mình.
3. Bấm **▶️ Lancer le tri**, hoặc chờ hệ thống tự chạy mỗi `POLL_INTERVAL_MIN` phút.
4. Vào **Cần duyệt (À valider)**:
   - Bấm 👁 để xem trước tệp.
   - Sửa công trình hoặc loại nếu sai.
   - Tick các dòng cần duyệt, bấm **Valider**, hoặc **Ignorer** để bỏ qua.
5. Bấm **⬇ Télécharger les nouveaux** để tải ZIP, rồi giải nén vào thư mục Chantiers (OneDrive) trên máy.

Ngôn ngữ giao diện đổi bằng nút **FR | VI | EN**.

### Thử nghiệm không cần Google/Microsoft

Đặt trong `.env`:

```
MAIL_SOURCE=local
AUTH_DISABLED=true
COMPOSE_PROFILES=
APP_BASE_URL=http://localhost:5000
```

Rồi chạy `start.bat` → `demo.bat` → bấm *Lancer le tri* → vào *À valider*.

---

## C. Xử lý sự cố

| Triệu chứng | Cách xử lý |
|---|---|
| `Configuration invalide` | Đọc dòng lỗi và sửa `.env` |
| Google `redirect_uri_mismatch` / Microsoft `AADSTS50011` | Redirect URI phải đúng y `APP_BASE_URL` + `/auth/callback` (Google) hoặc `/auth/microsoft/callback` (Microsoft) |
| Microsoft `AADSTS7000215` | `MS_CLIENT_SECRET` sai, thường do copy nhầm *Secret ID* thay vì *Value* |
| Microsoft "Need admin approval" / `AADSTS65001` | Công ty của người dùng chặn tự cấp quyền: admin của công ty đó duyệt một lần (xem A2) |
| Microsoft `AADSTS50194` / `AADSTS700016` | Loại tài khoản của app không khớp `MS_TENANT`: app "any organization + personal" phải dùng `MS_TENANT=common` |
| `ERR_NGROK_105` / `ERR_NGROK_313` / `ERR_NGROK_320` | Token ngrok sai / domain không được cấp cho tài khoản / domain thuộc tài khoản khác. Token và domain phải **cùng một tài khoản** |
| Trang "You are about to visit…" của ngrok | Cảnh báo của gói Free: bấm **Visit Site** |
| Hộp thư báo *Reconnexion requise* | Token hết hạn hoặc bị thu hồi: bấm **Reconnecter** |
| ZIP có file `_NON_INCLUS.txt` | Mail gốc đã bị xoá khỏi hộp thư nên không lấy lại được tệp |
| Mail kế toán không được gửi | Mặc định `FORWARD_ENABLED=false` (chỉ mô phỏng). Đặt `true` khi đã sẵn sàng |

---

## D. Phát triển (không dùng Docker)

```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env      # rồi sửa: MAIL_SOURCE=local, AUTH_DISABLED=true, COMPOSE_PROFILES=, APP_BASE_URL=http://localhost:5000
.\venv\Scripts\python scripts\make_sample_emails.py
.\venv\Scripts\python main.py          # http://localhost:5000
.\venv\Scripts\python -m pytest        # bộ test, gồm golden set lấy từ các bẫy trong rule.md
```

### Cấu trúc

```
main.py               FastAPI (lifespan, session, routers), uvicorn 1 worker
config.py             cấu hình .env (pydantic-settings) + kiểm tra an toàn
db.py                 SQLite: users, mailboxes, runs, events (nhật ký), documents (chờ duyệt), processed_messages
rules/                chantiers.yaml (danh sách công trình), aliases.yaml (bí danh, stop-word)
classifier/           logic thuần: normalize, chantiers (tầng 2), doctype (tầng 3), extract (zip/PDF/Excel),
                      router (tầng 1 + tổng hợp), fsutil (tên file an toàn trong ZIP)
mailsrc/              gmail_source (Gmail API), outlook_source (Microsoft Graph), local_source (.eml), parser (MIME)
services/             pipeline (phân loại → documents), documents (duyệt, forward, ZIP), access (phân quyền),
                      runner (thread + lock), scheduler, oauth (Google), oauth_ms (Microsoft), secrets, stats
web/                  i18n, deps, routers (auth, pages, review, api, health), templates, static
locales/              fr.json, vi.json, en.json
```

### Quy tắc chính (tóm tắt rule.md)

1. **Mail nội bộ** (`INTERNAL_DOMAIN`): chỉ lưu tệp `.eml`, không tách tệp đính kèm.
2. **Công trình**:
   - Pha 1: tên tệp và tiêu đề mail, có áp bí danh.
   - Pha 2: nội dung (3 trang PDF / 30 dòng Excel), rồi tới nội dung mail.
   - Nếu hai công trình bằng điểm (ví dụ `_MI` và `_ME`) mà không có gợi ý MI/ME, tài liệu thành *cần kiểm tra* và người dùng chọn công trình khi duyệt.
3. **Loại tài liệu** chỉ xét tên tệp, rồi tới tiêu đề. Không bao giờ xét nội dung. Thứ tự ưu tiên: PV > An toàn > Planning > SAV > BL > Kế toán > Báo giá.
4. **Kế toán**: Facture → `COMPTA_FOURNISSEUR_EMAIL`, Situation/DGD → `COMPTA_CLIENT_EMAIL`, gửi sau khi duyệt.
5. **PV đầu tiên**: là PV đầu tiên mà hệ thống biết cho công trình đó. Được đánh dấu `PREMIER_PV`, hiện banner, và gửi `TECH_ALERT_EMAIL` sau khi duyệt.
6. **Đường dẫn dài**: tên tệp trong ZIP được cắt sao cho `HOST_PATH_PREFIX_LEN` + đường dẫn ≤ 255 ký tự khi giải nén trên Windows/OneDrive.

API JSON: `POST /api/run`, `GET /api/runs/{id}`, `GET /api/stats`, `GET /api/events` (chỉ dữ liệu của người gọi). Swagger ở `/docs` (chỉ dành cho admin).
