# Tri des mails — Menuiserie Ghezzi

🇻🇳 Tiếng Việt (trang này) · 🇫🇷 [Français](README.fr.md) · 🇬🇧 [English](README.en.md)

Ứng dụng web giúp tự động đọc hộp thư Gmail và xếp tệp đính kèm vào đúng thư mục công trình (OneDrive). Chứng từ kế toán được chuyển cho phòng kế toán, còn tài liệu không xác định được công trình thì để riêng chờ kiểm tra. Quy tắc phân loại lấy theo [docs/rule.md](docs/rule.md). Bản này chưa dùng LLM.

---

## A. Dành cho dev: chuẩn bị một lần

### A1. Google OAuth

1. Vào <https://console.cloud.google.com/>, tạo một project, ví dụ `tri-ghezzi`.
2. Vào **APIs & Services → Library** và bật **Gmail API**.
3. Vào **OAuth consent screen**:
   - User type: **External** (dùng được cả cho Gmail cá nhân và Google Workspace).
   - Thêm scope `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`, `.../auth/gmail.modify`.
   - Bấm **Publish app**. Nếu app vẫn ở trạng thái *Testing*, refresh token sẽ **hết hạn sau 7 ngày** và người dùng phải kết nối lại hộp thư. App chưa được Google xác minh vẫn chạy được: người dùng chỉ thấy một màn hình cảnh báo, và app bị giới hạn dưới 100 người dùng.
   - Với Google Workspace: admin của domain có thể phải cho phép app trong *Security → API controls*.
4. Vào **Credentials → Create credentials → OAuth client ID**:
   - Application type: **Web application**.
   - Authorized redirect URIs: `https://<NGROK_DOMAIN>/auth/callback`. Nếu cần chạy trên chính máy chủ thì thêm cả `http://localhost:5000/auth/callback`.
   - Lấy **Client ID** và **Client secret**. Bạn có thể dán thẳng vào `.env`, hoặc tải file JSON về và đặt vào `data/credentials.json`.

> Google **không** chấp nhận redirect URI dạng IP LAN như `http://192.168.x.x`. Vì vậy hệ thống dùng ngrok để có domain HTTPS cố định.

### A2. ngrok

1. Tạo tài khoản tại <https://dashboard.ngrok.com>.
2. Vào **Domains** và copy domain mà ngrok **tự cấp** cho tài khoản, ví dụ `xxxx-yyyy-zzzz.ngrok-free.dev`. Gói Free **không cho tự đặt tên domain**: dùng tên tự đặt (ví dụ `ghezzi-tri.ngrok-free.app`) sẽ gặp lỗi `ERR_NGROK_313`.
3. Dùng domain đó cho cả ba chỗ sau:
   - `NGROK_DOMAIN=xxxx-yyyy-zzzz.ngrok-free.dev`
   - `APP_BASE_URL=https://xxxx-yyyy-zzzz.ngrok-free.dev`
   - Redirect URI trong Google Cloud: `https://xxxx-yyyy-zzzz.ngrok-free.dev/auth/callback`
4. **Authtoken**:
   - Nếu máy chạy ứng dụng đã đăng nhập ngrok (`ngrok config add-authtoken ...`), để trống `NGROK_AUTHTOKEN`. `start.bat` sẽ tự lấy token từ `%LOCALAPPDATA%\ngrok\ngrok.yml` và truyền vào container. Container không tự đọc được file này của máy.
   - Nếu chưa đăng nhập, dán token từ mục *Your Authtoken* vào `NGROK_AUTHTOKEN`.
5. Gửi cho người dùng các giá trị: domain ngrok, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, danh sách email/tên miền được phép đăng nhập, và authtoken nếu máy của họ chưa đăng nhập ngrok.

---

## B. Dành cho người dùng: cài đặt và chạy

