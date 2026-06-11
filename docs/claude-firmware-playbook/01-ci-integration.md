# 01 — 把 Claude 納入 CI 流程

> 目標讀者：已經有 CI（GitHub Actions / GitLab CI / Jenkins）的韌體團隊，
> 想把 Claude 加進去，但不確定該放在哪、怎麼放才安全。

---

## 1. 核心觀念：Claude 在 CI 裡的正確位置

韌體 CI 的典型 pipeline 長這樣：

```
lint → build (多組 target/config) → 單元測試 (host) → 靜態分析 → HIL 測試 (硬體在環) → 出 artifact
```

**Claude 不取代上面任何一關。** 它加在旁邊，做三類工作：

| 類型 | 觸發時機 | Claude 做什麼 | 輸出 |
|------|----------|---------------|------|
| **PR 審查** | PR opened / updated | 審查 diff：ISR 安全性、記憶體使用、volatile 正確性、MISRA 風格問題 | PR review comment（唯讀） |
| **失敗分診（triage）** | build / test 失敗 | 讀 log，找根因，指出最可能的 commit 或檔案 | PR / job comment（唯讀） |
| **互動式修復** | 工程師主動 @claude 或本機呼叫 | 在護欄內改 code、跑測試、push 到 feature branch | commit（永遠不直推 main） |

關鍵原則：**前兩類是唯讀的，預設就該從唯讀開始導入。**
等團隊信任度建立後，再開放第三類。

---

## 2. 基礎建設：CLAUDE.md 與 headless 模式

### 2.1 CLAUDE.md —— 一切的前提

CI 裡的 Claude 沒有人可以問，所以環境知識必須事先寫在 repo 根目錄的
`CLAUDE.md`。韌體專案至少要包含：

- build / flash / test 的**完整指令**（含 toolchain 路徑與版本）
- 目標 MCU、Flash/RAM 大小、binary size 上限
- 哪些目錄是第三方/自動生成的程式碼（**不准改**）
- 專案的程式碼規範（例如：ISR 內禁止 malloc、共享變數必須 volatile + critical section）

完整範本見 [`templates/CLAUDE.md.example`](../../templates/CLAUDE.md.example)。

### 2.2 Headless 模式 —— CI 呼叫 Claude 的方式

CI 裡用 `claude -p`（print mode，非互動）：

```bash
claude -p "分析 build.log，指出最可能的根因" \
  --output-format json \
  --max-turns 15 \
  --allowedTools "Read,Grep,Glob" \
  --permission-mode default
```

每個參數都是護欄：

| 參數 | 作用 |
|------|------|
| `-p "<prompt>"` | 非互動執行，跑完即退出 |
| `--output-format json` | 結構化輸出，方便後續腳本解析（含 cost、turn 數） |
| `--max-turns N` | 限制回合數，防止失控燒 token |
| `--allowedTools` | 白名單工具。唯讀任務只給 `Read,Grep,Glob`；要跑指令才加 `Bash(make:*)` 這類受限模式 |
| `--permission-mode` | CI 中**不要**用 `bypassPermissions`，除非跑在拋棄式容器且工具已嚴格白名單 |

### 2.3 GitHub Actions —— 用官方 action

GitHub 上不必自己包腳本，用 `anthropics/claude-code-action@v1`：

```yaml
- uses: anthropics/claude-code-action@v1
  with:
    anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
    prompt: "..."
    claude_args: "--max-turns 15 --allowedTools Read,Grep,Glob"
```

完整 workflow 見下方第 3、4 節與 `templates/github-actions/`。

---

## 3. 範本一：PR 自動審查（唯讀，建議的第一步）

這是導入成本最低、價值最快顯現的整合點。
完整檔案：[`templates/github-actions/claude-pr-review.yml`](../../templates/github-actions/claude-pr-review.yml)

設計重點：

1. **審查重點寫死在 prompt 裡，且是韌體專屬的**。
   通用的「找 bug」prompt 在韌體 code 上效果差；
   明確列出 ISR 安全、stack 使用、timing、volatile 等檢查項，命中率高一個量級。
2. **要求 Claude 對每個發現標註信心等級與行號**，
   並明確指示「不確定就不要報」——CI 審查最怕的是噪音淹沒真問題。
3. **只給唯讀工具**。審查不需要寫入權限。
4. **用 `paths` 過濾**，只在韌體原始碼變動時觸發，省 token 也省噪音。

### 審查 prompt 的教科書寫法

