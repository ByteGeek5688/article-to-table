#!/usr/bin/env python3
"""把网页或本地文件转成干净的可分段纯文本。

纯标准库实现（urllib + html.parser），不依赖任何第三方 API 或库。

用法：
    # 抓取网页正文
    python3 fetch_article.py https://example.com/news/123 --out article.txt

    # 转换本地 HTML
    python3 fetch_article.py page.html --out article.txt

    # 文本文件仅做规范化并输出统计
    python3 fetch_article.py article.md --stats-only

说明：
- 抓取失败（403/超时/需登录）时不要编造内容，直接向用户说明并请求粘贴正文。
- PDF / Word / Excel 等二进制格式本脚本不处理，应改用对应读取工具。
"""

import argparse
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
SKIP_TAGS = {
    "script", "style", "noscript", "svg", "iframe", "canvas", "form",
    "nav", "footer", "header", "aside", "button", "select", "textarea",
}
BLOCK_TAGS = {
    "p", "div", "section", "article", "br", "li", "ul", "ol", "tr", "td", "th",
    "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "table", "figure",
}
HEADING_TAGS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####", "h5": "#####", "h6": "######"}
VOID_TAGS = {
    "br", "img", "meta", "link", "input", "hr", "source", "col", "area",
    "base", "embed", "param", "track", "wbr",
}
# 常见的广告、导航、页脚、推荐等噪声容器
NOISE_ATTR = re.compile(
    r"(^|[\s_-])(ad|ads|advert|banner|promo|sponsor|nav|navbar|menu|footer|header|"
    r"sidebar|side-bar|comment|recommend|related|share|social|breadcrumb|copyright)"
    r"($|[\s_-])",
    re.I,
)


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.stack = []
        self.parts = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in VOID_TAGS:
            if not self.skip_depth and tag in BLOCK_TAGS:
                self.parts.append("\n\n")
            return
        attr_text = " ".join(str(v) for k, v in attrs if k in ("class", "id", "role") and v)
        skip = tag in SKIP_TAGS or bool(NOISE_ATTR.search(attr_text))
        self.stack.append((tag, skip))
        if skip:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag in HEADING_TAGS:
            self.parts.append(f"\n\n{HEADING_TAGS[tag]} ")
        elif tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        idx = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), None)
        if idx is None:
            return
        for _, was_skip in self.stack[idx:]:
            if was_skip:
                self.skip_depth = max(0, self.skip_depth - 1)
        del self.stack[idx:]
        if self.skip_depth:
            return
        if tag in BLOCK_TAGS or tag in HEADING_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if self._in_title:
            if not self.title:
                self.title = data.strip()
            return
        if self.skip_depth:
            return
        text = data.strip()
        if text:
            self.parts.append(text + " ")

    def get_text(self) -> str:
        text = "".join(self.parts)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def fetch_url(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        sys.exit(f"抓取失败：HTTP {e.code} {e.reason}。请让用户直接粘贴正文，不要凭记忆补写内容。")
    except Exception as e:  # noqa: BLE001 - 网络异常种类多，统一提示
        sys.exit(f"抓取失败：{type(e).__name__}: {e}。请让用户直接粘贴正文，不要凭记忆补写内容。")
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def html_to_text(html: str):
    parser = ArticleParser()
    parser.feed(html)
    return parser.title, parser.get_text()


def read_local(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def main():
    ap = argparse.ArgumentParser(description="网页/HTML 转纯文本")
    ap.add_argument("input", help="URL 或本地文件路径")
    ap.add_argument("--out", help="输出文本路径，缺省打印到 stdout")
    ap.add_argument("--timeout", type=int, default=30)
    ap.add_argument("--stats-only", action="store_true", help="只输出统计，不写文件")
    args = ap.parse_args()

    src = args.input
    title = ""
    if re.match(r"^https?://", src, re.I):
        html = fetch_url(src, args.timeout)
        title, text = html_to_text(html)
        origin = src
    else:
        path = Path(src)
        if not path.exists():
            sys.exit(f"文件不存在: {path}")
        if path.suffix.lower() in {".html", ".htm", ".xhtml"}:
            title, text = html_to_text(read_local(path))
        elif path.suffix.lower() in {".txt", ".md", ".markdown", ".csv", ".json"}:
            text = read_local(path)
        else:
            sys.exit(
                f"不支持直接解析 {path.suffix}。PDF/Word/Excel 请先用对应读取工具转成文本，"
                "不要用本脚本硬解二进制。"
            )
        origin = str(path)

    header = ""
    if title:
        head_lines = [ln.strip().lstrip("#").strip() for ln in text.split("\n")[:6]]
        if title not in head_lines:
            header = f"# {title}\n\n"
    body = header + text
    chars = len(re.sub(r"\s+", "", body))
    paras = len([b for b in re.split(r"\n\s*\n", body) if b.strip()])

    if args.stats_only:
        print(f"来源: {origin}\n标题: {title or '(未识别)'}\n字符数(去空白): {chars}\n段落块数: {paras}")
        return

    if args.out:
        Path(args.out).write_text(body + "\n", encoding="utf-8")
        print(f"已写入 {args.out}｜标题: {title or '(未识别)'}｜{chars} 字｜{paras} 块")
    else:
        print(body)


if __name__ == "__main__":
    main()
