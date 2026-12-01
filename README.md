# 學校自動排課系統 School Timetable System

[![CI](https://github.com/aaachun18/elementary-school-timetable/actions/workflows/ci.yml/badge.svg)](https://github.com/aaachun18/elementary-school-timetable/actions/workflows/ci.yml)

給國中小教學組長使用的排課系統：設定教師、班級與科目需求後自動排出課表，排不出來時說明原因，排好後可以手動拖曳微調再發布。

這是一個**約束滿足問題（CSP）的建模與求解專案**。核心是自行實作、完全獨立於 Web 框架與資料庫的排課引擎 `scheduling_engine/`；FastAPI、PostgreSQL 與 React 是把它包裝成可操作系統的基礎設施。

![課表畫面](docs/images/timetable-view.png)

## 特色

- **自動排課**：前向檢查搜尋，保證滿足 14 條 Hard Constraint，再以爬山法與模擬退火依 6 條偏好最佳化。
- **說得出排不出來的原因**：九類靜態預檢不用搜尋就能證明無解，失敗時指出是哪位老師、哪條限制，以及要回到精靈的哪一步修正。
- **6 步驟排課精靈**：教師、年級節次、科目需求、連堂、固定時段、共同排課；可批次指定老師，或從 Excel 匯入任課分配。
- **手動調整**：拖曳移動或對調，事先標示可放與衝突的格子；每次調整先預覽，完成後自動重新檢查。
- **排課紀錄與發布**：每次排課各自保存設定與課表，每學期一筆已發布供全校老師查看。
- **三種角色、依學校隔離**：系統管理員、教學組長、一般老師，權限由後端檢查。

## 畫面截圖

| | |
|---|---|
| ![排課精靈：教師設定](docs/images/wizard-teachers.png) | ![排課精靈：科目需求](docs/images/wizard-requirements.png) |
| 精靈：教師設定與不可排時段 | 精靈：科目需求、連堂與指定老師 |
| ![手動調整](docs/images/timetable-edit.png) | ![連堂整組拖曳](docs/images/block-drag.png) |
| 手動調整：可放、衝突、可對調的格子 | 連堂整組拖曳 |
| ![檢查衝突](docs/images/conflict-check.png) | ![排課紀錄](docs/images/records.png) |
| 檢查衝突並在課表上定位 | 排課紀錄、狀態與發布 |

## 快速開始

需要 Docker Desktop 與 Python 3.13（用來灌入示範資料）。

```bash
cp .env.example .env                           # 填入資料庫帳密與 SECRET_KEY
docker compose --profile full up --build -d    # 啟動資料庫、後端、前端

python -m venv .venv && source .venv/bin/activate   # Windows：.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python scripts/seed_test_data.py               # 建立示範國小
```

開啟 `http://localhost:5173`，以教學組長 `coordinator@example.com`（密碼 `demo-pass-123`）登入，到「開始排課」即可排課。

本機開發、環境變數說明、建立第一個管理員帳號與疑難排解，請見 [`docs/SETUP.md`](docs/SETUP.md)。

## 架構

```mermaid
flowchart TB
    subgraph Client["前端 — frontend/"]
        React["React / TypeScript / Vite"]
    end

    subgraph API["API Layer — backend/app/routers/"]
        FastAPI["FastAPI /api/v1<br/>JWT + RBAC"]
    end

    subgraph Service["Service Layer — backend/app/services/"]
        SVC["業務邏輯 / 依學校隔離<br/>ORM ↔ Domain 轉換"]
    end

    subgraph Engine["Scheduling Engine — scheduling_engine/（框架獨立）"]
        Static["靜態可行性預檢"]
        Algo["前向檢查搜尋"]
        Constraints["Hard Constraints"]
        Soft["Soft Constraint 最佳化"]
    end

    subgraph Data["Data Layer"]
        PG[("PostgreSQL<br/>SQLAlchemy / Alembic")]
    end

    React -->|"axios + JWT"| FastAPI
    FastAPI --> SVC
    SVC -->|"Domain dataclass"| Static
    Static -->|"通過"| Algo
    Constraints -.->|"即時驗證"| Algo
    Algo -->|"合法課表"| Soft
    Constraints -.->|"每一步都不得違反"| Soft
    Soft -->|"結果 / 失敗原因"| SVC
    SVC --> PG

    style Engine fill:#f0f7ff,stroke:#4a7fc9,stroke-width:2px
```

排課引擎不 import FastAPI 或 SQLAlchemy，只接收與回傳純 Python dataclass，因此可以不啟動 API、不連資料庫就完整測試。設計理由見 [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md) 第 2 節。

## 排課引擎

1. **靜態可行性預檢**：教師工作量、可用時段、年級節次、固定時段、連堂等九類問題，用加總與比對就能證明無解時，直接回報原因。
2. **前向檢查搜尋**：每一步挑候選最少的排課單位（一節課或一組連堂），放下後立即刪除其他單位不能再用的候選；卡住太多次就依 Luby 數列重新開始。上限 90 秒，相同輸入與 seed 得到相同課表。
3. **Soft Constraint 最佳化**：在合法課表上依序爬山、模擬退火、再爬山，每一步都維持所有 Hard Constraint 成立。上限 30 秒。

**Hard Constraints**（`scheduling_engine/constraints/`）

| | | | |
|---|---|---|---|
| H1 教師衝堂 | H2 班級衝堂 | H3 教室衝堂 | H4 教師不可排時段 |
| H5 參與排課的教師 | H6 指定教師 | H7 每週節數 | H8 教師節數上限 |
| H9 指定教室 | H11 非教學時段 | H12 停用狀態 | H13 年級可排節次 |
| H14 共同排課同時段 | H15 同班同科一位老師 | | |

H10 教室容量不實作，改以教室「一次最多幾班同時使用」併入 H3。連堂與固定時段由搜尋的定義域保證。

**Soft Constraints**（`scheduling_engine/algorithms/preferred_periods.py`）

| | |
|---|---|
| S1 | 國語、數學排在每天第 1–2 節 |
| S2 | 體育避開第 1、4、5 節 |
| S3 | 國小全日的最後一節排活動性課程 |
| S4 | 非導師的老師減少空堂 |
| S5 | 非鐘點教師每天最多 5 節，各天節數平均 |
| S6 | 鐘點教師減少到校天數 |

完整說明（導師規則、失敗類型、各項決策）見 [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md) 第 5、6 節。

## 技術棧

| 分類 | 技術 |
|---|---|
| 前端 | React 19、TypeScript、Vite、React Router、Tailwind CSS |
| 後端 | Python 3.13、FastAPI、Pydantic、SQLAlchemy、Alembic |
| 資料庫 | PostgreSQL 16 |
| 認證 | JWT（python-jose）、bcrypt（passlib） |
| 測試 | pytest、Vitest |
| 部署與 CI | Docker Compose、nginx、GitHub Actions |

## 專案結構

```text
backend/            FastAPI 後端（routers / services / models / schemas）與 Alembic 遷移
scheduling_engine/  排課引擎：domain model、Hard Constraints、搜尋演算法、最佳化
frontend/           React 前端（說明見 frontend/README.md）
tests/              後端測試；scheduling_engine/ 子目錄為不需資料庫的引擎測試
scripts/            示範資料、大型國小（41 班）資料與排課基準測試腳本
docs/               安裝說明、系統設計、示範腳本、系統分析資料與截圖
```

## 測試

```bash
python -m pytest tests/                     # 後端（需要 PostgreSQL 測試資料庫）
python -m pytest tests/scheduling_engine/   # 只跑排課引擎，不需資料庫
cd frontend && npm test                     # 前端
```

測試分三層：排課引擎的純邏輯測試、接真實 PostgreSQL 的 API 整合測試、前端純函式測試。CI 在每次 push 與 pull request 時執行全部測試、遷移驗證與前端建置。測試策略見 [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md) 第 9 節。

## 文件

| 文件 | 內容 |
|---|---|
| [`docs/SETUP.md`](docs/SETUP.md) | 安裝、環境變數、示範資料、測試、疑難排解 |
| [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md) | 系統現況、架構與演算法、ER 圖、決策紀錄、除錯歷程 |
| [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) | 5–8 分鐘的操作示範流程 |
| [`docs/SYSTEM_ANALYSIS_PRESENTATION.md`](docs/SYSTEM_ANALYSIS_PRESENTATION.md) | 系統分析：需求、DFD、UML、資料字典 |
| [`docs/FRONTEND_REQUIREMENTS.md`](docs/FRONTEND_REQUIREMENTS.md) | 前端最初的需求與取捨 |

後端啟動後，API 文件（Swagger UI）在 `http://localhost:8000/docs`。

## 已知限制

- Soft Constraint 以科目名稱判定（例如名稱包含「體育」），分數尚未顯示在畫面上。
- 手動調整不阻擋衝突，儲存後無法復原。
- 一般老師看到的是全校已發布課表，沒有預設只看自己的課。
- 前端只有純函式單元測試，元件與頁面互動以手動驗證為主。

完整清單見 [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md) 第 10 節。

## License

本專案僅供學習與作品展示使用。
