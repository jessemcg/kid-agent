"""Render structured Markdown tokens into native text. No URI activation."""
import re
from markdown_it import MarkdownIt

from .answer_tables import box_table

PARSER = MarkdownIt('commonmark', {'html': False, 'linkify': False, 'typographer': False}).enable('table')
PARSER.block.ruler.before('table', 'box_table', box_table, {'alt': ['paragraph']})
CITATION = re.compile(r'[ \t]*\[\d{1,3}(?:\s*[,–-]\s*\d{1,3})*\]')
URL = re.compile(r'\b(?:https?://|www\.)[^\s<>]+', re.I)


def parts(markdown, *, tables=None):
    """Return readable spans and optionally collect table cell character ranges."""
    out, tags, lists = [], [], []
    offset = 0
    def add(value, *extra):
        nonlocal offset
        if value:
            offset += len(value)
            out.append((value, tuple(dict.fromkeys([*tags, *extra]))))
    def apply(tok):
        t = tok.type
        if t in ('text', 'code_inline'):
            val = URL.sub('', tok.content)
            if t == 'text':
                val = CITATION.sub('', val)
            add(val, *(['code'] if t == 'code_inline' else []))
        elif t == 'inline':
            for child in tok.children or ():
                apply(child)
        elif t in ('softbreak', 'hardbreak'):
            add('\n')
        elif t in ('image', 'html_block', 'html_inline'):
            pass
        elif t in ('fence', 'code_block'):
            add(tok.content.rstrip() + '\n\n', 'code')
        elif t in ('bullet_list_open', 'ordered_list_open'):
            lists.append(None if t == 'bullet_list_open' else int(tok.attrGet('start') or 1))
        elif t in ('bullet_list_close', 'ordered_list_close'):
            lists.pop()
            if not lists:
                add('\n')
        elif t == 'list_item_open':
            value = lists[-1]
            add('   ' * (len(lists)-1) + ('• ' if value is None else f'{value}. '))
            if value is not None:
                lists[-1] += 1
        elif t in ('paragraph_close', 'heading_close'):
            if t == 'heading_close' and 'heading' in tags:
                tags.remove('heading')
            add('\n' if lists else '\n\n')
        elif t in ('heading_open', 'strong_open', 'em_open', 'blockquote_open'):
            tags.append({'heading_open': 'heading', 'strong_open': 'strong', 'em_open': 'em', 'blockquote_open': 'quote'}[t])
        elif t in ('strong_close', 'em_close', 'blockquote_close'):
            tag = {'strong_close': 'strong', 'em_close': 'em', 'blockquote_close': 'quote'}[t]
            if tag in tags:
                tags.remove(tag)
        elif t == 'hr':
            add('―――\n\n')
    def table(rows):
        start = offset
        ranges = []
        for i, row in enumerate(rows):
            if i:
                add('\n')
            cells = []
            for j, inline in enumerate(row):
                if j:
                    add('\t')
                a = offset
                apply(inline)
                cells.append((a, offset))
            ranges.append(cells)
        if tables is not None:
            tables.append((start, offset, ranges))
        add('\n\n')

    tokens = iter(PARSER.parse(markdown))
    for token in tokens:
        if token.type == 'table_open':
            rows = []
            for child in tokens:
                if child.type == 'table_close':
                    break
                if child.type == 'tr_open':
                    rows.append([])
                elif child.type == 'inline':
                    rows[-1].append(child)
            table(rows)
        elif token.type == 'box_table':
            table([[PARSER.parseInline(cell)[0] for cell in row] for row in token.meta['rows']])
        else:
            apply(token)
    return out


def tag_buffer(buffer):
    from gi.repository import Pango
    buffer.create_tag('heading', weight=Pango.Weight.BOLD, scale=1.32)
    buffer.create_tag('strong', weight=Pango.Weight.BOLD)
    buffer.create_tag('em', style=Pango.Style.ITALIC)
    buffer.create_tag('quote', left_margin=22, style=Pango.Style.ITALIC)
    buffer.create_tag('code', family='monospace')


def append(buffer, spans):
    for line, tags in spans:
        buffer.insert_with_tags_by_name(buffer.get_end_iter(), line, *tags)
