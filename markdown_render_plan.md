# bd TUI Markdown 渲染計畫

## 目標與邊界

讓 `bd` 互動介面中的模型回覆更易讀，同時保留可複製的程式碼與網址。只改顯示層，不改送回模型的對話歷史、工具參數或非互動 CLI 輸出。這是 `docs/prd/bd.md` 第一版範圍之外的增量功能。

目前 `apps/bd/worker.blood` 的 `receive` 在 `.Model(response)` 收到完整回覆後，用 `line` 顯示 `response.text`，再將原始 `response` 交給 `app.session.reply`。第一版以完整訊息為解析單位，不新增串流協定，也不跨訊息配對標記。

**只有 `.Model` 的非空文字走 Markdown 路徑。** 使用者輸入、工具預覽、Bash 核准畫面、錯誤、登入資訊及系統提示仍用 `apps/bd/app.blood` 的 `line` → `Transcript.push`。不可根據標籤或內容猜測來源，尤其不可讓 Markdown 隱藏待核准指令的任何字元。

## 第一版顯示規格

採用小型 Markdown 子集，不宣稱相容完整 CommonMark。語法辨識以清理過的文字為準。

| 輸入 | 顯示方式 |
| --- | --- |
| 行首 1–6 個 `#` 加空格 | 移除前綴，標題加粗並使用既有淡紫色 |
| `**文字**`、`*文字*` | 粗體、斜體；不解析底線，避免誤判識別字 |
| 單反引號包住的行內程式碼 | 移除外框，使用程式碼前景色，內容不再解析 |
| 行首三個反引號的成對圍欄 | 移除圍欄；選填的語言名稱另以淡色顯示。保留內文縮排、空行及標記，不加行號或複製時會混入的前綴 |
| 行首 `- `、`* `、`+ ` 或數字加 `. ` | 無序項目改用 `• `；有序項目保留原編號。只處理單層 |
| 行首 `> ` | 改用淡色 `│ ` 前綴 |
| `[文件](https://example.org)` | 顯示「文件 (https://example.org)」，標籤加底線，目的地完整可見；僅辨識簡單 HTTP(S) 連結，不產生 OSC 8 |

保留原文換行與空白段落。先辨識成對圍欄，再處理其他區塊與行內語法；行內程式碼優先於強調，雙星號優先於單星號。第一版不做巢狀樣式、跨行強調、表格排版、HTML 渲染、圖片載入或語法高亮。未配對或有歧義的標記保留原文；未閉合圍欄從起始行至訊息末端按純文字顯示，不影響下一則訊息。

## 實作步驟

### 1. 建立不含 ANSI 的顯示資料

- [ ] 新增 `pkg/tui/markdown.blood` 與 `markdown_tests.blood`。先用 `pkg/tui/render.blood` 的 `plain` 統一 CRLF、展開 tab、處理 ESC、C1 和雙向控制字元，再解析；程式碼與網址也不例外。
- [ ] 解析結果包含顯示文字與依位置排序、不重疊的樣式區間。區間採**顯示文字**的 UTF-8 byte offset `[start, end)`，不使用原始 Markdown 的位置或終端欄數。樣式用固定列舉，不能由輸入指定 ANSI。
- [ ] 用逐行掃描和有界的行內配對避免對大量未閉合標記重複掃描全文。先測試純文字結果與區間，再接終端。例：`看 **bd**` 產生 `看 bd`，粗體區間為 `[4, 6)`。

### 2. 擴充 Transcript，不改換行模型

- [ ] 在 `pkg/tui/transcript.blood` 新增 `Transcript.push_markdown(tag, text)`。與 `push` 共用追加邏輯：記錄 `latest`、清理並加入標籤、追加已清理的正文及結尾 CRLF、呼叫 `wrap(start)`。不要重複清理或把 ANSI 寫進 `t.text`。
- [ ] 將正文區間加上標籤後的正文起點，轉成 transcript 全域位移。保留既有標籤配色；`contains` 查詢的是顯示文字，原始 Markdown 仍在 session。追加時只解析新訊息，調整視窗大小時只重建列索引。
- [ ] `render` 從首個可見列找出第一個相交區間，再順序掃描。每列只輸出與 `[start, limit)` 相交的文字與固定 SGR；樣式結束或列尾重設，下一列若仍在同一區間則重新套用。從區塊中間翻頁也要正確著色，不污染後續提示或輸入框。
- [ ] 沿用 `wrap` 的 grapheme 寬度計算、極窄視窗省略號、滿欄自然折行與 `reflow` 的捲動錨點。不可為了樣式插入額外換行，或在組合字元、emoji 序列中間插入 ANSI。

### 3. 接入 bd 並驗收

- [ ] 在 `apps/bd/worker.blood` 的 `.Model` 分支改用 `app.transcript.push_markdown("  bd  ", response.text)`，保持原有非空判斷與 `app.session.reply(move response)`。不改其他 `line` 呼叫。
- [ ] 在 `apps/bd/app_tests.blood` 或 `view_tests.blood` 驗證來源分流：同一段 `**文字**` 在模型回覆中加粗，在使用者訊息和 Bash 預覽中逐字保留；session 歷史保留原始標記。
- [ ] 在 `pkg/tui/transcript_tests.blood` 補跨列、跨頁、resize、追加後保持錨點、`show_latest`、寬度 0/1、中日文、組合字元、emoji、長網址與多行程式碼測試。移除渲染器加入的 SGR 後，結果應與相同顯示文字走純文字路徑一致。
- [ ] 在解析器測試覆蓋每種支援語法、空區塊、未閉合標記、連續星號與惡意控制字元。確認只有渲染器能產生終端控制序列，沒有內容遺失或樣式外溢。

## 檢查與完成條件

實作後從工作區根目錄依序執行：

```sh
blood check
blood build cli.main
blood build host.main
blood test
```

再於真實終端手動驗收：讓模型輸出含標題、中文列表、長網址和多行程式碼的回覆，縮窄視窗、翻頁再放寬；確認捲動位置穩定，複製網址和程式碼不多出折行或裝飾字元。最後檢視含星號與反引號的 Bash 核准預覽，不需執行指令，確認內容逐字可見且選單配色正常。上述測試與驗收通過才啟用模型回覆的 Markdown 路徑；若需回退，只將 `.Model` 顯示呼叫改回 `line`。