1. Cài **Docker Desktop**: <https://www.docker.com/products/docker-desktop/>. Mở Docker Desktop một lần và chờ dòng *Engine running*.
2. Giải nén hoặc copy thư mục ứng dụng vào máy.
3. Nhấp đúp **`start.bat`**.
   - Ở lần chạy đầu, script tạo file `.env` và mở Notepad. Điền các giá trị dev đã gửi, **lưu lại**, đóng Notepad rồi nhấp đúp `start.bat` một lần nữa.
   - Lần build đầu mất vài phút.
   - Khi chạy xong, trình duyệt tự mở trang ứng dụng.
4. Đăng nhập bằng Google.
5. Admin vào **Hộp thư → Kết nối hộp thư Gmail**, rồi chọn đúng tài khoản Gmail cần phân loại (ví dụ hộp thư lễ tân).
6. Bấm **▶️ Chạy phân loại ngay**, hoặc chờ hệ thống tự chạy theo `POLL_INTERVAL_MIN`.

| Script | Tác dụng |
|---|---|
| `start.bat` | Kiểm tra Docker, kiểm tra `.env`, build rồi chạy ứng dụng |
| `stop.bat` | Dừng ứng dụng |
| `update.bat` | Cập nhật lên phiên bản mới (`git pull` rồi build lại) |
| `logs.bat` | Xem log để gửi cho dev khi có lỗi |
| `demo.bat` | Tạo 15 mail mẫu, dùng với `MAIL_SOURCE=local` |

Ngôn ngữ giao diện đổi bằng nút **FR | VI | EN** ở góc phải. Lựa chọn được ghi nhớ cho từng người.

### Dùng thư mục OneDrive thật

Trong `.env`, đặt `CHANTIERS_HOST_PATH` trỏ tới thư mục chứa các công trình đã đồng bộ OneDrive, dùng dấu `/`. Ví dụ:

```
CHANTIERS_HOST_PATH=C:/Users/Stacy/OneDrive - Ghezzi/Chantiers
```

Sau đó chạy lại `start.bat`. Mỗi thư mục cấp 1 không bắt đầu bằng `_` được coi là một công trình. Các thư mục con được tạo tự động khi cần.

### Thử nghiệm không cần Google

Đặt các giá trị sau trong `.env`:

```
MAIL_SOURCE=local
AUTH_DISABLED=true
COMPOSE_PROFILES=
APP_BASE_URL=http://localhost:5000
```

Sau đó chạy `start.bat`, rồi `demo.bat`, rồi bấm *Chạy phân loại ngay*.

---

## C. Xử lý sự cố

| Triệu chứng | Cách xử lý |
|---|---|
| `start.bat` báo Docker chưa chạy | Mở Docker Desktop, chờ *Engine running*, rồi chạy lại |
| `Configuration invalide` | Đọc dòng lỗi rồi sửa `.env`. Ví dụ: thiếu `ALLOWED_DOMAINS`, hoặc bật ngrok mà `APP_BASE_URL` không phải https |
| Google báo `redirect_uri_mismatch` | URI trong Google Cloud phải **đúng y** `APP_BASE_URL` + `/auth/callback` |
| `ERR_NGROK_105` (authtoken không hợp lệ) | `NGROK_AUTHTOKEN` sai, hoặc vẫn là chuỗi mẫu. Để trống để dùng token của ngrok đã đăng nhập trên máy |
| `ERR_NGROK_313` (custom subdomain) | Gói Free không tự đặt tên domain được. Dùng đúng domain ngrok đã cấp (trang **Domains**) |
| `ERR_NGROK_3200` (endpoint offline) | Container ngrok chưa chạy được: xem `logs.bat` |
| Trang "You are about to visit…" của ngrok | Đây là cảnh báo của gói ngrok miễn phí. Bấm **Visit Site**. Gói trả phí không có trang này |
| Đăng nhập xong lại quay về trang login | Hãy mở bằng đúng `APP_BASE_URL`. Cookie bảo mật không chạy nếu trộn `localhost` với domain ngrok |
| Hộp thư báo *Cần kết nối lại* | Token đã hết hạn hoặc bị thu hồi (xem mục A1, ý về *Publish app*). Admin bấm **Kết nối lại** |
| `no_refresh_token` | Vào <https://myaccount.google.com/permissions>, gỡ quyền của app, rồi kết nối lại |
| Mail kế toán không được gửi đi | Mặc định `FORWARD_ENABLED=false` nên chỉ mô phỏng. Đặt `true` khi đã sẵn sàng |

