# 系統設計文件:學校自動排課系統

> 本文件給面試/作品集講述用,說明「為什麼這樣設計」。API 規格已經由 FastAPI 自動產生的 `/docs` 涵蓋,這裡不重複。內容來自實際程式碼、docstring,以及開發過程中每個 Task 的實作紀錄;不確定的地方會註明「這是我的推論,不是逐字紀錄」。
>
> **閱讀方式**:第 0 節是 2026-12-01 的系統現況,與後文衝突時一律以第 0 節為準;第 3–10 節保留各 Task 當時的設計紀錄(標明「歷史紀錄」的段落描述的是當時的畫面與規則),第 7 節的決策紀錄依時間排列,後面的決策可能取代前面的。

---

## 0. 目前系統現況(2026-12-01,與後文衝突時以這裡為準)

### 0.1 一句話

各級學校(國小、國中、高中)的排課系統:教學組長用 6 步驟精靈設定一筆「排課紀錄」,排課引擎在滿足 15 條 Hard Constraint 的前提下自動排出課表、再依 6 條 Soft Constraint 調整,排不出來時說明原因;之後可以手動拖曳微調(每次調整自動重新檢查),最後發布給全校老師查看。

### 0.2 角色與學校

| 角色 | 能做什麼 |
|---|---|
| 系統管理員 `ADMIN` | 只管理學校與帳號:建立學校(國小/國中/高中,建立時自動產生年級、時段,國小另帶 10 個預設科目與各年級節數)、建立教學組長帳號(只填所屬學校與 Email)、停用/啟用與重設密碼、改帳號所屬學校(含分配「無所屬學校」的老師);看不到系統管理員帳號、不能建立系統管理員或一般老師、不能刪除帳號;完全不能讀寫排課資料(後端 403) |
| 教學組長 `COORDINATOR` | 自己學校的全部排課工作與學校資料;建立自己學校的一般老師帳號(只填 Email 與教師姓名)、重設密碼、「離校」;本身也有教師資料,可以被排課,也能看已發布的課表 |
| 一般老師 `TEACHER` | 唯讀,只看得到自己學校已發布的課表;離校後為「無所屬學校」,只能用個人資料頁,其他頁面顯示「目前無所屬學校,請聯絡系統管理員」 |

- 教學組長與一般老師的帳號就是 Email;建立帳號時系統產生 8 碼亂數密碼並寄出通知信(`services/mailer.py`,標準函式庫 `smtplib`;沒設定 `SMTP_HOST` 時只寫到後端 log;寄信失敗帳號仍建立,畫面顯示一次密碼)。帳號不能刪除。
- 帳號與教師資料:建教學組長/一般老師帳號同時建教師(`teachers.user_id`);每個帳號同時只有一筆「在職」教師資料(`has_left = false` 的部分唯一索引)。離校或改學校時舊學校的教師資料保留(舊課表照常顯示姓名)但標記 `has_left`、停用,不再出現在排課清單;到新學校另建一筆,回到原學校則恢復原本那筆。停用帳號即不出現在排課勾選清單。同名老師以帳號(Email)區分,畫面上對管理者在名字後加帳號(「王老師(wang@example.com)」);身分證字號功能已移除。
- 每個角色都有個人資料頁(`/profile`,`GET/PATCH /api/v1/me`、`PATCH /api/v1/me/password`):系統管理員只有帳號名稱與重設密碼;教學組長/一般老師有名字(可改,即課表上的教師姓名)、Email(唯讀)與重設密碼(需輸入目前密碼)。
- 教師、科目、教室、時段、學年度、年級帶 `school_id`;其他資料經由它們歸屬學校(`services/school_scope.py`),跨校存取一律當成不存在。
- 登入後閒置 30 分鐘才自動登出,操作中前端自動換發 token(`POST /auth/refresh`)。

### 0.3 排課紀錄(ScheduleVersion,v3)

每次「開始排課」或複製都會留下一筆**排課紀錄**,每筆紀錄各自保存一整份排課設定與課表——修改一筆永遠不會影響另一筆:

- **設定掛在紀錄上**:參與教師與每週最低/最高節數、不可排時段、導師班級、是否為鐘點教師(`semester_teachers`、`semester_teacher_unavailabilities`)、各年級可排節次(`semester_grade_time_slots`)、班級科目需求與課程(`class_subject_requirements.schedule_version_id`、`lessons`)、共同排課(`combined_lessons`)。
- **狀態**:`NOT_SCHEDULED` 尚未排課 / `AUTO` 自動排課 / `MANUAL` 手動排課 / `COPIED` 複製自編號 x;另有不列出的 `EDITING` 暫存副本。只有「尚未排課」能改設定與執行自動排課;要改設定請「複製此次排課設定」。
- **發布不是狀態**:`is_published` 標記每學期唯一一筆已發布的紀錄;發布新的一筆時,舊的那筆回到原本的狀態;也可以「取消發布」。
- **編號**:`version_number` 是永久的全校流水號;畫面顯示 `display_number`(1 = 全校最新,建立/刪除都會位移);「複製自編號 x」顯示來源目前的顯示編號。
- **手動編輯不直接改紀錄**:開始手動編輯時在背景建立 `EDITING` 暫存副本;「儲存課表」時,手動排課紀錄直接覆蓋,其他(自動排課、複製、已發布)另存成新的手動排課紀錄;離開頁面則丟棄暫存副本。
- **學期鎖定**:紀錄建立後學期就固定;精靈的步驟導覽可點回第 1 步,但只是唯讀畫面。
- **指定老師只能是參與教師**(決策 61):新增、單筆或批次修改科目需求時,指定的老師不在這筆紀錄的參與教師中,後端回 422;教師設定移除某位老師時,指定給他的科目需求在同一次儲存中自動改為不指定,精靈儲存前會先列出這些需求請使用者確認。
- **大量指定老師**:科目需求步驟的「批次指定老師」(決策 59)一次把一位老師指定給多班的同一科;「匯入任課分配(Excel)」(決策 60)上傳「教師/科目/班級」的 `.xlsx`,逐列預覽後整批指定。兩者都經同一個批次端點、單一交易儲存。

### 0.4 前端頁面

| 頁面 | 路由 | 誰能用 | 內容 |
|---|---|---|---|
| 公開首頁 | `/` | 所有人 | 系統介紹、四張功能卡片、登入入口;已登入者自動導向自己的後台首頁 |
| 登入 | `/login` | 所有人 | 系統名稱與登入框置中(帳號欄輸入 Email) |
| 後台首頁 | `/home` | 教學組長、一般老師 | 依角色的儀表板:學期狀態、最新紀錄的檢查結果、學校資料缺漏與三張入口卡片;一般老師只看已發布課表的資訊 |
| 學校資料 | `/data` | 教學組長 | 班級、科目、科目需求(學校層級的年級節數)、教室(含「一次最多幾班同時使用」1–10)、時段五個分頁;名稱點一下即可在列內編輯(淡灰虛線框);班級/科目/教室統一「狀態」徽章與停用/啟用 |
| 開始排課 | `/wizard` | 教學組長 | 6 步驟精靈:學年度與學期 → 教師設定 → 年級與可排節次 → 科目需求 → 共同排課 → 確認並排課;自動回到上次未完成的紀錄與步驟 |
| 排課紀錄 | `/records` | 教學組長 | 紀錄清單(分頁、備註、狀態、檢視課表、檢視排課設定、刪除) |
| 檢視排課設定 | `/records/:id/settings` | 教學組長 | 該筆紀錄的全部設定(唯讀),「複製此次排課設定」重新排課 |
| 課表 | `/timetable` | 教學組長、一般老師 | 依班級/教師/教室三種視角;教學組長從排課紀錄開啟時可手動編輯、複製、發布;教學組長導覽列的「課表」(`?view=published`)與一般老師一樣只看已發布課表、唯讀 |
| 帳號管理 | `/users` | 系統管理員、教學組長 | 序號、教學組長在前、依姓名筆畫排序、後端搜尋(Email/姓名);系統管理員:新增教學組長、所屬學校下拉、停用/啟用、重設密碼,篩選所有帳號/教學組長/一般老師/無所屬學校;教學組長:新增一般老師、重設密碼、離校。沒有編輯與刪除 |
| 個人資料 | `/profile` | 所有角色 | 見 0.2 節 |
| 學校管理 | `/schools` | 系統管理員 | 學校清單與建立 |

所有教師/班級下拉選單都可以打字搜尋(`components/SearchableSelect.tsx`);科目一律依「國語、英、數、生活、美勞、自然、社會、藝術、音樂、健康、體育、綜合」排序(名稱包含即可,`utils/subjectOrder.ts`)。所有確認框都是系統置中對話框(`hooks/useConfirm.tsx`),否定選項一律「取消」。

### 0.5 Domain 語意(相對於 `AGENTS.md` 原始設計的變更,皆經使用者確認)

| 項目 | 原始設計 | 目前 |
|---|---|---|
| H5 | 任教資格(`TeacherSubject`) | **參與這筆紀錄的排課**:取消資格概念,任何參與的老師都能教任何科目;沒指定老師的課分給還沒超過上限的老師 |
| H9 | 教室類型配對 | **指定教室**:需求指定一間教室(`required_room_id`);沒指定 = 原班上課,不佔教室、不做教室衝突(班級沒有導師教室欄位) |
| H10 | 教室容量 | 不實作:教室容量欄位已刪除,改為教室「一次最多幾班同時使用」(`rooms.max_classes`),併入 H3 |
| 導師 | — | 每筆紀錄在教師設定指派,一位老師最多一班、每班都要有導師;國小選定導師時把該班國語文、數學的指定老師設為導師 |
| 年級 | 任意整數 | 國小 1–6、國中 7–9、高中 10–12;每年級的可排節次在每筆紀錄的精靈中勾選(H13) |
| 每週節數 | 任意正整數 | 1–6;連堂樣式(例如 `2+1`)最多 5 組 |
| 時段 | 可新增刪除 | 建立學校時自動產生(國小 0–9 節、國高中 0–10 節;0/午休/末節預設不可排),只能改標籤與是否可排課 |

舊的資料表與欄位(`teacher_subjects`、`teacher_availabilities`、`teachers.min/max_weekly_periods`、`rooms.room_type`、`class_subject_requirements.required_room_type`、`consecutive_limit`)保留但不再讀取。

### 0.6 排課規則

**Hard Constraints(15 條,`scheduling_engine/constraints/`)**:H1 教師衝堂(同一合併節的老師可同時出現在多班)、H2 班級衝堂、H3 教室衝堂(教室同時段最多 `max_classes` 班,合併節算 1 班)、H4 教師不可排時段、H5 參與排課、H6 指定教師、H7 每週節數、H8 每週節數上限、H9 指定教室、H11 非教學時段、H12 停用狀態、H13 年級可排節次、H14 合併節(共同排課)不可拆開、H15 同一班同一科目只能由一位老師授課;H10 不實作(見 0.5)。另有以定義域保證的連堂組合與固定時段,以及只警告、不阻擋的最低每週節數(`TEACHER_MIN_WORKLOAD`)。

**Soft Constraints(6 條,`algorithms/preferred_periods.py`)**:所有 Hard Constraint 都滿足之後,再以爬山法與模擬退火對全校課表加分,每項權重相同(一堂課、一節或一天一分):

- **S1**:國語文、數學排在每天第 1–2 節(名稱包含「國語」「國文」「數學」)。
- **S2**:體育避開每天第 1、4、5 個教學節(第 5 節是午休後的第一節;名稱包含「體育」)。
- **S3**(只限國小):班級「全日」(午休前後都有課的日子)的最後一節排活動性課程;非活動性課程以名稱判定(包含國語、國文、數學、英語、英文、社會、自然、本土語),其餘都算活動性。
- **S4**(2026-11-29,決策 57):不是導師的老師(含鐘點教師)同一天的課盡量連續,第一節到最後一節之間每空一個教學節扣 1 分;午休等非教學時段不算空堂。
- **S5**(決策 57):不是鐘點教師的老師(含導師)每天超過 5 節,每多一節扣 1 分;有課的那幾天最多與最少節數相差超過 2,每多差 1 扣 1 分(6 節排 3+3、4+2 不扣分,5+1 扣 2 分)。
- **S6**(決策 57):鐘點教師(教師設定勾選「鐘點教師」,`semester_teachers.is_hourly`)盡量減少到校天數,第一天之外每多一天扣 1 分,不受每日 5 節限制。

尚未實作(`AGENTS.md` 列在 Soft Constraints 最後):S7 同科目分散到不同天、S8 避免過多連堂、S9 第一節偏好、S10 班級每日平均。S7 目前只有「最佳化不讓同一需求的非連堂課更集中」的保護,沒有計分;S8 由連堂樣式(Hard)控制。

> **編號調整(2026-11-30)**:原本程式與文件用 S8–S13,`AGENTS.md` 另列一份尚未實作的 S1–S7。現在統一為:已實作的排在前面 S1–S6(原 S8→S1、S9→S2、S10→S3、S11→S4、S12→S5、S13→S6),未實作的排在後面 S7–S10。原 `AGENTS.md` 的「教師每日負擔平衡」「教師每日上限偏好」由 S5 涵蓋、「減少教師空堂」由 S4 涵蓋。本文件較早的紀錄也一併改用新編號。

**演算法**:自動排課使用前向檢查(`algorithms/forward_checking.py`,決策 45):每次重新挑候選最少的排課單位、放下後立即刪除其他單位不能用的候選(含 H15:一門課選定一位老師後,同一門課其他節只剩這位老師),依 Luby 數列重新開始,90 秒上限;每次排課用新的 seed,所以每次課表不同。Greedy 與 Backtracking 保留作為對照。

**導師規則(2026-11-12,決策 55,`algorithms/homeroom.py`)**:沒有指定教師的課,自動排課不會分給「別班的導師」——只要有任何一份滿足所有 Hard Constraint 的課表做得到;做不到時(例如非導師的老師節數上限不夠),改為讓導師教別班的節數(跨班節數)盡量少。指定教師(H6)是學校自己的決定,一律不算跨班;導師教自己班、或不是導師的老師,都不受影響。

### 0.7 手動調整(課表頁,手動編輯中)

- **拖曳或點選**:選取或拖曳一堂課時,後端 `move-candidates` 一次試算每一格——可放(淺綠)、衝突(淺紅)、可對調(淺藍,圖示 ⇄);圖例依序為「可放 / 衝突 / 可對調」。依班級、依教師檢視中拖到有課的格子就是對調(空格才出現「移到這裡」);依教室檢視列出同一格所有共用教室的班級,超過教室的「一次最多幾班」時頁面上方顯示錯誤。
- **連堂**:可以拖到任何放得下的位置;擋在路上的本班課會換到連堂空出來的時段,放不進去時拒絕(「被換走的課放不進連堂空出來的時段」);兩組節數相同的連堂可以整組對調;單節拖到連堂上時連堂整組移過來。
- **更換教師**:選取一堂課後在工具列換老師,整門課一起換,同時更新這筆紀錄的科目需求指定教師;「換教師」面板也可逐門課處理離職的連鎖換人。任何手動編輯都能用(不再只限複製的課表)。
- **選取後的兩列**:第一列「已選取:班級 科目(時段)。點選課表上節次以移動或對調課程。」與「取消」;第二列(藍底)是「目前教師/更換教師(可搜尋)」與「目前教室/更換教室(這一堂或整門課)」,各自先預覽再儲存。「換教師」面板的開關在課表區塊右上方(主色按鈕)。「剛調整」標記已移除。
- **先預覽再儲存**:每次調整都先預覽會新增/解決哪些問題(以「問題身分」比對),衝突不阻擋;調整後自動重新檢查整份課表,結果以標題下方的標籤顯示。
- **移出課表與未排入課程**:把課拖到課表上方的「移出課表」框(或選取後點它),先預覽、確認後這堂課——連堂整組一起——從暫存副本移出(`POST /schedule-versions/{id}/unschedule-lesson`),回到「未排入課程」卡片,之後可拖曳或點選放回;共同排課的課不能移出(`UNSCHEDULE_COMBINED`),因為放回時無法帶著其他班的課。

### 0.8 改版歷程摘要

| 時間 | 改版 | 重點 |
|---|---|---|
| Task 98(2026-10-19) | 排課精靈 | 基礎資料/需求總覽/排課控制台整併成精靈;三種角色、依學校隔離、帳號與教師一對一;取消任教資格與教室類型;H13 |
| 第五輪 | 學校類型 | 學校類型、自動建年級與時段、年級科目需求、未指定教室 = 原班上課 |
| v3 | 排課紀錄 | 設定改掛每筆紀錄;新狀態;暫存副本;每學期一筆已發布 |
| 第八、九輪 | 導師與共同排課 | 導師指派;S1;共同排課(合併節)與 H14;教室 `max_classes` |
| Task 99–103 | 介面一致化 | 系統置中確認框、設計 token 與對比測試、停用一致化、分頁、複製連堂設定 |
| Task 104 | 演算法與首頁 | 前向檢查排課;取消發布;閒置登出;公開首頁與左右分割登入頁 |
| 第十四、十五輪(2026-10-30–31) | 規則與手動調整 | H15、S2、S3;連堂任意拖放、可對調淺藍標示、手動換教師;可搜尋選單、科目排序、複製教室設定;帳號序號、筆畫排序、搜尋與角色篩選 |
| 第十六輪(2026-11-10) | 手動調整 | 移出課表(連堂整組、共同排課不可移出)與放回、更換教室(這一堂或整門課);首頁未發布紀錄簡化 |
| 第十七輪(2026-11-12) | 導師規則 | 無指定教師的課不分給別班導師;做不到時最少化跨班節數(決策 55) |
| 第十八輪(2026-11-17) | 帳號改版 | Email 帳號與寄信、離校、個人資料頁、教學組長可被排課、移除身分證字號(決策 56) |
| 第十九輪(2026-11-29–12-01) | 大型學校 | 鐘點教師與 S4–S6(決策 57);批次指定老師、任課分配 Excel 匯入、指定老師須為參與教師(決策 59–61);41 班大型國小資料與基準測試腳本、模擬退火、最佳化 30 秒(決策 58) |

開發中各輪的詳細決策,見第 7 節決策 35 起。

---

## 1. 專案定位

這是一個**約束滿足問題(Constraint Satisfaction Problem, CSP)的建模與求解專案**:輸入是一筆排課紀錄的設定——參與的老師、他們的不可排時段與每週節數上下限、各年級可排的節次、班級的每週授課節數需求、指定教師、指定教室、連堂與固定時段、共同排課;輸出是一份滿足所有 Hard Constraint 的課表,或者——當滿足不了的時候——一份講得出具體原因的失敗報告。CRUD、Auth、REST API 是把這個求解引擎包裝成可操作系統所需要的基礎設施,核心是 `scheduling_engine/` 這個完全獨立的約束引擎與排課演算法。

---

## 2. 整體架構

```mermaid
flowchart TB
    subgraph Client["前端 — frontend/"]
        React["React / TypeScript / Vite<br/>公開首頁 / 登入 / 後台首頁 / 學校資料 /<br/>開始排課精靈 / 排課紀錄 / 課表 /<br/>帳號管理 / 學校管理"]
    end

    subgraph API["API Layer — backend/app/routers/"]
        FastAPI["FastAPI Routers<br/>/api/v1/*<br/>JWT Auth + RBAC(三種角色)"]
    end

    subgraph Service["Service Layer — backend/app/services/"]
        SVC["業務邏輯 / Session 管理<br/>依學校隔離 / 暫存副本<br/>ORM ↔ Domain Dataclass 轉換<br/>例外分類與轉譯"]
    end

    subgraph Engine["Scheduling Engine — scheduling_engine/(框架獨立)"]
        Domain["Domain Dataclasses<br/>LessonAssignment / SchedulingResources"]
        Static["Static Feasibility Checks<br/>(工作量 / 可用時段 / 停用狀態 / 固定時段 /<br/>連堂 / 教室 / 年級節次 / 共同排課)"]
        Constraints["Constraint Engine<br/>H1–H9, H11–H15"]
        Algo["Forward Checking Scheduler<br/>(Greedy / Backtracking 作為對照)"]
        Soft["Soft Constraint Optimizer<br/>S1 – S6"]
    end

    subgraph Data["Data Layer"]
        ORM["SQLAlchemy Models"]
        PG[("PostgreSQL")]
    end

    React -->|"axios + JWT(sessionStorage)"| FastAPI
    FastAPI --> SVC
    SVC -->|"組裝"| Domain
    Domain --> Static
    Static -->|"通過"| Algo
    Domain --> Constraints
    Constraints -->|"提供即時驗證"| Algo
    Algo -->|"合法課表"| Soft
    Constraints -->|"每一步都不得違反"| Soft
    Soft -->|"排課結果 / 失敗原因"| SVC
    SVC --> ORM
    ORM --> PG

    style Engine fill:#f0f7ff,stroke:#4a7fc9,stroke-width:2px
```

**為什麼 Scheduling Engine 要獨立於框架**:`scheduling_engine/` 底下沒有任何一行 import SQLAlchemy、FastAPI,或是直接碰資料庫,只吃/吐純 Python dataclass(`LessonAssignment`、`SchedulingResources`、`ConstraintViolation`…)。這個邊界帶來幾個具體、可驗證的好處:

- **測試速度**:`tests/scheduling_engine/` 底下的 257 個測試(Constraint、Greedy、Backtracking、前向檢查、Soft Constraint、靜態可行性檢查、固定時段、連堂、共同排課、導師規則)都不需要資料庫,幾秒內就跑完,因為完全不需要 `Base.metadata.create_all()`/`drop_all()` 這種資料庫層級的操作。相對地,`tests/` 底下 1023 個 API 層測試,因為每個測試都要對真實 PostgreSQL 建表/清表,耗時明顯較長(2026-10-31 完整後端實測約 24 分鐘,當時 942 個)。
- **獨立可測試性**:Task 17 到 Task 23 開發整個約束引擎、Greedy、Backtracking、靜態可行性檢查的過程中,一次都沒有啟動過 FastAPI 或連過資料庫——所有邏輯都是用手寫的 dataclass 資料直接驗證。直到 Task 21 才第一次需要「接上真實資料庫」,而那個轉接層(`backend/app/services/scheduler.py`)清楚地被隔離在 Service 層,`scheduling_engine/` 本身完全沒被碰過。
- **關注點分離**:排課邏輯的正確性(這組候選會不會衝突、這樣排合不合法)跟「這筆資料在資料庫裡長怎樣」是兩個完全不同層次的問題,混在一起會讓兩邊都難測試、難改。

---

## 3. 前端架構

> **歷史紀錄**:本節記錄前端從 Task 26 起的設計歷程;目前的頁面、角色與手動調整方式見第 0.4、0.7 節。

第一版本文件(Task 26)寫成時,系統完全沒有前端,只能透過 Swagger UI 操作——這種呈現方式沒辦法讓非技術背景的人(或只有幾分鐘評估時間的面試官)在短時間內感受到 Scheduling Engine 背後的設計價值。`docs/FRONTEND_REQUIREMENTS.md` 明確把前端存在的目的定義為「**降低理解門檻,不是做一套完整的教務系統**」,並訂出一條貫穿所有頁面取捨的判斷標準:「這個畫面能不能讓看的人在 10 秒內感受到『這是一個會思考的排課系統,不是一個表單工具』?不能的,不做。」

這個定位決定了採**分階段策略**:

- **階段 A(已完成)**:本節描述的 6 個核心頁面,唯讀為主,聚焦展示排課引擎的核心能力。
- **階段 B(已完成)**:9 張基礎資料表與排課需求的新增/編輯/刪除表單、老師的任教資格與不可用時段管理、依角色區分的畫面權限,以及統一的 Tailwind 設計系統,見 3.4–3.6。使用者/角色管理介面不在階段 B 的範圍內,之後由 Task 59 補上帳號管理頁(見 3.2),剩餘限制列在第 10 節。

階段 A 開發時刻意保留了往階段 B 擴充的空間,而不是先把架構寫死成純唯讀再回頭重寫——`docs/FRONTEND_REQUIREMENTS.md` 第 4 章把這點列為硬性約束而非建議:API 呼叫層一開始就完整定義 `list`/`get`/`create`/`update`/`remove` 五種操作的簽章(階段 A 只是「先不呼叫」後三種,不是「介面裡沒有」)、清單頁的表格版面預留操作按鈕欄位、TypeScript 型別對齊後端 Pydantic Schema 的全部欄位而非只挑顯示會用到的子集。

### 3.1 技術選型

| 項目 | 決定 | 理由 |
|---|---|---|
| 前端框架 | React + TypeScript + Vite | 沿用專案最初規格書既定選型 |
| 路由 | React Router | 頁面數量少,業界標準,學習成本低 |
| 狀態管理 | React 內建 `useState`/`useContext` | 頁面少、資料流簡單,不需要 Redux/Zustand 這類額外套件增加複雜度 |
| HTTP 呼叫 | axios(而非原生 `fetch`) | 每個請求都要帶 JWT token、且需統一處理排課失敗時的結構化錯誤(`lesson_failures`/`post_hoc_violations`),axios 的攔截器(interceptor)可以統一處理「自動帶 token」與「錯誤格式轉換」,讓開發精力留給課表呈現、失敗診斷這些核心功能 |
| Token 儲存 | `sessionStorage` | 分頁關閉即清除,比 `localStorage` 稍微安全,demo 情境已足夠 |

完整的選型理由、階段 A 的三項擴充性硬性約束、以及失敗診斷畫面的 id/類型轉換機制規格,見 `docs/FRONTEND_REQUIREMENTS.md` 第 4 章。

### 3.2 六個核心頁面

> **歷史紀錄**:下表是 Task 98 改版前的頁面;目前的頁面見第 0.4 節(排課需求總覽與排課控制台已移除,舊網址 `/requirements`、`/scheduler` 會導向新頁面)。

| 頁面 | 路由 | 定位 |
|---|---|---|
| 登入 | `/login` | JWT 認證,取得 token,存入 `sessionStorage` |
| 基礎資料瀏覽 | `/data` | 學校/學年度/學期/年級/老師/班級/科目/教室/時段九類資料的分頁籤(單頁 + 分頁籤切換,不做成獨立路由);階段 A 為唯讀瀏覽,階段 B 起每個分頁皆可新增/編輯/刪除,老師列可展開管理任教資格與不可用時段 |
| 排課需求總覽 | `/requirements` | 顯示目前學期設定的 `ClassSubjectRequirement`,id 轉名稱呈現;階段 B 起可新增/編輯/刪除 |
| 排課控制台 | `/scheduler` | **核心亮點頁面**:選版本 → 展開課程清單 → 觸發自動排課 → 顯示結果;排課失敗時內嵌顯示失敗診斷(見 3.3);版本管理(發布、取消發布、切換生效版本、複製成新草稿,見 3.7) |
| 課表檢視 | `/timetable` | **核心亮點頁面**:依班級/教師/教室三種視角查看排課結果,縱軸節次、橫軸星期一到五;選到已封存版本時提示「僅供查看」;`ADMIN` 可「檢查衝突」並從清單定位到課表格子(見 3.8) |
| 失敗診斷 | 無獨立路由,內嵌於排課控制台 | **核心亮點頁面**:見 3.3 |

（改版前 `/` 是依角色顯示的儀表板(Task 97,決策 33);目前 `/` 是公開首頁,儀表板移到 `/home`,見第 0.4 節。）

