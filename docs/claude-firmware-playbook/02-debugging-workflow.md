# 02 — 用 Claude 解 bug 的標準流程

> 目標讀者：在 Linux 上開發韌體、會用 gdb / openocd / 邏輯分析儀，
> 想知道 Claude 在 debug 流程的每一步該扮演什麼角色。

---

## 1. 核心觀念：Claude 是「假設引擎」，不是「猜答案機」

韌體 bug 的特性是：**症狀離根因很遠**（HardFault 的 PC 可能跟肇事程式碼
毫無關係）、**證據昂貴**（要重新編譯、燒錄、重現）。
所以頂尖工程師用 Claude 的方式不是「貼個錯誤訊息問怎麼修」，而是：

```
重現 → 蒐證 → [Claude] 產生排序過的假設 → 設計最便宜的實驗
  ↑                                              │
  └────────── 證據回饋，淘汰或確認假設 ←──────────┘
                       │
                確認根因 → 修復 → 回歸測試 → 文件化
```

Claude 最強的兩個位置：

1. **蒐證後的假設生成**：給它完整證據（log、暫存器、map file、diff），
   它能列出按可能性排序的假設清單，而且常包含你沒想到的方向。
2. **每個假設的「最便宜驗證實驗」設計**：好的實驗一次淘汰一半假設空間。

最弱的位置：證據不足時硬要它給答案——它會給，而且講得很有自信。
**規則：餵證據，不餵猜測；要實驗，不要直接要修法。**

---

## 2. 六步流程範本

### 步驟 0：開一個乾淨的 session，建立 bug 檔案

每個 bug 開新的 Claude session（避免舊脈絡污染），
並建立一份 bug 筆記檔讓 Claude 維護：

```bash
cd ~/project
claude
```

```text
我們要 debug 一個問題。請建立 docs/bugs/BUG-142.md，之後每確認一個
事實或淘汰一個假設，就更新這個檔案。格式：症狀 / 重現步驟 /
已確認事實 / 假設清單(含狀態) / 實驗記錄。
```

這份檔案就是 debug 的單一事實來源——session 中斷、換人接手、
事後寫 postmortem 都靠它。

### 步驟 1：重現（Reproduce）

沒有穩定重現之前，不要進入假設階段。Claude 在這一步能做的：

```text
這個 bug 的症狀是：[症狀]。目前重現率約 1/20。
請讀 src/uart/ 和 CLAUDE.md，提出 3 個可能提高重現率的方法
（例如壓力參數、時序擾動、特定開機順序），並說明各自針對什麼假設。
```

韌體常用技巧（可直接要求 Claude 幫你實作）：
拉高中斷頻率、縮短 timer 週期、在可疑路徑插入隨機延遲、
開 `-O2`/`-O0` 對照（重現率隨最佳化等級改變 → 高度懷疑 race 或缺 volatile）。

### 步驟 2：蒐證（Gather Evidence）

**這一步決定整個 debug 的品質。** 給 Claude 的證據包：

| 證據 | 怎麼取得 | 為什麼重要 |
|------|----------|------------|
| 完整錯誤輸出 / RTT log | `defmt`、SEGGER RTT、UART log | 原文照貼，不要摘要 |
| HardFault 暫存器 | fault handler 印出 CFSR/HFSR/BFAR/MMFAR + stacked PC/LR | Claude 很會解碼 Cortex-M fault 暫存器 |
| gdb backtrace | `arm-none-eabi-gdb` + openocd，`bt full` | 含區域變數的完整 backtrace |
| map file 相關段落 | `build/firmware.map` | 查 stack/heap 邊界、section 配置 |
| 反組譯片段 | `arm-none-eabi-objdump -d` 出事位址前後 | 驗證編譯器是否做了你以為沒做的事 |
| 最近的 diff | `git log --oneline -10` + `git diff <last-good>` | 「上週還好的」幾乎都在 diff 裡 |
| 環境差異 | toolchain 版本、板子批次、電源狀況 | 排除非軟體因素 |

教科書級的蒐證 prompt：

```text
請讀以下證據，先不要提出修法。
1. 列出證據中「確定為真」的事實
2. 列出證據之間的矛盾或缺口
3. 告訴我還缺哪些證據、用什麼指令取得

[貼上 fault dump]
[貼上 log 尾段 100 行]
gdb backtrace 在 /tmp/bt.txt，map file 在 build/firmware.map，自己讀。
```

注意最後一行：**檔案讓 Claude 自己讀**（它有 Read/Grep 工具），
你只貼無法落地成檔案的東西。

### 步驟 3：假設（Hypothesize）

```text
基於 docs/bugs/BUG-142.md 中已確認的事實，列出可能的根因假設：
- 按可能性排序，每個附「支持的證據」與「反對的證據」
- 對每個假設，設計一個「最便宜」的驗證實驗（優先：不用重新燒錄 >
  只加一行 log > 要改 code 重燒 > 要上邏輯分析儀）
- 明確標出哪個實驗能一次淘汰最多假設
```

韌體高頻根因清單（Claude 知道這些，但你在 prompt 裡點名會更聚焦）：

- **缺 volatile / 編譯器最佳化**：變數被 ISR 改、主迴圈看不到
- **race condition**：read-modify-write 沒進 critical section
- **stack overflow**：通常表現為「無關區域的記憶體被改掉」
- **ISR 內做了不該做的事**：malloc、長迴圈、非 reentrant 函式
- **DMA 與 cache 一致性**（有 cache 的 MCU）
- **未初始化變數**：換了最佳化等級或 linker 順序就變臉
- **時序假設失效**：外設 errata、缺 timeout 的輪詢、clock 設定
- **off-by-one / 整數提升**：尤其是跨 signed/unsigned 邊界

