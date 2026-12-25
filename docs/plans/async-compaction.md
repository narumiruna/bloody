# bd 非同步對話壓縮（Async compaction）

狀態：提案，尚未修改 runtime。搭配[互動模擬器](./async-compaction.html)在瀏覽器離線試跑。

## 使用者看到的行為

在 `settings.json` 增加 `"compaction_threshold": 60`（整數百分比，預設 60，1–100；0 關閉自動壓縮）。舊檔案缺欄位沿用預設值；越界時回報設定錯誤。設定介面顯示 `Auto compact · 60%`。變更只影響下一次判斷，不改寫已啟動的快照。

每次準備送出合法的模型請求時，若預估輸入達到或超過 `model.context_window × threshold / 100`，在背景壓縮**此刻的完整有效 context**。不另外保留最近 N 則訊息。前景照常運行；只在下一次請求無法安全送出時等待。狀態列顯示 `Context 65% · Compacting`，不佔用前景 `app.working`，不把摘要插進使用者看到的對話。

以 200k 視窗為例，以下略去固定指令與工具開銷：

| 時點 | 下一次模型輸入 | 背景工作 |
| --- | --- | --- |
| 55% | M1…M11（110k） | 無 |
| 60% | M1…M12（120k） | 凍結到 M12，開始生成 S1 |
| 75% | M1…M12 + M13…M15（150k） | 快照不變 |
| 提交後 | S1（5k）+ M13…M15（30k） | 只切換一次，原文仍在 |

## 資料與正確性

`H = Session.history` 只追加；`H[0]` 為固定 developer 指令。`b = H.len()` 是啟動時原始歷史的排他上界，不是壓縮後輸入的長度，更不是 JSONL 行號。主迴圈是唯一寫入者。

```text
context(H, none)    = H
context(H, cp)      = [H[0], assistant_summary(cp)] ++ H[cp.b..]
start               = freeze(epoch, generation, job_id, b, context(H, cp))
commit(valid reply) = cp ← (b, summary); generation += 1
```

- 只在 `Session.next()` 返回 `.Model` 且所有 call 已閉合時取快照。若等待容量，保留該次已取得的 step，不重複呼叫 `next()` 或多算 64 步額度；等待期間仍處理停止與輸入。
- 摘要只涵蓋快照。提交時不要求 `H.len() == b`。從 `H[b]` 起的文字、圖片、call、output、steering 一律按原順序保留一次；尚未派送的 queue 不進快照。提交時即使工具還在執行也不改動 pending，下一次合法請求才使用新輸入。
- 每個 session 最多一項背景工作。核對 epoch、generation、job_id、帳號綁定及 `old_b < b <= H.len()`；切換會話、帳號或模型時取消並使舊工作失效。舊前景請求正常收回，但其 usage 不可覆蓋新 generation 的估算。
- 再次壓縮時輸入是前次摘要加未壓縮的原文，不重讀整份歷史。若沒有新增訊息，新的輸入只有固定指令及摘要。摘要應保留目標、最新更正、停止狀態、決策、已驗證結果與待辦；明示為歷史資料，不提升為 developer 指令。

## 實作順序

1. [ ] **純資料層**：在 `pkg/agent` 實作 `context()`、快照與 checkpoint 提交。`apps/bd/worker.blood` 改用有效輸入，`sessions.blood` 仍依完整 history 追加。先測空增量、多輪摘要及多個工具的配對。
2. [ ] **設定與容量**：在 `apps/bd/settings.blood`、設定 UI、`view.blood` 接入百分比。在同一 generation 下以最近前景 `usage.input_tokens` 加上該請求以後保留的回覆與新增項目估算，不累加歷次 usage。缺少 usage、恢復會話或剛提交時重新估算有效輸入（含工具、圖片）。同時檢查輸出預留與序列化 byte 上限。
3. [ ] **背景通道**：在 `apps/bd/main.blood` 的 `run()` scope 建立獨立、有界的工作與結果 channel，跨越多次 `run_job()`。前景等待期間及每次排程前輪詢；閒置但有背景工作時支援喚醒。退出時取消並釋放。不要占用 `app.job`、執行工具、呼叫前景 `stop()` 或改變使用者的佇列。憑證刷新需協調既有非阻塞鎖，前景優先。
4. [ ] **摘要請求**：在 `pkg/coding-agent` 定義交接提示。盡量沿用原模型、指令和相容的工具定義，將摘要要求附在最後；優先禁止工具選擇，必要時移除工具。拒絕含 calls、空白、超長或未節省容量的結果。失敗保留舊 context，有限退避，不逐次重試。
5. [ ] **容量不足**：即使未達使用者門檻，下一個請求若已不安全也不直接送出。有進行中的摘要則等候並重算；否則在允許且快照大小可行時啟動。關閉壓縮、快照本身超限、重試耗盡或增量仍過大時，明示原因並安全停止，不默默丟訊息或無限等待。
6. [ ] **恢復**：`apps/bd/sessions.blood` 與 `resumes.blood` 增加帶版本的 checkpoint 紀錄，先保存涵蓋的原文，再保存摘要；獨立追蹤已保存的 generation，不改變 `Journal.saved` 的原文計數。恢復時選最後一份合法 checkpoint，檢查邊界與工具配對；無有效摘要時從原文重建。保留原有損壞歷史檢查。

## Cache 與驗收

背景執行中前景只追加訊息，不反覆改寫 prefix。切換摘要會改變 prefix，下一次請求**可能需要重新建立快取**。背景請求是否命中亦取決於 provider；不能以相同字數推論命中率。以相同工作負載比較啟用前後的前景延遲、等待次數、摘要耗時、輸入成本與 provider 回報的 cached input tokens（若有），不記錄對話內容。

- [ ] 固定假時鐘與假 worker：59% 不啟動、60% 只啟動一次，失敗退避、關閉、設定往返與舊檔預設皆可驗證。
- [ ] 控制完成順序：摘要早於或晚於前景 reply、零增量、工具執行中、steering、Ctrl+C、`/new`、`/resumes`、過期結果及重複提交。確認每次請求 call/output 閉合、增量無遺失或重複。
- [ ] 模擬超大工具輸出、圖片 byte 限制、背景鎖競爭、限流與超時；確認前景不因背景錯誤停止，容量不足時可取消等待。
- [ ] 重啟後比對原始 transcript、有效輸入、journal 游標與舊版會話。執行 `blood check`、`blood build cli.main`、`blood build host.main`、`blood test`。