「失敗診斷」刻意沒有獨立路由,而是排課失敗時直接嵌入排課控制台畫面——這是實作階段做的決定:失敗診斷永遠緊接在「按下開始排課」這個動作之後,拆成獨立頁面等於多一次導覽、多傳一份跨頁面的 state,對這個一次性、上下文緊密的畫面沒有實質好處。

### 3.3 失敗診斷:整個前端最能對應後端設計理念的一頁

`docs/FRONTEND_REQUIREMENTS.md` 明確把失敗診斷列為「整個前端最有價值的一頁」,理由是它直接把第 6 節 Explainable Scheduling 的設計——`ConstraintViolation` 的共同格式、三種搜尋層級失敗類型、Task 23 的靜態可行性預檢——攤開給非技術背景的人看,呈現「為什麼排不出來、具體是哪個老師哪個限制、建議去哪個畫面修」。

實作上分兩層轉換,都在前端完成,不修改後端或 `scheduling_engine/`(刻意維持後者 framework-independent 的邊界,見第 2 節):

1. **代碼 → 中文說明**:一份 `Record<string, string>` 對照表,涵蓋 5 種頂層 `failure_type`(`DEFINITELY_INFEASIBLE`/`SEARCH_LIMIT_EXCEEDED`/`TIMEOUT`/`REQUIREMENT_PERIODS_MISMATCH`/`STATIC_CHECK_FAILED`)與 22 種 `ConstraintViolation.type`(H1–H9、H11、H12 共 11 條 Hard Constraint,加上 `NO_CANDIDATE_TEACHER`/`H6_REQUIRED_TEACHER_NOT_QUALIFIED` 兩種合成類型,加上 3 種靜態檢查類型,以及 Task 81 的 6 種固定時段預檢類型)。查不到對照的類型會 fallback 顯示原始英文訊息,不會吞掉或顯示空白。
2. **id → 名稱**:畫面載入時一併查詢教師/班級/科目/教室/時段清單(與基礎資料瀏覽頁共用同一組 API 呼叫,不重複查詢),把 `teacher_id`/`class_id` 這類裸露的資料庫 id 轉換成「楊老師」「五年一班」這樣的實際名稱。

畫面上每則違規固定兩行:違規說明(中文樣板組字,結尾用驚嘆號)、以及「請至 XX 頁面修正」(依違規類型對應到最適合的既有頁面,可點擊連結導向;少數在目前 API 流程中實際不可能觸發、也沒有對應可修正頁面的類型,顯示固定說明文字而非勉強塞一個不準確的連結)。同一個需求底下因完全相同原因失敗的多堂課,會合併成一則訊息(「XX 班的 XX 科目(共 N 堂課):……,這些課無法排定!」)呈現,不逐堂課重複顯示編號無意義的 `lesson_id`。

前端頁面與元件的互動沒有自動化測試:每個階段 A 頁面的驗證方式是啟動真實的前後端服務、用真實資料手動觸發情境確認;失敗診斷這類邏輯較複雜的模組另外搭配對已編譯原始碼的直接呼叫重放真實 API 回應驗證。Task 74 起,邏輯較複雜的**純函式**有 Vitest 單元測試(`npm test`,測試檔與原始碼相鄰,`*.test.ts`),涵蓋:衝突句子合併、分組與前後比對(`utils/violationMerge.ts`,含各違規類型的「問題身分」鍵)、「在課表中查看」的定位規則(`utils/violationLocate.ts`)、拖放規則(`utils/lessonDrop.ts`)、換教師的目前教師判定與列表(`utils/teacherReassignment.ts`)、版本狀態標籤(`utils/scheduleVersionFormat.ts`)、API 錯誤訊息翻譯(`constants/errorMessages.ts` 的 `extractApiErrorMessage()`)、密碼規則(`utils/passwordRule.ts`)、節次顯示(`utils/periodDisplay.ts`、`utils/timeSlotFormat.ts`,Task 78)、版本刪除規則(`utils/versionDelete.ts`,Task 80)、固定時段預檢的失敗診斷句子(`utils/failureDiagnostics.ts`,Task 81)、候選格標示的判定與快取鍵(`utils/moveCandidates.ts`,Task 84)、對話框的鍵盤判斷(`utils/dialogKeyboard.ts`,Task 85)、預覽對話框的結論與問題行(`utils/previewSummary.ts`,Task 92A)、未排入課程的卡片與放入規則(`utils/placement.ts`,Task 93)、教室類型的建議清單與配對提示(`utils/roomTypes.ts`,Task 94)、更改教室的選項排序與預覽文字(`utils/roomChange.ts`,Task 95)、調整成功後的刷新規則(`utils/adjustmentRefresh.ts`,Task 96)、首頁儀表板的資料整理(`utils/dashboard.ts`,Task 97)。這項限制列入第 10 節。

### 3.4 階段 B:兩個共用狀態機

階段 B 的 CRUD 畫面共 10 個(`DataBrowser.tsx` 的 9 個分頁 + `RequirementsOverview.tsx`),如果每個畫面各自處理「新增中/編輯中/送出中/錯誤訊息」,同一套互動規則會被寫 10 次、而且很快就會出現細微差異。因此把互動機制抽成兩個 hook,各畫面只負責自己的欄位與版面:

| Hook | 用途 | 使用處 |
|---|---|---|
| `hooks/useCrudList.ts`(Task 42) | 一般資料表的新增/行內編輯/刪除:`isAdding`、`editingId`、`pendingKey`(同一時間只有一列在送出,送出期間該列按鈕 disabled)、逐列錯誤訊息 `rowErrors`;成功後直接更新本地清單,不重新查詢 | `DataBrowser.tsx` 9 個分頁、`RequirementsOverview.tsx` |
| `hooks/useMembershipList.ts`(Task 46) | 「某項目是否屬於這個集合」的子資源:只有加入/移除,沒有編輯,也沒有標準的 Create/Update 結構 | 老師列展開後的「任教資格」「不可用時段」兩區 |

兩者刻意分開而不是用一個 hook 加參數切換:`TeacherSubject`/`TeacherAvailability` 是 `Teacher` 的語意子資源(後端端點為 `POST`/`DELETE /teachers/{id}/subjects` 這類形式),本身沒有可編輯的欄位,硬套 `useCrudList` 會多出一堆永遠用不到的編輯狀態。Task 73 起,`useCrudList` 也統一處理逐列錯誤的清除時機:修改該列任何欄位(新增/編輯列的 `<tr>` 帶 `data-row-key`,表格的 `<tbody>` 掛一個 `handleRowChange`,利用 React 的 change 事件冒泡,不必在每個輸入框各自接線)、再次送出、取消、成功時都會清除;送出中「確認」顯示「送出中…」,失敗訊息至少在點擊 0.4 秒後才出現,讓快速失敗的重試看得出確實重新送出過。兩個 hook 的錯誤訊息都經過同一個 `extractApiErrorMessage()`(`constants/errorMessages.ts`),確保後端錯誤在每個畫面都以同樣方式翻譯、顯示。

### 3.5 設計系統:`styles/ui.ts`

`frontend/src/styles/ui.ts`(Task 48)集中定義全前端共用的 Tailwind class 字串常數(標題、內文、按鈕的一般/小型兩種尺寸與主要/次要/危險三種樣式、表單元件、表格等),各頁面 `import` 常數使用,而不是各自寫 inline style 或各自拼 class。這不是元件庫,只是把「同一種按鈕長什麼樣子」收斂到一處;配色固定為一個強調色(blue-600)加灰階,再加上成功/錯誤/載入三種語意色。

### 3.6 角色權限:JWT 帶 role,但只用於畫面呈現

- **後端**:登入時把 `role` 寫進 JWT 的 claim(`backend/app/routers/auth.py`,Task 42),見第 7 節決策 10。目前角色為 `ADMIN`(系統管理員)、`COORDINATOR`(教學組長)、`TEACHER`(一般老師)三種(第 0.2 節)。
- **前端**:`utils/auth.ts` 只解碼 JWT 的 payload 段取出 `role`(**不驗證簽章**,前端也無法驗證),用來決定導覽列、按鈕與每個角色的落地頁(`homePathFor()`:系統管理員到學校管理,其他人到 `/home`);解不出來的 role 不顯示管理入口(fail closed)。
- **路由**:`components/RoleRoute.tsx`(Task 98,取代 Task 43 的 `AdminOnlyRoute`)讓每個頁面只對列出的角色開放,其他角色被導回自己的落地頁;`components/ProtectedRoute.tsx` 擋下未登入的請求並導向 `/login`;公開首頁 `/` 與 `/login` 不需登入。
- **真正的權限邊界在後端**:排課資料的寫入由 `require_coordinator` 把關,帳號管理由 `require_manager`,學校管理由 `require_admin`;每個查詢都依登入者的學校過濾,系統管理員讀不到任何排課資料,一般老師只看得到已發布的紀錄(決策 11、20)。前端的按鈕隱藏與路由導回只是使用體驗,就算有人竄改 token 讓按鈕出現,呼叫時仍會被後端拒絕。

---

### 3.7 版本管理介面(Task 67)

> **歷史紀錄**:3.7–3.10 描述 Task 67–70 當時的「排課控制台」與課表編輯模式(草稿/已發布/已封存、`ADMIN` 操作)。目前的排課紀錄與手動調整見第 0.3、0.7 節;其中「剛調整」標記、手動更改教室已移除,換教師不再限於草稿或複製的課表。

排課控制台在「目前操作版本」卡片上依版本狀態提供不同動作,版本狀態一律以同一個函式(`utils/scheduleVersionFormat.ts` 的 `formatVersionStatus()`)顯示為草稿/已發布/已封存,未知狀態顯示原始字串:

| 狀態 | 動作 |
|---|---|
| 草稿 | 發布、複製成新草稿、刪除(Task 68,連同其排課結果,課程與需求不受影響) |
| 已發布 | 取消發布(改為已封存)、複製成新草稿;不提供刪除,改顯示「已發布的版本無法刪除，請先取消發布」 |
| 已封存 | 發布(切換為生效版本)、複製成新草稿、刪除(Task 80,決策 22) |

- **確認對話框**:這三種動作都改用共用的 `components/ConfirmDialog.tsx`(原生 `<dialog>` + `showModal()`,不額外安裝套件),取代原本的 `window.confirm()`;動作進行中按鈕停用,失敗時錯誤顯示在對話框內、對話框保持開啟。發布前會說明同學期目前生效的版本將自動封存(若有),取消發布前會說明這個學期將沒有生效的課表。
- **對話框的鍵盤操作(Task 85)**:所有使用 `ConfirmDialog` 的對話框(版本管理、移動/對調預覽、換教師預覽)行為一致。開啟時焦點一定在「取消/返回」,並在下一個事件循環再確認一次(若有東西把焦點移出對話框,例如拖放結束後瀏覽器重設焦點,就拉回來);開啟期間每個按鍵都由純函式 `utils/dialogKeyboard.ts` 的 `dialogKeyAction()` 判斷,不論焦點在哪裡:Esc 等同「返回」(動作進行中則忽略),並且不會再傳到頁面自己的 Esc 處理(例如課表的「取消選取」);Enter 只啟動目前有焦點的按鈕,按住不放而自動重複的 Enter 一律忽略(Task 70 的修正),焦點在對話框外時 Enter 只會把焦點拉回「返回」;Tab 與 Shift+Tab 在對話框內循環。監聽掛在 window 的 capture 階段,頁面上任何元素都比它晚收到。關閉後焦點回到開啟前的元素;若它已不存在或無法取得焦點(例如預覽載入期間被停用的「移到這裡」),改用呼叫端提供的 `restoreFocusFallback`——課表檢視會回到剛才調整的那堂課,不行就回到課表區塊。根因:原生 `<dialog>` 的 `showModal()` 不會把 Tab 限制在對話框內,從最後一個按鈕按 Tab 會離開頁面(到瀏覽器的網址列或工具列),此時 Enter 沒有作用,在一般視窗中 Esc 也到不了頁面,看起來就像「按 Enter、Esc 沒反應,但 Tab 可以切換」;另外關閉後焦點會掉到 `<body>`。**Task 86 修正 Enter 無作用**:程式從未對「焦點在按鈕上的 Enter」呼叫 `preventDefault`,以 CDP 的 trusted 輸入在 Chrome/Edge 中一般的 Enter 也都正常;能重現使用者症狀的是**輸入法處理過的 Enter**(例如微軟注音):keydown 的 `key` 是 `"Process"`(`keyCode` 229)而 `code` 仍是 `"Enter"`,且不會產生 keypress——Chromium 正是在 Enter 的 keypress 時原生啟動按鈕,所以按鈕從未被按下,而 Esc 與 Tab 不受影響。修正:Enter 也以 `code`(`Enter`/`NumpadEnter`)辨認;焦點在對話框內的按鈕時仍不 `preventDefault`、先讓瀏覽器原生啟動,但會記下這次按下,若到 keyup 都沒有 click 到達該按鈕,就在 keyup 時補按一次(一般 Enter 已有原生 click,不會重複;自動重複的 Enter 與開啟對話框的那一次 Enter 仍被忽略)。是否 `preventDefault`、`stopPropagation` 與是否需要補按都由 `dialogKeyAction()` / `enterKeyUpShouldActivate()` 決定並有單元測試。另外補上兩處焦點回復:儲存移動或對調後課表重新載入會停用課程按鈕,載入完成後焦點回到那堂課(只在焦點仍落在 `<body>` 時);對話框若在開啟狀態下被卸載(例如刪除版本時版本卡片連同對話框一起消失),也照同樣規則回復焦點(排課控制台回到「步驟一」,換教師預覽回到換教師面板)。
- **複製**:對話框讓使用者選「同一學期(建立新草稿)」或「同學年的其他學期」,成功後自動切換到新建立的草稿。
- **刪除(Task 80)**:確認對話框寫明版本名稱與「刪除後無法復原」,已封存版本另外說明「也無法再切換回這個版本」以及排課需求可能因此解除鎖定;可不可以刪與刪除後切換到哪個版本(同學期的已發布版本,沒有則最新的,都沒有就回到選擇版本)由 `utils/versionDelete.ts` 的純函式決定。課表檢視若網址指定的版本已不存在(例如已被刪除),會顯示提示並改回選擇版本,而不是載入失敗的畫面。
- **重新載入**:發布會連帶改變同學期另一個版本的狀態,所以任何版本動作成功後都重新查詢整份版本清單,而不只更新目前這一筆。
- **步驟二、三只適用於草稿**:已發布與已封存版本的「展開課程清單」停用並說明原因;已經有排課結果的草稿(例如複製出來的)會先以 `GET /schedules?schedule_version_id=…&limit=1` 檢查,停用「開始自動排課」並說明原因,而不是讓使用者按下去才看到後端的拒絕訊息。
- **課表資料載入**:`hooks/useTimetableData.ts` 改用 Task 66 的篩選參數,只抓該版本的排課列與該學期的課程、需求;`hooks/useResource.ts` 新增 `reload()`,供之後的手動調整畫面在修改後重新載入。

### 3.8 檢查衝突與衝突清單(Task 68)

課表檢視對 `ADMIN` 多一個「檢查衝突」區塊,呼叫唯讀的 `GET /schedule-versions/{id}/check`(決策 15),任何狀態的版本都能檢查。由使用者按鈕觸發(`hooks/useScheduleCheck.ts`),不會在載入時自動執行;切換版本時舊結果立即清除,較晚回來的舊請求結果會被丟棄。

- **可重用的衝突清單**:`components/ConflictChecklist.tsx` 只接收 `violations` 與名稱對照 `lookups`,自己不打 API,之後換人預覽、移動預覽可以直接重用。課表檢視的 `lookups` 由 `useTimetableData` 已載入的資料建立(時段、老師、班級、科目、教室、該學期的需求與課程),不額外請求;排課失敗診斷 `FailureDiagnostics` 仍維持自己抓清單的做法。
- **中文句子**:沿用 `getViolationSentence()` 與 `VIOLATION_TYPE_TEMPLATES`,新增檢查專屬的兩種 type:`INCOMPLETE_SCHEDULE_ROW`(哪個班級的哪一科缺時段/老師)與 `FIXED_TIME_SLOT_MISMATCH`(固定時段不在違規欄位裡,透過 `lesson_id` 查課程的 `fixed_time_slot_id`;查不到時改用不需要固定時段名稱的句子)。後端英文的 `suggested_action` 不顯示,改用每種 type 一句的中文建議。
- **合併規則**:一個衝突常被每堂相關的課各回報一次(例如兩堂課衝堂產生兩筆 H1,句子完全相同)。`utils/violationMerge.ts` 以**最終中文句子**為鍵合併,顯示一次並標示「×N」,再依 type 分組;摘要「共 N 項問題」計算的是合併後的項目數。兩個函式都是純函式,方便日後補單元測試。
- **定位**:「在課表中查看」依違規 type 決定切到哪種檢視(Task 69 起;`utils/violationLocate.ts`),讓問題出現在最容易看出來的那張課表——例如老師衝堂只有在該老師的課表上才看得出同一格有兩堂課。該 type 需要的欄位是空的時候,退回 Task 68 的欄位規則:有班級(H7 只有需求,取需求的班級)→ 依班級;否則有老師 → 依教師;否則有教室 → 依教室。並把該違規的時段格子以琥珀色框線標示、捲動到課表。沒有時段的違規(H7、H8、缺時段的排課資料)只切換檢視、不標示格子。切換檢視、對象、版本或重新檢查時,標示即清除。

  | type | 檢視 |
  |---|---|
  | H1 老師衝堂、H4 老師不可排課時段、H5 任教資格、H6 指定教師、H8 每週授課上限 | 依教師 |
  | H2 班級衝堂、H11 非教學時段 | 依班級 |
  | H3 教室衝堂、H9 教室類型 | 依教室 |
  | H12 涉及已停用項目 | 依實際停用的那一項:老師 → 依教師;班級或科目 → 依班級;教室 → 依教室 |
  | H7、`INCOMPLETE_SCHEDULE_ROW`、`FIXED_TIME_SLOT_MISMATCH`、其他 | 欄位規則(通常為依班級) |

### 3.9 課表編輯模式(Task 69)

課表檢視對 `ADMIN` 提供「編輯模式」開關,只有 DRAFT 版本能開啟;已發布或已封存的版本顯示停用的開關與「請先複製成新草稿」的說明,切換版本時自動關閉。可以用點選或拖拉操作(拖拉於 Task 71 加入):

- **操作**:點一堂課選取它(再點一次、按「取消」或 Esc 取消選取),再點某個教學時段格子的「移到這裡」移動,或點另一堂課與它對調。編輯模式下同一格的多堂課全部列出(非編輯模式維持只顯示第一筆加 ⚠️),設有固定時段的課標示「固定」。所有可點元素都是 `button`,有描述動作的 `aria-label`;選取狀態以粗框線加「✓ 已選取」文字標示,不只靠顏色。
- **先預覽再儲存**:選定動作後,同時呼叫目前版本的 `GET .../check`(之前)與同一動作的 `dry_run`(之後),在 `ConfirmDialog` 中只顯示**這次異動造成的差異**——`utils/violationMerge.ts` 的 `diffViolations()` 以「問題身分」為鍵比對兩次檢查(Task 71 修正;原本以中文句子為鍵,但固定時段等句子含「目前排在…」,課一移動就被誤判成「解決一項、新增一項」)。身分欄位依 type 而定:時段本身就是問題的衝堂與不可排課時段(H1 老師+時段、H2 班級+時段、H3 教室+時段、H4 老師+時段)含時段;只是描述目前位置的(H11、`FIXED_TIME_SLOT_MISMATCH`、`INCOMPLETE_SCHEDULE_ROW`)以課堂為鍵;其餘不涉及時段(H5 老師+科目、H6 班級+科目+老師、H7 需求、H8 老師、H9 班級+科目+教室、H12 老師+班級+科目+教室)。前後都存在但句子變了的問題(例如仍不在固定時段、只是換了位置)歸入不受影響,並以「仍未解決:新句子」列出。分類結果:新增的問題(紅色,以 `ConflictChecklist` 列出)、會解決的問題(綠色)、不受影響的既有問題只顯示數量。完整的「之後」檢查會包含異動前就存在的所有問題,直接列出會讓使用者分不清哪些是這次造成的。會新增問題時確認鈕改為危險樣式的「仍要移動／仍要對調」;沒有任何變動(移到同一格)時只能關閉。
- **確認後**:送出 `dry_run=false`,成功後重新載入課表,以「剛調整」標記被移動的格子(Task 71 修正:與「在課表中查看」的琥珀色標示分開,只在編輯模式中顯示,關閉編輯模式、切換版本或檢視類型、開始下一次調整時清除);若頁面上已有檢查結果,直接以回應附帶的檢查結果更新(`useScheduleCheck` 的 `setResult`)。失敗時錯誤顯示在對話框內、對話框保持開啟。同一時間只有一個預覽或儲存請求,進行中整張課表停用。流程狀態集中在 `hooks/useLessonAdjustment.ts`,課表格抽成 `components/TimetableGrid.tsx`。
- **拖拉(Task 71)**:編輯模式下課堂按鈕可用原生 HTML5 拖拉(`dragstart`/`dragover`/`drop`/`dragend`,不額外安裝套件)。拖拉**只是另一種選取方式**:放開後呼叫與點選完全相同的 `requestPreview()`,一律先開預覽對話框,按「返回」不改任何資料,不會繞過預覽、也沒有新端點。拖到教學格(拖曳時每個可放的格子底部會出現「放到這裡(移動)」區域,即使格子已被課堂佔滿也有地方放)= 移動;拖到另一個時段的課堂上 = 與那堂課對調。非教學時段與來源自己的時段不可放:經過時格子顯示紅色虛線框、瀏覽器顯示禁止游標;可放的格子與課堂顯示綠色框。可放與否的規則(`utils/lessonDrop.ts`)與點選流程的「移到這裡」共用;目標時段一律取自格子的 TimeSlot,所以三種檢視都一致。拖曳只攜帶 scheduleId,放開時才從目前載入的課表資料查出完整內容。預覽或儲存進行中課堂不可拖;開始拖曳時會先清除點選選取。固定時段的課照常可拖(預覽會列出 `FIXED_TIME_SLOT_MISMATCH`)。拖拉只支援滑鼠,鍵盤操作仍走點選流程。**候選格標示**(Task 84,決策 25):選取或拖曳一堂課時,以 Task 83 的 `move-candidates` 端點一次取得每個時段的試算,以淡色底與格子右上角的小圖示(✓/✕)標出可放與衝突,對調的結果寫在課程的滑鼠提示中,判定與預覽對話框相同,僅供參考、不阻擋。Task 85 起,點選流程中空白格整格就是「移到這裡」按鈕(可 Tab、Enter/Space),有課的格子下方是一條細長虛線,滑過或聚焦時才展開;拖曳時空白格整格就是放置目標,只有拖曳經過的格子才顯示框線與「移到這裡」,這些提示不接收滑鼠事件,所以出現在游標下也不會改變放下的目標元素。
- **權限**:前端只對 ADMIN 顯示;後端的 move/swap 端點本身就要求 ADMIN 且版本必須是 DRAFT(決策 19),前端的限制只是介面呈現。

### 3.10 換教師面板(Task 70)

課表檢視對 `ADMIN` 在 DRAFT 版本提供「換教師」按鈕,展開 `components/TeacherReassignPanel.tsx`,呼叫既有的 `POST /schedule-versions/{id}/reassign-teacher`(決策 17)。使用情境是教師離職後逐門課指定新教師,可能是連鎖的(A 接綜合、C 接 A 的英文……),所以以「一門課」(一筆排課需求)為單位,可以連續操作多次。它與編輯模式互不影響。

- **列表**:先選「原教師」(列出這個版本中目前有課的教師),再列出他名下的每門課——班級、科目、每週節數、目前教師,每列可選「新教師」(只列啟用中的教師,排除原教師)並按「預覽」。「目前教師」的判定與後端一致:這個版本中該需求排課列上的教師;沒有任何排課列有教師時,用需求的指定教師(`utils/teacherReassignment.ts`)。資料全部取自課表檢視已載入的資料,不額外請求。
- **預覽與確認**:流程比照編輯模式(`hooks/useTeacherReassignment.ts`):同時取得目前版本的檢查與 `dry_run=true` 的結果,對話框顯示「班級 科目:原教師 → 新教師」、會改變教師的課堂數(`updated_schedule_row_count`),以及與編輯模式共用的前後差異(`components/ViolationDiffSummary.tsx`:新增、解決、不受影響的數量)。有新增問題時確認鈕改為危險樣式並提示,但仍可確認——後端不阻擋。對話框也依決策 17 說明影響範圍:只換教師、不動節次與教室;同時更新排課需求的指定教師與這個草稿中該課所有課堂的教師;同學期其他版本的課表不變,但因需求是同學期共用的,檢查那些版本可能出現 H6。
- **確認後**:重新載入課表;頁面上若已有檢查結果,自動重新檢查。剛換出去的課仍留在原教師的列表中並標示「剛換給…」,方便接著改選新教師處理下一步連鎖。切換版本時面板重新開始。

## 4. Domain Model

目前的資料模型(2026-10-31;歷史版本的 ER 圖已移除,演進見第 0 節與決策紀錄):

```mermaid
erDiagram
    SCHOOL ||--o{ USER : "教學組長 / 一般老師"
    SCHOOL ||--o{ TEACHER : "有"
    SCHOOL ||--o{ ACADEMIC_YEAR : "有"
    SCHOOL ||--o{ GRADE : "有"
    SCHOOL ||--o{ SUBJECT : "有"
    SCHOOL ||--o{ ROOM : "有"
    SCHOOL ||--o{ TIME_SLOT : "有"
    SCHOOL ||--o{ SCHEDULE_VERSION : "有(排課紀錄)"
    USER |o--o| TEACHER : "一般老師帳號 = 教師"
    ACADEMIC_YEAR ||--o{ SEMESTER : "有"
    SEMESTER ||--o{ SCHEDULE_VERSION : "有"
    GRADE ||--o{ CLASS_GROUP : "有"
    GRADE ||--o{ GRADE_SUBJECT_REQUIREMENT : "學校層級的年級節數"
    SUBJECT ||--o{ GRADE_SUBJECT_REQUIREMENT : "有"
    SCHEDULE_VERSION ||--o{ SEMESTER_TEACHER : "參與排課的教師"
    TEACHER ||--o{ SEMESTER_TEACHER : "參與"
    CLASS_GROUP |o--o{ SEMESTER_TEACHER : "導師班級(選填)"
    SEMESTER_TEACHER ||--o{ SEMESTER_TEACHER_UNAVAILABILITY : "不可排時段"
    SCHEDULE_VERSION ||--o{ SEMESTER_GRADE_TIME_SLOT : "年級可排節次"
    GRADE ||--o{ SEMESTER_GRADE_TIME_SLOT : "開放"
    SCHEDULE_VERSION ||--o{ CLASS_SUBJECT_REQUIREMENT : "科目需求"
    CLASS_GROUP ||--o{ CLASS_SUBJECT_REQUIREMENT : "有"
    SUBJECT ||--o{ CLASS_SUBJECT_REQUIREMENT : "有"
    TEACHER |o--o{ CLASS_SUBJECT_REQUIREMENT : "指定教師(選填)"
    ROOM |o--o{ CLASS_SUBJECT_REQUIREMENT : "指定教室(選填)"
    CLASS_SUBJECT_REQUIREMENT ||--o{ LESSON : "產生(diff-sync)"
    SCHEDULE_VERSION ||--o{ COMBINED_LESSON : "共同排課"
    COMBINED_LESSON ||--o{ COMBINED_LESSON_MEMBER : "合併的各班需求"
    CLASS_SUBJECT_REQUIREMENT ||--o{ COMBINED_LESSON_MEMBER : "被合併"
    LESSON ||--o{ SCHEDULE : "被排入"
    SCHEDULE_VERSION ||--o{ SCHEDULE : "包含"
    TEACHER |o--o{ SCHEDULE : "被指派(選填)"
    TIME_SLOT |o--o{ SCHEDULE : "被指派(選填)"
    ROOM |o--o{ SCHEDULE : "被指派(選填)"

    SCHOOL {
        int id PK
        string name
        string school_type
    }
    USER {
        int id PK
        string username
        string role
        bool is_active
        int school_id FK
    }
    TEACHER {
        int id PK
        int school_id FK
        string name
        int user_id FK
        bool has_left
        bool is_active
    }
    ROOM {
        int id PK
        int school_id FK
        string name
        int max_classes
        bool is_active
    }
    SCHEDULE_VERSION {
        int id PK
        int school_id FK
        int semester_id FK
        int version_number
        string status
        bool is_published
        int copied_from_number
        int editing_source_id FK
        string note
    }
    SEMESTER_TEACHER {
        int id PK
        int schedule_version_id FK
        int teacher_id FK
        int min_weekly_periods
        int max_weekly_periods
        int homeroom_class_id FK
        bool is_hourly
    }
    CLASS_SUBJECT_REQUIREMENT {
        int id PK
        int schedule_version_id FK
        int class_id FK
        int subject_id FK
        int weekly_periods
        int required_teacher_id FK
        int required_room_id FK
        string lesson_pattern
    }
    LESSON {
        int id PK
        int class_subject_requirement_id FK
        int sequence_number
        int fixed_time_slot_id FK
        int block_no
        int block_seq
    }
    COMBINED_LESSON {
        int id PK
        int schedule_version_id FK
        int merged_count
        string block_nos
        int room_id FK
    }
    SCHEDULE {
        int id PK
        int schedule_version_id FK
        int lesson_id FK
        int teacher_id FK
        int time_slot_id FK
        int room_id FK
    }
```

