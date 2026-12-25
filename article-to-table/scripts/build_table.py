#!/usr/bin/env python3
"""把表格规格 JSON 渲染为 Markdown / CSV / JSON / XLSX。

纯标准库实现（XLSX 由 zipfile + XML 直接写出），不依赖 openpyxl 等第三方库。

表格规格 JSON（唯一中间产物，提取阶段必须产出）：
{
  "source": {"title": "…", "origin": "…", "paragraph_count": 12, "char_count": 3400},
  "article_type": "news",
  "tables": [
    {
      "id": "T1",
      "title": "核心事件时间线",
      "pattern": "timeline",
      "purpose": "按时间还原事件经过",
      "columns": ["时间", "事件", "关键数据", "出处"],
      "rows": [["2024-03-01", "发布新品", "售价 199 美元", "P3"]],
      "derived_columns": [],
      "notes": "时间为原文给出的日期"
    }
  ],
  "summary": "…"
}

用法：
    python3 build_table.py spec.json --format md
    python3 build_table.py spec.json --format csv --out out.csv
    python3 build_table.py spec.json --format xlsx --out out.xlsx
    python3 build_table.py spec.json --format md --sort-by 时间 --order asc
    python3 build_table.py spec.json --format md --top-n 10
    python3 build_table.py spec.json --format json --tables T2
"""

import argparse
import csv
import io
import json
import re
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

NOT_MENTIONED = "原文未提及"
TO_CONFIRM = "待确认"
NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
DATE_RE = re.compile(r"^(\d{4})[-/年](\d{1,2})?[-/月]?(\d{1,2})?日?")
IMPORTANCE = {"高": 3, "中": 2, "低": 1, "高优": 3, "重要": 3, "一般": 2, "次要": 1}


# ----------------------------- 通用处理 -----------------------------


def load_spec(path: Path) -> dict:
    try:
        spec = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"规格 JSON 解析失败: {e}")
    if not isinstance(spec, dict) or "tables" not in spec:
        sys.exit("规格 JSON 缺少 tables 字段")
    for t in spec["tables"]:
        if not t.get("columns") or not isinstance(t.get("rows"), list):
            sys.exit(f"表格 {t.get('id')} 缺少 columns 或 rows")
    return spec


def select_tables(spec: dict, ids: str):
    if not ids:
        return spec["tables"]
    wanted = [x.strip() for x in ids.split(",") if x.strip()]
    picked = [t for t in spec["tables"] if t.get("id") in wanted]
    missing = [i for i in wanted if i not in {t.get("id") for t in picked}]
    if missing:
        sys.exit(f"未找到表格: {', '.join(missing)}")
    return picked


def sort_key(value: str):
    v = str(value).strip()
    if v in IMPORTANCE:
        return (0, IMPORTANCE[v], "")
    if NUM_RE.match(v.replace(",", "")):
        return (1, float(v.replace(",", "")), "")
    m = DATE_RE.match(v)
    if m:
        y = int(m.group(1))
        mo = int(m.group(2) or 1)
        d = int(m.group(3) or 1)
        return (2, (y, mo, d), "")
    return (3, 0, v)


def apply_view(tables, sort_by: str, order: str, top_n: int):
    out = []
    for t in tables:
        cols = t["columns"]
        rows = list(t["rows"])
        if sort_by:
            if sort_by not in cols:
                sys.exit(f"表格 {t.get('id')} 没有列「{sort_by}」，可排序列: {', '.join(cols)}")
            idx = cols.index(sort_by)
            rows.sort(key=lambda r: sort_key(r[idx] if idx < len(r) else ""), reverse=(order == "desc"))
        if top_n and top_n > 0:
            rows = rows[:top_n]
        new_t = dict(t)
        new_t["rows"] = rows
        out.append(new_t)
    return out


def md_cell(value) -> str:
    text = "" if value is None else str(value)
    text = text.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")
    return text.strip() or NOT_MENTIONED


# ----------------------------- Markdown -----------------------------


