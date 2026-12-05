# -*- coding: utf-8 -*-
"""极简 Markdown → HTML（够用即止，零依赖）。

- 支持标题、段落、有序/无序列表、表格、围栏代码、引用、分隔线、行内代码/加粗/链接
- 允许少量 HTML 标签原样输出（池内【自拟】标注使用 <u>…</u>）
- 相对链接改写为 SPA 路由 #doc=<池内相对路径>
"""
from __future__ import annotations

import html
import os
import posixpath
import re
from urllib.parse import quote

ALLOWED_TAGS = ('u', 'b', 'i', 'em', 'strong', 'br', 'sup', 'sub', 'kbd', 'mark')

RE_FENCE = re.compile(r'^(`{3,})[ \t]*([\w-]*)[ \t]*$')


def _is_close(s: str, marks: int) -> bool:
    """闭合围栏：同字符、个数不少于开启行（4 反引号可包住内部的 3 反引号示例）。"""
    m = re.match(r'^(`{3,})[ \t]*$', s.strip())
    return bool(m) and len(m.group(1)) >= marks
RE_H = re.compile(r'^(#{1,6})\s+(.*)$')
RE_UL = re.compile(r'^\s*[-*+]\s+(.*)$')
RE_OL = re.compile(r'^\s*(\d+)[.)]\s+(.*)$')
RE_HR = re.compile(r'^\s*([-*_])\1{2,}\s*$')
RE_TABLE_SEP = re.compile(r'^\s*\|?[\s:\-|]+\|[\s:\-|]*$')


def esc(s: str) -> str:
    s = html.escape(s, quote=False)
    for tag in ALLOWED_TAGS:
        s = re.sub(rf'&lt;(/?){tag}((?:\s[^&]*?)?)&gt;', rf'<\1{tag}\2>', s, flags=re.I)
    return s


def slug(text: str) -> str:
    t = re.sub(r'<[^>]+>', '', text)
    t = re.sub(r'[^\w\u4e00-\u9fff]+', '-', t).strip('-')
    return t.lower() or 'h'


def resolve_link(target: str, base_dir: str) -> str:
    if re.match(r'^[a-zA-Z]+://', target) or target.startswith('#'):
        return target
    path = posixpath.normpath(posixpath.join(base_dir, target)) if base_dir else target
    if path.endswith('.md'):
        return '#doc=' + quote(path)
    return '#file=' + quote(path)


def inline(s: str, base_dir: str) -> str:
    s = esc(s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<!\*)\*([^*\n]+)\*(?!\*)', r'<em>\1</em>', s)
    s = re.sub(r'~~([^~]+)~~', r'<del>\1</del>', s)

    def link(m):
        text, href = m.group(1), m.group(2)
        return f'<a href="{html.escape(resolve_link(href, base_dir))}">{text}</a>'

    s = re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)', link, s)
    # 裸路径：`D:\...` 已被行内代码包住，不处理
    return s


def render(md: str, base_dir: str = '') -> str:
    lines = md.replace('\r\n', '\n').split('\n')
    out, i, n = [], 0, len(lines)
    headings = []
    while i < n:
        line = lines[i]
        # 围栏代码
        m = RE_FENCE.match(line.strip())
        if m:
            marks = len(m.group(1))
            lang = m.group(2)
            i += 1
            buf = []
            while i < n and not _is_close(lines[i], marks):
                buf.append(lines[i])
                i += 1
            i += 1
            code = html.escape('\n'.join(buf))
            cls = f' class="lang-{lang}"' if lang else ''
            out.append(f'<pre><code{cls}>{code}</code></pre>')
            continue
        # 标题
        m = RE_H.match(line)
        if m:
            lv = len(m.group(1))
            txt = inline(m.group(2).strip(), base_dir)
            sid = slug(m.group(2))
            headings.append({'level': lv, 'text': re.sub(r'<[^>]+>', '', txt), 'id': sid})
            out.append(f'<h{lv} id="{sid}">{txt}</h{lv}>')
            i += 1
            continue
        # 表格
        if line.strip().startswith('|') and i + 1 < n and RE_TABLE_SEP.match(lines[i + 1]):
            header = [c.strip() for c in line.strip().strip('|').split('|')]
            i += 2
            rows = []
            while i < n and lines[i].strip().startswith('|'):
                rows.append([c.strip() for c in lines[i].strip().strip('|').split('|')])
                i += 1
            th = ''.join(f'<th>{inline(c, base_dir)}</th>' for c in header)
            body = ''.join('<tr>' + ''.join(f'<td>{inline(c, base_dir)}</td>' for c in r) + '</tr>' for r in rows)
            out.append(f'<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>')
            continue
        # 分隔线
        if RE_HR.match(line):
            out.append('<hr/>')
            i += 1
            continue
        # 引用
        if line.strip().startswith('>'):
            buf = []
            while i < n and lines[i].strip().startswith('>'):
                buf.append(re.sub(r'^\s*>\s?', '', lines[i]))
                i += 1
            out.append('<blockquote>' + render('\n'.join(buf), base_dir) + '</blockquote>')
            continue
        # 列表
        if RE_UL.match(line) or RE_OL.match(line):
            ordered = bool(RE_OL.match(line))
            tag = 'ol' if ordered else 'ul'
            items = []
            while i < n and (RE_UL.match(lines[i]) or RE_OL.match(lines[i])):
                mm = RE_OL.match(lines[i]) if ordered else RE_UL.match(lines[i])
                if not mm:
                    break
                items.append(inline(mm.group(mm.lastindex), base_dir))
                i += 1
                # 续行
                while i < n and lines[i].startswith('  ') and lines[i].strip() and not RE_UL.match(lines[i]) and not RE_OL.match(lines[i]):
                    items[-1] += ' ' + inline(lines[i].strip(), base_dir)
                    i += 1
            out.append(f'<{tag}>' + ''.join(f'<li>{x}</li>' for x in items) + f'</{tag}>')
            continue
        # 空行
        if not line.strip():
            i += 1
            continue
        # 段落
        buf = []
        while i < n and lines[i].strip() and not RE_H.match(lines[i]) and not lines[i].strip().startswith(('|', '>')) \
                and not RE_UL.match(lines[i]) and not RE_OL.match(lines[i]) and not RE_HR.match(lines[i]) \
                and not RE_FENCE.match(lines[i].strip()):
            buf.append(lines[i])
            i += 1
        if not buf:  # 兜底：任何未被上面分支吃掉的行也必须推进，避免死循环
            buf = [lines[i]]
            i += 1
        out.append('<p>' + '<br/>'.join(inline(b, base_dir) for b in buf) + '</p>')
    return '\n'.join(out)


def outline(md: str) -> list[dict]:
    res = []
    marks = 0          # 0 = 不在围栏里；>0 = 当前围栏的反引号个数
    for line in md.splitlines():
        if not marks:
            m = RE_FENCE.match(line.strip())
            if m:
                marks = len(m.group(1))
                continue
        else:
            if _is_close(line, marks):
                marks = 0
            continue
        m = RE_H.match(line)
        if m:
            txt = re.sub(r'<[^>]+>|[*`]', '', m.group(2)).strip()
            res.append({'level': len(m.group(1)), 'text': txt, 'id': slug(m.group(2))})
    return res