> 圖中的 `CLASS_GROUP` 對應程式碼裡的 `Class`(班級)——`CLASS` 是 Mermaid erDiagram 語法的保留字,拿來當實體名稱會導致解析失敗。學期、班級、需求、課程與排課結果沒有自己的 `school_id`,而是經由學年度/年級/紀錄往上找到學校(`backend/app/services/school_scope.py`)。`status` 只接受 `NOT_SCHEDULED`/`AUTO`/`MANUAL`/`COPIED`/`EDITING`(資料庫 CheckConstraint),`EDITING` 沒有編號、必有 `editing_source_id`;`COPIED` 必有 `copied_from_number`。已停用但保留資料的表與欄位(`teacher_subjects`、`teacher_availabilities`、`teachers.min/max_weekly_periods`、`rooms.room_type`、`class_subject_requirements.required_room_type`、`consecutive_limit`)未畫出。屬性細節以 `backend/app/models/` 原始碼為準。

### 4.1 四個非直覺但刻意的設計決策

> (1)、(3) 提到的 `TeacherAvailability`、`TeacherSubject` 已在 Task 98 停用;同樣「只記錄例外」的稀疏表示,現在用在每筆排課紀錄的不可排時段(`semester_teacher_unavailabilities`)。

**(1) `TeacherAvailability`:用「存在即不可用」取代 `is_available: bool` 欄位**
`TeacherAvailability` 表只記錄「這位老師在這個時段不可用」的例外情況,沒有欄位存「可用」——一個老師沒有出現在這張表裡,就代表所有時段都可用。這是刻意的精簡設計:現實中「不可用時段」通常是少數例外(某老師週三下午要開會),把「可用」當預設值、只記錄例外,資料量遠比「每個老師 × 每個時段都存一筆 True/False」小得多,查詢邏輯也更貼近業務語意(「這個時段有沒有被排除」而不是「查出所有 True 的列」)。`RequiredTeacherRule`、`RoomTypeRequirement` 也採用同一種「稀疏表示,沒有規則=無限制」的模式。

**(2) `Lesson` / `Schedule` / `ScheduleVersion` 三層分離**
這三張表分別回答三個不同的問題:`ClassSubjectRequirement` 說「這個班這學期這科目需要幾節課」;`Lesson` 是把「幾節課」具體展開成的一份**版本無關**的待排清單(3 節課 = 3 筆 `Lesson`,不管排到哪個版本);`Schedule` 才是「某個 `Lesson` 在某個特定 `ScheduleVersion` 裡實際落在哪個時段/老師/教室」。這樣分層之後,重新排一次課(建立新的 `ScheduleVersion`)不需要重新產生 `Lesson`,同一批 `Lesson` 可以在多個版本裡有不同的排法——這正是「Draft / Published 版本管理」得以成立的資料結構基礎。

**(3) 中介表語意化巢狀在資源底下,沒有獨立的 CRUD endpoint**
`TeacherSubject`(任教資格)、`TeacherAvailability`(不可用時段)走的是 `POST/GET/DELETE /api/v1/teachers/{id}/subjects`、`/api/v1/teachers/{id}/unavailable-slots`,沒有 `/api/v1/teacher-subjects`、`/api/v1/teacher-availabilities` 這種獨立資源。理由是這兩張表脫離「某位老師」的脈絡沒有獨立存在的意義——沒有人會想單獨查「所有教師資格紀錄」而不關心是哪位老師,把它們設計成子資源讓 API 的形狀直接對應到業務語意,也讓 404(教師不存在)自然發生在對的層級。

**(4) `ActiveStatusInfo` 用一個共用 dataclass 取代四個各自獨立的 Active 狀態類別**
H12(停用狀態)理論上要分別檢查教師/班級/科目/教室四種實體是否停用,直覺的做法是寫 `TeacherActiveStatus`、`ClassActiveStatus`…四個結構幾乎一樣的 dataclass。但這四者的「形狀」完全相同(一個 id + 一個布林值),差別只在 id 取自哪個實體的 id 空間,所以最終設計成一個帶 `entity_type: Literal["teacher","class","subject","room"]` 判別欄位的共用 dataclass。這避免了四份幾乎重複、卻仍然需要一樣的 Constraint 處理邏輯的程式碼。

---

## 5. 排課演算法

### 5.1 MRV → Greedy → Backtracking 的分工

三者彼此銜接,構成一條漸進的責任鏈:

1. **MRV(Minimum Remaining Values)排序**:兩個演算法共用同一套排序邏輯(`algorithms/resources.py::candidate_teacher_ids`)——先處理候選老師最少的 `Lesson`。有 `required_teacher_id` 的 `Lesson` 天生只有 1 個候選,永遠排最前面。這個排序只計算一次,搜尋過程中永遠不重新排序(重新排序的是「搜尋順序」的假設會被打破,不利於 Backtracking 的正確性推理)。
2. **Greedy Scheduler**:依照 MRV 順序,對每個 `Lesson` 選第一個通過即時 Hard Constraint 檢查的候選,選完就不再回頭。優點是快、實作簡單;缺點是一旦某個選擇卡死後面的 `Lesson`,整次排課就直接宣告失敗,即使換一個更早的選擇就能成功。
3. **Backtracking Scheduler**:候選產生邏輯與 Greedy 完全共用(同一個 `resources.py`),差別只在「某個 `Lesson` 沒有候選可用時該怎麼辦」——Greedy 直接放棄,Backtracking 會**撤回前一個 `Lesson` 的選擇**,換下一個候選再試一次。這是用游標(`cursor[i]`)記錄每個位置下一個要試的候選索引,回溯時游標不歸零(只有「第一次前進到這個位置」才歸零),確保搜尋不會重複做過的嘗試。

測試中有一個具體案例直接證明兩者的差異:`test_backtracking_succeeds_where_greedy_fails`——同一組輸入,Greedy 因為貪心搶走了唯一一間特殊教室而失敗,Backtracking 靠撤回重試成功排出結果。

4. **Forward Checking Scheduler(Task 104,目前自動排課使用的演算法,決策 45)**:`algorithms/forward_checking.py`。Backtracking 的順序一開始就固定、候選一律從最早的時段試起;每個班都剛好排滿時,真正出錯的往往是很早以前的某個選擇,只撤回最近幾個位置永遠修不到它,於是在上限內排不出來(實際案例:一個六班、每班時段全滿的學期,把上限放寬到 20 萬次也排不出來)。新的做法:(1) **前向檢查**——每放一個排課單位,就立刻刪掉其他還沒排的單位因此不能用的候選(同老師/同班/同教室同時段、教室已滿、老師已達上限、同需求另一組連堂在同一天),有單位沒候選了就馬上換;(2) **空位計數**——每個班(以及固定由某位老師教的課)剩下還能用的不同時段,必須不少於還沒排的節數;設了連堂樣式的需求,剩下還能用的不同天數也必須不少於還沒排的段數(各段要排在不同天;2026-11-30 加入,原本要排到很後面才發現天數不夠),兩者在搜尋開始前也先檢查一次;(3) **每一步重新挑剩下候選最少的單位**;(4) **重新開始**——一輪撤回太多次就換一個嘗試順序重來,每輪允許的撤回次數依 Luby 數列(1, 1, 2, 1, 1, 2, 4, …)× 30。嘗試順序由 `seed` 決定:同樣的輸入與 seed 一定得到同樣的課表;服務每次排課都用新的 seed(回傳在結果裡),所以每次排出的課表不同。**導師規則**(2026-11-12,決策 55):搜尋先把「無指定教師的課不分給別班導師」當成硬性條件(跨班節數預算 0);排不出來才放寬——偏好沒有跨班節數的候選,找到課表後用 `reduce_cross_homeroom()` 在同樣時段內把需求換給其他老師,再以「比目前最好的少一節」為上限重新搜尋,直到失敗或時間用完,取跨班節數最少的完整合法課表。Hard Constraint 仍只有原本那一套 Constraint 類別:候選先逐一用它們檢查,排完的課表再整份用它們檢查一次,不通過就視為引擎錯誤丟出例外、什麼都不寫入。Backtracking 與 Greedy 保留在引擎中作為對照,測試不變。

### 5.2 Hard Constraint 實作狀態(H1–H15)

| # | 名稱 | 狀態 | 說明 |
|---|------|------|------|
| H1 | Teacher Conflict | ✅ 已做 | 即時檢查;同一個合併節(共同排課)的老師可同時出現在多班 |
| H2 | Class Conflict | ✅ 已做 | 即時檢查 |
| H3 | Room Conflict | ✅ 已做 | 即時檢查;教室同時段最多 `max_classes` 班(預設 1),合併節算 1 班;沒有教室的課(原班上課)不參與 |
| H4 | Teacher Availability | ✅ 已做 | 即時檢查;不可排時段是每筆紀錄各自的設定 |
| H5 | Teacher Participation | ✅ 已做 | Task 98 起取代任教資格:只有參與這筆紀錄的老師能授課;手動調整時違反會被檢查回報,不阻擋 |
| H6 | Required Teacher | ✅ 已做 | 同時影響候選產生與即時驗證;指定的老師沒參與排課時在排課前回報 |
| H7 | Weekly Subject Requirement | ✅ 已做,**僅整批驗證** | 數學上無法逐候選檢查,詳見 5.3 |
| H8 | Teacher Maximum Workload | ✅ 已做 | 前向檢查與 Backtracking 即時過濾,Greedy 整批驗證,詳見 5.3 |
| H9 | Required Room | ✅ 已做 | Task 98 起取代教室類型:指定了教室就必須在那間上課 |
| H10 | Room Capacity | ➖ 不實作 | 教室容量欄位已刪除(第五輪,使用者決定),改以 H3 的 `max_classes` 表達一間教室同時能容納幾班 |
| H11 | Non-teaching Period | ✅ 已做 | 即時檢查 |
| H12 | Active Status | ✅ 已做 | 即時檢查,涵蓋教師/班級/科目/教室;排課前檢查也會列出 |
| H13 | Grade Time Slots | ✅ 已做 | Task 98:班級只能排在所屬年級在這筆紀錄開放的節次 |
| H14 | Combined Lesson Split | ✅ 已做 | 第九輪:同一個合併節的各班必須排在同一時段 |
| H15 | Requirement Mixed Teachers | ✅ 已做 | 第十四輪:同一班同一科目的所有節由同一位老師授課;前向檢查選定老師後立即刪去同一門課其他節的其他老師候選(`constraints/requirement_teacher.py`) |
| — | 連堂組合(Lesson Block,非 H 編號) | ✅ 已做 | 需求的連堂樣式(如 2+1,最多 5 組);同組同一天相鄰教學時段、同教師同教室,不同組不同天;以「一組一個排課單位」實作(決策 26);手動移動的規則見決策 48 |
| — | 固定時段(Fixed Time Slot,非 H 編號) | ✅ 已做 | 以定義域實作:固定課的時段候選只剩固定時段;不可能成立的固定時段在排課前預檢 |
| — | 最低授課節數(`TEACHER_MIN_WORKLOAD`) | ✅ 只檢查、不阻擋 | 低於最低每週節數時列為 WARNING,不影響課表是否合法 |

15 個編號中 14 條已實作(H1–H9、H11–H15),H10 依使用者決定不實作;連堂與固定時段也是引擎保證的規則(不在 H 編號內)。

### 5.3 H7 與 H8:為什麼一個永遠整批驗證、一個可以即時過濾

H7(「這個需求恰好要有 N 節課」)是一個**等式**限制:排課過程中任何時間點,已排入的節數必定 ≤ 目標值,這跟「真的會短缺」在數學上無法區分,只有排入最後一節課的當下才知道對不對。所以 H7 在兩個演算法裡都只能是排完之後的整批檢查,不存在「提早篩掉候選」的可能。

H8(「這位老師每週不能超過上限」)是一個**上限**限制:一旦某個候選會讓老師超過上限,這個事實不會因為後面又排了別的東西而改變,可以安全地在候選產生階段就篩掉。但兩個演算法對這件事的態度不一樣——**Greedy 選擇不做即時 H8 過濾**,因為 Greedy 沒有回頭機制,提早篩掉候選只會讓失敗發生在更早的 `Lesson`,不會改變「這次排課到底成不成功」的結果,所以不值得為此增加複雜度;**Backtracking 選擇即時過濾**,因為 Backtracking 可以靠撤回重試來利用這個提早發現的資訊,避免整個搜尋走進一個從一開始就注定失敗的分支,能有效減少不必要的回溯次數。


### 5.4 Soft Constraints:排出合法課表之後才調整

`AGENTS.md` 的原則是「先滿足所有 Hard Constraints,再比較 Soft Constraint score」。實作上把兩者完全分開:搜尋(5.1)只負責產生一份完整、合法的課表,之後才交給 `algorithms/preferred_periods.py` 的 `optimize_preferred_periods()`,它只會把課表換成**另一份同樣完整、合法**的課表。

| # | 偏好 | 計分 | 科目判定(`services/scheduler.py` 的 `soft_constraint_subjects()`) |
|---|---|---|---|
| S1 | 國語文、數學排在每天第 1–2 節 | 每堂 +1 | 名稱包含「國語」「國文」「數學」 |
| S2 | 體育避開每天第 1、4、5 個教學節(第 5 節是午休後的第一節) | 每堂 −1 | 名稱包含「體育」 |
| S3 | 國小班級「全日」(午休前後都有課)的最後一節排活動性課程 | 每堂 +1 | 只限國小;名稱不含國語、國文、數學、英語、英文、社會、自然、本土語的科目都算活動性 |
| S4 | 不是導師的老師(含鐘點教師)一天之中沒有空堂 | 每個空堂 −1 | 依老師:`SemesterTeacher.homeroom_class_id` |
| S5 | 不是鐘點教師的老師每天最多 5 節,且有課的日子節數平均(最多與最少相差 ≤ 2) | 每超過 1 節 −1;相差每超過 1 −1 | 依老師:`SemesterTeacher.is_hourly = false` |
| S6 | 鐘點教師到校天數越少越好 | 第一天之外每天 −1 | 依老師:`SemesterTeacher.is_hourly = true` |
| S7 | 同一科目分散到不同天 | 未實作 | (只保證最佳化不讓它更集中) |
| S8 | 避免過多連堂 | 未實作 | (由連堂樣式 Hard Constraint 控制) |
| S9 | 第一節偏好 | 未實作 | — |
| S10 | 班級每日節數平均 | 未實作 | — |

- **方法**:爬山法 → 模擬退火 → 再爬山一次。每一步都是移動一個排課單位(單節或整組連堂)到本班空著的位置,或與本班佔著那裡的課對調,且整份課表必須仍滿足所有即時 Hard Constraint(H1–H6、H8、H9、H11–H15 與連堂規則);另外不讓同一需求的非連堂課在同一天比一開始多,所以一週的分散程度不會變差。
  - **爬山法**:只接受「這一步移動到的課總分會提高」的步驟,直到沒有這種步驟。
  - **模擬退火**(2026-11-30 加入):爬山法會停在局部最佳(41 班的大型國小給再多時間分數也不再提高)。退火隨機挑一個可移動單位和一個同大小的位置,分數不變或變好就接受,變差則以 exp(分數變化 ÷ 溫度) 的機率接受;溫度從 1.0 降到 0.05(大型國小實測 1.0 比 2.0 分數高)。結束時回到過程中看過最好的課表(不會比開始差),再爬山一次。步數預設為「可移動單位數 × 100」,隨機性來自排課的 seed。
  - **合法性只檢查附近的課**:一步只會影響和被移動的課同班、同老師、同教室或同一需求的課,而移動前整份課表是合法的,所以只檢查這些課就能判斷整份課表是否合法(比每次檢查整份課表快很多)。結束時仍會對整份課表再檢查一次,若不合法是引擎錯誤,直接拋出。
- **S4–S6 是以「老師的一週」計分**(`TeacherDayRules`、`teacher_day_penalty()`):一節課的分數取決於同一位老師的其他課,所以每一步的分數是「移動到的課」加上「這些課的老師」的分數變化;有扣分的老師,他的每個可移動單位都會嘗試所有同大小的位置。一位老師的「節數」是他上課的不同教學時段數(一位老師同時教合併節的多個班算一節)。老師有課的天數少於 ⌈節數 ÷ 5⌉ 時,缺的天數以 0 節計入「平均」(6 節全在同一天 = 超過 1 節 + 相差 6−0−2 = 5 分,比 5+1 的 2 分差),否則一次只移一節的爬山法無法從「全在同一天」走到 4+2。
- **分散保護優先於 S6**:同一需求的非連堂課不會變得更集中,所以鐘點教師教「同一班同一科」的多節課仍分在不同天;集中到校天數只靠不同班、不同科的課。
- **不動的課**:固定時段的課、合併節(共同排課)的課;每一步都保留原本的老師與教室,只換時段。
- **確定性**:爬山法依固定順序嘗試;模擬退火依 seed(與搜尋使用同一個 seed),所以相同輸入與 seed 得到相同結果。`max_checks`/`timeout_seconds` 限制工作量(自動排課給最佳化 30 秒,`SOFT_OPTIMIZATION_TIMEOUT_SECONDS`;引擎預設 15 秒);退火的溫度依「已走步數」或「已用時間」兩者中進度較快的那個下降,所以時間不夠時仍會降溫完畢(只有這時結果會受電腦速度影響)。
- **為什麼科目用名稱判定**:系統沒有「科目類別」欄位,學校的科目名稱又各自不同(國語文/國語/國文);以「名稱包含」判定可以涵蓋這些寫法,不需要改資料模型。代價見第 10 節。
---

## 6. Explainable Scheduling

系統的一個核心原則(來自 `AGENTS.md` 第 8 節)是:排課失敗不能只回一句「排不出來」,必須講出「為什麼」跟「可能怎麼解決」。第 3.3 節說明了這個原則如何在前端被視覺化。

### 6.1 `ConstraintViolation`:所有失敗訊息的共同格式

每一種違規都用同一個 dataclass 表達:`type`、`severity`、`lesson_id`、`teacher_id`、`class_id`、`subject_id`、`time_slot_id`、`message`、`suggested_action`,加上後來因應實際需求陸續補上的 `room_id`(Task 17.5)與 `class_subject_requirement_id`(Task 19),以及 Task 88 為連堂與前端比對補上的三個可空欄位:`block_no`(連堂違規所屬的組)、`identity_key`(同一個問題在移動前後相同的穩定識別,只有較新的類型會填,其他類型為空、由前端依欄位自行判斷)、`schedule_id`(違規所在的排課列,由檢查服務依 `lesson_id` 填入,引擎本身不知道排課列)。`severity` 有 `ERROR` 與 `WARNING` 兩級,目前只有 `TEACHER_MIN_WORKLOAD` 是 `WARNING`。這個欄位集合是隨著實際寫測試、發現「這種違規講不清楚是哪個班的哪個需求」才逐步補齊的,不是一開始就設計完整。這也是為什麼優先順序把「正確性」跟「可理解性」放在「功能完整」前面:先讓已實作的部分講得清楚,比一開始就設計一個大而全的結構更重要。

### 6.2 三種搜尋層級的失敗類型

Backtracking 的結果區分三種本質不同的失敗:

- **`DEFINITELY_INFEASIBLE`**:搜尋空間被完整耗盡(或某個 `Lesson` 一開始就零候選)。這是確定的結論——保證無解,跟後面兩種「還沒找到」不同。
- **`SEARCH_LIMIT_EXCEEDED`**:在 `max_backtrack_steps` 次回溯內沒找到解,但不代表無解,只代表搜尋預算不夠。
- **`TIMEOUT`**:同樣不代表無解,只是時間到了。

這個區分很重要:對使用者來說,「保證排不出來,問題出在資料本身」跟「可能排得出來,但機器沒找到,試著放寬搜尋預算」是完全不同的建議。

### 6.3 靜態可行性檢查(Task 23,Task 38 擴充為四類,Task 81 擴充為五類,Task 87 擴充為六類):不用搜尋就能證明無解

有六類問題根本不需要跑一次搜尋就能靠加總/比對確定會失敗:

1. **教師工作量超標**:被 `required_teacher_id` 指定的所有 `Lesson` 節數加總,超過該教師 `max_weekly_periods`。
2. **教師可用時段不足**:被指定的節數超過該教師實際可用的時段數(全校時段數 − 該教師不可用時段數)。
3. **停用狀態衝突**:需求涉及的教師/班級/科目本身就是停用狀態。
4. **零合格教師**(Task 38 補上):某個 `Lesson` 完全沒有任何候選老師——沒有 `required_teacher_id` 規則、也沒有任何老師具備該科目的 H5 資格;或 `required_teacher_id` 指定的老師剛好不具資格。這類判斷原本只存在 Backtracking 自己的 pre-flight 步驟裡,直到 Task 38 一個真實案例(見第 8 節案例一)才發現它沒有被納入這裡,導致跟其他三類檢查「互斥」。
5. **固定時段不可能成立**(Task 81,決策 23):固定的時段不存在或是非教學時段、能教這堂課的教師在該時段都不可排課、同班或只能由同一位教師授課的兩堂以上課固定在同一時段、同一時段需要某類型教室的固定課多於該類型教室數。每一項都指出是哪一堂課(班級、科目、時段)。
6. **連堂組合不可能成立**(Task 87,決策 26):一組的節數超過任何一天最長的連續教學時段(`STATIC_BLOCK_TOO_LONG`)、組數多於有教學時段的天數(`_TOO_MANY_DAYS`)、有足夠天數但沒有足夠「各自有夠長連續時段」的不同天(例如 3+3 只有一天有連續 3 節,`_NOT_ENOUGH_DAYS`)、組內固定時段互相矛盾或讓整組跨過非教學時段(`_FIXED_CONFLICT`)、同一需求的兩組被固定在同一天(`_FIXED_SAME_DAY`)、能教這組的教師在每一段可能的連續時段裡都有不可排課的節次(`_TEACHER_UNAVAILABLE`)。每一項都指出需求(班級、科目)與組別。搜尋中排不進去的組(Greedy)會把該組每一節都列為失敗,沒有任何可用起始位置時原因是 `BLOCK_NO_WINDOW`。

7. **教室的課多於教學時段**(Task 98,`STATIC_ROOM_OVERBOOKED`):指定同一間教室的課,超過這間教室在教學時段能容納的節數(依 `max_classes` 計算)。
8. **年級開放節次不足**(Task 98,`STATIC_CLASS_SLOTS_INSUFFICIENT`、`STATIC_FIXED_SLOT_CLASS_CLOSED`):班級每週要上的節數多於年級開放的節次,或固定在年級沒開放的節次。
9. **共同排課的固定時段互相矛盾**(第九輪,`STATIC_COMBINED_FIXED_CONFLICT`):合併節裡各班的固定時段不一致。

這些檢查(標題的「六類」是 Task 87 時的數量,目前共九類)在自動排課之前執行(目前呼叫前向檢查 `schedule_forward_checking()`,當時是 `schedule_backtracking()`),一旦命中就直接回報,完全不進入搜尋。這樣做除了節省搜尋時間,也避免這類失敗被 Backtracking 自己發現時,落入「搜尋整個耗盡、但無法歸咎到單一 `Lesson`」的模糊地帶(這正是 Task 22 修的那個 bug 的根源:一個必然失敗的案例,因為候選產生邏輯沒有正確識別它是「零候選」,結果搜尋跑到底才回報「無解」卻給不出任何理由——跟 Task 38 的案例是同一種「零候選沒被正確辨識」的根本問題,只是發生在流程的不同位置)。

### 6.4 具體案例:教師工作量超標的完整錯誤訊息

假設老師 6 被兩個需求(id=1、id=2)都指定為 `required_teacher_id`,兩者加起來需要 6 節課,但這位老師的 `max_weekly_periods` 只有 5。呼叫 `POST /api/v1/schedule-versions/{id}/run-scheduler` 會得到:

```json
HTTP 422

{
  "failure_type": "STATIC_CHECK_FAILED",
  "lesson_failures": [],
  "post_hoc_violations": [
    {
      "type": "STATIC_TEACHER_WORKLOAD_EXCEEDED",
      "severity": "ERROR",
      "lesson_id": null,
      "teacher_id": 6,
      "class_id": null,
      "subject_id": null,
      "time_slot_id": null,
      "room_id": null,
      "class_subject_requirement_id": null,
      "message": "Teacher 6 is required (via required_teacher_id) for 6 lessons this run -- across requirement(s) [1, 2] -- but their max_weekly_periods is only 5.",
      "suggested_action": "Raise teacher 6's max_weekly_periods, reduce weekly_periods on the affected requirement(s), or reassign the required-teacher rule on some of them."
    }
  ],
  "backtrack_count": 0
}
```

`backtrack_count: 0` 是結構性保證:`schedule_backtracking()` 這一行程式碼在原始碼裡位於這個提早回傳之後,根本不會被執行到。

---

## 7. 關鍵架構決策紀錄

