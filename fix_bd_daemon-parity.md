# bd：恢復預設 daemon 模式的操作與資訊完整性

Created: 2027-01-03
Updated: 2027-01-03

## Goal

不用離開現有 Session 或改用 `--no-daemon`，就能看懂每次工具呼叫、判斷進度與失敗原因、操作佇列與模型、找回分支和草稿。以 standalone 的實際操作為基準，保留多端控制與復原保障。

## References

基準 `2a46f4d`。原始案例：連續 read、bash 卡片只剩名稱和 completed；底部已顯示 Ctrl+O collapse。`docs/bd.md` 明載目前只傳摘要，不能靠預設展開修復。其餘盤點須先實測。

- `pkg/coding-agent/server/{catalog,subscription}.blood`、`pkg/protocol/pages.blood`：比對即時與已存歷史；基準版 publish_history 傳入空結果佇列。
- `pkg/coding-agent/client/{view,presentation,input,pickers,reports}.blood`：追蹤事件、控制權和畫面重建，保留既有報表與草稿修正。
- `pkg/coding-agent/modes/interactive/{activity,tool_parts,resume,header,help,completion}.blood`、`pkg/tui/tool_block_tests.blood`：以 standalone 渲染、快捷鍵及還原行為為準，不複製本地執行權限。
- 擴充 `pkg/coding-agent/server/subscription_tests.blood`、`pkg/coding-agent/client/{presentation,pty}_tests.blood`、`pkg/coding-agent/modes/interactive/app_tests.blood`。依 `AGENTS.md` 建置及發版。

## Architecture

Daemon 持有執行結果與權限。保留文字摘要給 watch、受限角色與舊端；新 client 協商能力後取得結構化列，展開時按需分頁讀取已授權細節。即時與歷史共用投影和 TUI renderer，不從顯示字串反推狀態。每次讀取檢查角色、Session、分支版本及項目歸屬。預設不切換啟動模式、不合併 journal、不繞過 recovery guard。

## Plan

### 0．建立可重現基準

- [x] 用隔離暫存 home、假模型和合成結果建立雙模式 PTY 案例，記錄收合、點擊、Ctrl+O、窄窗及重播畫面；先證明原始案例在 daemon 失敗而 standalone 通過。
- [x] 逐項追蹤下列功能的輸入、協定、儲存與渲染；特別驗證 skill、廣播、分支、錯誤前綴及重連，不能只憑 help 判斷。記錄差異矩陣，已有功能只補測試。
- [x] 核對協定協商、影像與訊息上限、歷史 ID、角色和遮罩規則，產出相容矩陣與資料預算，作為階段 1 前置；階段 3 可獨立進行。

基準證據（83550df，與 2a46f4d 同樹）：`scripts/test-bd-terminal.py` 的 `tool_parity(False/True)` 雙模式通過基準斷言。110×24 收合 standalone 顯示 sample.txt / printf，daemon 只有 read / bash；點擊第一筆只展開該筆；Ctrl+O、45×24 與冷啟動重播前者顯示 Error: literal text / $ printf sample / Exit status: 0，後者兩筆都是 completed。兩者模型收到相同工具輸出，重播不寫原檔。

| 項目 | standalone | daemon 基準 |
|---|---|---|
| 工具 | Activity 及真實輸出 | publish_history 丟失結果，catalog 依文字猜測；首屏無 context |
| 操作 | skill、@all、!、Alt+Up、F8 有對應測試 | terminal_route 只取首個同名 agent；terminal_submit 拒絕 !；Ctrl+S 僅 scoped list；其他端到端待驗 |
| 歷史 | branch 選擇及草稿 | branch marker、斷線失權、草稿保留測試通過；跨模式未驗 |
| 相容 | 同 major、minor 取小、能力取交集 | history 必需，interactive 可選；watch、observer、未協商端只可讀摘要；catalog_visible 遮罩 key、Bearer、base64，不足以直接傳原始輸出 |
| 預算 | 圖片檔上限 32 MiB，不可整筆傳 | JSON-RPC 16 MiB 含 envelope，page 依 revision、item_id、UTF-8 offset；item_id 為分支對應 journal 行。細節另限每頁 64 KiB，首頁不含內容 |

Linux（WSL2，2a7a42c，暫存 HOME、假模型、無 verdict cache）：Blood 0.0.30、Changenote 0.18.0，check、lint、三建置、1918/1918、status、diff --check、daemon 和完整 terminal PTY 通過。macOS 的 49 個失敗未重現。原始碼與測試另確認：

