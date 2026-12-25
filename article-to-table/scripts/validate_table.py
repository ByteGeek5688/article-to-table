#!/usr/bin/env python3
"""表格规格校验器：把「不准编造」变成可执行的机械检查。

纯标准库实现。校验对象是提取阶段产出的表格规格 JSON + 原文文本。

ERROR（必须修复后才能交付）：
  E1 行列数与列名数量不一致
  E2 单元格为空或使用 N/A、-、未知 等模糊占位（应写「原文未提及」或「待确认」）
  E3 单元格中的数字/日期在原文中找不到（疑似编造或改写）
  E4 单元格中的引号原文表述在原文中找不到（疑似伪造引文）
  E5 出处段落编号不存在
  E6 列名为空或重复

WARN（需在交付说明中解释）：
  W1 表格缺少「出处」列
  W2 某行没有任何出处引用
  W3 完全重复的行
  W4 「原文未提及」占比过高（列设计过宽）
  W5 存在「待确认」单元格
  W6 同一列的日期/数值格式不统一
  W7 原文段落覆盖率偏低（可能漏提取）

用法：
    python3 validate_table.py spec.json --source article.md
    python3 validate_table.py spec.json --source article.md --json report.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import segment_text  # noqa: E402

NOT_MENTIONED = "原文未提及"
TO_CONFIRM = "待确认"
MARKERS = {NOT_MENTIONED, TO_CONFIRM, "—", "不适用"}
BAD_PLACEHOLDERS = {"n/a", "na", "-", "--", "未知", "无", "暂无", "null", "none", "?", "？", "/", "\\"}
ANALYSIS_PREFIX = ("AI分析", "【AI分析】", "推算", "估算", "AI 分析")
SOURCE_COL = re.compile(r"(出处|来源|段落|原文位置|引用)")
NUM_TOKEN = re.compile(r"\d+(?:\.\d+)?")
QUOTED = re.compile(r"「([^」]{2,})」|“([^”]{2,})”|\"([^\"]{2,})\"")
DATE_LIKE = re.compile(r"^\d{4}[-/年]\d{1,2}([-/月]\d{1,2}日?)?$")

FULLWIDTH = str.maketrans("０１２３４５６７８９．％", "0123456789.%")


def norm_text(s: str) -> str:
    return re.sub(r"\s+", "", str(s).translate(FULLWIDTH))


def numeric_variants(token: str):
    out = {token}
    if "." in token:
        out.add(token.rstrip("0").rstrip("."))
        try:
            out.add(str(int(float(token))))
        except ValueError:
            pass
    if token.isdigit():
        stripped = token.lstrip("0")
        out.add(stripped or "0")
        if len(token) == 1:
            out.add("0" + token)
    return {v for v in out if v}


def build_source_index(source_text: str):
    norm = norm_text(source_text)
    tokens = set()
    for m in NUM_TOKEN.finditer(norm):
        tokens |= numeric_variants(m.group(0))
    return norm, tokens


def is_analysis(cell: str) -> bool:
    c = str(cell).strip()
    return any(c.startswith(p) or f"（{p}" in c or f"({p}" in c for p in ANALYSIS_PREFIX)


def main():
    ap = argparse.ArgumentParser(description="表格规格防幻觉校验")
    ap.add_argument("spec", help="表格规格 JSON")
    ap.add_argument("--source", required=True, help="原文文本文件")
    ap.add_argument("--json", help="把报告另存为 JSON")
    ap.add_argument("--quiet", action="store_true", help="只输出结论")
    args = ap.parse_args()

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    src_path = Path(args.source)
    if not src_path.exists():
        sys.exit(f"原文文件不存在: {src_path}")

    seg = segment_text.segment(segment_text.read_text(src_path), str(src_path))
    valid_pids = {p["id"] for p in seg["paragraphs"]}
    norm_source, source_tokens = build_source_index("\n".join(p["text"] for p in seg["paragraphs"]))

    errors, warns, infos = [], [], []
    referenced = set()
    total_cells = 0
    not_mentioned_cells = 0

    for t in spec.get("tables", []):
        tid = t.get("id", "?")
        title = t.get("title", "")
        cols = t.get("columns", [])
        rows = t.get("rows", [])
        derived = set(t.get("derived_columns", []))

        if len(set(cols)) != len(cols):
            errors.append(f"[E6] {tid} 列名重复: {cols}")
        for c in cols:
            if not str(c).strip():
                errors.append(f"[E6] {tid} 存在空列名")

        src_col_idx = [i for i, c in enumerate(cols) if SOURCE_COL.search(str(c))]
        if not src_col_idx:
            warns.append(f"[W1] {tid}「{title}」缺少出处列，用户无法核查")

        seen_rows = set()
        for r_idx, row in enumerate(rows, start=1):
            if len(row) != len(cols):
                errors.append(
                    f"[E1] {tid} 第{r_idx}行有 {len(row)} 个单元格，但列名有 {len(cols)} 个"
                )
            key = tuple(str(x) for x in row)
            if key in seen_rows:
                warns.append(f"[W3] {tid} 第{r_idx}行与前面的行完全重复")
            seen_rows.add(key)

            row_has_source = False
            for c_idx, cell in enumerate(row[: len(cols)]):
                total_cells += 1
                col_name = str(cols[c_idx]) if c_idx < len(cols) else f"#{c_idx}"
                text = "" if cell is None else str(cell).strip()
                loc = f"{tid} 第{r_idx}行「{col_name}」"

                if not text:
                    errors.append(f"[E2] {loc} 为空，应写「{NOT_MENTIONED}」或「{TO_CONFIRM}」")
                    continue
                if text.lower() in BAD_PLACEHOLDERS:
                    errors.append(f"[E2] {loc} 使用了模糊占位「{text}」，应写「{NOT_MENTIONED}」")
                    continue
                if text == NOT_MENTIONED:
                    not_mentioned_cells += 1

                if c_idx in src_col_idx:
                    pids = re.findall(r"P\d+", text)
                    if pids:
                        row_has_source = True
                        for pid in pids:
                            if pid not in valid_pids:
                                errors.append(f"[E5] {loc} 引用了不存在的段落 {pid}")
                            else:
                                referenced.add(pid)
                    continue

                if text in MARKERS or is_analysis(text) or col_name in derived:
                    continue

                for m in NUM_TOKEN.finditer(norm_text(text)):
                    token = m.group(0)
                    if not (numeric_variants(token) & source_tokens):
                        errors.append(
                            f"[E3] {loc} 数字「{token}」在原文中未出现（原文片段：{text[:40]}）"
                        )

                for m in QUOTED.finditer(text):
                    quote = next(g for g in m.groups() if g)
                    if norm_text(quote) not in norm_source:
                        errors.append(f"[E4] {loc} 引文「{quote[:30]}」在原文中未出现")

            if src_col_idx and not row_has_source:
                warns.append(f"[W2] {tid} 第{r_idx}行没有填写任何出处段落编号")

        for c_idx, col_name in enumerate(cols):
            if not re.search(r"(时间|日期|年份|月份)", str(col_name)):
                continue
            shapes = {}
            for row in rows:
                if c_idx >= len(row):
                    continue
                v = str(row[c_idx]).strip()
                if v in MARKERS or not v:
                    continue
                shape = "iso" if DATE_LIKE.match(v) else ("year" if re.match(r"^\d{4}$", v) else "other")
                shapes.setdefault(shape, []).append(v)
            if len(shapes) > 1:
                sample = {k: v[:2] for k, v in shapes.items()}
                warns.append(f"[W6] {tid}「{col_name}」列日期格式不统一: {sample}")

        if rows and cols:
            ratio = sum(1 for r in rows for c in r[: len(cols)] if str(c).strip() == NOT_MENTIONED)
            ratio /= max(1, len(rows) * len(cols))
            if ratio > 0.35:
                warns.append(
                    f"[W4] {tid}「{title}」有 {ratio:.0%} 单元格为「{NOT_MENTIONED}」，"
                    "考虑删掉原文无法支撑的列"
                )
        if any(str(c).strip() == TO_CONFIRM for r in rows for c in r):
            warns.append(f"[W5] {tid} 存在「{TO_CONFIRM}」单元格，交付时需说明歧义来源")

    total_paras = seg["source"]["paragraph_count"]
    body_pids = [p["id"] for p in seg["paragraphs"] if p["type"] == "para"]
    referenced_body = [pid for pid in body_pids if pid in referenced]
    coverage = len(referenced_body) / max(1, len(body_pids))
    unreferenced = [pid for pid in body_pids if pid not in referenced]
    infos.append(
        f"正文 {len(body_pids)} 段，表格引用了 {len(referenced_body)} 段，覆盖率 {coverage:.0%}"
        f"（全文共 {total_paras} 段，含标题 {total_paras - len(body_pids)} 段）"
    )
    if unreferenced:
        sample = "、".join(unreferenced[:12]) + ("…" if len(unreferenced) > 12 else "")
        infos.append(f"未被引用的正文段落：{sample}")
    if coverage < 0.6 and len(body_pids) > 5:
        warns.append(
            f"[W7] 正文覆盖率仅 {coverage:.0%}，未被引用的段落：{'、'.join(unreferenced[:12])}，请确认是否漏提取"
        )

    report = {
        "spec": args.spec,
        "source": args.source,
        "tables": len(spec.get("tables", [])),
        "rows": sum(len(t.get("rows", [])) for t in spec.get("tables", [])),
        "cells": total_cells,
        "not_mentioned_cells": not_mentioned_cells,
        "coverage": round(coverage, 4),
        "errors": errors,
        "warnings": warns,
        "infos": infos,
        "passed": not errors,
    }

    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if not args.quiet:
        print(f"=== 校验 {args.spec} ===")
        print(f"表格 {report['tables']} 个｜数据行 {report['rows']} 行｜单元格 {report['cells']} 个")
        for i in infos:
            print(f"INFO  {i}")
        if errors:
            print(f"\nERROR × {len(errors)}")
            for e in errors:
                print(f"  ✗ {e}")
        if warns:
            print(f"\nWARN × {len(warns)}")
            for w in warns:
                print(f"  ! {w}")
    print(f"\n结论: {'通过' if not errors else '未通过（必须先修复 ERROR）'}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
