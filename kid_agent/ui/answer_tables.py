"""Pi's terminal tables as a Markdown block, alongside markdown-it's pipe tables."""
import re


TOP = re.compile(r'┌─+(?:┬─+)+┐')
RULE = re.compile(r'├─+(?:┼─+)+┤')
BOTTOM = re.compile(r'└─+(?:┴─+)+┘')


def box_table(state, start, end, silent):
    def line(n):
        return state.src[state.bMarks[n] + state.tShift[n]:state.eMarks[n]].rstrip()

    top = line(start)
    if state.is_code_block(start) or not TOP.fullmatch(top):
        return False
    columns = top.count('┬') + 1
    rows, row = [], None
    for n in range(start + 1, end):
        if state.sCount[n] < state.blkIndent:
            return False
        value = line(n)
        if value.startswith('│') and value.endswith('│'):
            cells = value[1:-1].split('│')
            if len(cells) != columns:
                return False
            if row is None:
                row = [[] for _ in cells]
                rows.append(row)
            for fragments, cell in zip(row, cells):
                if cell.strip():
                    fragments.append(cell.strip())
        elif row is not None and RULE.fullmatch(value) and value.count('┼') == columns - 1:
            row = None
        elif row is not None and BOTTOM.fullmatch(value) and value.count('┴') == columns - 1:
            if not silent:
                token = state.push('box_table', '', 0)
                token.map = [start, n + 1]
                token.meta['rows'] = [[' '.join(cell) for cell in r] for r in rows]
                state.line = n + 1
            return True
        else:
            break
    return False