| 路徑 | standalone | daemon 交接版實測與缺口 |
|---|---|---|
| 技能與廣播 | 假模型收到一次 TEST_BODY；單人保留 @all 字面，團隊派送 | 同一 PTY 輸入 /skill:check sample 得 invalid_params；@all greet 得 not_found。受信任技能已在 ExecutionContext，UI 未接上；route 只尋找單一名稱 |
| 執行 | 依呼叫預覽、Header、重試倒數 | subscription 只送開始/結束與 Waiting，重連 snapshot 沒有工具；context 與失敗原因停在 runtime |
| 操作 | shell 同意、語音取消、佇列草稿、選擇與預設分開 | terminal_submit 擋 !、client_key 擋聽寫和取回、withdraw 只丟棄，Ctrl+S 只存範圍 |
| 歷史 | 依 journal 節點切換 | PTY 驗證分叉、重連、失權、草稿與報表；picker 只列當前路徑，重建 transcript 遺失個別展開和錨點 |
| 儲存 | standalone/sessions；舊檔沒有 writer 證據 | sessions 與 agents 獨立；ownership 測試確認鎖與恢復檢查，沒有跨模式複製 |
| 工具 | 點擊內容及標色 | tool_parity 即時和冷啟動仍只有 ok。subscription 測試同時覆蓋 Error:/Skipped:/Warning: 成功及無前綴失敗 |

### 1．P0：工具資料與呈現

- [x] 統一即時、重連、離線重播的真實結果來源，保留成功、失敗、略過、中斷及截斷。用成功讀出 `Error:`、`Skipped:`、警告字串及無前綴失敗驗證不誤判；無可靠狀態的舊資料標示未知。
- [x] 增加可協商的結構化歷史及細節讀取，含穩定呼叫 ID、目標、參數摘要、耗時、統計、結果片段及圖片參照。驗證新舊端雙向相容、分頁邊界、長輸出與過期回覆；歷史首頁不夾帶全部原始內容。
- [x] 落實伺服器端權限檢查及遮罩，用合成資料驗證 observer、watch、跨 Session、切換分支或失去控制權不會取得未授權細節；失權清除敏感快取。舊 daemon 明示僅摘要，不顯示無效的展開提示。
- [x] 從結構化資料建立 Activity 並共用 renderer。逐項驗證 Bash 指令、exit status、輸出；Read 路徑、範圍、內容；Write 目標；Edit 差異與上色；CodeMode 腳本及區塊；MCP 參數與結果；圖片預覽或文字替代、錯誤、截斷、耗時及統計。
- [x] 回放原始案例：收合即可辨認操作，點擊只展開該筆，Ctrl+O 切換目前頁籤全部。區分載入、受限、空輸出、失敗；同名工具交錯完成不能錯配或重複。

交接時：`published and replayed tool outcomes never guess from output prefixes` 驗證提交、重載、離線、截斷及舊紀錄 unknown；雙模式 PTY 在 daemon 即時及冷啟動由 completed 變成 ok，仍無細節。後續結構化列上線時須將 PTY 的摘要斷言移至舊端案例。

Linux 驗收：`server/cards_tests.blood`、`client/cards_tests.blood`、`protocol/initialize_tests.blood` 及 `tool_parity`、`edit_parity` 通過。交接版與新版 binary 在兩份獨立 HOME 互換 client／daemon 均能使用舊格式，未協商的讀取請求回覆 capability_required。控制端以 interactive + interactive-v2 取得結構化摘要；每頁按 Session、runtime、revision、epoch 和 journal 項目重新核對。owner 釋放後畫面退回摘要，原 observer 取得控制才可讀取。watch 和未協商端沿用公開列。

110×24 原始案例節錄（耗時依執行而異）：交接版收合只見 read、bash，展開各為 ok。新版收合顯示 sample.txt、printf。下列內容在 Ctrl+O、45×24 和冷重播都各出現一次：

```text
▎ ✓ Tool · Read
▎   sample.txt
▎   File contents:
▎   Error: literal text
▎ ✓ Tool · Bash
▎   $ printf sample
▎   Exit status: 0
▎   sample
```

讀取第 2 行、Edit、再讀第 2 行的 PTY 驗證兩次內容分別為 before 和 after，差異行分別使用刪除色及新增色。合成測試另涵蓋 Write、CodeMode 來源和圖文次序、MCP、舊狀態、統計、耗時、截斷、空結果及過期回覆。圖片用 MIME／大小文字替代，含二進位資料的 MCP 結果限制讀取，不傳 base64。

### 2．P1：執行狀態與診斷（依賴 1）

