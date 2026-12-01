# 安裝與開發環境

本文件說明如何在本機啟動系統、建立帳號與示範資料、執行測試。專案介紹請見[根目錄 README](../README.md)。

- [前置需求](#前置需求)
- [設定環境變數](#設定環境變數)
- [方式一：用 Docker 一次啟動](#方式一用-docker-一次啟動)
- [方式二：本機開發](#方式二本機開發)
- [建立第一個系統管理員帳號](#建立第一個系統管理員帳號)
- [示範資料](#示範資料)
- [執行測試](#執行測試)
- [疑難排解](#疑難排解)

## 前置需求

- Docker Desktop（執行 PostgreSQL；用 Docker 啟動全部服務時只需要它）
- Python 3.13（本機開發、執行測試與資料腳本）
- Node.js 22.12 以上或 24.x（Vite 8 與 Vitest 5 的需求；開發與 CI 使用 24）
- Git

## 設定環境變數

在專案根目錄複製 `.env.example` 為 `.env`，填入實際值：

```
DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5433/<dbname>
SECRET_KEY=
POSTGRES_DB=
POSTGRES_USER=
POSTGRES_PASSWORD=
TEST_DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5433/<test_dbname>

# 寄信（選填）
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_FROM=no-reply@timetable.local
SMTP_USE_TLS=true
APP_LOGIN_URL=http://localhost:5173/login
```

| 欄位 | 用途 |
|---|---|
| `DATABASE_URL` | 後端與 Alembic 連線的開發資料庫位址 |
| `SECRET_KEY` | 簽發與驗證 JWT 的密鑰，請填一段夠長的隨機字串 |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Docker 容器啟動時建立的資料庫名稱、帳號與密碼 |
| `TEST_DATABASE_URL` | pytest 專用的測試資料庫（同一個 PostgreSQL、不同資料庫名稱） |
| `SMTP_*` | 寄送帳號通知信的 SMTP 設定；`SMTP_HOST` 留空時不寄信，信件內容只寫到後端 log |
| `APP_LOGIN_URL` | 通知信中的登入網址 |

本機開發的填寫範例（請自行替換密碼與密鑰）：

```
DATABASE_URL=postgresql+psycopg://timetable:timetable_pw@localhost:5433/timetable
SECRET_KEY=change-me-to-a-long-random-string
POSTGRES_DB=timetable
POSTGRES_USER=timetable
POSTGRES_PASSWORD=timetable_pw
TEST_DATABASE_URL=postgresql+psycopg://timetable:timetable_pw@localhost:5433/timetable_test
```

注意事項：

- `POSTGRES_USER`、`POSTGRES_PASSWORD`、`POSTGRES_DB` 三個都必須填值。`POSTGRES_PASSWORD` 留空時，PostgreSQL 容器會拒絕初始化並反覆重啟。
- 這三個值必須與 `DATABASE_URL` 裡的帳號、密碼、資料庫名稱一致；`TEST_DATABASE_URL` 的帳號密碼也相同。
- `POSTGRES_PASSWORD` 請避免 `@ : / # ? %` 等特殊字元，否則 Docker 模式組出的連線字串會出錯。
- `TEST_DATABASE_URL` 的資料庫名稱必須與 `DATABASE_URL` 不同。測試會對它執行 `drop_all()`，兩者相同時 `tests/conftest.py` 會拒絕執行。
- PostgreSQL 對外使用 `5433` 埠（`docker-compose.yml` 的設定），避免與本機既有的 PostgreSQL 衝突。

## 方式一：用 Docker 一次啟動

不想在本機安裝 Python 與 Node 時，可以用 Docker 同時啟動資料庫、後端與前端。完成「設定環境變數」後，在專案根目錄執行：

```bash
docker compose --profile full up --build -d
```

| 服務 | 網址 / 埠 | 說明 |
|---|---|---|
| 前端 | `http://localhost:5173` | nginx 提供建置好的靜態檔 |
| 後端 | `http://localhost:8000`（API 文件：`/docs`） | 啟動前自動執行 `alembic upgrade head` |
| PostgreSQL | `localhost:5433` | 與本機開發共用同一個容器與 volume |

後端容器沿用 `.env` 的帳號、密碼與 `SECRET_KEY`，只把資料庫位址改成容器內部的 `postgres:5432`。

停止：

```bash
docker compose --profile full down
```

> ⚠️ 不要加 `-v`，否則會連同資料庫 volume 一起刪除，所有資料都會消失。

> ⚠️ Docker 模式與本機開發共用同一個資料庫，但後端與前端只能擇一啟動，否則 `8000`、`5173` 會發生埠號衝突。

啟動後請接著[建立第一個系統管理員帳號](#建立第一個系統管理員帳號)，或直接[灌入示範資料](#示範資料)。

## 方式二：本機開發

### 1. 啟動 PostgreSQL

```bash
docker compose up -d
```

不加 `--profile full` 時只會啟動資料庫。

### 2. 建立測試資料庫（只需一次）

```bash
docker compose exec postgres psql -U <POSTGRES_USER> -d <POSTGRES_DB> -c "CREATE DATABASE <test_dbname>;"
```

`<test_dbname>` 是 `TEST_DATABASE_URL` 裡的資料庫名稱。

### 3. 安裝依賴

```bash
# 建立並啟用虛擬環境（在專案根目錄）
python -m venv .venv
.venv\Scripts\Activate.ps1        # Windows PowerShell
source .venv/Scripts/activate     # Windows Git Bash
source .venv/bin/activate         # macOS / Linux

# 後端
pip install -r requirements.txt

# 前端
cd frontend
npm install
```

之後每次開新的終端機執行後端、遷移或測試前，都要先啟用虛擬環境。

### 4. 執行資料庫遷移

必須在**專案根目錄**執行（`alembic.ini` 位於根目錄）：

```bash
alembic upgrade head
```

### 5. 啟動後端

必須在 **`backend/` 目錄內**執行：

```bash
cd backend
python -m uvicorn app.main:app --reload
```

預設監聽 `http://127.0.0.1:8000`，API 文件在 `/docs`。使用 `python -m uvicorn` 是因為部分 Windows 環境的應用程式控制原則會阻擋 `uvicorn.exe`。

### 6. 啟動前端

```bash
cd frontend
npm run dev
```

開啟 `http://localhost:5173`。一定要用 `localhost`，後端 CORS 只允許這個來源。

## 建立第一個系統管理員帳號

`POST /api/v1/auth/register` 只有在系統內還沒有任何使用者時才能使用，建立的帳號一律是系統管理員（`ADMIN`）。之後再呼叫一律回 `403`，其他帳號都從「帳號管理」建立。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "<your-password>"}'
```

也可以在 `http://127.0.0.1:8000/docs` 直接呼叫。

建立後的使用流程：

1. 系統管理員登入，在「學校管理」建立學校（自動產生年級與時段，國小另帶 10 個預設科目與各年級節數）。
2. 在「帳號管理」替學校建立教學組長（選學校、填 Email，系統寄出 8 碼密碼）。
3. 教學組長登入，到「個人資料」填姓名，再到「帳號管理」建立一般老師。
4. 在「學校資料」補齊班級、科目、教室，調整時段標籤與是否可排課。
5. 到「開始排課」設定並排課。

**寄信設定**：在 `.env` 設定 `SMTP_*` 與 `APP_LOGIN_URL`（見 `.env.example`）。沒有設定 `SMTP_HOST` 時不會寄信，信件內容（含密碼）只寫到後端 log；寄信失敗時帳號仍會建立，畫面會顯示一次密碼。

## 示範資料

### 示範國小

```bash
# 在專案根目錄、已啟用虛擬環境
python scripts/seed_test_data.py          # 建立示範國小
python scripts/seed_test_data.py --run    # 建立後直接自動排課
```

腳本直接呼叫 Service 層（不透過 HTTP），依 `.env` 的 `DATABASE_URL` 寫入資料庫，Docker 模式也適用。建立內容：

| 項目 | 內容 |
|---|---|
| 帳號 | 系統管理員 `admin`（尚無系統管理員時才建立）、教學組長 `coordinator@example.com`、一般老師 `teacher01@example.com`–`teacher10@example.com`；密碼都是 `demo-pass-123` |
| 學校資料 | 一到六年級各一班、星期一到五的時段、10 個預設科目與各年級節數、115 學年度第 1 學期、自然教室與藝術教室 |
| 排課紀錄 | 一筆「尚未排課」：所有老師參與（每週 8–20 節、少數不可排時段）、各年級預設可排節次、國語文由各班導師授課、自然與藝術為 `2+1` 連堂並指定特殊教室 |

示範國小已存在時腳本會停止。要重來請先重設開發資料庫，例如 `alembic downgrade base && alembic upgrade head`。

後端 image 不含 `scripts/`。沒有安裝 Python 時，可把 `scripts/` 掛進後端容器執行（尚未實測）：

```bash
docker compose --profile full run --rm -v "./scripts:/app/scripts" backend python scripts/seed_test_data.py --run
```

### 大型國小與效能基準（選用）

```bash
python scripts/seed_large_school.py [--run]
python scripts/benchmark_scheduler.py --version-id <紀錄 id> [--seeds 20] [--timeout 90] [--profile]
```

- `seed_large_school.py`：依 `scripts/large_school_assignments.csv`（由國教署人力資源網配課表轉出，教師姓名已遮罩）建立 41 班的「大型國小」、全部教師帳號（假的 example.com Email，不寄信）與一筆尚未排課的紀錄。連堂、教室與不可排時段留給教學組長在精靈中設定。
- `benchmark_scheduler.py`：以多個 seed 對一筆紀錄重跑排課引擎（靜態檢查、前向檢查、Soft Constraint 最佳化），列出成功率、搜尋時間與各項軟性分數。**不寫入資料庫**，已排課的紀錄也可以使用。

## 執行測試

### 後端（pytest）

需要 PostgreSQL 與 `.env` 的 `TEST_DATABASE_URL`：

```bash
# 在專案根目錄、已啟用虛擬環境
python -m pytest tests/                       # 全部
python -m pytest tests/scheduling_engine/     # 只跑排課引擎（不需資料庫，約 10 秒）
```

API 測試會對測試資料庫逐一建表、清表，完整執行需要二十分鐘以上。

### 前端（Vitest）

```bash
cd frontend
npm test          # 單元測試
npm run lint      # oxlint
npm run build     # 型別檢查 + 建置
```

CI（`.github/workflows/ci.yml`）在每次 push 與 pull request 時執行後端測試、遷移驗證，以及前端的 lint、test、build。

## 疑難排解

| 狀況 | 處理方式 |
|---|---|
| Windows 上 `psycopg` 連線失敗或載入錯誤 | 應用程式控制原則（如 WDAC）可能封鎖 `psycopg` 的 C 擴充套件，可改用 `requirements.txt` 已列出的 `psycopg-binary` |
| `uvicorn.exe` 被封鎖 | 改用 `python -m uvicorn app.main:app --reload`（在 `backend/` 內執行） |
| 前端無法啟動、顯示 `5173` 已被使用 | 前端固定使用 `5173`（後端 CORS 只允許這個來源），請先關閉佔用該埠的舊程式 |
| `dependency postgres failed to start` | 執行 `docker compose --profile full logs postgres` 查看原因。若是「superuser password is not specified」，代表 `POSTGRES_PASSWORD` 是空的；填入後執行 `down`（不加 `-v`）再重新 `up --build -d` |
| `port is already allocated` / `address already in use` | 先停掉本機開發啟動的後端與前端，以及其他資料夾仍在執行的資料庫容器（`docker compose stop`），確認 `5173`、`8000`、`5433` 都沒被佔用 |