def render_markdown(spec, tables, with_summary=True, with_notes=True) -> str:
    lines = []
    src = spec.get("source", {})
    if src.get("title"):
        lines.append(f"# {src['title']}")
        lines.append("")
    for i, t in enumerate(tables, 1):
        lines.append(f"## 表{i}：{t.get('title', t.get('id', ''))}")
        if t.get("purpose"):
            lines.append(f"*{t['purpose']}*")
        lines.append("")
        cols = t["columns"]
        lines.append("| " + " | ".join(md_cell(c) for c in cols) + " |")
        lines.append("|" + "|".join(["---"] * len(cols)) + "|")
        for row in t["rows"]:
            cells = [md_cell(row[j]) if j < len(row) else NOT_MENTIONED for j in range(len(cols))]
            lines.append("| " + " | ".join(cells) + " |")
        lines.append("")
        if with_notes and t.get("notes"):
            lines.append(f"> 说明：{t['notes']}")
            lines.append("")
    if with_summary and spec.get("summary"):
        lines.append("## 小结")
        lines.append("")
        lines.append(spec["summary"])
        lines.append("")
    lines.append(
        "> 标注约定：「原文未提及」= 原文没有该信息；「待确认」= 原文表述存在歧义；"
        "「AI分析」= 非原文事实的分析结论；出处列的 P 编号对应原文段落。"
    )
    return "\n".join(lines)


# ----------------------------- CSV -----------------------------


def render_csv(spec, tables) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    for i, t in enumerate(tables, 1):
        if len(tables) > 1:
            writer.writerow([f"# 表{i}：{t.get('title', t.get('id', ''))}"])
        writer.writerow(t["columns"])
        for row in t["rows"]:
            writer.writerow([row[j] if j < len(row) else NOT_MENTIONED for j in range(len(t["columns"]))])
        writer.writerow([])
    if spec.get("summary"):
        writer.writerow(["# 小结", spec["summary"]])
    return buf.getvalue()


# ----------------------------- XLSX（纯标准库） -----------------------------


def col_letter(idx: int) -> str:
    s = ""
    idx += 1
    while idx:
        idx, rem = divmod(idx - 1, 26)
        s = chr(65 + rem) + s
    return s


def sheet_xml(rows, widths, freeze=True) -> str:
    parts = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
    ]
    if freeze:
        parts.append('<sheetViews><sheetView workbookViewId="0">'
                     '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                     '</sheetView></sheetViews>')
    parts.append("<cols>")
    for i, w in enumerate(widths, 1):
        parts.append(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>')
    parts.append("</cols>")
    parts.append("<sheetData>")
    for r_idx, row in enumerate(rows, 1):
        parts.append(f'<row r="{r_idx}">')
        style = 1 if r_idx == 1 else 2
        for c_idx, value in enumerate(row):
            ref = f"{col_letter(c_idx)}{r_idx}"
            text = "" if value is None else str(value)
            if r_idx > 1 and NUM_RE.match(text.replace(",", "")):
                parts.append(f'<c r="{ref}" s="{style}"><v>{escape(text.replace(",", ""))}</v></c>')
            else:
                parts.append(
                    f'<c r="{ref}" t="inlineStr" s="{style}"><is>'
                    f'<t xml:space="preserve">{escape(text)}</t></is></c>'
                )
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


STYLES_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="3">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1">'
    '<alignment vertical="center" wrapText="1"/></xf>'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
    '<alignment vertical="top" wrapText="1"/></xf>'
    '</cellXfs></styleSheet>'
)


def safe_sheet_name(name: str, used: set) -> str:
    clean = re.sub(r"[\[\]:*?/\\]", "_", name).strip() or "Sheet"
    clean = clean[:31]
    base, i = clean, 2
    while clean in used:
        suffix = f"_{i}"
        clean = base[: 31 - len(suffix)] + suffix
        i += 1
    used.add(clean)
    return clean


def display_width(text: str) -> int:
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(text))