- [x] 以呼叫 ID 顯示執行中預覽及並行數量，重連從快照補齊；測試批次、部分取消、跳過及完成後不留舊卡。
- [x] 傳送 context 比例、門檻及壓縮階段，恢復 header 進度條、警示與 Compacting；比對門檻前後、手動與自動壓縮、窄窗及未知值。
- [x] 區分重試倒數、等待批准、等待壓縮與停止，提供遮罩後的失敗類別和下一步。以假時鐘模擬網路、模型、儲存與取消，不一律提示重新登入。

驗收：`runtime/diagnostics_tests.blood`、`{client,server}/execution_tests.blood`、`protocol/execution_tests.blood` 和 `modes/interactive/header_tests.blood` 覆蓋進行中批次、重連、過期快照、假時鐘、窄欄位及壓縮前後的數值。失敗類別在載入中的 runtime 可查，不將上游錯誤原文寫入 journal。PTY 另驗證設定變更時提示 /reload。

### 3．P1：輸入與操作（依賴 0）

- [x] 恢復 `!` 和 `!!`，沿用專案、批准與取消規則；驗證 `!` 只分享一次、`!!` 不送入 daemon、模型或持久歷史，重連不重跑。
- [x] 以穩定 ID 原子取回排隊訊息；測試已消費、撤回競爭、控制權移交、steer 與 follow-up 順序，以及既有草稿不遺失。
- [x] 恢復 F8 聽寫入口，沿用本地錄音與同意流程；假音訊服務測試取消、缺少 FFmpeg、失敗與插入，不自動送出或跨頁籤。
- [x] 恢復模型與 thinking picker 的 Ctrl+S，區分本次選擇、預設值與 scoped list；測試重啟、唯讀角色、寫入失敗及不覆蓋其他頁籤。
- [x] 依基準補齊 `/skill:name` 與 `@all` 的解析、提示、補全和派送；驗證專案信任、權限拒絕及合格 agent 各收一次。核對 help 與重映射快捷鍵。

驗收：`shared_inputs` 雙模式比對實際假模型請求和 journal。!! 不上傳，! 只附在一筆 user 訊息，取回後按原順序派送並保留游標。queue 測試確認 ID、單筆撤回紀錄、儲存失敗重查、過期及失權。local_input、dictation、voice 測試使用合成資料，驗證同意、取消、失敗與插入。preferences 測試涵蓋確認、重啟、唯讀和設定競爭。route、skills 及 completion 測試驗證重新綁定、可信目錄、佇列、實際假模型展開與未載入同事各收一次；廣播中的 /skill: 保持字面。

### 4．P2：歷史與復原（依賴 1）

- [x] 讓 `/resume`、`/tree`、`/fork` 使用可辨識摘要與穩定節點，補全其他分支導覽和合法提示選取。用兩條同名工具分支驗證分叉、原分支不變、拒絕過期選取且不重跑工具。
- [x] 依 Session、分支、頁籤和項目 ID 保存展開、捲動錨點與本地報表；測試重連、壓縮、切回分支、控制權移交與草稿復原。失效錨點安全回退，過期報表刷新或標示，不傳給模型或其他端。
- [x] 辨識歷史歸屬並提示正確 resume 指令；跨模式續接提供明確離線複製流程。用隔離資料驗證來源不變、目的 ID 獨立、分支可續接。執行中、鎖定、復原未完成或無法保留權限時拒絕，不共寫 journal。

驗收：navigation、pickers、switch、history 及 branches 測試涵蓋同名工具、分支切換、提示分叉與 revision 過期；cards、tabs 和 PTY 測試驗證位置、草稿、報表及控制權交接。顯示狀態只保留在開啟的終端；過期報表標示 Earlier report。offline_copy 及安全測試 8 項通過；`offline_transfer` 實際完成 standalone → daemon → standalone、拒絕使用中來源、用新 ID 續接並比對原檔。僅允許有 writer 證據的隔離 standalone 或 daemon root；無證據的舊檔仍以原模式開啟。

### 5．整合與交付

- [x] 將各階段雙模式案例納入常規測試，覆蓋 controller、observer、新舊端、斷線、慢速分頁、長歷史與窄窗；留存原始案例前後畫面與資源預算檢查結果。
- [x] 更新 `README.md`、`docs/bd.md` 與內建說明，列出操作、授權差異、舊端限制及升級方法。先檢查 `.changenote/*.md`，每項獨立使用者變更更新或新增 `codemode` patch note。

資源驗收：JSON-RPC 上限含外層 16 MiB，測試跨頁歷史及 UTF-8 接續；細節每頁含外層上限 64 KiB，折疊或離開可視區不再要求細節。100 筆合成歷史、45×7 內容區驗證可視項目優先、分頁間接受按鍵、交接時丟棄最後一頁。原始案例、跨模式輸入與離線複製已加入常規 terminal 測試。README、操作文件及 /help 已更新；新增 11 份 patch note。交接版工具狀態修正已由 main 的發版流程收錄於 CHANGELOG.md。