### 步驟 4：驗證（Verify）—— 一次一個假設

```text
我們先驗證假設 2（stack overflow）。請：
1. 在 linker script 的 stack 底部加 canary pattern，
   並在主迴圈裡檢查 canary 是否被覆寫
2. 改動控制在最小，不要順手重構
3. 給我燒錄後要觀察什麼、什麼結果代表假設成立/不成立
```

紀律要求（寫進 CLAUDE.md 讓 Claude 也遵守）：

- **一次只驗證一個假設**，一次只改一個變因
- 實驗用的 instrumentation code 打上統一標記（如 `// DEBUG-BUG-142`），
  方便最後一次清除
- 每個實驗結果回填 `docs/bugs/BUG-142.md`

### 步驟 5：修復（Fix）—— 修根因，不是修症狀

確認根因後才讓 Claude 改正式的 code：

```text
根因已確認：[根因]。請修復：
1. 先寫一個會因此 bug 而失敗的測試（host 端單元測試或 HIL 測試）
2. 實作最小修復，跑測試確認轉綠
3. 搜尋 codebase 中相同模式的其他位置（這種 bug 很少只有一處）
4. 移除所有 DEBUG-BUG-142 標記的 instrumentation
```

第 3 點是資深工程師的反射動作：找到一處缺 critical section，
就 `grep` 全專案找同樣的存取模式。Claude 做這件事又快又徹底。

### 步驟 6：回歸與文件化（Regress & Document)

```text
1. 跑完整測試（make test && make hil-smoke），貼結果
2. 把 docs/bugs/BUG-142.md 補完：根因、修法、為什麼之前沒被抓到
3. 評估：CI 該加什麼檢查才能在 PR 階段就攔下這類 bug？
   （靜態分析規則？單元測試？code review checklist 項目？）
```

第 3 點是飛輪：**每個 bug 都應該回饋到 01 號文件的 CI 審查 prompt
或靜態分析規則裡**。頂尖團隊的審查清單就是這樣長出來的。

---

## 3. 實戰範例：HardFault 分析（最常見場景的完整走法)

```text
板子在跑了約 30 秒後進 HardFault。fault handler 輸出：

CFSR  = 0x00008200   (BFARVALID | PRECISERR)
BFAR  = 0x20018004
HFSR  = 0x40000000   (FORCED)
Stacked PC = 0x0800C3A2
Stacked LR = 0x0800C355

MCU 是 STM32F407（RAM 0x20000000–0x2001FFFF, 128KB+CCM）。
請：
1. 解碼這些暫存器，說明 fault 的精確型態
2. 用 arm-none-eabi-addr2line -e build/firmware.elf 0x0800C3A2 找出肇事行
   （你可以直接執行）
3. 讀該函式的 code 和 build/firmware.map 裡 0x20018004 附近的配置
4. 提出排序過的假設
```

這個 prompt 的教科書要素：**原始暫存器值**（不要自己先解讀）、
**記憶體地圖脈絡**、**授權 Claude 自己跑工具**（addr2line、讀 map file）、
**要求假設而非答案**。

對於更深的互動需求，可以設定 gdb MCP server 或請 Claude 透過
`Bash` 驅動 `arm-none-eabi-gdb --batch -ex "..."` 取得目標板狀態。

---

## 4. 反模式清單

| 反模式 | 後果 | 正確做法 |
|--------|------|----------|
| 只貼一行錯誤訊息就問「怎麼修」 | 得到自信但錯誤的答案 | 走步驟 2 的證據包 |
| 把 log 摘要後才給 Claude | 摘要丟掉的那行往往就是關鍵 | 原文照貼或讓它自己讀檔 |
| 讓 Claude 連續猜，猜錯就「再試一個」 | 變成擲骰子，且 context 被錯誤假設污染 | 每輪用實驗結果淘汰假設；歪掉就開新 session 重餵事實 |
| 一次改五個地方看會不會好 | 好了也不知道為什麼好 | 一次一個變因 |
| 症狀消失就結案 | 修到症狀（如加 delay），bug 換個地方再爆 | 必須能解釋「為什麼這個修法消除這個根因」 |
| debug 完不清 instrumentation | 殘留的 printf 改變時序，掩蓋或製造 bug | 統一標記 + 步驟 5 一次清除 |
| 不寫 bug 筆記 | 同類 bug 三個月後重來一次 | 步驟 0 的 bug 檔案 + 步驟 6 回饋 CI |

---

## 5. 把流程固化：寫進 CLAUDE.md

讓這套流程變成 Claude 的預設行為，在 `CLAUDE.md` 加上：

```markdown
## Debug 紀律
- 被要求 debug 時，先依 docs/claude-firmware-playbook/02-debugging-workflow.md
  的六步流程進行：先蒐證與假設，未經我確認根因前不要動正式 code
- 假設一律附「支持/反對證據」與「最便宜的驗證實驗」
- 所有 debug instrumentation 加註 // DEBUG-<bug-id> 標記
- 修復必須先有失敗測試，並 grep 全專案找同模式問題
```

也可以做成 slash command（`.claude/commands/debug.md`），
讓 `/debug <症狀>` 直接展開整套流程。
