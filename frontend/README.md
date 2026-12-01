# Frontend

學校自動排課系統的前端，使用 React + TypeScript + Vite。整體介紹請見[根目錄 README](../README.md)，後端與資料庫的安裝方式請見 [`docs/SETUP.md`](../docs/SETUP.md)。

## 技術

- React 19、TypeScript、Vite 8
- React Router 7
- axios（呼叫後端 `/api/v1`）
- Tailwind CSS 4
- Vitest（單元測試）、oxlint（lint）

## 開發環境

需要 Node.js 22.12 以上或 24.x，並先啟動後端（`http://localhost:8000`）。

```bash
npm install
npm run dev
```

開啟 `http://localhost:5173`。

> 後端 CORS 只允許 `http://localhost:5173`，所以 Vite 設定了 `strictPort`，5173 被佔用時會直接報錯，而不是改用其他埠。請先關掉佔用的程式再啟動。

後端位址寫在 `src/api/client.ts`（`http://localhost:8000`），目前沒有用環境變數設定。

## 指令

| 指令 | 說明 |
|---|---|
| `npm run dev` | 啟動開發伺服器 |
| `npm run build` | 型別檢查（`tsc -b`）並建置到 `dist/` |
| `npm run preview` | 預覽建置結果 |
| `npm test` | 執行單元測試（`vitest run`） |
| `npm run lint` | 執行 oxlint |

CI 會在每次 push 與 pull request 時執行 `lint`、`test`、`build`。

## 目錄結構

```text
src/
  pages/        頁面（公開首頁、登入、首頁、學校資料、排課精靈、排課紀錄、課表、帳號管理等）
  components/   共用元件；wizard/ 為排課精靈各步驟，schoolData/ 為學校資料各分頁
  api/          各資源的 API 呼叫，client.ts 統一處理 JWT 與 401
  types/        API request / response 型別
  hooks/        共用的資料讀取、CRUD 與課表調整流程
  utils/        純函式規則（衝突比對、拖放規則、精靈規則等），*.test.ts 為對應測試
  constants/    錯誤訊息與違規說明的中文對照
  styles/       共用樣式 token（顏色定義在 index.css 的 @theme）
```

## 開發慣例

- 畫面元件只負責呈現；可以測試的規則放在 `utils/`，並在旁邊加上 `*.test.ts`。
- API 呼叫集中在 `api/`，頁面與元件不直接發送請求。
- 前端驗證只是為了操作體驗，所有限制都以後端檢查為準。
- JWT 存在 `sessionStorage`，關閉分頁即失效；閒置 30 分鐘自動登出。

## Docker

`Dockerfile` 先用 Node 建置，再由 nginx 提供 `dist/` 靜態檔（`nginx.conf` 已處理 SPA 路由）。通常不需單獨建置，在根目錄執行：

```bash
docker compose --profile full up --build -d
```