---

## D. Phát triển (chạy không cần Docker)

```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env      # rồi sửa: MAIL_SOURCE=local, AUTH_DISABLED=true, COMPOSE_PROFILES=, APP_BASE_URL=http://localhost:5000
.\venv\Scripts\python scripts\make_mock_chantiers.py
.\venv\Scripts\python scripts\make_sample_emails.py
.\venv\Scripts\python main.py          # http://localhost:5000
.\venv\Scripts\python -m pytest        # bộ test, gồm golden set lấy từ các bẫy trong rule.md
```

### Cấu trúc

```
main.py               FastAPI (lifespan, session, routers), uvicorn 1 worker
config.py             cấu hình .env (pydantic-settings) + kiểm tra an toàn
db.py                 SQLite: users, mailboxes, runs, events, processed_messages
classifier/           logic thuần (không I/O mạng): normalize, chantiers (tầng 2), doctype (tầng 3),
                      extract (zip/PDF/Excel), router (tầng 1 + tổng hợp), fsutil (ghi file an toàn)
mailsrc/              gmail_source (Gmail API), local_source (.eml), parser (MIME)
services/             pipeline, runner (thread + lock), scheduler, oauth, secrets, stats
web/                  i18n, deps, routers (auth, pages, api, health), templates, static
locales/              fr.json, vi.json, en.json
rules/aliases.yaml    bí danh công trình và stop-words, sửa được mà không cần build lại
scripts/              mock data, kiểm tra cấu hình
tests/                pytest
```

### Quy tắc chính (tóm tắt rule.md)

1. **Mail nội bộ** (`INTERNAL_DOMAIN`): chỉ lưu tệp `.eml`, không tách tệp đính kèm.
2. **Nhận diện công trình**:
   - Pha 1 dựa trên tên tệp và tiêu đề mail, có áp bí danh.
   - Pha 2 chỉ chạy khi pha 1 không ra kết quả: đọc 3 trang PDF hoặc 30 dòng Excel, rồi tới nội dung mail.
   - Nếu hai công trình bằng điểm (ví dụ cùng tên `_MI`/`_ME`) và không có gợi ý MI/ME, tệp vào `_A_VERIFIER_MANUEL`.
3. **Loại tài liệu** chỉ xét **tên tệp**, nếu tên tệp không có từ khoá thì xét tiêu đề mail. Không bao giờ xét nội dung. Thứ tự ưu tiên: PV > An toàn > Planning > SAV > BL > Kế toán > Báo giá.
4. **Kế toán**:
   - Facture → `_TRANSFERTS_COMPTA/FOURNISSEURS`, forward tới `COMPTA_FOURNISSEUR_EMAIL`.
   - Situation/DGD → `_TRANSFERTS_COMPTA/CLIENTS`, forward tới `COMPTA_CLIENT_EMAIL`.
5. **PV đầu tiên** của một công trình (thư mục PV đang trống) được đánh dấu `PREMIER_PV` và hiện banner trên dashboard.
6. **Đường dẫn dài**: tên tệp được cắt sao cho đường dẫn phía Windows/OneDrive ≤ 255 ký tự. Khi chạy trực tiếp trên Windows, hệ thống dùng thêm tiền tố `\\?\`.

API JSON: `POST /api/run`, `GET /api/runs/{id}`, `GET /api/stats`, `GET /api/events`. Swagger nằm ở `/docs` (chỉ dành cho admin).
