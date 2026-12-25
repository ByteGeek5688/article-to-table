#!/usr/bin/env bash
# 把 article-to-table 安装到用户级 Skill 目录（~/.workbuddy/skills/）
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/article-to-table"
DEST_ROOT="${HOME}/.workbuddy/skills"
DEST="${DEST_ROOT}/article-to-table"
# 备份必须放在 skills 目录之外：放在目录内会被当作同名 Skill 扫描，技能列表会出现重复条目
BACKUP_ROOT="${HOME}/.workbuddy/skill-backups"

if [ ! -f "${SRC_DIR}/SKILL.md" ]; then
  echo "错误：未找到 ${SRC_DIR}/SKILL.md" >&2
  exit 1
fi

mkdir -p "${DEST_ROOT}"
if [ -d "${DEST}" ]; then
  mkdir -p "${BACKUP_ROOT}"
  BACKUP="${BACKUP_ROOT}/article-to-table.$(date +%Y%m%d%H%M%S)"
  mv "${DEST}" "${BACKUP}"
  echo "已存在旧版本，已备份到 ${BACKUP}"
fi

# 复制时排除系统文件
mkdir -p "${DEST}"
(cd "${SRC_DIR}" && find . -type f ! -name '.DS_Store' -print0 | while IFS= read -r -d '' f; do
  mkdir -p "${DEST}/$(dirname "$f")"
  cp "$f" "${DEST}/$f"
done)

echo "已安装到 ${DEST}"
echo "文件清单："
find "${DEST}" -type f | sed "s|${DEST}/|  |"
echo
echo "请重启 WorkBuddy（或在技能管理中刷新）以识别新 Skill。"