def write_xlsx(spec, tables, out_path: Path):
    sheets = []
    used = set()
    for i, t in enumerate(tables, 1):
        cols = t["columns"]
        rows = [cols] + [
            [row[j] if j < len(row) else NOT_MENTIONED for j in range(len(cols))] for row in t["rows"]
        ]
        widths = []
        for c_idx in range(len(cols)):
            longest = max(display_width(r[c_idx]) for r in rows)
            widths.append(min(max(longest + 2, 10), 60))
        sheets.append((safe_sheet_name(f"表{i} {t.get('title', '')}", used), rows, widths))

    info_rows = [["项目", "内容"]]
    src = spec.get("source", {})
    info_rows.append(["原文标题", src.get("title", NOT_MENTIONED)])
    info_rows.append(["原文来源", src.get("origin", NOT_MENTIONED)])
    info_rows.append(["文章类型", spec.get("article_type", NOT_MENTIONED)])
    info_rows.append(["段落数", str(src.get("paragraph_count", NOT_MENTIONED))])
    for t in tables:
        info_rows.append([f"表 {t.get('id', '')}", f"{t.get('title', '')}｜{t.get('purpose', '')}｜{t.get('notes', '')}"])
    if spec.get("summary"):
        info_rows.append(["小结", spec["summary"]])
    info_rows.append(["标注约定", "「原文未提及」= 原文没有该信息；「待确认」= 原文表述有歧义；「AI分析」= 非原文事实的分析结论；出处列 P 编号对应原文段落"])
    info_rows.append(["生成工具", "article-to-table skill"])
    sheets.insert(0, ("说明", info_rows, [18, 100]))

    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    for i in range(1, len(sheets) + 1):
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
    content_types.append("</Types>")

    wb_sheets = "".join(
        f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>'
        for i, (name, _, _) in enumerate(sheets, 1)
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{wb_sheets}</sheets></workbook>"
    )
    rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
    ]
    for i in range(1, len(sheets) + 1):
        rels.append(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{i}.xml"/>'
        )
    rels.append(
        f'<Relationship Id="rId{len(sheets) + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
    )
    rels.append("</Relationships>")

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "".join(content_types))
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook)
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))
        z.writestr("xl/styles.xml", STYLES_XML)
        for i, (_, rows, widths) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml(rows, widths, freeze=True))


# ----------------------------- 入口 -----------------------------


def main():
    ap = argparse.ArgumentParser(description="表格规格 JSON → Markdown/CSV/JSON/XLSX")
    ap.add_argument("spec", help="表格规格 JSON 路径")
    ap.add_argument("--format", choices=["md", "csv", "json", "xlsx"], default="md")
    ap.add_argument("--out", help="输出路径；xlsx 必填")
    ap.add_argument("--tables", help="只输出指定表格 ID，逗号分隔，如 T1,T3")
    ap.add_argument("--sort-by", help="按列名排序")
    ap.add_argument("--order", choices=["asc", "desc"], default="asc")
    ap.add_argument("--top-n", type=int, default=0, help="每个表格只保留前 N 行")
    ap.add_argument("--no-summary", action="store_true")
    ap.add_argument("--no-notes", action="store_true")
    args = ap.parse_args()

    spec = load_spec(Path(args.spec))
    tables = apply_view(select_tables(spec, args.tables), args.sort_by, args.order, args.top_n)

    if args.format == "md":
        payload = render_markdown(spec, tables, not args.no_summary, not args.no_notes)
        if args.out:
            Path(args.out).write_text(payload + "\n", encoding="utf-8")
            print(f"已写入 {args.out}")
        else:
            print(payload)
    elif args.format == "csv":
        payload = render_csv(spec, tables)
        if args.out:
            Path(args.out).write_text(payload, encoding="utf-8-sig")
            print(f"已写入 {args.out}（UTF-8 BOM，可直接用 Excel 打开）")
        else:
            sys.stdout.write(payload)
    elif args.format == "json":
        out = {k: v for k, v in spec.items() if k != "tables"}
        out["tables"] = tables
        payload = json.dumps(out, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(payload + "\n", encoding="utf-8")
            print(f"已写入 {args.out}")
        else:
            print(payload)
    else:
        if not args.out:
            sys.exit("xlsx 格式必须指定 --out")
        write_xlsx(spec, tables, Path(args.out))
        print(f"已写入 {args.out}（{len(tables)} 个数据表 + 1 个说明表）")


if __name__ == "__main__":
    main()