```text
你是資深嵌入式韌體審查者。審查這個 PR 的 diff，只檢查以下類別：

1. ISR 安全：ISR 內呼叫非 reentrant 函式、malloc/printf、過長的執行路徑
2. 共享狀態：ISR 與主迴圈共享的變數缺 volatile 或缺 critical section
3. 記憶體：stack 上的大型陣列、可能的緩衝區溢位、未檢查的指標
4. 整數陷阱：隱式型別轉換、signed/unsigned 比較、位移超界
5. 硬體互動：對 register 的 read-modify-write 缺保護、輪詢缺 timeout
6. 資源洩漏：error path 上未釋放的 mutex / DMA channel / 外設

規則：
- 每個發現附上 檔案:行號、嚴重度（blocker/major/minor）、信心（高/中/低）
- 信心「低」且嚴重度「minor」的不要報
- 風格問題不要報（clang-format 已處理）
- 如果沒有發現，就明確說「未發現上述類別的問題」，不要硬湊
```

---

## 4. 範本二：build / test 失敗自動分診

韌體 CI 的失敗 log 又長又難讀（linker error、section overflow、
測試在 QEMU 裡 hang）。讓 Claude 在失敗時自動讀 log、留一則根因分析，
工程師打開 PR 就能看到方向。

完整檔案：[`templates/github-actions/claude-build-triage.yml`](../../templates/github-actions/claude-build-triage.yml)

設計重點：

1. 用 `if: failure()` 只在失敗時跑——成功的 build 不需要 AI。
2. 把 **log 尾段**（通常 200–400 行）與 **PR diff** 一起餵給 Claude。
   根因常常在 diff 裡，log 只是症狀。
3. 要求輸出固定格式：`根因 → 證據（log 行）→ 建議的下一步`。
4. 分診結果**只留言，不自動修**。自動修復是下一階段的事。

### 非 GitHub 的 CI（GitLab / Jenkins）

用 [`templates/scripts/claude-triage.sh`](../../templates/scripts/claude-triage.sh)，
在 pipeline 的 `after_script` 或 post-failure step 呼叫即可，
腳本內部就是第 2.2 節的 headless 呼叫。

---

## 5. 進階：讓 Claude 在 CI 裡修東西（第三階段才做）

當唯讀整合穩定運作一段時間後，可以開放有限的寫入權限，
典型場景：`@claude 修一下這個 CI 失敗`（透過 claude-code-action 的
interactive mode）。此時的護欄：

1. **永遠在 feature branch 工作**，由 branch protection 擋住 main。
2. **修完必須在 CI 環境裡重跑 build + 測試**，過了才算修好——
   把驗證指令寫進 prompt：「修復後執行 `make test`，全綠才能 commit」。
3. `--allowedTools` 限縮 Bash 範圍：`Bash(make:*),Bash(ctest:*),Edit,Read,Grep,Glob`。
4. **修復的 PR 仍然走人工 review**。AI 修 AI 審自己，是反模式。

---

## 6. 反模式清單（每一條都有人踩過）

| 反模式 | 為什麼錯 | 正確做法 |
|--------|----------|----------|
| 讓 Claude 判定 build 是否通過 | 確定性關卡交給機率模型 | build 結果由 exit code 決定，Claude 只解釋失敗 |
| CI 中用 `--dangerously-skip-permissions` 且工具不設白名單 | prompt injection 或幻覺指令可造成破壞 | 拋棄式容器 + 嚴格 `--allowedTools` 二者缺一不可 |
| 一個巨大 prompt 要 Claude「審查所有問題」 | 輸出發散、噪音高 | 列舉具體檢查類別（見第 3 節） |
| 沒有 `--max-turns` | 卡住的 agent 無限燒 token | 唯讀任務 10–15 turns 足夠 |
| API key 寫在 workflow 檔裡 | 洩漏 | 一律用 CI secret |
| 把 HIL 硬體測試交給 Claude 重試到過 | flaky 硬體測試被「重試到綠」掩蓋真 bug | flaky 要修，不是重試；Claude 可以幫你**分析**為何 flaky |
| 跳過 CLAUDE.md 直接上 CI | Claude 每次都重新摸索 build 系統，慢又貴 | 先寫好 CLAUDE.md 再整合 |

---

## 7. 導入路線圖（建議節奏）

```
第 1 週   寫 CLAUDE.md，團隊本機使用 Claude Code，校準 prompt
第 2 週   上線「build 失敗分診」（唯讀、只留言）
第 3-4 週 上線「PR 自動審查」，每週檢討誤報率並調整 prompt
第 2 個月 評估開放 @claude 互動式修復（feature branch + 人工 review）
```

衡量指標：分診留言的「有用率」（工程師認為指對方向的比例）、
PR 審查的誤報率、平均修復時間（MTTR）變化。
有用率低於五成就回頭改 prompt 和 CLAUDE.md，不要急著擴大範圍。