| # | 問題 | 選項 | 決定 | 理由 |
|---|------|------|------|------|
| 1 | `generate-lessons`(diff-sync)遇到「現有 Lesson 數量已超過 weekly_periods」該怎麼辦?排課失敗時,已經嘗試過的部分結果該不該寫入? | (a) 自動刪除多餘資料 / 寫入部分結果 (b) 整批中止,完全不寫入,回報清單 | (b) | `Lesson`/`Schedule` 底下可能已經有後續資料(已排課結果、人工調整),自動刪除或寫入部分結果等於默默丟棄或誤導使用者。`AGENTS.md` 明文禁止「把部分排好的課表當作成功結果」,採 all-or-nothing 讓呼叫端得到一個可預期、可驗證的結果,不留「半成功」的模糊狀態。 |
| 2 | `Teacher.qualified_subjects` / `unavailable_slots` 這類多對多關聯,要不要開放透過 relationship 直接 `.append()` 寫入? | (a) 可寫入的 relationship (b) `viewonly=True`,強制透過 `TeacherSubject`/`TeacherAvailability` 物件本身建立 | (b) | 這兩張中介表本身帶有業務語意(資格、不可用時段紀錄),不是純粹的多對多橋接表。強制透過物件寫入,確保「讀」跟「寫」走同一條、可測試的路徑,也避免關聯的隱式 INSERT 繞過未來可能加上的欄位驗證。 |
| 3 | 已發布(PUBLISHED)版本要不要能被修改? | (a) 允許管理員強制覆蓋 (b) 完全鎖定,包括不能改回 DRAFT,唯一出路是複製一份新 Draft | (b) | 規格明確要求「Published 不可直接修改」。若開放「改回 DRAFT」這個例外,等於留了一個繞過鎖定的後門——選擇行為最單純、最容易對使用者解釋的版本(「發布了就是發布了,要改就開新草稿」)。複製機制已由 Task 62 補上(決策 16);Task 64 新增的 ARCHIVED 狀態同樣完全鎖定(決策 18)。 |
| 4 | H9(教室類型)檢查時,如果查無對應的 `RoomInfo`/`TimeSlotInfo` 資料,該視為違規還是放行? | (a) 保守起見視為違規 (b) 視為「資料不足、無法判斷」,不算違規 | (b),並讓 H9 與已有的 H11 保持一致 | Hard Constraint 的職責是「證明違規」,不是「證明合法」。查無資料代表輸入資料本身不完整,那是上游資料品質的問題,不應該由 Constraint 用猜測的方式懲罰一個它其實無法判斷的案例。這是 Task 18.5 從一個實際不一致(H9 跟 H11 處理方式不同)修正而來的原則。 |
| 5 | 為什麼不直接用 OR-Tools(或其他現成的 CP-SAT/排課求解器)? | (a) 直接呼叫成熟求解器套件 (b) 自己實作 Constraint Engine + Greedy + Backtracking | (b) | 這是一個學習與作品集專案,核心價值在於展示「如何為一個真實問題建立 CSP 模型、設計約束、實作可解釋的求解演算法」的能力。直接呼叫 OR-Tools 會把最有學習/展示價值的部分外包掉;如果這是一個真正要上線給學校用的正式產品，我會優先考慮用 OR-Tools 這類成熟的 CP-SAT 求解器,因為它們經過大量優化、處理過更多邊界案例 |
| 6 | H7(精確節數)、H8(工作量上限)這類「加總型」限制,能不能像 H1–H6 一樣逐候選即時過濾? | (a) 全部整批驗證 (b) 依「上限型」與「精確型」分別處理 | (b):H7 永遠整批(數學上不可能提早判定);H8 在 Backtracking 即時檢查,Greedy 仍整批 | 詳見第 5.3 節的完整推導。 |
| 7 | `scheduling_engine/` 在 repo 根目錄,是 `backend/` 的手足目錄(不是子套件),`backend/app/services/scheduler.py` 要怎麼 import 它? | (a) 把 `scheduling_engine/` 搬進 `backend/app/` 底下 (b) 在轉接層檔案加一段 `sys.path` bootstrap | (b) | 搬動目錄會讓 `scheduling_engine/` 看起來像是 backend 的子模組,模糊了它「框架獨立、原則上可以獨立安裝/發布」的定位。專案裡已經有兩個方向相反、但問題本質相同的先例(`backend/alembic/env.py`、`tests/conftest.py`),延續同一套解法比改動目錄結構的架構代價更小。 |
| 8 | 對一個已經有 `Schedule` 記錄的版本重新呼叫 `run-scheduler`,該怎麼處理? | (a) 自動覆蓋既有結果 (b) 拒絕(409),要求先手動刪除既有記錄 | (b) | 與決策 1 同樣的「不自動覆蓋/丟棄資料」精神——已存在的 `Schedule` 可能是已發布的正式課表,或人工微調過的結果,自動覆蓋的風險遠高於多一步手動確認的成本。 |
| 9 | Task 38 發現「靜態檢查」與「Backtracking pre-flight」兩層獨立機制會因為 `run_scheduler()` 的 early-return 而互斥,該移除 early-return 讓兩層都跑,還是把 pre-flight 的判斷併入靜態層? | (a) 移除 early-return,靜態檢查失敗後仍呼叫 `schedule_backtracking()` 取得 pre-flight 結果 (b) 把「零候選教師」升級成 `check_static_feasibility()` 的第四種檢查 | (b) | (a) 對已經用加總就能確定失敗的案例,仍會多付出建構搜尋狀態的成本,且 `schedule_backtracking()` 的既有回傳形狀(`failure_type`/`backtrack_count`)沒有為「順便回報靜態問題」設計過,混用會模糊掉兩種機制原本的責任分界。(b) 讓 `check_static_feasibility()` 保持「不需要搜尋就能確定失敗」的單一職責,`schedule_backtracking()` 本身完全不用動,對直接呼叫它的既有呼叫端/測試沒有任何影響。完整案例見第 8 節。 |
| 10 | 前端要怎麼知道目前登入者是 `ADMIN` 還是 `TEACHER`,以決定要不要顯示新增/編輯/刪除按鈕?(Task 42) | (a) 新增 `GET /me` 端點查詢 (b) 登入時把 `role` 寫進 JWT claim,前端解碼 payload | (b) | 後端本來就沒有 `GET /me`,而 role 在 token 有效期間內不會變動,放進 claim 可以少一次請求。前提是把它定位成**純 UI 用途**:前端不驗證簽章,解出來的 role 只決定按鈕要不要顯示,所有寫入端點仍由後端 `require_admin` 獨立檢查——竄改 token 最多讓按鈕出現,按下去仍是 403。 |
| 11 | `TEACHER` 帳號只該看已發布課表,這個限制放在哪一層?(Task 43) | (a) 前端過濾掉草稿版本 (b) 後端查詢時依 role 過濾 | (b) | `AGENTS.md` 要求 Authorization 必須由後端強制,不能只靠前端隱藏。`get_schedule_versions()` 對 `TEACHER` 加上 `status == "PUBLISHED"` 條件,`get_schedule_version()`/`get_schedule()`/`get_schedules()` 同樣依 role 過濾;`TEACHER` 查詢草稿版本的 id 會得到與「不存在」相同的 404,而不是 403——看不到內容的人,也沒必要知道那個 id 存在一份草稿。 |
| 12 | 刪除一筆被其他資料參照的紀錄時,要一律擋下,還是連同參照它的資料一起刪?(Task 48–50、Task 56) | (a) 一律擋下(409) (b) 資料庫層 `ON DELETE CASCADE` 全部連動刪除 (c) 依參照的性質區分:只清掉「自己的附屬資料」,真實依賴仍擋下 | (c) | 一律擋下會讓「只是被標記過不可用時段的老師」永遠刪不掉(見第 8 節案例五);全面 cascade 則會默默刪掉排課需求或已排定的課表。實際做法在 Service 層判斷:老師連同自己的任教資格、不可用時段一起刪;科目連同指向它的任教資格一起刪;時段連同指向它的不可用時段紀錄一起刪;草稿版本連同其 `Schedule` 一起刪;排課需求連同其 `Lesson`(以及這些 `Lesson` 在草稿版本裡的 `Schedule`)一起刪,但這些 `Lesson` 只要有任何一筆被已發布或已封存(PUBLISHED/ARCHIVED,Task 64)版本的 `Schedule` 引用,就整批擋下(Task 56)。但被排課需求參照(指定教師 `required_teacher_id`、需求的科目)、被 `Schedule` 排入、被 `Lesson` 固定時段參照的情況仍然擋下,已發布的版本也仍不可刪(已封存的版本自 Task 80 起可刪,決策 22)。附屬資料的刪除與主資料在同一個交易內,只要最後 commit 失敗就整批 rollback,不會出現「附屬資料被刪了、主資料卻還在」的狀態。 |
| 13 | `POST /auth/register` 要怎麼開放?(Task 57) | (a) 維持完全開放 (b) 永遠需要 `ADMIN` 登入,但第一個帳號要怎麼建立? (c) `users` 表為空時允許匿名建立第一個帳號(強制為 `ADMIN`),之後一律需要 `ADMIN` 登入 | (c) | (a) 等於任何人都能自己建一個 `ADMIN`,後端的 `require_admin` 形同虛設。(b) 會遇到雞生蛋問題:第一個 `ADMIN` 只能靠直接寫資料庫或額外的初始化腳本建立,多一道部署步驟,也多一條繞過 API 驗證的路徑。(c) 讓「系統裡完全沒有人」成為唯一允許匿名的狀態,而且建出來的帳號一律是 `ADMIN`(不讓匿名呼叫端自己挑角色);一旦有任何使用者,行為就與其他寫入端點相同(沒帶 token 回 401、非 `ADMIN` 回 403)。「是否為空」的判斷與 insert 在同一個交易內,並先取得 `users` 表的 `SHARE ROW EXCLUSIVE` 鎖:兩個同時進來的 register 會被序列化,第二個要等第一個 commit 後才計數,不會同時建出兩個匿名 `ADMIN`。**剩餘風險**:空庫期間(剛部署、尚未建立第一個帳號)誰先呼叫誰就成為 `ADMIN`,部署後應立即建立第一個帳號;若日後所有使用者都被刪除,匿名建立的窗口會重新打開。鎖的語法是 PostgreSQL 專用,與本專案固定使用 PostgreSQL 一致。 |
| 14 | 帳號管理如何避免把系統鎖死?`ADMIN` 能刪帳號,要如何保證不會出現沒有任何 `ADMIN` 的狀態(那會重新打開匿名建立第一個 `ADMIN` 的窗口,見決策 13)?(Task 59) | (a) 不處理 (b) 刪除時檢查「是否為最後一個 `ADMIN`」 (c) 禁止刪除自己 | (c) | (a) 一旦 `ADMIN` 把所有管理員(包括自己)刪光,系統就沒有人能再管理帳號,而 `users` 表若因此變空,任何人都能匿名註冊成新的 `ADMIN`。(b) 需要額外查詢與計數,而且還得處理兩個 `ADMIN` 同時互刪的競爭情況。(c) 只用一條簡單規則就保證至少留下一位 `ADMIN`:只有 `ADMIN` 能刪帳號,而執行刪除的那位 `ADMIN` 永遠刪不到自己,所以任何一次刪除之後,執行者本人一定還在。即使兩位 `ADMIN` 同時互刪對方,各自都還是保留自己,最壞情況也只是剩下其中一位,不需要另外加鎖或計數。這條規則由後端強制(`delete_user()` 拋出 `CannotDeleteSelfError`,回 409);前端停用自己那一列的刪除按鈕只是使用體驗。 |
| 15 | 對已儲存的課表(含手動修改過的、已發布的)要如何發現 Hard Constraint 違規?檢查時要不要順便阻擋或修正?(Task 61) | (a) 在每次 `PATCH /schedules/{id}` 時即時驗證並拒絕違規 (b) 提供獨立的唯讀檢查 `GET /schedule-versions/{id}/check`,只回報不寫入、不阻擋手動修改 | (b) | 手動調課常需要「先把 A 課移到 B 課的位置、再把 B 課移走」這類中間步驟,中間狀態必然暫時違規;(a) 會讓這種兩步驟調整無法進行,而且會把「單筆寫入」和「整份課表是否合法」這兩個不同層次的問題綁在一起(H7 每週節數這類整批約束,本來就無法對單筆修改判斷)。(b) 只讀不寫:不 commit、不修改任何資料,DRAFT 與 PUBLISHED 皆可檢查,結果依 type、lesson_id、time_slot_id 固定排序。它重用排課服務的 `load_semester_requirements()`/`build_scheduling_resources()` 與引擎現有的各 Constraint(H1–H9、H11、H12;不含排課前的靜態可行性檢查),所以「檢查」與「排課」對合法的定義永遠一致。另外在 service 層補一種引擎沒有的違規 `INCOMPLETE_SCHEDULE_ROW`(Task 62):`Schedule` 列存在但 `teacher_id` 或 `time_slot_id` 為空——這種列會被各條約束直接跳過,不補這一條,未填完整的課表會被誤判為合法。同樣在 service 層補上 `FIXED_TIME_SLOT_MISMATCH`(Task 66):`Lesson` 設有 `fixed_time_slot_id`,但它在該版本的 `Schedule` 列位於另一個非空的時段——引擎只在 run-scheduler 搜尋時把固定時段當成起點,事後的檢查與手動移動原本都看不到它;`time_slot_id` 為空的列只回報 `INCOMPLETE_SCHEDULE_ROW`,不重複回報這一條。代價是違規不會被即時擋下,必須由呼叫端在修改後(或發布前)主動檢查;之後的「複製到下學期」「換人」也以這個檢查作為驗證基礎。**Task 88**:檢查同時執行連堂規則——直接使用引擎搜尋時用的同一個 `LessonBlockConstraint`(`block_constraints()`,分組由與排課共用的 `build_lesson_blocks()` 從課程的 `block_no`/`block_seq` 建立),兩邊規則不可能不一致;並以 `WARNING` 回報 `TEACHER_MIN_WORKLOAD`(在職教師的節數低於 `min_weekly_periods`,沒有任何排課列的教師算 0 節;停用教師不列入)。`is_valid` 改為「沒有 ERROR」,`violation_count` 仍計入全部。移動/對調預覽、換教師預覽與移動候選都呼叫同一個 `check_assignments()`,所以自動得到這些新類型,並以測試確認與實際儲存後的 `/check` 相同。排課(run-scheduler)與發布本來就不讀檢查結果,不受影響。 |
| 16 | 教務處的實際需求是「下學期課表幾乎照抄上學期,再逐門課換人」:複製課表時要不要檢查、要複製哪些資料?(Task 62) | (a) 複製時順便檢查,來源有衝突就拒絕或自動修正 (b) 原樣複製、不檢查;跨學期連同需求與 `Lesson` 一併複製,同學期只複製 `Schedule` | (b) | 複製的目的是「得到一份可以開始修改的草稿」,來源本身可能已經因為老師離職、停用而不合法,(a) 會讓最需要複製的情境反而複製不了,自動修正則等於系統替使用者做排課決定。(b) 把「複製」和「驗證」拆開:`POST /schedule-versions/{id}/copy` 只搬資料(空值照搬、衝突照搬、已停用的指定教師照搬),之後由 `GET .../check`(決策 15)列出所有問題。需求與 `Lesson` 是每學期一份、同學期所有版本共用,所以同學期複製只需新建版本與 `Schedule` 列(`lesson_id` 不變);跨學期則必須連同來源學期的全部需求(業務欄位以明確清單逐一複製)與全部 `Lesson`(含未排課的)一起複製,並把 `Schedule` 改指向新的 `Lesson`。新版本一律是 DRAFT,版本號為目標學期內最大值 + 1;整個操作在單一 transaction 內,任何一步失敗就整批 rollback。**限制**:只能在同一學年內跨學期複製(`Class` 沒有學期欄位,跨學年會遇到升級問題,目前的資料模型表達不了);目標學期必須還沒有任何排課需求(避免和既有需求合併或重複);複製出的版本已有 `Schedule` 列,不能直接再執行 `run-scheduler`(會得到 `ScheduleVersionAlreadyScheduledError`,決策 8),只能手動調整。 |
| 17 | 老師離職後要逐門課重新指派(例如綜合給 A、A 原本的英文給 C、自然給 B),換人的單位、範圍與衝突處理要怎麼定?(Task 63) | (a) 逐筆修改 `Schedule.teacher_id`,衝突就拒絕 (b) 重新排課 (c) 以需求為單位換人,只改老師、不移動節次,衝突不阻擋、由檢查結果回報,並提供 `dry_run` 預覽 | (c) | 教務處的思考單位是「這門課給誰」,不是「這一節給誰」,所以 `POST /schedule-versions/{id}/reassign-teacher` 一次處理一個需求:同時改需求的 `required_teacher_id`,以及這個 DRAFT 版本中該需求所有 `Schedule` 列的 `teacher_id`,其他版本的列不動。(b) 會把整份已經人工確認過的課表打亂。連鎖換人時,中間步驟必然暫時衝突(綜合給 A 之後,A 在同一節還有英文),(a) 的「衝突就拒絕」會讓這種操作根本做不下去;因此只拒絕資料本身不成立的情況(版本/需求/老師不存在、已發布版本、需求不屬於該學期、新老師已停用),任教資格 H5、不可用時段 H4、每週節數 H8、同時段衝堂 H1 都照樣保存,回應直接附上換人之後的完整檢查結果(決策 15),讓使用者每換一門課就立刻看到後果。`dry_run` 執行完全相同的更新與檢查,最後 rollback,用來「先看看換給誰會有什麼衝突」。回應的 `updated_schedule_row_count` 只計算 `teacher_id` 實際有變動的列(原本就是新老師的列不算,換成目前的老師為 0;Task 64 修正),`dry_run` 回報的是「若真的執行會變動的筆數」。取捨:需求是整個學期共用的,換人會同時改到同學期其他版本所看到的指定教師,見第 10 節。 |
| 18 | 同一學期可以同時有好幾個 PUBLISHED 版本,系統沒有「目前生效的是哪一版」的概念;換人後再發布新版本,舊版本仍是 PUBLISHED。發布時要怎麼處理同學期原本的已發布版本?(Task 64) | (a) 維持現狀,允許多個 PUBLISHED (b) 發布時把舊版本改回 DRAFT (c) 新增 ARCHIVED:發布即切換生效版本,同學期恰好一個 PUBLISHED,原本的自動封存,並可再發布回來 | (c) | (a) 讓「教師現在該看哪一份課表」沒有答案。(b) 會讓曾經對外公布過的課表重新變成可修改、可刪除,違反決策 3 的鎖定原則。(c) 讓 PATCH `status: "PUBLISHED"` 直接表示「切換生效版本」:同一個 transaction 內先把同學期原本的 PUBLISHED 改為 ARCHIVED 並 flush,再發布目標版本,任何一步失敗就整批 rollback,不會出現「舊版已封存、新版卻沒發布」的狀態。ARCHIVED 與 PUBLISHED 同樣完全鎖定(欄位、`Schedule`、generate-lessons、run-scheduler、換人都不行;刪除原本也不行,Task 80 起 ARCHIVED 可刪,見決策 22),要修改只能先複製成新草稿(決策 16);ARCHIVED 可以再發布,用來切換回舊版本。「同學期最多一個 PUBLISHED」除了 service 層處理,也由資料庫的 partial unique index(`uq_schedule_versions_one_published_per_semester`,`WHERE status = 'PUBLISHED'`)保證;升級 migration 會先把每個學期中 `version_number` 較小的多餘 PUBLISHED 改為 ARCHIVED,再建立 index。狀態轉換:DRAFT → PUBLISHED、ARCHIVED → PUBLISHED 允許(同學期原本的 PUBLISHED 變 ARCHIVED);狀態不變為成功的 no-op;PUBLISHED → ARCHIVED 為「取消發布」(Task 65),只改這個版本,該學期之後沒有任何 PUBLISHED 版本也是合法狀態;PUBLISHED → DRAFT、ARCHIVED → DRAFT、DRAFT → ARCHIVED 一律 409「不允許的課表狀態變更」。新版本一律以 DRAFT 建立(Task 65:`POST` 傳入 PUBLISHED 或 ARCHIVED 會得到 422),要發布只能走上述轉換,確保一定經過「發布即切換」。`TEACHER` 仍然只看得到 PUBLISHED,ARCHIVED 對他們和 DRAFT 一樣視為不存在。 |
| 19 | 換人之後常會留下衝堂,教務處需要「把這堂課挪到別的節次」或「兩堂課對調」。手動調整節次要怎麼提供?(Task 65) | (a) 沿用 `PATCH /schedules/{id}`,由前端自己改 `time_slot_id` (b) 移動時自動把目標節次的課換過來 (c) 專用的 move-lesson / swap-lessons 端點:只改 `time_slot_id`,衝突不阻擋、由檢查結果回報,支援 `dry_run` | (c) | (a) 不做任何檢查,使用者改完也不知道結果;而對調需要兩次 PATCH,中間狀態必然暫時衝突。(b) 的「自動對調」會在使用者沒預期時改動另一堂課。(c) `POST /schedule-versions/{id}/move-lesson` 把一堂課移到另一個節次(可選擇一併換教室,但不能把教室清空);`POST .../swap-lessons` 讓兩堂課互換 `time_slot_id`,老師與教室各自留在原本那一列(它們屬於那堂課,不屬於節次)。流程與換人(決策 17)相同:驗證(版本不存在、不是 DRAFT、排課紀錄不存在或不屬於該版本、目標節次/教室不存在、和自己對調,全部在任何修改之前拒絕)→ 更新 → flush → 對整個版本執行檢查(決策 15)→ 依 `dry_run` commit 或 rollback;回應的 `changes` 只列實際有變動的列。老師衝堂、班級衝堂、不可用時段都不阻擋,只由檢查結果回報;移到同班級已有課的節次也不會自動對調,要對調請明確使用 swap。`Schedule` 唯一的 unique 限制是 `(schedule_version_id, lesson_id)`,與 `time_slot_id` 無關,所以對調時直接更新兩列即可,不需要處理中間狀態。兩個端點都不修改 `Lesson`(包含 `fixed_time_slot_id`)與排課需求;把固定時段的課移離固定時段,會由檢查結果回報 `FIXED_TIME_SLOT_MISMATCH`(Task 66,決策 15)。`PATCH /schedules/{id}` 仍然不做衝突檢查,操作介面應改用這兩個端點。 |
| 20 | `TEACHER` 透過 API 能讀到哪些資料?排課需求被已發布或已封存的課表使用後,還能不能編輯?(Task 72) | (a) 維持現狀:`TEACHER` 可列出所有學期的課程與需求、可檢查已發布版本;需求只擋刪除 (b) 讀取範圍依「學期目前是否有 PUBLISHED 版本」收斂,檢查改為 ADMIN 限定;需求編輯比照刪除加上防護 | (b) | **讀取範圍**:`TEACHER` 能看到的版本與排課列本來就只限 PUBLISHED(決策 11),但課程(`Lesson`)與排課需求沒有版本欄位,原本完全不過濾,等於能看到草稿學期的課程規劃。改為只回傳「該學期目前有 PUBLISHED 版本」的課程與需求——這正是已發布課表在課表檢視裡需要的資料,其他學期一律看不到:列表是安靜的篩選(與 `/schedules` 相同,依版本或學期篩選到看不到的範圍時回空陣列),單筆查詢回與「不存在」相同的 404,不洩漏資源是否存在。判斷依當下狀態:取消發布後,該學期的課程與需求立即對 `TEACHER` 隱藏。`GET /schedule-versions/{id}/check` 會列出衝突細節,屬於管理工具,改為 `require_admin`(`TEACHER` 對任何版本一律 403)。基礎資料(老師、班級、科目、教室、時段、學期、學年度)維持所有登入者可讀,課表檢視需要它們。**需求編輯防護**:需求是同學期所有版本共用的,修改已發布或已封存課表所用到的需求,會讓這些鎖定的課表與需求不一致(例如出現 H6、H7)。因此 `PATCH /class-subject-requirements/{id}` 只要會實際改變任何欄位(送出與目前相同的值不算修改),且該需求的任何 `Lesson` 被 PUBLISHED 或 ARCHIVED 版本的 `Schedule` 使用,就回 409「此排課需求已被已發布或已封存的課表使用，無法修改」。判斷與刪除防護共用同一個函式 `is_used_by_locked_schedule()`。Task 73 起,需求的每個回應(列表、單筆、新增、修改)另附唯讀的 `is_locked` 欄位,由同一個「被鎖定需求」查詢計算(列表一次批次查詢,不逐筆查),不存進資料表、也不接受請求寫入;前端排課需求總覽據此事先把鎖定的列顯示為灰色、標示「已鎖定」與原因,並停用編輯與刪除,後端的 409 仍是最後防線。只被草稿使用或完全沒被使用的需求不受影響。換人 API 在 service 內直接更新需求、不經過 PATCH,且只能在 DRAFT 版本操作,所以同學期有已發布版本時仍可在草稿換人(決策 17 的既有行為,有測試保證)。 |
| 21 | 課表上的節次要怎麼標示?資料庫的 `period` 是排序用的原始號碼(0 早自習、5 午餐/午休、9 放學),直接顯示會出現「第 0 節」,午休後的課也會被叫成第 6–8 節(Task 78) | (a) 改資料庫的 `period` 編號 (b) 新增「教學節序號」欄位(需要 migration) (c) 資料庫不變,前端從時段推算 | (c) | `period` 同時是列的排序依據,把午休後的課改成 5 號就會和午休的 5 衝突,(a) 做不到;(b) 要改 schema、API、灌資料腳本與測試,而排課引擎與後端的檢查訊息本來就不用節次號碼(只用時段 id 與 `is_teaching_period`)。因此由 `utils/periodDisplay.ts` 推算:任何一天有教學時段的 period 為教學列,依 period 升冪編為第 1、2、3… 節;其餘為非教學列,只顯示名稱(該列任一時段的 `label`,都沒有則「非教學時段」)。課表列標題、衝突句子、預覽對話框、固定時段選單、老師的不可排課時段都用同一份對應表,時段資料本來就已載入,不新增請求。非教學列的每一格(包含沒有時段紀錄的星期,例如只有星期一有「放學」)都顯示為非教學格。列標題因此依列命名,但格子的名稱與教學狀態仍依各自的時段判斷(第 8 節案例三的修法不變)。基礎資料的「時段」分頁仍顯示與編輯原始 `period`,並註明課表會重新編號。取捨:後端的英文訊息與資料庫查詢看到的仍是原始 `period`,對照時要換算。 |
| 22 | 已封存的版本要不要能刪除?(Task 80) | (a) 維持 Task 64:已發布與已封存都不能刪,完整保留為歷史 (b) 草稿與已封存可刪,已發布不可刪,要刪須先取消發布 (c) 任何狀態都可刪 | (b) | (a) 讓版本只會越來越多,練習與示範留下的封存版本只能用 SQL 清除。(c) 會讓學期的生效課表直接消失,老師畫面上的課表跟著不見,所以已發布的版本刪除時回 409「已發布的版本無法刪除，請先取消發布」(`PublishedVersionDeleteError`);先取消發布(變成已封存)就能刪,這個兩步驟本身就是確認。刪除在同一個交易內先刪該版本的 `Schedule`,再刪版本,任何一步失敗就整批 rollback;`schedules.schedule_version_id` 是唯一指向 `schedule_versions` 的外鍵(複製不記錄來源,所以刪除來源不會影響複本)。排課需求的鎖定(`is_used_by_locked_schedule()`、`is_locked`,決策 20)本來就是每次請求依「已發布或已封存版本的 `Schedule`」即時計算,刪除後自然重算,不需要另外維護旗標:同學期若已沒有已發布或已封存的版本使用某需求,它就解除鎖定、可以修改。已封存版本的其他鎖定(欄位、`Schedule`、換人等)不變。取捨:刪除不可復原,也無法再切換回那個版本;前端以 `ConfirmDialog` 說明這一點,刪除後自動切換到同學期的已發布版本(沒有則最新的版本)。 |
| 23 | 自動排課要怎麼保證「固定時段的課一定排在固定時段」?固定時段本身不可能成立時要怎麼說明?(Task 81) | (a) 新增一條 Constraint,在每個候選上檢查「是否在固定時段」 (b) 縮小定義域:固定課的時段候選只剩固定時段,另外在排課前做預檢 (c) 排完再用檢查服務找出偏離的課 | (b) | 引擎裡每堂課是一個變數,定義域是(教師 × 時段 × 教室)的候選組合;Task 28 起固定課的 `LessonAssignment` 帶著已填好的 `time_slot_id` 進入搜尋,`candidate_time_slot_ids()` 只回傳這一個時段,所以搜尋本來就不可能把它排到別處——(a) 只會重複這件事,還要對每個候選多跑一次檢查;(c) 是事後補救,無法保證。這個做法缺的是「說得清楚」:固定時段本身不可能成立時(例如固定在午休),搜尋會跑完整棵樹才回報一個找不到原因的 `DEFINITELY_INFEASIBLE`。因此 `static_feasibility.py` 新增第 5 類預檢 `_check_fixed_time_slots()`,在搜尋前找出:時段不存在(`STATIC_FIXED_SLOT_UNKNOWN`)、非教學時段(`_NON_TEACHING`)、能教這堂課的教師(指定教師,或沒有指定時所有合格教師)在該時段都不可排課(`_TEACHER_UNAVAILABLE`)、同班兩堂以上固定在同一時段(`_CLASS_CLASH`)、只能由同一位教師(指定教師或唯一合格教師)授課的兩堂以上固定在同一時段(`_TEACHER_CLASH`)、同一時段需要某類型教室的固定課多於該類型教室數(`_ROOM_SHORTAGE`)。每一項都帶 `lesson_id`、班級、科目、時段與需求 id,沿用既有的 `STATIC_CHECK_FAILED`(422)回應,前端以既有的失敗診斷顯示成中文句子,時段經 `formatTimeSlotLabel()` 顯示教學節序號(決策 21)。沒有固定課時這一步只掃過一次課程清單,搜尋行為不變。寫入前 `run_scheduler()` 再以 `lessons_moved_off_fixed_slot()` 確認沒有固定課被移動,若有(只可能是引擎程式錯誤)就不寫入並丟出例外。固定時段不是 AGENTS.md 的 H1–H12 之一,所以不給 H 編號,文件中以「固定時段(以定義域實作)」呈現。分工:引擎保證自動排課的結果;檢查服務的 `FIXED_TIME_SLOT_MISMATCH` 保留,用來發現**手動移動或對調**之後偏離固定時段的課——手動移動刻意不更新 `Lesson.fixed_time_slot_id`(避免默默改掉排課前的設定),這個既有取捨不變。 |
| 24 | 編輯模式想在選取或拖曳一堂課時標出「放到每一格會不會產生新問題」,後端要提供什麼?(Task 83) | (a) 前端對每一格各呼叫一次 move-lesson 的 dry_run (b) 新端點一次回傳每個時段的試算,且直接算好「新增/解決的問題」 (c) 新端點一次回傳每個時段試算後的**完整違規清單**,差異由前端算 | (c) | (a) 一堂課約 40–50 個時段就要 40–50 次請求,每次都要重新查資料庫並寫入後 rollback,拖曳時太慢。`GET /schedule-versions/{id}/move-candidates/{schedule_id}` 一次回傳:`baseline`(目前的檢查,與 `GET /check` 相同)與每個時段一筆 `candidates`:`available`(非教學時段為 `NON_TEACHING_SLOT`、目前所在時段為 `CURRENT_SLOT`,兩者 `move` 為 null)、`move`(移到這裡、教室不變之後的完整檢查,等同 move-lesson 的 dry_run)、`swaps`(與這個時段中同班、同教師或同教室的每一堂課對調後的完整檢查與對方排課列 id,等同 swap-lessons 的 dry_run)。swap 對象列出三種關係的聯集,因為課表的班級/教師/教室三種檢視中,同一格顯示的課不同,由前端依目前檢視挑選。不採 (b):「新增/解決」的判斷以「問題身分」比對(Task 71 的 `violationIdentityKey()`),這套規則已在前端並有測試;後端若再實作一份,兩邊遲早會不一致,所以後端只回傳與既有端點完全相同格式的原始清單,前端沿用 `diffViolations()`。**唯讀且只限 DRAFT**:只有草稿能移動或對調,已發布或已封存的版本回 409(沿用鎖定訊息);權限比照 `/check`,只限 ADMIN,TEACHER 一律 403,在查任何資料之前就擋下,不洩漏哪些 id 存在;排課列不存在或屬於其他版本都回 404。**效能**:檢查服務拆成 `load_check_context()`(一次載入需求、資源與固定時段)與純計算的 `check_assignments()`,`GET /check` 改成兩者的組合,行為與回應不變;新端點只查一次資料庫,之後在記憶體中替換那一兩列的時段逐一試算,完全不寫入、也不做寫入後 rollback。一致性由測試保證:對同一份資料的每個候選時段,`move`/`swaps` 必須與實際呼叫 move-lesson/swap-lessons 的 dry_run 結果完全相同。量測(測試資料庫,50 個時段,含 HTTP 往返):30 列約 0.02–0.1 秒(第一次請求含啟動成本)、300 列約 0.23–0.24 秒。**Task 89(連堂)**:候選與 move-lesson/swap-lessons 改用同一個整組規劃(`services/block_adjustment.py`,見決策 26),回應只新增可空欄位:每個時段的 `block_members`(選取的課屬於 2 節以上的連堂、且該格可移動時,整組每一列 `{schedule_id, to_time_slot_id}`)與 `unsupported_swaps`(該格中依連堂規則不能對調的課 `{swap_with_schedule_id, reason}`,沒有時為 null),`swaps[]` 的 `block_members`(涉及連堂時兩組所有會動的列);`unavailable_reason` 新增 `BLOCK_OUT_OF_RANGE`、`BLOCK_TARGET_OCCUPIED`(只會出現在連堂的課),既有的 `NON_TEACHING_SLOT`/`CURRENT_SLOT` 與其優先順序不變。沒有分組的課,新欄位一律為 null(與它對調的對象是連堂時除外:那個對調列在 `unsupported_swaps`)。量測(Task 89 後):30 列約 0.12–0.17 秒、300 列約 0.39–0.43 秒,與改動前同一環境的 0.10–0.11 秒、0.41–0.42 秒相同。 |
| 25 | 選取或拖曳一堂課時,要怎麼在課表上標出候選位置?(Task 84) | (a) 只用顏色標格子,紅色格禁止放下 (b) 標示僅供參考:安全/衝突兩種標籤加文字與原因,任何格子都仍可放下並走既有預覽 | (b) | **判定與預覽對話框完全相同**:每個標示都是 `diffViolations(baseline, 移動或對調後)`(以 `violationIdentityKey()` 比對),有新增問題就是「衝突」、只解決或維持既有問題就是「安全」,句子也用同一個 `getViolationSentence()`(時段為教學節序號),所以紅色格正好就是放下後預覽會出現「這次異動會新增的問題」的格子;非教學時段與目前所在格不加標示,維持原本樣式。放置語意沿用 Task 71:格子空白處用 `move`,放到某堂課上用 `swaps` 中對方 id 相符的檢查,找不到就不提示(`utils/moveCandidates.ts`)。**外觀(Task 85 精簡)**:每格最多一個淡色底加一個小圖示——可放是淺綠底與 ✓,衝突是淺紅底加細斜紋與 ✕(形狀與紋路不同,不只靠顏色),非教學格與目前所在格不加標示;圖示的 `title` 與 `aria-label` 寫出會發生什麼並列出最多 3 條原因(超過顯示「…等 N 項」)。Task 84 原本的左側粗色條、「✓ 可放」「✕ 衝突」文字標籤與每堂課的「可對調」徽章讓格子太擠,改為對調的說明只放在該課的 `title` 與 `aria-label`。飽和度刻意壓低,與琥珀色定位框、天藍色「剛調整」、拖曳經過的框線、非教學格的深灰都分得出來;格子同時有這些標記時改顯示那個標記,圖示保留。課表上方的圖例縮成三個小色塊加「可放」「衝突」「非教學」,細節放在圖例的滑鼠提示。**不阻擋**:紅色格仍可放下,由預覽決定(「仍要移動」),因為中間步驟本來就可能暫時衝突(決策 15)。**載入與快取**:選取或開始拖曳時才呼叫 Task 83 的端點,每個(版本、排課列、編輯版次)只呼叫一次,重複選同一堂課讀快取;儲存移動、對調或換教師後版次加一,舊快取不再使用。課程改變時 AbortController 取消舊請求,結果也依快取鍵存放,舊回應不會套用到新課程;只在請求的回呼中更新狀態,不在 effect 內同步 setState。**不中斷拖曳**:拖曳來源由課表元件在 dragstart 之後的下一個事件循環才告知頁面(沿用 Task 71 的延後做法),請求與標示更新都在那之後;標示只改格子的 class 與在每格最後加上一個標籤元素,課程按鈕的 key 與位置不變、`draggable` 也不受影響,所以被拖曳的元素不會重新掛載。清除時機:放下或結束拖曳、取消選取或按 Esc、預覽或儲存進行中、離開編輯模式、換版本;切換檢視時,若那堂課不在新的課表上就不顯示。**失敗降級**:403、404、409 或網路錯誤時不跳錯誤對話框、不加標示,只在課表下方以次要樣式顯示「目前無法顯示候選位置，仍可直接放下並預覽」,其他功能照常。 |
| 26 | 每週不只一節的課常要綁成連堂(例如自然每週 3 節 =「2 節連堂 + 1 節」,且兩者不同天),要怎麼表示與排課?(Task 87) | (a) 沿用 `consecutive_limit`(單一上限數字) (b) 需求加「連堂樣式」字串(如 2+1),課程記錄所屬組;引擎把一組當成一個單位排 (c) 每節課仍獨立排,再加一條「同組要相鄰」的約束讓搜尋自己湊 | (b) | `consecutive_limit` 只是一個上限,表達不了「哪幾節綁在一起、幾組」;(c) 讓搜尋逐節猜測哪兩節要相鄰,組越大搜尋空間越大、失敗時也說不出是哪一組。**樣式**:`ClassSubjectRequirement.lesson_pattern`,例如 `2+1`、`2+2+1`、`3`;每組 1 到 3 節、總和必須等於 `weekly_periods`(建立時由 schema 檢查,修改時以修改後的兩個值檢查,不一致回 422);一律存成由大到小(`1+2` 存成 `2+1`),同一個樣式只有一種寫法,第 1 組永遠是最長的一組;空值 = 不指定連堂,所有行為與以前完全相同。樣式列入需求編輯保護(被已發布或已封存課表使用時不可修改,沿用 409)。**課程分組**:`Lesson.block_no`/`block_seq`(組別與組內順序,沒有樣式時都是 NULL,資料庫 CHECK 保證兩者同時有或同時沒有),依 `sequence_number` 依序填入各組;展開課程(diff-sync)會一併校正既有課程的分組,修改樣式時也立即重新分組,跨學期複製會連同樣式與分組一起複製。**規則**:同一組的所有節在同一天、`period` 相鄰且都是教學時段(中間隔著午休等非教學時段或缺一節就不算連續)、同一位教師、同一間教室,組內依序;同一需求的不同組必須在不同天。**引擎**:一組是一個排課單位,定義域是(教師、起始時段、教室),起始時段只列出「當天有連續 N 個教學時段」的位置;放置時把一組展開成各節的 `LessonAssignment`,再用既有的 H1–H12 約束逐節檢查,另加即時約束 `LessonBlockConstraint`(同組連續、不同組不同天);寫入時本來就是逐節的排課列。沒有分組的課程就是「只有一節的單位」,候選、排序、回溯與以前完全一樣——`SchedulingResources` 只多兩個預設為空的欄位(`lesson_blocks`、`time_slot_positions`),Task 87 之前既有的 560 個後端測試(其中引擎 107 個)全數未改預期而通過,同一份無樣式資料新舊版的排課結果相同、時間在誤差內。**檢查已儲存的課表(Task 88)**:只排了一部分的組,只判斷已有時段的節:每一節要在它在組內位置所對應的節次,且「整組在那裡會佔用的所有節次」都必須是存在的教學時段——所以只有在「不論其餘節怎麼排都不可能正確」時才回報,單純未排滿不算違規(缺的節由 H7 或 `INCOMPLETE_SCHEDULE_ROW` 回報,與其他規則的分工相同);沒有教師的列不算「另一位教師」。穩定識別:`BLOCK_NOT_CONSECUTIVE:{需求}:{組}`、`BLOCK_SAME_DAY:{需求}:{同一天的各組,由小到大}`,不含時段、星期或課堂,所以同一組在移動前後仍不連續時 key 不變。**與固定時段**:組內任何一節被固定,整組的起始時段就跟著決定(只保留讓該節落在固定時段的起始位置);組內固定時段互相矛盾(不同天、不相鄰、順序不符,或會讓整組跨過午休)或兩組被固定在同一天,都在預檢指出。**取捨**:`consecutive_limit` 欄位與資料保留,但已停用(API 標為 deprecated,沒有任何規則讀它),以免破壞既有資料與用戶端;前端的設定、顯示與整組拖曳見決策 27(Task 90)。**手動調整(Task 89)**:移動、對調一律以「組」為單位——一組是同一個連堂在該版本中已有排課列的所有課;沒有分組的課與只有 1 節的組(如 2+1 的「1」)各自是 1 節的組,行為與以前完全相同。move-lesson、swap-lessons(預覽與執行)與移動候選都呼叫同一個純函式 `services/block_adjustment.py`,先決定「哪幾列移到哪裡」(回應的 `changes` 列出所有實際變動的列,不另加欄位),再用 Task 88 的同一個 `check_assignments()`/`/check` 路徑檢查,整組在同一個交易內全部更新或全部不動。**移動**:被拖曳的是組內第 k 節、放到時段 T,整組從 T 往前 k−1 節開始,同一天依序排下去,教師與教室不變(move-lesson 指定教室時整組套用同一間);整組會佔用的每一節(含尚未排課的節)都必須存在且是教學時段,否則 `BLOCK_OUT_OF_RANGE`;移動後的課若落在本班其他課所在的時段,就不是移動而是對調,`BLOCK_TARGET_OCCUPIED`。**對調**:兩組大小相同時整組互換——第 i 節換到對方第 i 節的時段(兩組都連續時就是起始時段互換),教師與教室各自留在原列;下列情況不支援、回 `BLOCK_SWAP_UNSUPPORTED`:大小不同(2↔1,包括連堂與單節的課)、同一組內的兩節、任一組未排滿(缺排課列或缺時段)、以及「拖到好幾堂單節課上」(移動是 `BLOCK_TARGET_OCCUPIED`,與其中任一堂對調都是大小不同)。理由:大小不同或涉及多堂課時,「誰去哪裡」有多種合理解釋,任選一種都可能悄悄搬動使用者沒想動的課;只支援一對一互換,結果才完全可預期。被拒絕時端點回 409,`detail` 為中文說明、`reason` 為上述代碼,與候選端點的原因相同。**固定時段**不阻擋(與決策 15、19 及 Task 66 一致):組內有固定時段的課照樣整組移動或對調,由檢查回報 `FIXED_TIME_SLOT_MISMATCH`。**換教師**本來就以整個需求為單位(決策 17),同一需求的每一組一起換,不需修改。 |
| 27 | 前端要怎麼設定連堂樣式、顯示連堂,以及讓教務人員整組拖曳?(Task 90) | (a) 樣式用自由輸入的文字框 (b) 依每週節數產生的下拉選單;拖曳時前端自己推算整組落點 (c) 下拉選單;整組落點與能不能放一律以後端 move-candidates 的 `block_members`/原因代碼為準 | (c) | **設定**:排課需求總覽的「連堂樣式」欄改成下拉選單,選項由純函式 `utils/lessonPattern.ts` 依該列的每週節數產生:「不指定連堂」加上每一種「每組 1–3 節、總和等於每週節數」的寫法(由大到小、不重複,組數多的排前面,例如 3 節 = 1+1+1、2+1、3),並排除組數超過一週上課天數的組合(天數取自時段資料,取不到就不過濾);每週 1 節不顯示選單。選項文字直接說明意思,例如「2+1(一組 2 節連堂 + 一節單獨,不同天)」。修改每週節數讓目前樣式不再合法時,立即重設為「不指定連堂」並提示;既有樣式因天數過濾不在選項內時仍保留為「(目前設定)」,打開編輯不會悄悄改掉。自由輸入(a)容易打出後端會拒絕的寫法,且使用者需要先懂規則。`consecutive_limit` 已停用(決策 26),原「連續節數限制」欄直接改成「連堂樣式」欄,表單不再送出它。鎖定與 API 錯誤沿用既有需求編輯保護與中文訊息。**顯示**:同一組連堂的各格在左緣有一條低調的靛色細條,相鄰兩格的細條跨過格線連成一段(兩端內縮圓角,所以上下相鄰的兩個不同組不會看起來連在一起),不增加任何文字;唯讀與編輯模式、三種視角都一樣(`utils/lessonBlocks.ts` 的 `buildBlockLinks()`)。只有 1 節的組(2+1 的「1」)與沒有分組的課沒有細條。**拖曳與候選標示**:點選或拖曳組內任一節,整組各節一起變成「已選取/拖曳中」的樣式;拖到某格時,整組會落在的其他格以綠色虛線框出(來自後端 `block_members`,不是前端推算——規則只寫在後端一處,前端不必知道午休、節次邊界)。後端回 `BLOCK_OUT_OF_RANGE`/`BLOCK_TARGET_OCCUPIED`/`unsupported_swaps` 的目標標成灰色斜紋加 ⊘,提示文字寫原因(例如「整組放不下:會超出當天節次或跨過午休」);在這種目標放下或點選時**不發出任何請求**,直接在課表上方顯示原因——後端一定會回 409,送出只是多一次失敗。候選資料沒有載入時沿用原本的備援(照常送出,409 的中文原因顯示為預覽失敗)。預覽對話框列出後端 `changes` 的每一列並註明「整組 N 節一起移動」或「兩組連堂整組對調」;確認、取消、鍵盤操作沿用 Task 85/86。**比對與嚴重程度**:違規帶 `identity_key` 時以它判斷移動前後是不是同一個問題(移動後仍被拆開的連堂顯示為「仍未解決」,不會變成「解決一項、新增一項」),沒有的舊類型照 Task 71 的欄位規則。候選格的紅色、預覽的「仍要…」都只算新增的 ERROR;新增的 WARNING(`TEACHER_MIN_WORKLOAD`)在預覽中只是一行淡色提示,檢查清單中以「警告」標示分開列出,整份課表是否合法以後端 `is_valid` 為準。**預覽對話框的結構(Task 92A)**:移動、對調與換教師的預覽固定為「標題 → 一行這次會做什麼(連堂註明整組幾節)→ 一行結論(綠色 ✓ 沒有新增問題/紅色 會新增 N 項問題,有解決時加「解決 M 項」)→ 問題清單 → 一行小字備註 → 按鈕」。問題清單每項一行「類別標籤 + 說明」,同一問題多堂合併為「(N 堂)」,依序為新增的問題、新增的警告、仍未解決、已解決,最多顯示 3 項,其餘以可用鍵盤操作的「另外 N 項」展開;每類的建議句只放在該行的 title 與 aria-label。換教師的影響範圍預設收合。理由:使用者實測後認為原本的分組卡片、建議句與整段警語太雜,一般使用者只需要看懂「會改什麼、會不會新增問題、要不要繼續」;結論與每一行由純函式 `utils/previewSummary.ts` 產生並有測試。鍵盤行為(Task 85/86)不變。 |
| 28 | 需求與課程是學期共用、所有版本共享:排課後新增的需求展開出新課程,已排好的版本沒有它們的排課列,檢查回報每週節數不符。要怎麼把這些「未排入的課程」放進版本?(Task 92) | (a) 重新自動排課(版本已有排課列時不允許,且會打掉手動調整) (b) 用 `PATCH`/`POST /schedules` 手動建立排課列(不做整組計算也不附檢查) (c) 專用端點:列出未排入的課程、試算每個時段、放入時沿用移動的整組規則與完整檢查 | (c) | **未排入課程**:`GET .../unscheduled-lessons` 列出版本所屬學期中,在該版本沒有排課列的課程(唯讀,任何版本狀態都可讀),依班級、科目、組別、組內順序排序;每一堂附指定教師、連堂分組與樣式、建議教室與 `eligible_teachers`(有該科任教資格的在職教師,依名稱排序;需求有指定教師時仍回傳,前端預設選指定教師)。**教師的決定順序**:請求的 `teacher_id` → 需求的指定教師 → 都沒有就回 409 `TEACHER_REQUIRED`(候選端點整個回 409,不以「沒有教師」試算,所以候選與放入一致);已停用的教師回 409(同換教師)。資格、可用時段、工作量、衝堂都不阻擋,由檢查回報。**教室預設與自動排課一致**(Task 92B 起,決策 29):請求的 `room_id`;否則需求沒有教室類型(原班上課)時用班級的導師教室,班級沒有導師教室就留空。需求有指定教室類型時不自動挑,由使用者自己帶 `room_id`。清單的「建議教室」:沒有類型時是導師教室(就是放入的預設),有類型時是第一間符合類型的在職教室(只是提示)。注意:H9 只比對已有的教室,教室留空不會被回報(與既有排課列相同),所以前端應以建議教室為預設值。**連堂**:規則寫在 `block_adjustment.py` 的 `plan_place()`,與移動共用時段位置與整組計算。被放的是組內第 k 節時,整組起點 = 目標往前推 k-1 節,同組所有未排入的節一起放入,教師與教室相同;目標不是教學時段回 `NON_TEACHING_SLOT`(單節也是),整組超出當天節次或跨午休回 `BLOCK_OUT_OF_RANGE`。該組已有部分節次排好時,已排的節必須剛好在推算出的整組範圍上(沒有時段的排課列也算不符),否則回 `BLOCK_PARTIAL_MISMATCH`——放入只新增排課列,從不移動已排的課,所以不會產生拆開的連堂。目標時段已有本班其他課一律回 `BLOCK_TARGET_OCCUPIED`(單節也是):對調不適用於還不在課表上的課。**檢查**:候選端點在記憶體中以 `check_assignments()` 試算(與 move-candidates 相同),`place-lesson` 則寫入、flush 後跑完整檢查再提交,`dry_run` 時回滾;兩者都是同一個 `check_assignments()`。預覽時新列會回滾,暫用的 id 沒有意義,所以 `dry_run` 回應中新列的 `changes[].schedule_id` 與違規的 `schedule_id` 為 null,改看 `lesson_id`;其餘欄位與執行後的 `/check` 完全相同(測試逐格比對)。全部成功或全部不動;權限與版本狀態沿用既有(ADMIN、僅 DRAFT、404、409)。**不做「移出」(把排好的課變回未排入)**:移出會讓版本立即出現每週節數不符,實際需要的是移動或對調(既有端點);要重來可先複製草稿(決策 16)。真的需要時再另外討論。 |
| 29 | 原班上課(需求沒有指定教室類型)的課,自動排課一律不排教室,「依教室」檢視沒有資料,示範資料要靠腳本補教室。要怎麼使用班級的導師教室?(Task 92B) | (a) 維持留空 (b) 導師教室當成搜尋變數之一(和其他教室一起當候選) (c) 導師教室固定為這門課唯一的教室候選 | (c) | **規則**:需求沒有指定教室類型、且班級有導師教室(`Class.homeroom_room_id`)時,這門課每一節的教室就是導師教室;班級沒有導師教室時照舊留空,結果與先前完全相同。需求有指定教室類型時照舊從該類型的教室中挑,從不使用導師教室。實作是 service 層把導師教室轉成引擎輸入 `SchedulingResources.default_rooms`(`DefaultRoom`),`candidate_room_ids()` 對原班上課的課只回傳這一間(沒有就是 `None`),引擎不知道「導師教室」這個資料庫概念。**為什麼固定而不是搜尋變數**:原班上課的意思就是「在自己班上課」,讓演算法把它排到別班的教室沒有意義;固定時候選數仍是 1,MRV 順序與搜尋空間都不變(效能實測同規模 264 堂課 0.78 秒 → 0.87 秒,回溯次數相同)。**衝突與連堂、固定時段**:導師教室成為被占用的資源,沿用既有的 H3(同一教室同一時段不能有兩堂課),沒有新增約束——兩班共用一間導師教室時,H3 會讓兩班的原班課錯開。整組連堂、固定時段的課也都用這一間(唯一候選),固定時段與教室的一致性檢查不受影響。**預檢(Task 92B 新增)**:導師教室已停用 → `STATIC_INACTIVE_ENTITY_CONFLICT`(帶 `room_id`);共用導師教室的兩班有課固定在同一時段 → `STATIC_FIXED_SLOT_HOMEROOM_CLASH`;一間導師教室要上的課多於一週的教學時段 → `STATIC_HOMEROOM_OVERBOOKED`;需求的教室類型找不到任何在職教室(類型以完全相同的字串比對,多一個空白也算不同)→ `STATIC_ROOM_TYPE_NOT_FOUND`,訊息寫出班級與科目名稱。三個新類型的訊息直接是中文句子(前端還沒有對應的翻譯)。**與放入一致**:place-lesson 沒帶 `room_id` 時用同一條規則(決策 28)。手動移動、對調的教室照舊不變。 |
| 30 | 後端可以把未排入的課程放進草稿(決策 28),前端要怎麼讓教務人員補排?(Task 93) | (a) 另開一頁列出未排入課程,選時段後送出 (b) 在課表檢視的編輯模式加一個「未排入課程」區,卡片直接拖進課表格子或點選後再點格子,沿用移動的候選標示與預覽 | (b) | **位置與顯示**:只在編輯模式(ADMIN + 草稿)顯示,放在選擇班級下方、課表正上方;沒有任何未排入課程時整區不顯示(不留空白提示)。標題「未排入課程(N)」的 N 是整個版本的未排入節數。依班級分組,每張卡寫「科目 · N 節」;班級視角預設只顯示該班,可切換「顯示全部班級」,教師與教室視角顯示全部。**連堂卡與錨點**:同一組尚未排入的節合併成一張「自然 · 2 節連堂」卡(只計未排入的節;該組已有節次排入時卡片的提示說明要放在它旁邊);拖曳或選取時以該組最前面一節未排入課程的 lesson_id 呼叫後端,整組範圍由後端推算(候選的 `block_members` 畫整組落點)。**教師與教室**:需求有指定教師就用它,卡上不顯示;沒有指定時卡上有一個「選教師…」下拉(選項為 `eligible_teachers`),沒選之前卡片呈禁用外觀,點選或拖曳只提示「請先選擇教師」,不發任何請求。教室預設為 `suggested_room_id`,選取卡片後可在「已選取」列改選;「不指定教室」只在後端預設本來就是空時才提供(需求有指定類型,或班級沒有導師教室),因為 place-lesson 不帶 `room_id` 時,原班上課會自動用導師教室,前端無法要求「空教室」。**拖放與點選**:兩種方式都有(卡片是按鈕,Enter/空白鍵選取、Esc 取消);沿用移動的候選標示(綠/紅/灰不可放,`assessCandidate` 的只算 ERROR 規則)與拖曳安全做法(dragstart 後一個 tick 才更新狀態、提示元素 pointer-events-none)。灰色格子放下不發請求,直接顯示原因;候選載入失敗時照常可以放下並預覽。候選快取鍵包含錨點課程、教師、教室與編輯修訂號。**預覽**:沿用 Task 92A 的結構,「會做什麼」寫「班級 科目:放入 星期一第 2 節(整組 2 節一起放入)」,連堂的各節以 lesson_id 對應(預覽的新列沒有 schedule_id),新舊問題以問題身分(identity_key 與既有規則)比對。**不做移出**:把已排的課變回未排入沒有提供(理由同決策 28)。 |
| 31 | 教室的「類型」與需求的「指定教室類型」都是自由輸入的文字,必須完全相同才配得到;使用者把教室名稱填成「自然教室」、類型填「專科教室」,需求指定「自然教室」時,放入的課沒有教室,檢查也完全沒有提示。要怎麼讓這種情況容易發現、也不容易發生?(Task 94) | (a) 改 H9,沒有教室也算違規 (b) 檢查服務新增一個 WARNING,前端在表單與放入時提示 (c) 把類型改成下拉選單的固定清單 | (b) | **缺教室警告**:檢查服務(`schedule_check.py`)新增 `ROOM_MISSING_FOR_TYPE`,嚴重程度 WARNING:需求有指定教室類型、排課列已有教師與時段、但教室為空時,每堂課一筆(帶 `lesson_id`、`schedule_id`,`identity_key` 為 `ROOM_MISSING_FOR_TYPE:{lesson_id}`,移動前後相同),訊息寫出班級、科目與類型並註明是警告。不改 H9:H9 是 Hard Constraint,定義是「有教室時類型要相符」,自動排課與預檢都依它判斷;把「沒有教室」也算進去會改變 H9 的語意,而且讓所有舊資料突然變得不合法。WARNING 沿用決策 26 之後的規則(Task 88):不影響 `is_valid`,不阻擋自動排課、發布、移動、對調、換教師、放入;因為共用 `check_assignments()`,預覽與候選端點自動帶出。**`unscheduled-lessons` 的 `default_room_id`**:新增 `room_type`、`default_room_id`(place-lesson 沒帶 `room_id` 時實際使用的教室,與放入共用 `default_room_id()` 函式)與 `has_matching_room`(有指定類型時是否有在職且類型完全相同的教室;沒有指定類型時為 null,表示「不需要配對」)。理由:「不指定教室」能不能選取決於後端的預設規則(決策 29),前端原本用需求內容與導師教室自己重算一次,規則一改就會不一致;由後端回傳同一個函式的結果,前端只負責顯示。教室下拉的預設值仍是 `suggested_room_id`(有指定類型時是第一間符合的教室,比後端預設的空教室更好;原班上課時兩者相同)。**表單防呆**:(c) 固定清單需要新的資料表與 migration,而且學校的教室類型本來就會增加,暫不採用。改為:教室表單的「類型」旁加說明並提供現有類型的建議清單(`<datalist>`,仍可輸入新類型);需求表單的「指定教室類型」也提供在職教室類型的建議清單,值不在其中時顯示琥珀色提示(不阻擋儲存,教室可能稍後才建立);需求總覽該欄以 ⚠ 標示;放入時「已選取」列提示找不到教室並連到教室頁。比對一律是完全相同的字串(大小寫、前後空白都算不同),與後端一致。 |
| 32 | 已排好的課,教室只能在排課或放入當下決定;先排課、後建立教室(或教室類型改了)時會出現「指定了教室類型卻沒有教室」的警告,卻沒有辦法修正。要怎麼更改已排課的教室?(Task 95) | (a) 擴充 `move-lesson`:帶 `target_room_id`、時段不變 (b) 新增 `POST .../change-room`,可選範圍,先預覽再儲存 | (b) | **端點**:(a) 對單節與連堂其實可行(移到自己的時段只會改教室),但 `target_room_id` 為 null 的語意是「教室不變」,無法清除教室,也沒有「整門課」的範圍,硬加會改變既有請求的意思,所以另開端點。請求 `schedule_id`、`room_id`(null 表示清除)、`scope`、`dry_run`。**範圍**:`lesson` 是選取的課,若屬於連堂的組,同組在此版本中有排課列的全部節一起改(沿用 `block_adjustment.Layout.group()`,與移動的分組相同,一組連堂始終同一間教室);`requirement` 是該需求在此版本的全部排課列。只改教室,教師與時段不變。**守衛與檢查**:ADMIN、僅 DRAFT(沿用既有 409 訊息)、排課列或教室不存在 404、教室已停用 409「無法指派已停用的教室」(與換教師相同)。教室類型與需求不符、教室衝堂都不阻擋,由檢查回報;H9 的定義不變(決策 31)——要改的是資料,不是規則。流程與換教師、移動相同:驗證 → 更新 → flush → 版本完整檢查(`check_assignments()`)→ 提交或 `dry_run` 回滾,預覽與執行是同一個函式,全部成功或全部不動。**沒有變動**:範圍內每一列都已經是這間教室時回 200、`changes` 為空(只列出真的改變的列),前端顯示「沒有任何變動」、只有「關閉」——與移到原本時段的做法一致,不用另一種錯誤碼表示「不需要做」。**前端**:編輯模式選取一堂已排的課時,「已選取」列多出目前教室、「更改教室」下拉(在職教室,與需求類型相同的以 ★ 排在最前面,另有「不指定教室」)、範圍選擇與「預覽」;預覽沿用 Task 92A 的結構。**調整成功後自動重新檢查(Task 96)**:更改教室、放入、移動、對調、換教師成功後,由同一個函式(`utils/adjustmentRefresh.ts` 的 `planAdjustmentRefresh()`)決定要刷新什麼——重新載入課表、編輯模式下的未排入課程,且畫面上已有檢查結果時自動重新檢查(等同按「重新檢查」,舊結果保留到新結果回來,不清空、不閃爍);「在課表中查看」的琥珀框在新的檢查結果已沒有那個問題時自動消失。 |
| 33 | 首頁原本只寫「登入成功,系統功能建置中」。要放什麼?教師與管理員要不要看到一樣的內容?需要新的彙總 API 嗎?(Task 97) | (a) 新增唯讀的 `GET /dashboard/summary`(僅 ADMIN)一次回傳 (b) 只用現有 API 組合,依角色顯示不同的儀表板 | (b) | **不新增端點**:管理員版需要的資料都已有 API,而且是固定的少數幾個請求(學期、學年度、版本、老師、班級、科目、教室各一次清單,加上最新草稿的 `GET .../check` 與 `GET .../unscheduled-lessons`),沒有逐班或逐版本的請求,為此另寫一支彙總端點只是重複;發布時間沒有專用欄位,用版本的 `updated_at`(已發布版本被鎖定,之後只有狀態變更會更新它;資料庫存的是不帶時區的 UTC,前端以 UTC 解讀)。**管理員版**:學期狀態(目前學期、已發布版本與發布時間、草稿數;沒有已發布版本時明確提示)、最新草稿健康度(錯誤、警告、未排入課程數,與檢查清單相同以「問題身分」去重計數;有問題時連到課表檢視與排課控制台)、資料健康度(啟用中的老師、班級、科目、教室數,並列出缺漏,例如沒有導師班教室的班級,連到基礎資料對應分頁)、快速入口。「目前學期」沒有專用欄位:取最新的、有已發布版本的啟用學期,其次最新的啟用學期,再其次最新的學期——下一學期常在準備中且也是啟用的,不能讓它蓋過正在使用的課表;「最新草稿」則取所有學期中最新建立的草稿並標出所屬學期。**教師版**:只有歡迎訊息、目前學期的已發布版本(沒有時提示)與「前往課表檢視」,不顯示草稿、檢查、資料健康度與任何管理入口;因此 `/` 不再對教師導向課表,導覽列對教師也顯示「首頁」,其他管理頁的導向(Task 43)不變。每張卡片各自載入、各自顯示「載入中…」或可重試的錯誤,一張失敗不影響其他卡片;空狀態(沒有學期、沒有版本、全部為零)都有文字說明。整理資料的規則是純函式 `utils/dashboard.ts`,有單元測試。 |
| 34 | 介面各頁自己挑顏色與按鈕樣式(藍色主要鈕、紅框刪除鈕、黃色發布鈕、文字連結當按鈕),一個畫面常有好幾個同樣醒目的按鈕,停用的按鈕只是變淡、不說原因;說明文字整段放在頁首。要怎麼統一?(Task 98) | (a) 引入 UI 元件庫與 icon 套件 (b) 只換 Tailwind 顏色,其餘照舊 (c) 自建小型設計系統:語意化色票 + 固定的按鈕層級 + 少數共用元件 | (c),分 5 階段(A 設計基礎 → B 列操作與確認框 → C 頁面骨架 → D 各頁 → E 各步驟)。A 階段:**色票**寫在 `index.css` 的 Tailwind 4 `@theme`(唯一來源,`styles/tokens.test.ts` 讀它驗證每組文字/底色對比 ≥ 4.5);**按鈕六種**:Primary(每個畫面最多一個)、Secondary、Success(只用於「發布」這種流程最後一步)、Danger(實心紅,只出現在確認框的確認鈕,列表不放紅色按鈕)、Ghost(無框文字,用於帶內容的設定入口、返回連結)、IconButton(32×32、icon 20px,必附 `aria-label` 與 `title`);所有可互動元件同一個 focus 外框(2px primary、間距 2px),點擊區域至少 32px;**停用一定說原因**(`DisabledReason` 小字 + `title` + `aria-describedby`,文字由 `utils/disabledReason.ts` 決定);**StatusBadge** 五種語氣(淺底深字);**InfoPopover**:標題旁的 (i),點擊/Enter 展開、滑鼠停留預覽、Esc 關閉並把焦點還給按鈕、點外面關閉、最寬 360px;`ConfirmDialog` 改用 `tone`(danger/success/primary)取代 `danger` 布林,取消鈕固定 Secondary 且仍是初始焦點。B 階段:**列操作**——學校資料各分頁(班級、科目、科目需求、教室)與排課紀錄的「刪除」改成常駐的垃圾桶 IconButton(中性灰,滑鼠移上才變紅底紅字,`aria-label` 帶對象,例如「刪除班級「一年甲班」」),操作欄縮窄靠右;排課紀錄一列 [檢視課表][檢視排課設定][垃圾桶],已發布的紀錄垃圾桶停用並說明「已發布的紀錄不可刪除」;**確認框風險分級**——不可逆或影響資料的動作(刪除班級/科目/科目需求/教室/學校/帳號/排課紀錄、發布、停用帳號、放棄未儲存的課表修改)一律先彈窗,可立即復原的設定操作(取消導師班級、取消勾選、清除單項設定、移除共同排課的一列)不彈窗、畫面即時反映;**確認框文字**——(Task 99 修訂)否定選項固定為「取消」(`ConfirmDialog` 的 `cancelLabel` 預設值,`utils/confirmText.ts` 的 `CANCEL_LABEL`),肯定選項為具體動詞(「刪除班級」、「發布課表」、「放棄修改」、「儲存」);只有一顆按鈕的資訊型對話框(沒有變動的預覽「關閉」、固定時段的「完成」)不算否定選項,維持原字。內文照後端實際行為寫後果(例如班級仍被排課紀錄使用時會被擋下),刪除類文字集中在 `utils/confirmText.ts`;帳號管理的刪除也改為垃圾桶,登出與重設密碼保留確認框(使用者決定),列內編輯的「確認/取消」維持原名。C 階段:**頁面骨架**——`PageHeader`(標題 + 學期·紀錄 #N 與狀態徽章等小標籤 + (i) + 右側動作)取代獨佔一行的標題與說明段落;精靈改用單列 `Stepper`(24px 圓形編號、已完成打勾、目前 Primary 實心、未到灰色,< 900px 只顯示目前步驟文字,可點擊規則沿用原本);每張卡片只留一個標題(`CardHeader`,旁邊是 (i));各頁頂部長說明全收進 InfoPopover,只留下影響結果的一行淡色規則(科目需求「修改後會立即儲存」、共同排課「只有每週節數與連堂相同的課能合併」、確認並排課的成功/失敗狀態、課表編輯模式的操作提示);精靈底部的上一步/下一步改為 sticky `ActionBar`(次要靠左、主要靠右)。D 階段:首頁三張整張可點的 Action Card(一行動態說明由 `utils/homeCards.ts` 組合)、健康度卡片的「檢視並發布/前往修正」、排課紀錄的無框備註欄、排課設定頁的標題列與年級可排節次精簡表格、課表頁標題區(次要動作在左、發布在右,已發布顯示徽章)。E 階段:教師設定的頂部工具列與未勾選卡片降低強度、年級列對齊、科目需求欄寬、共同排課的「1 選年級 → 2 選班級 → 3 選科目」與選取樣式(底色 + 打勾)和不彈窗的「取消合併」、排課成功後只留「檢視課表 / 排課紀錄」、各處空狀態附下一步連結。**Task 99 補述**:**首頁健康度以徽章呈現**——「最新未發布課表健康度」卡片標題右側一個 StatusBadge(錯誤與警告皆 0 為綠色「可發布」、只有警告為琥珀「N 個警告」、有錯誤為紅色「N 個錯誤」;紅色徽章用既有的 `danger-soft` 底 + `danger-hover` 字,對比 ≥ 4.5,StatusBadge 因此多一種 `danger` 語氣),錯誤/警告/未排入的數字為 0 時灰色、非 0 才上色,「檢視並發布」(有錯誤時「前往修正」)靠右,判斷集中在 `utils/dashboard.ts` 的 `draftHealthBadge()` / `draftHealthAction()` / `statTone()`;不再出現「✓ …」文字行。**資料齊全時不顯示**——「資料健康度」卡片在老師、班級、科目、教室都有時整張不顯示(數量已在學校資料入口卡),缺資料時才出現一張琥珀提醒卡,逐項附連結;載入失敗仍顯示錯誤與重試。**表格寬度原則**——學校資料的班級、科目、科目需求、教室四個表格寬度跟隨內容、最寬 880px、靠左(`DATA_TABLE_WRAPPER`),資料欄最少 128px(欄與欄之間的空白不超過約 160px),操作欄維持最窄;科目需求的每週節數下拉 120px;時段與課表格這類格狀表格的表頭、節次欄與格內文字一律置中。排課紀錄表格全部靠左,操作欄移到最後。**小尺寸按鈕**——設計系統新增表格列專用的尺寸(`BUTTON_PRIMARY_ROW` / `BUTTON_SECONDARY_ROW`):高 28px、左右 10px、字級 13px、圓角 6px(點擊區域即整顆按鈕,仍 ≥ 28px),列內按鈕之間 8px;只用於表格列操作(帳號管理的重設密碼/編輯/停用與重設密碼的確認/取消、學校資料的編輯/確認/取消、換教師表格的預覽),其他地方的 sm 按鈕(登出、重試、另開新的排課、共同排課清單等)維持原本的 32px,不另寫零碎 class。**發布前檢查未排入課程**——按「發布此課表」時先讀這筆紀錄的未排入課程,還有未排入的課時只跳出「此課表尚需調整後才能發布」警示(說明幾堂課尚未排入、請先手動編輯放入),不進入發布確認框;判斷在 `utils/scheduleVersionFormat.ts` 的 `publishBlockedMessage()`。這是前端的擋法,後端的發布 API 目前未檢查未排入課程。另外精靈的步驟按鈕不再是 sticky 白底橫條,改為卡片下方一列(上一步靠左、主按鈕靠右),教師設定也有「上一步」(Task 100 撤銷:第 1 步的學期在紀錄建立後已鎖定,回去沒有可做的事,教師設定底部只留「儲存並下一步」,見決策 35);課表手動編輯只剩標題列(含「編輯中・未儲存」徽章)與控制列(檢視分頁、選單、(i);檢查標籤在 Task 100 移到標題列下方,見下方 Task 100 補述);同名老師在所有顯示老師姓名處於名字後加帳號,例如「王老師(teacher11)」(`utils/teacherName.ts`,課表格內放在姓名下方第二行;同名判斷包含停用的老師);只對系統管理員與教學組長顯示,一般老師登入時同名老師不加帳號(使用者決定,帳號清單也只有管理者能讀) | AGENTS.md 不讓為了外觀加大型依賴,元件庫會帶來自己的焦點與鍵盤行為,和 Task 86 已調好的 `ConfirmDialog` 互相干擾;icon 只要十個以內,自製 inline SVG(viewBox 24、stroke 1.75、`currentColor`)就夠。色票刻意比常見的「品牌原色」深一階(例如 primary 用 `#00749B` 而非較亮的藍綠、danger 用 `#D32F2F`):白字在按鈕上要達到 4.5 的對比,亮一階的版本只有 3–4,對學校常見的投影與低亮度螢幕不夠;次要文字與中性 icon 用 `#6B7280`,在白底與頁面底色上都 ≥ 4.5。課表格的功能色(候選綠/紅/灰、琥珀警告、「剛調整」、導師標籤)保留原本的 Tailwind 顏色,新色票不覆蓋它們——它們表達的是排課狀態,不是品牌。測試讀 CSS 原始檔而不是把色碼抄進測試,避免同一個色碼在兩處各改各的。風險分級的理由:每個動作都彈窗會讓人養成「看都不看就按確認」的習慣,真正危險的刪除反而失去保護;只在無法復原或影響其他資料時才問,問的時候按鈕直接寫出後果,使用者不必讀內文也知道按下去會發生什麼。教師設定原本紅色的「刪除班級」實際上只是在畫面上取消這位老師的導師指派(按「儲存並下一步」才寫入),不會刪除任何班級,因此改名「取消導師班級」、改為 Ghost、不再彈窗。說明文字收進 (i) 的取捨:每天使用的人不需要每次重讀整段說明,長段落讓真正的內容被推到畫面下方;但「修改後會立即儲存」這類會影響結果的規則若藏起來就容易出錯,所以保留成一行淡色字。底部操作列用 sticky 而非固定在視窗底部:長頁面捲動時按鈕一直可及,短頁面它就停在內容下方,不會蓋住內容或與頁尾分離(Task 99 依使用者回饋取消 sticky 與白底:白色橫條在短步驟上看起來像多出一張卡片,按鈕本身就夠清楚)。否定選項統一為「取消」(Task 99):按鈕一多,「保留不刪除」「先不發布」「繼續編輯」各說各話,使用者反而要讀字才找得到退出鍵;退出固定同一個字、同一個灰色,肯定鈕寫動詞,一眼就分得出兩邊。首頁資料齊全時不顯示健康度卡片:沒有要處理的事就不佔版面,出現時就一定是要處理的提醒。**Task 100 補述**:**檢查結果標籤統一**——課表的查看模式與手動編輯共用一個 `CheckStatusTag` 元件,位置固定在標題列(「課表・編號 N」)正下方、檢視分頁與選單之上;沒有問題為綠色「無衝突」(打勾 icon),有錯誤為紅色「N 個錯誤」、有警告為琥珀「N 個警告」(警示 icon,兩者並排),高 32px、14px 粗體,沿用 badge 色票(對比 ≥ 4.5);點標籤展開/收起問題清單,有錯誤或警告時預設展開,清單與「在課表中查看」照舊。查看模式載入時也自動檢查一次(已發布或其他任何紀錄),檢查中顯示「檢查中…」,失敗顯示訊息與「重試」。檢查 API 只限教學組長(一般老師一律 403),因此一般老師看不到標籤、頁面也不呼叫它(`utils/checkTag.ts` 的 `checkTags()` / `isCheckListOpen()` / `canSeeCheckTags()`),取代 Task 99 控制列裡的小標籤。**定位標記的清除時機**——「在課表中查看」的琥珀框記住它是在哪筆紀錄、是否編輯模式、哪個班級/教師/教室畫面上標的;只要其中一項改變(儲存成功後換成儲存的紀錄並離開編輯、切換紀錄、取消編輯、切換班級/教師/教室或檢視方式)就不再顯示,這些時機也直接清掉狀態;仍在同一畫面時,較新的檢查結果已沒有那個問題也隱藏(`utils/locateMark.ts` 的 `visibleLocateSlot()`)。原本的錯誤是儲存後沒有清掉標記,而 Task 96 的「新結果沒有該問題才隱藏」在沒有檢查結果時一律保留,儲存後的查看頁沒有檢查結果,琥珀框就一直留著。**編輯按鈕的呈現**——表格或清單每一列的「編輯」(學校、科目、教室、帳號管理、共同排課清單)改為灰色鉛筆 IconButton(`EditIconButton`,與垃圾桶同尺寸,滑鼠移上淺灰底、顏色加深,`aria-label`/`title` 帶對象,例如「編輯國語文」「編輯 teacher01」);帳號管理的「重設密碼」「停用」維持小文字按鈕。頁面層級的模式切換保留文字:「手動編輯課表」「修改排課設定」不變,學校資料「時段」的「編輯」改為 Secondary 並在左側加鉛筆 icon(純 icon 不足以說明這顆會切換整張表的編輯模式)。另外排課紀錄的操作欄改為固定寬度的三格 [檢視課表][檢視排課設定][垃圾桶],尚未排課的列第一格留空,每一列的連結與垃圾桶垂直對齊,備註欄吃掉剩餘寬度;學校資料五個分頁放在同一個置中的內容欄(最寬 880px),切換分頁標題不跳動;排課成功面板只留「排課完成:排定 N 堂課(排課紀錄編號 X)」與按鈕。**Task 101 補述**:**表格採固定排版與比例欄寬**——取代 Task 99「跟隨內容、最寬 880px、靠左」的做法(表格縮到約 385px、欄位擠在左邊):學校資料的班級、科目、科目需求、教室表格撐滿置中的 880px 內容欄,`table-layout: fixed` 並以 `<colgroup>` 給每欄比例(班級 22/24/36/18%、科目 55/25/20%、科目需求 45/40/15%、教室 28/34/20/18%,最後一欄是操作、靠右;一般老師沒有操作欄時其餘欄依比例放大),科目需求的每週節數下拉約 140px;時段表同樣撐滿並固定排版,五天等寬、文字置中;工具列與表格同一左邊界。固定欄寬下列內錯誤訊息改在操作欄內靠右換行(`ROW_ERROR_TEXT_FIXED`)。排課紀錄同樣固定排版:編號 6%、學期 19%、狀態 13%、建立時間 16%、備註吃剩餘寬度、操作固定 240px(三格加內距,垃圾桶每列貼齊右側內距)。**特定欄位不換行**——「學期」「狀態」「建立時間」儲存格一律 `whitespace-nowrap`(排課紀錄與帳號管理的狀態)。**窄螢幕改水平捲動**——排課紀錄表格最小寬度 960px,視窗不夠寬時外層 `overflow-x-auto` 水平捲動,不以換行擠壓欄位。登入頁的系統名稱移到卡片外的正上方(30px 粗體、間距 24px),名稱與卡片一起置中、略高於畫面中央 |
| 35 | 開始排課第 1 步(學年度與學期)按「下一步」就建立一筆「尚未排課」的排課紀錄,之後的設定都存在這筆紀錄裡。紀錄建立後還能不能改學期?回到第 1 步要看到什麼?(Task 100) | (a) 尚未排課時允許改學期,並清除已存的設定 (b) 紀錄建立後學期鎖定,要排其他學期就另開新的排課 | (b)。紀錄建立後第 1 步的學年度與學期欄位唯讀,欄位下方一行說明「這筆紀錄的學期已確定,無法修改。要排其他學期,請另開新的排課。」與一顆 Secondary 小按鈕「另開新的排課」(與頁首的同一個處理函式);全新開始(還沒有紀錄)時欄位可編輯、沒有說明。判斷在 `utils/wizard.ts` 的 `isSemesterStepLocked()`。因此教師設定(第 2 步)不再有「上一步」(撤銷 Task 99 第 6 項);改由步驟導覽點回第 1 步(使用者決定:紀錄建立後,除了目前步驟以外的每一步都可點,第 1 步也可以,打開就是唯讀的鎖定畫面,`utils/wizard.ts` 的 `canJumpToStep()`)。第 1 步按「下一步」只回到教師設定,不會新增紀錄 | 排課紀錄是某個學期設定的快照:參與教師、不可排時段、年級可排節次、科目需求都是依那個學期的資料(班級、年級科目需求、時段)建立的,改學期等於讓已存的設定和新學期的資料對不上。(a) 看似方便,但「清除設定」是使用者不一定預期的資料遺失,而且尚未排課與已排課的紀錄會出現兩套規則。若重來,會提供「複製到其他學期」:把一筆紀錄的設定複製成另一個學期的新紀錄,原紀錄不動,和課表的「複製此課表」可選同學年度其他學期的做法一致 |
| 36 | 班級被排課紀錄使用後不能刪除(外鍵擋下,只回「此資料仍被其他資料參照」),學期結束或併班後,舊班級只能一直留在新排課裡。要怎麼讓它退出新的排課又不破壞舊紀錄?(Task 102) | (a) 允許刪除並連帶刪除舊紀錄中的需求與課表 (b) 刪除時把舊紀錄中的班級改成快照文字 (c) 班級新增「停用」,被使用的班級只能停用 | (c)。`classes.is_active`(migration `d4f6a8c0e215`,既有班級預設啟用);`POST /classes/{id}/deactivate`、`/activate`(教學組長)。刪除時先數使用它的排課紀錄(需求、導師、合併課,聚合查詢),大於 0 就回 409 並帶 `code: CLASS_IN_USE` 與 `record_count`,前端改顯示「已被 N 筆排課紀錄使用,無法刪除。可改為停用…」與[取消][停用班級];沒被使用的照常刪除。新的排課只用啟用中的班級:精靈的科目需求同步(`sync_version_requirements`)、教師設定的導師清單、共同排課的班級、首頁資料健康度都排除停用班級;排課前檢查會把仍留在尚未排課紀錄裡的停用班級列為阻擋問題(`INACTIVE_CLASS_IN_RECORD`,回到科目需求即自動移出)。既有紀錄不變:需求、課表照舊,課表頁的班級選單仍列出該紀錄用到的停用班級並標「(已停用)」。學校資料的班級表預設只列啟用中,另有「顯示已停用」 | 排課紀錄是當時設定的快照,刪除班級等於改寫歷史;(b) 要為每張參照班級的表加快照欄位,代價大且課表頁、檢查都要改讀快照。停用不刪任何資料,重新啟用就回到新的排課。限制:學年度升級(一年甲班升為二年甲班)的班級編制沒有處理,目前只能停用舊班、新增新班 |
| 37 | 教師(帳號)、科目、教室早就有停用,但各自的效果與提示不一:停用科目後年級科目需求仍會同步進新紀錄、排課直接失敗;停用教室後下拉選單看不到原本選的教室;停用前也不知道會影響哪些課表。要怎麼一致處理?(Task 102) | (a) 停用時連帶清除所有參照 (b) 停用時把 H12 改為只對新排課生效、舊課表不報錯 (c) 停用前顯示影響範圍、新排課一律排除停用項目、H12 不變 | (c)。**影響範圍**:`GET /{users|subjects|rooms|classes}/{id}/deactivation-impact`(唯讀,教學組長;帳號另開放系統管理員,一般老師一律 403)回傳使用它的課表(已發布/其他,不含編輯中的工作副本)、尚未排課紀錄設定中參照它的筆數、年級科目需求筆數,皆為聚合查詢。四處「停用」共用 `DeactivateConfirmDialog`,內文最多三行(Task 102 附加指令二精簡,`utils/deactivation.ts` 的 `deactivateDialogText()`):固定「停用後,新的排課不能再使用。」;有課表使用它時「已有 N 筆排課紀錄使用,需換成其他項目才能發布。」(N = 已發布與其他紀錄合計,不再拆分已發布/其他/尚未排課的設定;班級不顯示這行,因為班級不屬於 H12);科目且有年級科目需求時「各年級需求 N 筆將隱藏,重新啟用後恢復。」;帳號另加「對應的教師資料會一併停用,且該帳號無法再登入。」。載入中「計算中…」,失敗仍可停用並顯示「無法取得影響範圍」;重新啟用不確認。**科目停用採隱藏而非刪除**:年級科目需求列表預設不含停用科目(`include_inactive=true` 才含),學校資料的科目需求表下方顯示「另有 N 筆已停用科目的需求已隱藏」與「顯示」;精靈同步時略過停用科目並回傳 `skipped_subjects`,科目需求步驟顯示「有 N 個已停用科目的需求未納入本次排課」。**選擇用下拉不列出停用項目**:精靈的指定老師、特殊教室與共同排課教室只列啟用中的,已儲存的值若已停用,選單顯示琥珀色「請重新選擇」與「原指定的「X」已停用」(`components/ChoiceSelect.tsx`、`utils/choiceSelect.ts`);換教師、更改教室、放入未排入課程原本就只列啟用中。課表頁的依教師/依教室選單是唯讀檢視,只列出該紀錄課表用到的停用項目並標「(已停用)」。**排課前檢查**:`GET /schedule-versions/{id}/preflight` 重用 `check_static_feasibility()`(語意不變),以記憶體中組出的課程(已存在的沿用、缺的以負數 id 代替)檢查,不產生課程、不寫入;精靈步驟 6 列出阻擋問題(例如「一年甲班 國語文:指定老師「王老師」已停用」),連結只回到前面的步驟或學校資料,有問題時「自動排課」停用並說明「請先處理上列問題」 | H12 是「課表裡不能有停用的東西」,維持它才能讓已發布課表在換人前被檢查出來;(b) 會讓同一份課表在不同時間檢查出不同結果。(a) 會在使用者不知情時改掉舊紀錄。限制:已封存或舊的紀錄仍會因停用項目在檢查時顯示錯誤(這是 H12 的本意,但看舊紀錄時可能讓人誤會);班級不屬於 H12,停用班級不會讓舊課表出錯;共同排課指定的教室若事後停用,排課前檢查不會列出(後端在儲存合併課時才拒絕停用教室) |
| 38 | 精靈的步驟導覽原本可以點任何已到過的步驟,也能用網址 `?step=` 直接跳到後面,跳過前面步驟的儲存(例如教師設定未存就到排課)。要怎麼限制?(Task 102) | (a) 維持可前後跳,在排課步驟再檢查一次全部設定 (b) 導覽只能往回,前進只靠各步驟的「下一步/儲存並下一步」 (c) 完全不能點導覽 | (b)。目前步驟不可點;之前的步驟可點(打勾);之後的步驟灰色、`aria-disabled`、不可聚焦,滑過顯示「請依序完成前面的步驟」;回到前面後也不能用導覽跳回後面。網址或瀏覽器上下頁要到比「已到達的最遠步驟」更後面的步驟時,改開最遠的那一步;最遠步驟以紀錄編號為 key 存在 sessionStorage(讀不到就只算目前步驟),重新整理也不會跳步(`utils/wizardNav.ts`)。各入口落在哪一步沿用原本規則。教師設定有未儲存的變更時點導覽返回,先問「離開這一步?」[取消][不儲存並返回];其他步驟都是改了就存,不需要。排課成功後整列唯讀 | 每一步都會寫入紀錄的設定,前進時才是「儲存並驗證」的時機;讓導覽可以往前跳等於繞過這些時機。(a) 要把每一步的檢查重複寫在最後一步;(c) 會讓使用者無法回頭修改。「已到達的最遠步驟」沒有從後端推得:共同排課步驟沒有一定會留下的資料,推不出使用者是否到過,所以用 sessionStorage,代價是換一個分頁或瀏覽器時,只認得開啟的那一步 |
| 39 | 學校資料的班級、科目、教室三個清單各自處理啟用狀態:班級有狀態徽章與停用/啟用按鈕,科目、教室卻是「啟用中:是/否」欄,要按鉛筆進編輯列、取消勾選「啟用中」才會停用;科目需求要不要也能各自停用?(Task 102 附加指令二) | (a) 維持各頁原樣 (b) 三個清單統一狀態欄與停用/啟用按鈕,科目需求也加 (c) 統一三個主檔清單,科目需求不設停用 | (c)。班級、科目、教室的表格最後兩欄一律是「狀態」(徽章「啟用中」綠底/「已停用」灰底)與「操作」(灰色次要按鈕「停用」/「啟用」+ 垃圾桶,刪除規則不變);停用走 `DeactivateConfirmDialog`,啟用直接生效。移除鉛筆圖示與所有「啟用中」勾選框(新增預設啟用),啟用狀態只能用操作欄改。可編輯欄位改為點文字進入列內編輯(Enter 儲存、Esc 取消,也保留「確認」「取消」;Enter 以 `code` 辨認,輸入法選字的 Enter 不會送出,`utils/inlineEdit.ts`):科目「名稱」、教室「名稱」與「一次最多幾班同時使用」;班級沒有可編輯欄位。三頁表格上方同位置都有「顯示已停用」(`components/schoolData/ShowInactiveToggle.tsx`),預設不勾;勾選後已停用列淡化顯示。**科目需求不設停用**:它只隨科目停用而隱藏(決策 37),沒有自己的狀態欄或按鈕。時段維持課表格子(只改標籤與可排課),沒有啟用狀態,不列入統一 | 同一種「退出新的排課」在三頁用同一種操作,使用者不必記各頁差異;停用從編輯表單拆出來,才能每次都先看影響範圍。科目需求是科目底下的設定,另開停用會出現「科目啟用但需求停用」的第二種隱藏狀態。時段沒有 `is_active`,加上它要改 H11/H12 語意,使用者決定不做 |
| 40 | 決策 38 的導覽只能往回:先回到第 2 步修改後,要再到第 5 步只能一路按「下一步」。要怎麼讓已走過的步驟都能直接點?(Task 103) | (a) 維持只能往回 (b) 記錄「曾到達的最高步驟」,不超過它的步驟都可點 (c) 全部可點,在排課前再檢查 | (b),取代決策 38 的「回到前面後也不能用導覽跳回後面」。`schedule_versions.wizard_furthest_step`(migration `e7b2c4d6f813`,可為空、`>= 0`):每次到達更高的步驟(「下一步」或進入精靈時)就以 `PATCH /schedule-versions/{id}` 寫回;後端只增不減(較小的值忽略,例如舊分頁送來的)。導覽列中編號不超過它的步驟都可點(`utils/wizardNav.ts` 的 `navItemState()`,包含先返回之後的較後步驟),更後面的維持灰色不可點;經導覽列跳到較後步驟時不重做驗證,最後由步驟 6 的排課前檢查把關;網址指定更後面的步驟時仍退回這個步驟。既有紀錄沒有這個值時,以進入時的步驟為初始值。取代 Task 102 存在 `sessionStorage` 的做法 | 存在紀錄上,重新整理、換瀏覽器或換電腦都一致,也不受瀏覽器儲存空間被清除或停用影響;只增不減由後端保證。代價是一個欄位與一支 migration;寫回失敗時這次瀏覽不受影響,下一次「下一步」會再寫,最差情況是重新整理後可點的步驟變少 |
| 41 | 排課紀錄、帳號管理與檢視排課設定的參與教師一多,表格就很長。要怎麼分頁?(Task 103) | (a) 後端分頁(skip/limit + 總數) (b) 前端分頁,資料照舊一次載入 | (b)。每頁 10 筆,翻頁控制在表格正下方:「上一頁」「第 X / Y 頁」「下一頁」,總筆數不超過 10 筆時不顯示。共用 `utils/pagination.ts`(`pageCount`、`clampPage`、`pageSlice`,有單元測試)、`hooks/usePagination.ts`、`components/Pagination.tsx`。頁碼在每次畫面更新時夾限:刪除後若目前這頁沒有資料,自動退到最後一頁;重設密碼、停用等不改變筆數的操作留在原頁 | 這三個清單本來就一次載入全部(一所學校的紀錄、帳號、教師數量有限),前端切片不必改 API;後端分頁要等資料量真的大到需要時再做 |
| 42 | 同年級各班的連堂設定通常一樣,精靈的科目需求要一班一科逐一設定。要怎麼一次套用?(Task 103) | (a) 前端逐筆呼叫既有的 PATCH (b) 後端依來源班級自行決定要改哪些 (c) 前端算出要改哪些、後端批次端點逐筆驗證並在單一交易內儲存 | (c)。年級下拉旁的次要按鈕「複製此連堂設定至所有同年級班級」:來源是目前選取的班級,把它每一科的連堂樣式(含「不指定連堂」)複製到同年級其他班級的相同科目,不動節數、固定時段、指定老師與特殊教室。**略過規則**(`utils/lessonPatternCopy.ts` 的 `planLessonPatternCopy()`,有單元測試):目標班級沒有該科目、連堂各組節數總和不等於目標的每週節數、需求已鎖定、或該需求已設定共同排課(連堂不能改)——略過、不報錯。同年級只有一個班時按鈕停用並以 title 說明。按下先確認(「複製連堂設定?」/「同年級其他班級的連堂設定會被覆蓋。」/[取消][複製]),完成後顯示「已複製到 N 個班級」,有略過再加「,略過 M 項(節數不符或無此科目)」。後端 `PATCH /class-subject-requirements/lesson-patterns`:每一筆都照單筆 PATCH 的規則檢查(尚未排課、節數總和、共同排課、同校),全部成功才 commit,任何一筆失敗整批回滾 | (a) 不是單一交易,中途失敗會留下一半已改的狀態;(b) 把「要複製到哪些班」的畫面規則放進後端,之後畫面改規則就要改 API。(c) 前端只決定範圍,後端仍是最終驗證者,且一次交易完成 |
| 43 | v3 只有「發布新的一筆時,舊的自動改為未發布」,已發布的課表無法單獨撤下。要怎麼讓教學組長取消發布? | (a) 維持只能用發布另一筆來取代 (b) 新增取消發布,學期可以暫時沒有已發布的課表 | (b)。`POST /schedule-versions/{id}/unpublish`(教學組長):`is_published` 改回 false,紀錄回到原本的狀態(自動排課/手動排課/複製),課表與設定不變,也不會自動發布其他紀錄;未發布的紀錄呼叫它不會有任何變化。課表頁中,已發布紀錄右上角原本的「已發布」標籤改為「取消發布」按鈕(次要按鈕;狀態仍顯示在標題列),先確認(「取消發布這份課表?」,danger)再執行 | 「每學期最多一筆已發布」不變(資料庫的部分唯一索引),只是允許零筆;撤下錯誤發布的課表不必先另外準備一份來取代。一般老師在這段期間看不到這學期的課表 |
| 44 | 登入後的 JWT 固定 60 分鐘到期,之後任何一個請求收到 401 就被導回登入頁——編輯到一半也一樣。要怎麼做到「閒置才登出、工作中不會被踢出」? | (a) 把效期拉長(例如 8 小時) (b) 前端偵測閒置,工作中定期向後端換新的 token;閒置 30 分鐘自動登出 (c) 另做 refresh token 機制 | (b)。後端 `IDLE_TIMEOUT_MINUTES = 30`,token 效期為它再加 5 分鐘(`ACCESS_TOKEN_EXPIRE_MINUTES`,`app/core/security.py`),新增 `POST /api/v1/auth/refresh`:需要仍有效的 token 與啟用中的帳號,依帳號目前的角色發新 token。前端 `hooks/useIdleSession.ts`(掛在共用的 `Layout`)記錄最後一次操作(滑鼠、鍵盤、觸控、捲動、拖曳),每 30 秒依 `utils/session.ts` 的 `sessionAction()` 判斷:閒置滿 30 分鐘就清掉 token 並回到登入頁;最近有操作且距上次換發滿 5 分鐘就換新 token;回到分頁時立即檢查一次。登入頁會說明原因(「閒置超過 30 分鐘,已自動登出」;token 被拒時「登入已逾時」) | (a) 只是把被踢出的時間往後延,閒置的人也一直保持登入;(c) 需要另存 refresh token、撤銷機制與資料表,對目前規模太重。(b) 的 token 仍是短效期的,電腦休眠或分頁關閉後一樣會失效;代價是工作中每 5 分鐘一個續期請求。要改成 15 分鐘時,前後端的 `IDLE_TIMEOUT_MINUTES` 一起改 |
| 45 | 自動排課在「每班時段全滿、部分老師只能排特定幾天、有固定時段與連堂」的學期失敗:「排課嘗試次數已達上限」,放寬上限也一樣,但手排得出符合所有規則的課表。要怎麼改進搜尋?(Task 104) | (a) 只放寬 Backtracking 的上限 (b) 換外部求解器(如 OR-Tools) (c) 自己實作前向檢查 + 動態 MRV + 空位計數 + 隨機重新開始 | (c),`algorithms/forward_checking.py` 的 `schedule_forward_checking()`,做法見 5.1 第 4 點;`run_scheduler()` 改呼叫它,時間上限 90 秒(`SCHEDULER_TIMEOUT_SECONDS`),不另設嘗試次數上限(`max_nodes=None`;2026-11-30 起,原本 100 萬次的上限在困難資料上約 55 秒就先用完,90 秒沒用滿;引擎預設仍是 100 萬次,兩者都不給時直接報錯);Backtracking 保留作為對照。每次排課用新的隨機 seed(`new_scheduler_seed()`),所以同一份設定每次排出不同的課表;seed 與搜尋統計(`node_count`、`restart_count`、`elapsed_seconds`、`seed`)加在 run-scheduler 的成功與失敗回應中,前端在排課完成時顯示花費秒數。失敗類型照舊:一輪沒有被重新開始打斷就走完全部可能才回報「確定無法排出」,其餘為次數或時間上限(不代表無解,前端提示可以再按一次)。迴歸測試用該學期的實際輸入(`tests/scheduling_engine/data/full_school_semester.json`,只有編號):Backtracking 回報 SEARCH_LIMIT_EXCEEDED,新演算法排出通過所有 Hard Constraint 的課表 | (a) 已實測放寬到 20 萬次、2 分鐘仍排不出;(b) 是大型 dependency,也會把專案的核心(排課引擎)交給外部套件。(c) 在該學期 30 個 seed 全部排出,多數在幾秒內;代價是每次結果不同(由使用者決定,要重現時用回傳的 seed),且搜尋仍有上限,極端情況可能要再按一次 |
| 46 | 一個班的一門課(例如國語 6 節)可能被自動排課分給兩位老師,實務上不可能。要在哪裡保證「一門課一位老師」?(第十四輪) | (a) 排完再修正 (b) 新增 Hard Constraint,搜尋時就排除 | (b):H15 `H15_REQUIREMENT_MIXED_TEACHERS`(H14 已被共同排課使用);前向檢查放下一堂課後,立即刪掉同一需求其他節不同老師的候選 | 與其他 Hard Constraint 同一套 Constraint 類別,檢查服務也會在手動編輯造成多位老師時列出;搜尋中提早剪枝,不會讓排課變慢 |
| 47 | 體育排在第 1 節或剛吃完午餐的第 5 節不理想;國小全日的最後一節希望是活動性課程。要硬性還是軟性?科目怎麼認?(第十四輪) | (a) Hard Constraint (b) Soft Constraint,依科目名稱關鍵字判定 | (b):S2(體育避開第 1、4、5 個教學節)與 S3(國小全日最後一節排活動性課程),與 S1 一起在合法課表上爬山,權重相同;S1 也改成名稱包含比對 | 這些是偏好,做成硬性會讓本來排得出來的學期失敗;科目沒有類別欄位,用名稱包含可以涵蓋各校不同寫法,不需改資料模型。「本土語」「國文」是否算非活動性已向使用者確認(本土語算) |
| 48 | 手動移動連堂原本只能和「同樣節數的整組」對調,落點有其他課就拒絕,教學組長常常拖不動。要怎麼放寬?(第十四輪,取代決策 26、27 的手動移動規則) | (a) 維持只能整組對調 (b) 連堂可拖到任何放得下的位置,擋路的本班課換到連堂空出的時段 | (b):`services/block_adjustment.py` 的 `_plan_block_to()`:連堂落點上本班的課(及它所屬的整組)放進連堂空出來的時段,放不下時回 `BLOCK_DISPLACED_UNFIT`;同節數整組照舊兩兩對調;單節拖到連堂上時連堂整組移過來 | 交換只在本班內發生,換走的課仍受所有 Hard Constraint 檢查並在預覽中列出,不會偷偷產生衝突;放入未排課仍不能蓋掉本班其他課(`BLOCK_TARGET_OCCUPIED`) |
| 49 | 手動編輯中,換教師原本只限「複製」的課表,而且教室可以手動改。實際使用時常要直接換人,改教室反而少用、還容易和指定教室不一致。(第十四輪,取代決策 32 的前端部分) | (a) 維持 (b) 所有手動編輯都能換教師,並同步需求的指定教師;移除手動更改教室 | (b):選取一堂課後在工具列換老師(整門課),同時更新這筆紀錄的需求指定教師;前端的更改教室元件移除,後端 `change-room` API 暫時保留 | v3 起需求屬於每筆紀錄(暫存副本),同步需求不會影響其他紀錄,決策 17 的「改到學期共用需求」問題已不存在;保留後端 API 是因為刪除功能需使用者另外確認 |
| 50 | 依教室檢視一格只顯示一堂課,看不出共用教室的班級;教室「一次最多幾班」被超過時沒有提示。(第十四輪) | (a) 只在檢查清單中列出 (b) 檢視中列出同一格所有班級,超過時頁面上方顯示錯誤 | (b):`utils/roomCapacity.ts` 計算每格的班級數(合併節算 1 班) | 問題直接出現在看得出來的地方;H3 的檢查仍是後端權威 |
| 51 | (已由決策 56 取代:身分證字號移除,搜尋只比對 Email 與姓名)帳號管理要能搜尋帳號、姓名、身分證字號,但前端只拿得到 `has_national_id`。要在哪裡搜尋?(第十四輪) | (a) 前端過濾 (b) 後端 `GET /users?search=` | (b):後端以 `icontains`(自動跳脫 `%`、`_`)比對三個欄位;前端只有按放大鏡或 Enter 才查詢,✕、「顯示全部」與空白搜尋都回到全部帳號 | 身分證字號不會為了搜尋而送到前端;教師依姓名筆畫排序用瀏覽器內建的 `zh-Hant-TW` 排序,不需新增套件 |
| 52 | 系統沒有公開頁面,未登入者打開網站只看到登入表單。要放什麼、後台首頁搬到哪?(Task 104) | (a) 維持 (b) `/` 改為公開首頁,後台首頁移到 `/home` | (b):`pages/Landing.tsx`;已登入者進 `/` 依角色導向(`homePathFor()`);登入頁改左右分割,品牌區為純 CSS/SVG 裝飾,文字對比以 vitest 檢查(含半透明文字,`utils/contrast.ts` 的 `blendOver()`) | 不需新增套件或字體;漸層改用比主色深一階的 `--color-brand-start/end`,因為 85% 白的副標放在原主色上只有 3.88 的對比 |
| 53 | 系統管理員要能只看某一種角色的帳號。要後端還是前端篩選?(第十五輪) | (a) 後端參數 (b) 前端對已載入清單篩選 | (b):`utils/accountList.ts` 的 `filterByRole()`,可與後端搜尋並用;「顯示全部」同時清除搜尋與角色 | 角色在清單資料中本來就有,不需要新的 API;帳號數量小,前端篩選即可 |
| 54 | v3 起需求在排課後鎖定,「未排入課程」面板(Task 93)沒有正常的觸發方式;決策 49 拿掉手動更改教室後,教學組長又需要逐堂改教室。(第十六輪,部分取代決策 49) | (a) 移除面板 (b) 加「移出課表」,並把更換教室加回 | (b):課表上方的「移出課表」框(拖曳或選取後點選)→ `unschedule-lesson`(只限暫存副本,連堂整組刪除排課列,共同排課的課拒絕 `UNSCHEDULE_COMBINED`);選取列拆成兩列,第二列放更換教師與更換教室(沿用 `change-room` API 與當時的元件) | 移出與放入是一組對稱的操作,教學組長可以先把課拿出來、再放到別的位置;沿用既有的預覽流程與檢查,沒有新的規則。共同排課的課放回時無法帶著其他班,所以不允許移出 |
| 55 | 有導師的老師常被分去教別班沒指定教師的課,導師在自己班的時間被壓縮;但硬性禁止可能讓本來排得出來的學期排不出來。(第十七輪,2026-11-12) | (a) 不處理 (b) 硬性禁止 (c) 先當硬性條件,排不出來才放寬並最少化跨班節數 | (c) | **規則**:跨班節數 = 一堂已排的課,老師是**別班**的導師,且需求沒有指定教師(H6 指定的老師是學校的決定,不算);合併節由成員指定老師時也不算。**搜尋**:先以預算 0 搜尋;失敗才放寬——偏好沒有跨班節數的候選,找到後以 `reduce_cross_homeroom()` 在相同時段把需求換給其他老師,再以「比目前最好少一節」為上限重跑,直到失敗或時間到,取跨班節數最少的完整合法課表。**邊界**:規則在引擎內(`algorithms/homeroom.py`),service 只把 `SemesterTeacher.homeroom_class_id` 轉成 `SchedulingResources.homeroom_teachers`;Hard Constraint 定義不變,結果仍經 H1–H15 整份驗證。手動調整不檢查這條規則。 |
| 56 | 帳號改版(第十八輪,2026-11-17):帳號由管理者手打帳號密碼、同名老師要填身分證字號、教學組長不能被排課、老師換學校只能由系統管理員改。要怎麼調整? | (a) 維持 (b) 帳號改為 Email、系統產生密碼並寄信;移除身分證字號;教學組長也有教師資料;教學組長以「離校」把老師交給系統管理員分配 | (b),使用者逐項決定:**建立**:系統管理員只建教學組長(學校+Email),教學組長只建一般老師(Email+姓名),`POST /api/v1/users/`;`/auth/register` 只剩空系統建立第一位系統管理員。**寄信**:`smtplib`(不新增套件),未設定 SMTP 時寫 log,寄信失敗帳號仍建立並回傳一次密碼。**管理**:系統管理員看不到系統管理員帳號,保留停用/啟用、重設密碼、改學校;教學組長只有重設密碼與離校;沒有編輯與刪除帳號。**離校**:`POST /users/{id}/leave-school`,帳號 `school_id = NULL`(`users` CHECK 改為只有一般老師可無學校),舊校教師資料 `has_left` 保留;系統管理員分配新學校時新建教師資料,回原校則恢復。**個人資料**:`/api/v1/me`,名字可改、Email 唯讀。 | 舊課表與排課紀錄參照教師 id,讓教師資料跟著帳號搬家會讓舊學校的課表指向別校老師,所以每校各一筆、以 `has_left` 區分;Hard Constraint 定義不變(離校教師與停用教師一樣不能加入新的排課設定) |
| 57 | 專任老師一天排太多節、各天不平均;非導師的老師空堂多;鐘點教師希望少來幾天。(2026-11-29) | (a) 不處理 (b) 硬性限制 (c) 軟性限制,與 S1–S3 同權重 | (c),使用者逐項決定:**S4** 非導師(含鐘點)沒有空堂;**S5** 非鐘點(含導師)每天 ≤ 5 節、有課的日子最多與最少相差 ≤ 2;**S6** 鐘點教師到校天數越少越好、不受每日 5 節限制。鐘點教師是每筆排課紀錄的教師設定(`semester_teachers.is_hourly`,migration `a1b3c5d7e902`),精靈教師設定勾選後名稱旁顯示「鐘點」tag。排課結果回傳 `teacher_gap_periods`、`over_daily_limit_periods`、`uneven_day_periods`、`extra_hourly_days` | 做成硬性會讓本來排得出來的學期失敗(例如老師的不可排時段只剩一天);以老師為單位計分需要在每一步重算受影響老師的整週,仍在既有爬山法內完成,不需新的搜尋。天數不足時以 0 節補齊,是為了讓爬山法從「全在同一天」能一步步變好 |
| 58 | 41 班的大型國小基準測試(2026-11-30,`scripts/benchmark_scheduler.py`):軟性限制最佳化 15 秒幾乎都用滿,但給 180 秒分數也不再提高——爬山法停在局部最佳。 | (a) 只加快爬山法 (b) 爬山法後加模擬退火 (c) 換用外部求解器 | (b),並同時加快:合法性只檢查附近的課、老師扣分快取、連堂規則不再每次重建區塊大小表。退火依排課 seed,可重現 | 只加快不會讓分數變高;外部求解器要新增大型套件。紀錄 id=12 同一份課表:爬山法 367 分 → 加退火 431 分,老師日扣分 34 → 11,仍在 15 秒內。2026-12-01:有連堂的紀錄約一半在 15 秒內走不完退火步數,自動排課的最佳化時間放寬到 30 秒(`SOFT_OPTIMIZATION_TIMEOUT_SECONDS`),按下排課後最長等待從 105 秒變 120 秒,前端提示同步改為「最多 120 秒」 |
| 59 | 大型學校(41 班)每一科都要在精靈一班一班選指定老師,太花時間。(2026-11-30) | (a) 以班級為主的表格編輯 (b) 以教師為主的批次對話框:一位老師、一個科目、多個班級 | (b)。科目需求步驟的「批次指定老師」對話框(`components/wizard/BatchAssignTeacherDialog.tsx`):選老師、科目,依年級全選或逐班勾選,先預覽哪些班會被覆蓋(原本是別的老師)、哪些略過(該班沒有這科、需求已鎖定、已是這位老師)。要改哪些由前端算出(`utils/requiredTeacherAssign.ts` 的 `planTeacherAssignment()`,有單元測試),後端 `PATCH /class-subject-requirements/required-teachers` 每一筆照單筆 PATCH 的規則再檢查(同校、尚未排課、參與教師),全部成功才 commit | 與決策 42 相同的分工:前端決定範圍,後端是最終驗證者並在單一交易完成;實務上配課表本來就是「某老師教某幾班的某一科」 |
| 60 | 學校的配課通常已經整理在 Excel 裡,在畫面上逐筆指定仍然慢。要不要、怎麼匯入?(2026-11-30) | (a) 不做 (b) 匯入 `.xlsx` 的任課分配,只指定老師 (c) 連教師帳號、班級一起匯入 | (b),使用者決定第一版只做任課分配、格式 `.xlsx`、後端新增 `openpyxl`(使用者同意)。三欄「教師/科目/班級」,一列一位老師一科;班級可寫完整班名或代碼(`301` = 三年級第 1 個班名,`301-309` 範圍,逗號或頓號分隔)。解析是純函式(`services/assignment_import/parsing.py`,上限 1 MB、2000 列,`.xls` 提示另存);`POST /schedule-versions/{id}/assignment-import/preview` 只比對、不寫入,逐列回報錯誤與覆蓋;`GET /schedule-versions/{id}/assignment-import/template` 下載範本。沒有錯誤時,前端把預覽的 `items` 送到決策 59 的批次端點 | (c) 牽涉帳號建立與寄信,範圍太大;預覽與寫入分開,寫入沿用已有驗證的批次端點,不另做一套儲存規則。國教署人力網匯出的 `.xls` 是「排好的課表」格式(一列一節課,含時段),不適合當匯入格式;匯出到人力網暫不做 |
| 61 | 指定老師可以選到沒有參與這筆紀錄的老師,自動排課才在 H5 失敗;教師設定移除老師後,舊的指定也留著。(2026-11-30) | (a) 只在排課前檢查報錯 (b) 指定時就擋下;移除參與教師時自動改為不指定並提醒 (c) 移除時要求使用者先逐筆改掉 | (b)。新增、單筆與批次修改需求時,指定老師不是這筆紀錄的 `SemesterTeacher` 就回 422(`TeacherNotParticipatingError`);改為不指定、或只改其他欄位不受影響。教師設定儲存(`replace_semester_teachers`)時,被移除老師的指定在同一交易改為不指定;精靈儲存前以確認框列出受影響的班級與科目(`utils/withdrawnTeachers.ts`) | 越早擋下越容易理解;(c) 對大型學校要逐筆處理太多,而使用者確認過的自動清除不會留下不一致的設定 |

**決策 18 的狀態轉換表**(歷史紀錄:v3 起狀態改為尚未排課/自動排課/手動排課/複製,發布改用 `is_published` 標記,見第 0.3 節;下表是 Task 65 當時 `PATCH /schedule-versions/{id}` 的 `status`):

| 目前狀態 \ 目標狀態 | DRAFT | PUBLISHED | ARCHIVED |
|---|---|---|---|
| DRAFT | no-op | 允許;同學期原本的 PUBLISHED 變 ARCHIVED | 409 |
| PUBLISHED | 409 | no-op | 允許(取消發布,Task 65);只改這個版本,該學期之後沒有 PUBLISHED |
| ARCHIVED | 409 | 允許;同學期原本的 PUBLISHED 變 ARCHIVED | no-op |

PUBLISHED 與 ARCHIVED 版本的其他欄位(`semester_id`、`version_number`)一律不可修改,分別回 409「已發布版本不可修改，請建立新草稿版本」與「已封存的課表無法修改，請先複製成新草稿」。


---

## 8. 除錯歷程

決策紀錄(第 7 節)講的是「當初怎麼選」,這一節講的是「選完之後,實際用真實資料跑起來時發現了什麼」——每個案例都是先有一個具體、可重現的錯誤現象,再一路往回追到根因。格式大致為**問題 → 發現過程 → 根因 → 修法**。

### 案例一:靜態檢查機制互斥導致漏報(Task 38)

**問題**:排課控制台實際操作時,一次排課同時觸發「教師工作量超標」與「完全沒有合格教師」兩種完全不同的失敗原因,畫面卻只顯示工作量超標那一則,另一種問題完全沒出現。

**發現過程**:先繞過前端,直接呼叫 `POST /api/v1/schedule-versions/{id}/run-scheduler`,用真實資料重現同一個情境(一組需求把某教師的 `required_teacher_id` 指定到超過其 `max_weekly_periods`,另一組需求的科目完全沒有任何教師具備資格)。確認後端回應本身 `lesson_failures` 就是空陣列——不是前端漏渲染,是後端真的沒有把第二種問題算出來。

**根因**:`run_scheduler()` 一旦 `check_static_feasibility()`(當時只做工作量/可用時段/停用狀態三種檢查)找到任何問題就立刻 `return`,`schedule_backtracking()` 完全不會被呼叫到。而「這個 `Lesson` 有沒有任何候選教師」這個判斷,原本只存在 `schedule_backtracking()` 自己的 pre-flight 步驟裡。兩層各自獨立、各自正確的檢查機制,因為這個 early-return 而彼此互斥——靜態層先攔下,搜尋層(連同它自己的 pre-flight)就整個被跳過,不是「只回報第一個」,是「第二層根本沒機會執行」。

**修法**:不是移除 early-return(對一個已經能用加總確定會失敗的案例,仍跑一次搜尋只是浪費),而是把「零合格教師」升級成 `check_static_feasibility()` 的**第四種**靜態檢查,讓它跟另外三種一起被收集、一起回報。`schedule_backtracking()` 自己的 pre-flight 邏輯完全沒有被動過(直接呼叫它的既有呼叫端/測試行為不變),只是透過 `run_scheduler()` 這條路徑時,靜態層會先一步把四種問題一起抓出來。新增 4 個回歸測試,其中一個直接重現「工作量超標 + 零合格教師同時發生」的情境,斷言兩種問題會同時出現在同一份回應裡。

### 案例二:`generate-lessons` 的 `created_count` 語意誤用(Task 32.8)

**問題**:排課控制台顯示「共 0 堂課待排」,使用者卻緊接著按下「開始自動排課」,結果成功排定了一大批課——畫面上出現兩個互相矛盾的數字。

**發現過程/根因**:`generate-lessons` 本身是 diff-sync 設計,刻意做成 idempotent——對一個已經同步過的版本再呼叫一次,「這次新增的筆數」正確地是 0,這是設計上有意的行為,不是 bug。但排課控制台把這個「本次新增筆數」(`created_count`)直接當成「目前總共有幾堂課待排」顯示,兩者在語意上是完全不同的問題(「這次做了什麼」vs.「現在情況如何」),混用在絕大多數情況下(第一次呼叫)剛好數字相同、看不出差異,只有在「已經同步過、再呼叫一次」這個路徑上才會顯現出矛盾。

**修法**:後端 `GenerateLessonsResult` 新增 `total_lesson_count` 欄位,明確回傳「這次呼叫結束後,該學期實際的 `Lesson` 總數」(等於所有需求 `weekly_periods` 加總——這個等式能成立,前提正是「沒有任何需求被過度佈建」,而這正是程式能執行到這一步就已經保證成立的條件)。前端排課控制台改讀這個明確欄位,不再從 `created_count` 反推「目前有多少」。這個案例也是本文件「Explainable」原則的一個小型翻版:不是讓呼叫端自己從一個為了別的目的設計的數字去猜語意,而是把呼叫端真正想問的問題,直接做成一個獨立、明確的欄位。

### 案例三:完整時段框架顯示的迭代(Task 35 → Task 35.5)

**問題**:課表檢視頁面最初的設計,是每個節次(period)挑一個「代表性」`TimeSlot` 來決定整**列**要顯示的名稱、以及是不是非教學時段。

**發現過程**:具體做法是取每個 period 底下「`weekday` 最小」的那筆 `TimeSlot` 代表整列——例如週一第 0 節是「早自習」,這個名稱就被用來代表所有星期的第 0 節。但 `TimeSlot` 資料模型本身是逐 `(weekday, period)` 各自一筆記錄,週三第 0 節完全可能是另一個名稱(例如「導師時間」),這種「取最小 weekday 代表整列」的做法會把週三第 0 節的真實名稱靜默地蓋掉,整列只顯示「早自習」。這違反了一個更根本的邏輯:是不是教學節次、叫什麼名字,本來就該是**每一格獨立**判斷的屬性,不是一個可以被「代表」的列層級屬性。

**根因**:問題不在資料模型(`TimeSlot` 本來就是逐格記錄),而在前端顯示邏輯把它「壓平」成列層級的屬性,用一個不具代表性的樣本去代表五天。

**修法**:拿掉列層級的標籤/教學狀態這個中間表示,`periods` 只留下單純排序過的節次數字清單;改用 `(weekday, period)` 複合 key 查表(`timeSlotByWeekdayAndPeriod`),每個儲存格各自查自己的 `TimeSlot`、各自決定要不要顯示非教學標籤、顯示什麼名字。列標題反過來簡化成單純的「第 N 節」,不再嘗試讀取任何名稱——因為同一節次在不同星期本來就可能有不同名字,列標題本來就不該有單一答案。

### 案例四:登入錯誤訊息閃現即消失(Task 29.5)

**問題**:輸入錯誤密碼登入時,畫面上的錯誤訊息會先短暫顯示,幾乎立刻又消失,使用者來不及看清楚寫了什麼。

**發現過程**:追蹤 `apiClient`(axios 實例)的 response interceptor,發現它對「任何」401 回應都會清掉 token、並用 `window.location.href` 強制導回登入頁。登入請求本身也是透過同一個 `apiClient` 送出的,密碼錯誤回傳的 401 因此也被同一段邏輯攔截。

**根因**:這個 interceptor 原本是為了處理「已登入但 token 過期」的情境設計——在任一個受保護頁面收到 401,代表 session 失效,理當導回登入頁。但它沒有區分「這個 401 是不是來自登入端點本身」,於是 `Login.tsx` 才剛把錯誤訊息的 state 設好,interceptor 就用整頁重新載入的方式把它清掉了。

**修法**:interceptor 判斷這次 401 回應的請求網址是否為登入端點(`/api/v1/auth/login`),是的話視為登入頁自己該處理的一般失敗結果放行,不觸發「session 過期」的清除與強制導頁。

### 案例五:老師刪不掉——附屬資料擋住外鍵(Task 48 → Task 49、50)

**問題**:在基礎資料瀏覽頁刪除一位老師,只要這位老師曾經被設定過任教資格或不可用時段,刪除就會失敗,畫面顯示「此資料仍被其他資料參照,無法刪除」——即使這位老師根本沒有被任何排課需求指定,也從沒被排進任何課表。

**發現過程**:後端回的是 409,對應 `DependentRecordsExistError`,代表 commit 時撞到外鍵限制。逐一檢查指向 `teachers.id` 的外鍵:`teacher_subjects`、`teacher_availabilities`、`class_subject_requirements.required_teacher_id`、`schedules.teacher_id`,前兩者都沒有 `ON DELETE CASCADE`。

**根因**:刪除邏輯把所有參照都當成「還有別的資料依賴它」,但這四種參照的性質不同。任教資格與不可用時段是老師**自己的附屬資料**,老師不在了,這些紀錄本身就沒有意義;排課需求的指定教師與已排定的課表,才是真正「還有東西需要這位老師」的依賴。把兩類一視同仁,結果是幾乎所有實際用過的老師都刪不掉。

**修法**:`delete_teacher()` 在刪除老師前,先在同一個交易裡刪掉該老師的 `TeacherSubject` 與 `TeacherAvailability`;排課需求與 `Schedule` 的參照維持原樣,仍會讓 commit 失敗並回 409,而且因為整個交易 rollback,附屬資料也不會被誤刪。同樣的判斷隨後套用到另外三處:刪除科目時一併清掉指向它的 `TeacherSubject`,但仍被排課需求使用的科目照樣擋下(Task 49);刪除時段時一併清掉指向它的 `TeacherAvailability`(但被 `Lesson` 固定時段、被 `Schedule` 排入的仍擋下,Task 50);刪除草稿版本時一併清掉其 `Schedule`(已發布版本仍不可刪,Task 50)。四處都加了回歸測試,涵蓋「有附屬資料可刪除成功」與「被真實依賴擋下時附屬資料仍保留」兩種情況(`tests/test_teacher.py` 3 個、`tests/test_subject.py` 2 個、`tests/test_time_slot.py` 3 個、`tests/test_schedule_version.py` 2 個)。決策本身見第 7 節決策 12。

### 案例六:錯誤訊息混雜英文,排課控制台沒接上翻譯層(Task 53)

**問題**:操作過程中,部分錯誤訊息是中英混雜的句子(中文句子裡夾著 `Schedule`、`Lesson`、`weekly_periods` 這類程式名稱),部分則是整句英文直接顯示在畫面上。

**發現過程**:前端已經有一份共用的翻譯表(`constants/errorMessages.ts` 的 `KNOWN_ERROR_MESSAGES`),CRUD 畫面透過 `extractApiErrorMessage()` 統一經過它。追查後發現兩個獨立的缺口:一是排課控制台的錯誤處理沒有走這條共用路徑;二是即使走了,後端 `main.py` 全域例外處理器本身送出的訊息就夾帶英文欄位名,翻譯表也還缺 `Lesson`/`Schedule`/`ScheduleVersion` 三種 404 訊息。

**根因**:翻譯層是逐畫面接上的,沒有一處保證「所有顯示給使用者的後端錯誤都經過它」;另外,後端訊息有一部分是為開發者寫的,沒有被當成會直接呈現給使用者的文字來檢查。

**修法**:排課控制台的錯誤(建立版本、展開課程清單、排課非 422 的失敗、發布、固定時段)全部改用 `extractApiErrorMessage()`;run-scheduler 的結構化 422 仍維持原本專用的失敗診斷處理。翻譯表補上缺少的三種 404 訊息。後端 `main.py` 那兩則中英混雜的訊息直接改成純中文,不再靠前端翻譯補救——後端已經能送出正確中文的訊息,就不該在前端再對照一次。這種「依英文原文字串比對」的做法本身的脆弱性,列入第 10 節。

### 案例七:埠號被舊服務佔用

**問題**:開發環境下出現兩種與埠號有關的連線問題。PostgreSQL 方面,本機若已有原生 PostgreSQL 服務佔用 `5432`,Docker 容器無法以同一個 host port 對外;前端方面,若前一次啟動的 Vite 開發伺服器沒有關閉,新的 `npm run dev` 會自動改用 `5174`,畫面能開,但所有 API 呼叫都失敗。

**根因**:前端的問題在於後端 CORS 設定只允許 `http://localhost:5173` 這個來源(`backend/app/main.py`),Vite 在預設埠被佔用時會自動換埠,而不是報錯停止,於是從 `5174` 發出的請求全部被瀏覽器的 CORS 檢查擋下——錯誤出現在瀏覽器主控台,不是後端,所以乍看像是後端沒啟動。

**修法**:PostgreSQL 由 `docker-compose.yml` 對外映射到 `5433`(`"5433:5432"`),`.env` 的 `DATABASE_URL`/`TEST_DATABASE_URL` 一律連 `5433`,避免與本機既有的 PostgreSQL 衝突。前端則沒有改程式,而是把「前端固定使用 `5173`,若被改到 `5174` 請先關閉舊的前端程式」寫進 README 疑難排解。


### 案例八:手動調整拖曳後放開沒有反應(Task 103)

**問題**:編輯模式拖曳課程時,目標格顯示綠色「移到這裡」,放開後課程沒有移動,也沒有任何提示(回報畫面為「依教師」視角)。

**重現**:以 Chrome DevTools Protocol 的拖放事件,以及在有畫面的 Chrome 上用 Windows `SendInput` 做真正的滑鼠拖曳,逐一測試依班級/依教師/依教室 × 一般課/連堂/對調,並在頁面上記錄 `dragstart`/`dragover`/`drop`/`dragend` 的順序、`defaultPrevented` 與當下游標下的元素。`dragover` 都有 `preventDefault`、`drop` 都在 `dragend` 之前觸發、綠框與提示是 `pointer-events-none` 不會攔截事件、移動 API 與預覽都正常;一般的「拖到綠色提示上放開」在各視角都能重現成功。**回報的確切情境沒有完全重現**,但找到兩個會造成「拖了沒反應」的真實缺陷:

**根因一:操作途中版面位移**。(1) 開始拖曳時,每個有課的格子底下會多出一條虛線條(`DROP_STRIP`),整張課表的列變高,游標下的格子換了;(2) 游標停在有課的格子時,「移到這裡」以佔空間的方式撐高該格;(3) 存檔後的成功訊息、「無法放在這裡」、「正在預覽…」都放在課表上方,4–5 秒後消失時課表整體上移約 36px。實測:存檔後約 4 秒按下一堂課,按下的瞬間課表上移,按到的是格子空白處,瀏覽器改成「選取文字」(`selectstart`)而不是拖曳;拖曳中版面位移時,放開點落在午休等不可放的格子上,`drop` 根本不會觸發。因為提示訊息在課表上方,頁面往下捲時也看不到。

**根因二(主因,使用者環境確認):放下時用另一個來源找課程,找不到就默默不處理**。格子上的綠色「移到這裡」是依頁面自己記住的拖曳中課程(`dragging`)畫的,但 `drop` 只讀瀏覽器的拖曳資料(`dataTransfer` 的 `text/plain`)來找是哪一堂課;在使用者的 Chrome 中放下時讀到的資料對不上任何一堂課(全新設定檔的自動化與真實滑鼠測試都讀得到,所以一直重現不出來),第一次修正加上原因提示後,使用者回報每一格都出現「沒有認出拖曳的課程」,才確認是這一條。另外,`TimetableGrid` 的 `drop` 處理在 `edit.disabled`(上一個預覽或儲存仍在處理)時直接 return;拖曳資料讀不到課程時會走到「放入未排入課程」的分支,而這時沒有選中的卡片,也是什麼都不做。這兩條路徑下格子仍顯示綠色提示,但放開後沒有任何回應。

**修法**:(1) 編輯模式下,有課的格子一律保留虛線條的高度(沒有虛線條時是同樣高度的空白 `DROP_STRIP_SPACE`),開始拖曳不再改變列高;「移到這裡」/不可放的原因改為疊在格子底部(`absolute`),不佔空間;(2) 成功、無法放置、預覽中這類短暫提示改為固定在視窗下方(`TOAST_REGION`),出現與消失都不推動課表,捲到哪裡都看得到;錯誤訊息與選取列維持原位;(3) 放下時以拖曳開始時記住的課程為準(`utils/lessonDrop.ts` 的 `pickDraggedLesson()`,拖曳資料只當備援,有回歸測試),與綠色提示用同一個來源;放入卡片的分支只在真的有卡片被拖曳時才走。依使用者要求,放下後不顯示任何原因提示(包括連堂被擋下時原本的「無法放在這裡:…」),不能放的格子在拖曳中仍以格子上的標示說明;點選流程的提示不變。修正後讓頁面的 `getData` 一律回傳空字串模擬使用者的環境,一般課、對調、連堂都能開啟預覽(只有連堂規則本來就不允許的位置不動作);也以同一套真實滑鼠流程重測:存檔後立即拖曳、各視角的一般課/連堂/對調都會開啟預覽或顯示原因,沒有再出現沒反應的情況。
---

## 9. 測試策略

測試分成三個完全獨立的層級,理由直接對應第 2 節提到的架構分離:

- **`tests/scheduling_engine/`(257 個測試)**:純 Python 邏輯測試,輸入輸出都是手寫的 dataclass,不碰資料庫、不啟動 FastAPI。
- **`tests/`(1023 個測試)**:透過 `TestClient` 打真實的 FastAPI + PostgreSQL(獨立的測試資料庫,`TEST_DATABASE_URL`),涵蓋 API、資料庫互動、認證與權限、依學校隔離。
- **`frontend/src/**/*.test.ts`(583 個測試)**:Vitest,只測純函式(不使用 jsdom 或 Testing Library)。

兩層後端測試分開,是因為它們回答的問題完全不同:引擎層測試不應該因為資料庫連線設定錯誤而失敗,API 層測試也不需要重新驗證約束邏輯本身對不對(那是引擎層的責任)。前端把規則抽成純函式(`utils/*.ts`),畫面元件只負責呈現,所以規則可以在不啟動瀏覽器的情況下測試。

**持續整合(Task 58)**:每次 push 到 `main` 與每個 pull request,都會由 GitHub Actions(`.github/workflows/ci.yml`)執行後端測試、遷移驗證,以及前端的 lint、test、build。

**目前總計 1863 個測試**(2026-12-01 以 `pytest --collect-only` 與 `npx vitest run` 計數):後端 1280 個、前端 583 個。2026-12-01 執行:引擎 257 個全數通過(約 10 秒)、前端 583 個全數通過;API 1023 個該次未重新執行(2026-11-30 加入移除參與教師的處理後完整執行,當時 1272 個全數通過)。

| 類別 | 測試數 |
|---|---|
| **Scheduling Engine(純邏輯)** | **257** |
| ├─ Constraint 單元測試(H1–H15 與連堂、最低節數) | 42 |
| ├─ 導師規則(跨班節數、放寬與最少化) | 12 |
| ├─ 固定時段的保證與預檢 | 40 |
| ├─ 連堂組合 | 26 |
| ├─ 前向檢查(含 H15 剪枝、連堂各段可用天數、重新開始、seed 決定性) | 29 |
| ├─ 原班上課的教室候選 | 15 |
| ├─ 靜態可行性檢查 | 13 |
| ├─ Soft Constraints(S1 偏好節次 8、S2/S3 5、S4–S6 老師的一週 20、模擬退火 7) | 40 |
| ├─ Backtracking / Greedy | 17 |
| ├─ 共同排課(合併節) | 10 |
| ├─ 年級可排節次(H13) | 8 |
| └─ 最低每週節數警告 | 5 |
| **API / 整合測試** | **1023** |
| ├─ 排課設定與需求(每筆紀錄的教師/年級設定、連堂樣式與批次複製、指定教室批次複製、批次指定老師、任課分配匯入 47、指定老師須為參與教師、移除參與教師、需求鎖定、年級科目需求、共同排課、課程) | 286 |
| ├─ 手動調整(移出課表與放入、連堂調整與換位、移動/對調、換教師、更換教室、移動候選試算) | 213 |
| ├─ 排課紀錄(建立、複製、發布與取消發布、刪除、暫存副本、精靈進度、清單篩選、排課列) | 140 |
| ├─ 學校資料(學校與自動結構、班級、科目、教室、時段、學年度/學期、教師、年級、停用與刪除指引) | 146 |
| ├─ 帳號與權限(三種角色、登入與換發、帳號管理與搜尋、寄信、離校、個人資料、依學校隔離、一般老師的讀取範圍) | 130 |
| ├─ 檢查衝突(各類違規、連堂、固定時段、最低節數、指定教室警告) | 65 |
| └─ 自動排課(排課 API、教室、導師規則、輸入排序與決定性、搜尋時間上限、Soft Constraint 科目判定) | 43 |
| **前端純函式單元測試(Vitest,59 個檔案)** | **583** |

> API 測試的分類依測試檔歸類(2026-12-01 重新歸類,與 2026-11-13 的分法略有不同,例如共同排課與導師 API 測試的歸屬)。

前端測試涵蓋:設計 token 與對比(含登入頁半透明文字)、失敗診斷句子、衝突句子合併與前後比對、「在課表中查看」定位、候選格標示(可放/衝突/可對調)、未排入課程、拖放規則、對話框鍵盤操作、預覽對話框、排課紀錄與精靈規則、連堂樣式與複製、批次指定老師、任課分配匯入、移除參與教師的提醒、共同排課、可搜尋選單、科目排序、教室容量、帳號清單排序與篩選、閒置登出等。各測試檔與原始碼相鄰(`utils/xxx.test.ts`)。

## 10. 已知限制與未來規劃

以下是 2026-12-01 仍然存在的限制(早期版本列過、之後已解決或因改版不再適用的項目已移除:例如帳號與教師沒有關聯、`School` 沒接進資料模型、Soft Constraints 未開始、刪除使用瀏覽器內建確認框、教室類型必須完全相同、換人改到學期共用需求)。

**排課規則**
- **H10 教室容量不實作**:教室容量欄位已刪除(使用者決定),一間教室能同時容納幾班改用 `max_classes` 表達;系統不知道班級人數。
- **Soft Constraint 的科目以名稱判定**:S1/S2/S3 依科目名稱包含的關鍵字判斷(第 5.4 節);科目改名(例如「體能」)就不會被認出。根治需要為科目加上類別欄位。
- **Soft Constraint 部分未實作**:S7 同科目分散到不同天、S8 避免過多連堂、S9 第一節偏好、S10 班級每日平均 尚未實作;分數也沒有顯示在畫面上。
- **最低每週節數只檢查、不保證**:自動排課不會為了讓老師達到最低節數而調整,只在檢查結果列出警告。
- **年級沒設定可排節次時不受限制**:精靈的「下一步」一定會為每個年級存下設定(至少一節);直接用 API 跳過時,該年級視為全部節次都可排。
- **`TimeSlot.period` 跨星期一致性依賴建立學校時自動產生的時段**:時段不能新增刪除,只改標籤與是否可排課;資料庫層級沒有強制每天的節次相同。
- **任課分配匯入只指定老師**:只接受 `.xlsx`,教師、科目、班級與參與教師都必須已存在,不建立帳號或班級;匯出到國教署人力資源網尚未實作(決策 60)。

**手動調整**
- **衝突不阻擋、儲存後沒有上一步**:每次調整都先預覽並自動重新檢查,但衝突不會被擋下;未儲存的編輯可以離開頁面放棄(丟棄暫存副本),儲存之後沒有復原。
- **換教師一次一門課**:要把離職教師的所有課交給同一位新教師,需要逐門處理。
- **移動節次不會更新 `Lesson.fixed_time_slot_id`**:被固定時段的課移到別的節次後,檢查會列出「不在固定時段」;固定時段只能在尚未排課的紀錄(精靈的科目需求)設定,要改請「複製此次排課設定」重新排課。
- **移出課表的限制**:共同排課(合併節)的課不能移出;移出後檢查會列出每週節數不足(H7),直到放回為止。

**權限與帳號**
- **一般老師看到的是全校已發布課表**:帳號已與教師一對一,但課表頁沒有「只看自己的課」的預設篩選。
- **`TeacherClassAssignment` 未實作**:`AGENTS.md` 原始設計的「實際授課分配」由排課需求的指定教師與導師設定取代。
- **帳號(Email)不能自行修改**:個人資料頁的 Email 是唯讀(使用者決定),寫錯只能另建帳號。
- **寄信沒有重寄**:寄信失敗時只顯示一次密碼;之後要由管理者「重設密碼」再自行告知。
- **同名老師的帳號標示只看目前在職的教師資料**:離校老師在舊學校的教師資料不會在名字後加帳號。
- **「有未排入課程時不能發布」只在前端擋下**:後端的發布 API 沒有同樣的檢查。

**工程**
- **錯誤翻譯依賴後端英文原文字串比對**:前端 `constants/errorMessages.ts` 以後端 `detail` 字串對照中文,後端訊息改字就會退回顯示英文原文。
- **前端只有純函式的單元測試**:元件與頁面互動(拖曳、搜尋選單、精靈)沒有自動化測試,以手動驗證為主。
- **列表 API 的分頁上限**:`GET` 列表端點的 `limit` 沒有設定上限。
- **既有 migration `02850681b45e` 的 downgrade 無法執行**:它在 downgrade 時要刪除一個沒有名稱的外鍵;只影響降版,不影響 `upgrade head`。
- **複製與刪除的極小競爭視窗**:複製課表、刪除需求的「檢查」與「寫入」之間沒有加鎖,同時操作時由資料庫的唯一索引或外鍵擋下,回傳的是一般的衝突錯誤而非友善訊息。
- **前端單一 bundle 超過 500 kB**:`npm run build` 會出現 Vite 的 chunk 大小警告,尚未做程式碼分割。

## 11. 電梯簡報草稿(30 秒版本)

> 這是一個給學校教學組長用的排課系統。核心是一套完全獨立於 API 框架跟資料庫的排課引擎:把參與的老師、不可排時段、每週節數上下限、各年級可排節次、班級的科目需求、連堂和共同排課建成 15 條 Hard Constraint,用前向檢查搜尋出一份一定合法的課表,再依「國語數學排早上、體育避開剛吃飽、全日最後一節排活動課」這類偏好做最佳化。排不出來的時候,它不會只說失敗,而是指出哪一班、哪位老師、哪一條規則出了問題、要去哪一步修。排好之後教學組長可以直接拖曳微調,每一次調整系統都會自動重新檢查,確認沒問題再發布給全校老師。

（可依實際口語習慣調整用詞與停頓,上面這版大約落在 30–40 秒中等語速。）
