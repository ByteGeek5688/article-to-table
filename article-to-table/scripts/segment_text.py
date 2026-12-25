#!/usr/bin/env python3
"""把文章切成带编号的段落，供提取与出处引用使用。

纯标准库实现，无第三方依赖。

核心用途：
1. 给每个段落分配稳定编号（P1、P2…），提取结果才能写「出处」列，方便用户回原文核查。
2. 识别标题行，构建章节范围，便于理解段落之间的逻辑关系。
3. 长文按 --chunk-size 切块（不切断段落），支持分段提取后再合并。

用法：
    # 输出带编号的纯文本（推荐：直接读入上下文做提取）
    python3 segment_text.py article.md --format text

    # 输出结构化 JSON（含章节、统计）
    python3 segment_text.py article.md --format json --out article.seg.json

    # 长文切块，每块不超过 4000 字符
    python3 segment_text.py article.md --format chunks --chunk-size 4000 --out chunks.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

# 标题行判定：Markdown 标题 / 中文序号标题 / 短行且无句末标点
MD_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
CN_HEADING = re.compile(
    r"^\s*(第[一二三四五六七八九十百零\d]+[章节部分篇]"
    r"|[一二三四五六七八九十]+[、.．]"
    r"|（[一二三四五六七八九十]+）"
    r"|\d+[、.．]\s*\S)"
)
SENTENCE_END = "。！？；.!?;：:…"
# 已经是本脚本产出的编号前缀，避免二次编号
ALREADY_NUMBERED = re.compile(r"^\s*P\d+\t")


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u3000", " ")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_blocks(text: str):
    """按空行切分为块；块内多行若都是短行则各自独立成段（适配无空行的网页文本）。"""
    blocks = []
    for raw_block in re.split(r"\n\s*\n", text):
        block = raw_block.strip()
        if not block:
            continue
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if len(lines) > 1 and all(len(ln) <= 60 for ln in lines):
            blocks.extend(lines)
        else:
            blocks.append(" ".join(lines))
    return blocks


def classify(block: str):
    """返回 (type, heading_level, clean_text)。"""
    m = MD_HEADING.match(block)
    if m:
        return "heading", len(m.group(1)), m.group(2).strip()
    if len(block) <= 40 and CN_HEADING.match(block):
        return "heading", 2, block
    if len(block) <= 30 and not any(ch in block for ch in SENTENCE_END):
        return "heading", 3, block
    return "para", 0, block


def segment(text: str, path: str = ""):
    blocks = split_blocks(normalize(text))
    paragraphs = []
    for block in blocks:
        if ALREADY_NUMBERED.match(block):
            raise SystemExit(
                "检测到输入已含 P 编号（如 'P12\t'），请提供原始文章，避免二次编号。"
            )
        ptype, level, clean = classify(block)
        paragraphs.append(
            {
                "id": f"P{len(paragraphs) + 1}",
                "type": ptype,
                "level": level,
                "text": clean,
                "chars": len(clean),
            }
        )

    sections = []
    current = {"heading_id": None, "title": "(无标题开头)", "start": None, "end": None}
    for idx, p in enumerate(paragraphs):
        if p["type"] == "heading":
            if current["start"] is not None:
                current["end"] = paragraphs[idx - 1]["id"]
                sections.append(current)
            current = {
                "heading_id": p["id"],
                "title": p["text"],
                "start": p["id"],
                "end": None,
            }
    if current["start"] is not None:
        current["end"] = paragraphs[-1]["id"] if paragraphs else None
        sections.append(current)

    body_chars = sum(p["chars"] for p in paragraphs if p["type"] == "para")
    return {
        "source": {
            "path": path,
            "paragraph_count": len(paragraphs),
            "heading_count": sum(1 for p in paragraphs if p["type"] == "heading"),
            "char_count": sum(p["chars"] for p in paragraphs),
            "body_char_count": body_chars,
        },
        "paragraphs": paragraphs,
        "sections": sections,
    }


def make_chunks(seg, chunk_size: int):
    """按字符上限聚合段落为块；标题随块携带，块内保留 P 编号。"""
    chunks = []
    buf, buf_chars = [], 0
    last_heading = None

    def flush():
        nonlocal buf, buf_chars
        if not buf:
            return
        chunks.append(
            {
                "chunk_id": f"C{len(chunks) + 1}",
                "para_ids": [p["id"] for p in buf],
                "chars": buf_chars,
                "context_heading": last_heading,
                "text": "\n".join(f"{p['id']}\t{p['text']}" for p in buf),
            }
        )
        buf, buf_chars = [], 0

    for p in seg["paragraphs"]:
        if p["type"] == "heading":
            last_heading = p["text"]
        if buf and buf_chars + p["chars"] > chunk_size:
            flush()
        buf.append(p)
        buf_chars += p["chars"]
    flush()
    return chunks


def render_text(seg) -> str:
    lines = []
    for p in seg["paragraphs"]:
        prefix = f"{p['id']}\t"
        if p["type"] == "heading":
            lines.append(f"{prefix}## {p['text']}")
        else:
            lines.append(f"{prefix}{p['text']}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description="文章分段编号工具")
    ap.add_argument("input", help="文章文件路径（txt / md / 已抓取的纯文本）")
    ap.add_argument("--format", choices=["text", "json", "chunks"], default="text")
    ap.add_argument("--chunk-size", type=int, default=4000, help="chunks 模式下每块字符上限")
    ap.add_argument("--out", help="输出文件路径，缺省打印到 stdout")
    args = ap.parse_args()

    path = Path(args.input)
    if not path.exists():
        sys.exit(f"文件不存在: {path}")

    seg = segment(read_text(path), str(path))

    if args.format == "text":
        payload = render_text(seg)
    elif args.format == "json":
        payload = json.dumps(seg, ensure_ascii=False, indent=2)
    else:
        payload = json.dumps(
            {"source": seg["source"], "chunks": make_chunks(seg, args.chunk_size)},
            ensure_ascii=False,
            indent=2,
        )

    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
        s = seg["source"]
        print(
            f"已写入 {args.out}｜段落 {s['paragraph_count']}｜标题 {s['heading_count']}"
            f"｜正文 {s['body_char_count']} 字"
        )
    else:
        print(payload)


if __name__ == "__main__":
    main()
