#!/usr/bin/env python
# -*- coding: utf-8 -*-
'''把 docs/corpus/ 下的 Markdown 语料渲染成真实 PDF，写入 data/knowledge/。

为什么要有这个脚本：W6 检查点要求「RAG 能对知识库 PDF 检索增强问答」，而 PDF 是
二进制，既不该手工塞进仓库，也不该让「拿到副本的人」无从复现。所以仓库只存 Markdown
源（可读、可 diff）+ 本脚本，跑一次就能得到同样的 PDF。

实现走 chromium 的无头打印，而不是手写 PDF 对象：
- 手写 Type0 字体要自己造 ToUnicode CMap，中文文本层极易变成不可提取的乱码；
- chromium 打印出来的 PDF 带 ToUnicode，pypdf 能正确取出中文（实测见笔记 2026-12-14）。

已知坑（脚本里已处理/已记录）：
- Noto CJK 系列渲染中文时，文本层会把部分汉字写成「康熙部首」码位（如 支→⽀），
  导致关键词检索假阴性。归一化放在 rag_retriever.load_document 的 PDF 分支，
  本脚本不重复处理——直接拿 pypdf 读这里的产物仍会看到部首字符，这是源头的字库行为。
- chromium 在无 dbus 的容器里会刷 ERROR 日志，不影响产物，所以屏蔽 stderr。

用法：
    python scripts/make_pdf_corpus.py                 # 转全部源
    python scripts/make_pdf_corpus.py after-sales-handbook   # 只转一份
'''

from __future__ import annotations

import html
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / 'docs' / 'corpus'
OUTPUT_DIR = ROOT / 'data' / 'knowledge'

CHROMIUM_CANDIDATES = (
    'chromium',
    'chromium-browser',
    'google-chrome',
    'google-chrome-stable',
    '/usr/local/bin/chromium',
    'chrome',
)

PAGE_CSS = '''
@page { size: A4; margin: 18mm 16mm; }
body {
    font-family: "AR PL UMing CN", "WenQuanYi Zen Hei", "Noto Serif CJK SC", serif;
    font-size: 11pt; line-height: 1.65; color: #1a1a1a;
}
h1 { font-size: 17pt; margin: 0 0 10pt 0; border-bottom: 1.5pt solid #333; padding-bottom: 6pt; }
h2 { font-size: 13pt; margin: 16pt 0 6pt 0; }
p  { margin: 6pt 0; text-align: justify; }
ul { margin: 4pt 0 4pt 0; padding-left: 18pt; }
li { margin: 3pt 0; }
'''


def find_chromium() -> str:
    '''按候选名找 chromium，找不到抛 RuntimeError。'''
    for name in CHROMIUM_CANDIDATES:
        hit = shutil.which(name)
        if hit:
            return hit
    raise RuntimeError('未找到 chromium / chrome，无法打印 PDF')


def render_inline(text: str) -> str:
    '''只处理转义，不解析粗体/行内代码——语料是给人看也给机器读的，够用就好。'''
    return html.escape(text.strip(), quote=False)


def markdown_to_html(markdown: str, title: str) -> str:
    '''极简 Markdown → HTML：支持 # / ## 标题、- 列表、普通段落。

    刻意不做完整解析：语料由我们自己维护，用不到的语法不实现，免得引入解析器依赖。
    '''
    body: list[str] = []
    in_list = False
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if not line:
            if in_list:
                body.append('</ul>')
                in_list = False
            continue
        if line.startswith('## '):
            if in_list:
                body.append('</ul>')
                in_list = False
            body.append('<h2>' + render_inline(line[3:]) + '</h2>')
        elif line.startswith('# '):
            if in_list:
                body.append('</ul>')
                in_list = False
            body.append('<h1>' + render_inline(line[2:]) + '</h1>')
        elif line.startswith('- '):
            if not in_list:
                body.append('<ul>')
                in_list = True
            body.append('<li>' + render_inline(line[2:]) + '</li>')
        else:
            if in_list:
                body.append('</ul>')
                in_list = False
            body.append('<p>' + render_inline(line) + '</p>')
    if in_list:
        body.append('</ul>')
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<title>' + html.escape(title, quote=False) + '</title>'
        '<style>' + PAGE_CSS + '</style></head><body>'
        + '\n'.join(body) + '</body></html>'
    )


def convert_one(markdown_path: Path, chromium: str) -> Path:
    '''单份 Markdown → PDF，返回产物路径。'''
    title = markdown_path.stem
    page = markdown_to_html(markdown_path.read_text(encoding='utf-8'), title)
    html_path = OUTPUT_DIR / (title + '.html')
    pdf_path = OUTPUT_DIR / (title + '.pdf')
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    html_path.write_text(page, encoding='utf-8')
    cmd = [
        chromium,
        '--headless',
        '--no-sandbox',
        '--disable-gpu',
        '--no-pdf-header-footer',
        '--print-to-pdf=' + str(pdf_path),
        html_path.as_uri(),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=180,
        env=dict(os.environ, HOME=os.environ.get('HOME', str(ROOT))),
    )
    html_path.unlink()  # 中间产物不留：html 只是打印用的临时壳
    if proc.returncode != 0 or not pdf_path.exists():
        raise RuntimeError(
            'PDF 生成失败：' + markdown_path.name
            + '；返回码 ' + str(proc.returncode)
            + '；stderr ' + (proc.stderr or '')[-500:]
        )
    return pdf_path


def main(argv: list[str]) -> int:
    if not SOURCE_DIR.exists():
        print('语料源目录不存在：' + str(SOURCE_DIR))
        return 1
    sources = sorted(SOURCE_DIR.glob('*.md'))
    if not sources:
        print('语料源目录里没有 .md：' + str(SOURCE_DIR))
        return 1
    if argv:
        wanted = [a.strip() for a in argv]
        picked = [p for p in sources if p.stem in wanted]
        missing = [w for w in wanted if w not in {p.stem for p in sources}]
        if missing:
            print('找不到源文件：' + ', '.join(missing))
            return 1
        sources = picked

    chromium = find_chromium()
    print('chromium ：' + chromium)
    print('源目录   ：' + str(SOURCE_DIR))
    print('输出目录 ：' + str(OUTPUT_DIR))
    for src in sources:
        pdf = convert_one(src, chromium)
        size = pdf.stat().st_size
        print('生成 ' + pdf.name + '  ' + str(size) + ' 字节  （源 ' + src.name + '）')
    print('完成：' + str(len(sources)) + ' 份')

    # 顺手校验：pypdf 在装的情况下直接读一遍，确认页数和文本层非空
    try:
        from pypdf import PdfReader
    except ImportError:
        print('提示：未安装 pypdf，跳过文本层校验（pip install pypdf 后可校验）')
        return 0
    for src in sources:
        reader = PdfReader(str(OUTPUT_DIR / (src.stem + '.pdf')))
        text = ''.join((page.extract_text() or '') for page in reader.pages)
        print(
            '校验 ' + src.stem + '.pdf  页数 ' + str(len(reader.pages))
            + '  提取字符 ' + str(len(text.strip())) + '  文本层'
            + ('非空' if text.strip() else '为空')
        )
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
