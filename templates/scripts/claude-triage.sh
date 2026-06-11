#!/usr/bin/env bash
# claude-triage.sh — 通用 CI（GitLab CI / Jenkins / 本機）的 build 失敗分診腳本
#
# 用法：
#   ./claude-triage.sh <build_log_path> [base_ref]
#   例：在 GitLab CI 的 after_script 中：
#       - ./scripts/claude-triage.sh build.log origin/main > triage.md
#       然後把 triage.md 貼成 MR comment（用 glab 或 API）。
#
# 前置：
#   - 已安裝 Claude Code（curl -fsSL https://claude.ai/install.sh | bash）
#   - 環境變數 ANTHROPIC_API_KEY 由 CI secret 注入
#
# 護欄：
#   - 唯讀工具白名單（Read/Grep/Glob + git diff/log）
#   - --max-turns 限制回合數
#   - 輸出到 stdout，由呼叫端決定怎麼用（貼 comment、存 artifact）

set -euo pipefail

LOG_FILE="${1:?用法: $0 <build_log_path> [base_ref]}"
BASE_REF="${2:-origin/main}"

if [[ ! -f "$LOG_FILE" ]]; then
    echo "錯誤：找不到 log 檔 $LOG_FILE" >&2
    exit 1
fi

if [[ -z "${ANTHROPIC_API_KEY:-}" ]]; then
    echo "錯誤：未設定 ANTHROPIC_API_KEY（請由 CI secret 注入）" >&2
    exit 1
fi

claude -p "$(cat <<EOF
韌體 CI 建置/測試失敗了。請分診：

1. 讀 ${LOG_FILE}（重點看最後 300 行）
2. 用 git diff ${BASE_REF}...HEAD 看這次改了什麼——根因常在 diff 裡
3. 必要時讀相關原始碼確認（專案脈絡見 CLAUDE.md）

以 Markdown 輸出分診結果，格式固定：

## CI 失敗分診（Claude 自動產生，僅供參考）
**最可能的根因**：<一句話>
**證據**：<引用 log 的具體行 + diff 中的相關變更>
**建議的下一步**：<具體可執行的動作>
**信心**：高/中/低

規則：證據不足就誠實寫「信心：低」並列出需要的額外資訊。
不要修改任何程式碼，只做分析。
EOF
)" \
    --output-format text \
    --max-turns 15 \
    --allowedTools "Read,Grep,Glob,Bash(git diff:*),Bash(git log:*)"
