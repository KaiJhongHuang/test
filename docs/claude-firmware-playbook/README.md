# Claude 韌體開發實戰手冊（Firmware Playbook）

> 針對在 Linux 環境下開發韌體、並使用 Claude Code 的工程師，
> 提供「CI 流程整合」與「解 bug 流程」兩大主題的教科書級入門範本。

## 這份手冊是什麼

頂尖韌體團隊使用 AI 工具的共同特徵不是「讓 AI 寫更多程式」，
而是把 AI 放進**有護欄的流程**裡：

1. **確定性的關卡（deterministic gates）永遠由工具負責** ——
   編譯、單元測試、靜態分析（cppcheck / clang-tidy / MISRA checker）、
   binary size 檢查。這些關卡的結果不該由 AI 判定。
2. **Claude 負責「需要理解語意」的工作** ——
   code review、build log 根因分析、測試缺口分析、回歸風險評估。
3. **AI 的輸出永遠是建議（advisory），不是裁決** ——
   除非有測試證明，否則不直接採信。

本手冊所有範本都依照這三個原則設計。

## 目錄

| 文件 | 內容 |
|------|------|
| [01-ci-integration.md](01-ci-integration.md) | 把 Claude 納入 CI 流程：架構、PR 自動審查、build 失敗自動分診、護欄設計 |
| [02-debugging-workflow.md](02-debugging-workflow.md) | 用 Claude 解 bug 的標準流程：重現 → 蒐證 → 假設 → 驗證 → 修復 → 回歸 |

## 可直接複製的範本

| 範本 | 用途 |
|------|------|
| [`templates/CLAUDE.md.example`](../../templates/CLAUDE.md.example) | 韌體專案的 `CLAUDE.md` 範本（放在 repo 根目錄） |
| [`templates/github-actions/claude-pr-review.yml`](../../templates/github-actions/claude-pr-review.yml) | PR 自動審查 workflow |
| [`templates/github-actions/claude-build-triage.yml`](../../templates/github-actions/claude-build-triage.yml) | build 失敗時自動分析根因並留言 |
| [`templates/scripts/claude-triage.sh`](../../templates/scripts/claude-triage.sh) | 通用 CI（GitLab CI / Jenkins）用的 headless 腳本 |

## 前置準備（5 分鐘）

```bash
# 1. 安裝 Claude Code（Linux）
curl -fsSL https://claude.ai/install.sh | bash

# 2. 登入（互動式使用）或設定 API key（CI 使用）
claude            # 第一次執行會引導登入
export ANTHROPIC_API_KEY=sk-ant-...   # CI 環境用 secret 注入，不要寫進 repo

# 3. 在專案根目錄建立 CLAUDE.md（用本手冊的範本改）
cp templates/CLAUDE.md.example CLAUDE.md
```

`CLAUDE.md` 是整套流程的地基：Claude 每次啟動都會讀它。
韌體專案的 `CLAUDE.md` 至少要寫清楚 **build / flash / test 指令、
目標 MCU 與記憶體限制、不可碰的程式碼區域**，
否則 Claude 在 CI 裡會浪費回合數摸索環境。