## Rollback / Recovery

若有越權、狀態錯配、歷史破壞或不相容，停止交付並關閉受影響的新能力，退回明示限制的摘要模式。保留原始 journal、鎖和 guard，以隔離副本驗證重連與歷史一致。禁止強停使用者 daemon、刪除 guard 或以舊 binary 開啟新版資料。

## Completion Checklist

- [x] 每項都有雙模式測試或既有功能的實測證據；原始案例在預設 daemon 直接通過。
- [x] 依序執行 `blood check`、`blood lint`、`bash scripts/build-bd.sh`、`blood build cli.main -o bin/codemode-worker`、`blood build host.main -o bin/host`、`blood test`；記錄結果並修復新增失敗。
- [x] 執行 `changenote status`、`git diff --check` 並審閱變更，確認相容、權限、復原與效能檢查通過，未驗證項目分列。

Linux 整合檢查（2027-01-03，暫存 HOME，假模型）：依序 check、lint（0）、三建置、`blood test` 1990/1990（skipped=0，refused=0）、Changenote status（codemode patch 0.0.19）、git diff --check、fixture 建置、daemon 與完整雙模式 terminal 測試通過。另通過 engine 32、export 22、Native/WASI、bundled／packaged smoke。可選 legacy runtime 使用暫存 Ubuntu 24.04 Python 3.12 與隔離掛載，runner 20、compiler 12、CodeMode smoke 通過。檢查中曾發現 recovery 匯出及技能列預期值未含新欄位，已補上精確比對並重跑。以上是同步 main 前的測試數。最終 commit 與審查結果以交付紀錄為準。

同步 main 後，第一輪獨立審查發現兩項問題：清理暫存檔的函式已改名；另一個 agent 留在線上時，/resume 會誤拒未載入且未變更的會話。已修正並加入先失敗再通過的版本檢查測試；舊版本必須拒絕且不建立訂閱。Linux check、lint、三建置、2001/2001（無跳過或拒絕）、daemon、完整雙模式 PTY、新舊端互連與 Changenote status 通過。main 的新 developer prompt 正常包含 private，因此 !! 測試改用專屬標記，檢查每個後續模型請求及整份 journal。

交付狀態：實作期間，PR #134 已由維護者以 2a7a42c 合併，遠端分支已刪除。合併時的 CI 不含本次修改。保留本機工作，已同步 main 6dcb23b 的路徑與全域指示更新，並保留雙方 PTY 案例。後續同步 main 7c12876 的路徑補全，保留 skill、@all 和檔案查詢；12 份相依套件驗證通過，completion、paths、route 15 項測試通過。使用者已同意以新 PR 交付後續變更。

第二輪獨立審查發現，回看第一筆提示時重新送出已取回的訊息，會在 daemon 尚未派送前先移動一次歷史位置。新增測試先確認錯誤（2 ≠ 1），修正後只在收到已派送的 user 紀錄時移動，並驗證派送前後的上下鍵、字面 /exit 和原草稿游標。23 項相關測試通過。

同步 main e929cb7 後，Linux 完整檢查通過：check、lint 0、三建置、2004/2004（skipped=0，refused=0）、Changenote 0.18.0 status（codemode patch 0.0.20）、git diff --check、daemon fixture、daemon 與雙模式 terminal PTY。最終版本的 smoke、獨立審查和遠端 CI 狀態由後續 PR 記錄。

剩餘限制：未執行下方實機項目。遮罩依已知特徵判定，不能辨識所有無標記的秘密。超出協定限制的分支清單拒絕傳送。更新 journal 後不要用舊 binary 直接開啟。

交接版 macOS 工具狀態修正的本機檢查：blood check、lint、三個建置、coding_agent 1092 測試、雙模式 tool_parity、Changenote 0.18.0 status（bin/changenote/bin/changenote）、git diff --check 通過。blood test 1869/1918；--failed 重跑仍有 ai 13、host 36 失敗。macOS 無 /usr/bin/cat、/usr/bin/sh、prlimit，README 要求 Linux，後續 Linux 基準與整合結果見上。

## External Handoff

- **實機驗收者** — 真實麥克風、已授權語音服務或 Kitty/Ghostty 實機顯示需用本機非敏感樣本確認 F8 插入與圖片展開；未完成前僅聲明模擬及 PTY 結果。
- **使用者／維運者** — 更新後若仍連到舊 daemon，待工作安全結束才執行 `bd daemon restart`，確認新連線取得細節能力。計畫不授權操作現役服務。
