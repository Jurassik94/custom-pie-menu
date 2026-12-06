"""Pure layout and hit testing, independent of Blender and the graphics driver."""
import math

# Blender's UI_UNIT_Y at 1x interface scale; pie buttons and menu rows use it.
UNIT = 20
VECTORS = {'W': (-1, 0), 'E': (1, 0), 'S': (0, -1), 'N': (0, 1),
           'NW': (-math.sqrt(0.5), math.sqrt(0.5)),
           'NE': (math.sqrt(0.5), math.sqrt(0.5)),
           'SW': (-math.sqrt(0.5), -math.sqrt(0.5)),
           'SE': (math.sqrt(0.5), -math.sqrt(0.5))}
NESTED_KINDS = {'SUBMENU', 'FLYOUT'}


def contains(rect, point):
    x, y, width, height = rect
    return x <= point[0] <= x + width and y <= point[1] <= y + height


def in_triangle(point, a, b, c):
    def side(p, q, r):
        return (p[0] - r[0]) * (q[1] - r[1]) - (q[0] - r[0]) * (p[1] - r[1])
    d1, d2, d3 = side(point, a, b), side(point, b, c), side(point, c, a)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def toward_panel(point, apex, panel):
    """Blender's submenu "safety triangle": is the pointer travelling from ``apex``
    toward the near edge of an open list?"""
    x, y, w, h = panel['rect']
    edge = x if panel['side'] == 'RIGHT' else x + w
    return in_triangle(point, apex, (edge, y - 4), (edge, y + h + 4))


def hit_test(groups, point):
    for group in reversed(groups):
        if group['opacity'] <= 0:
            continue
        for button in reversed(group['buttons']):
            if button['kind'] != 'SEPARATOR' and contains(button['rect'], point):
                return button
    return None


def button_width(item, height, ui_scale, measure):
    if item['kind'] == 'SEPARATOR':
        return 14 * ui_scale
    if item['icon_only']:
        return max(height, 28 * ui_scale)
    width = min(measure(item['name']), 220 * ui_scale) + 16 * ui_scale
    if item['has_icon']:
        width += 20 * ui_scale
    if item['kind'] in NESTED_KINDS:
        width += 14 * ui_scale
    return max(4 * UNIT * ui_scale, width)


def round_corners(rows):
    """Corners (bottom-left, bottom-right, top-right, top-left) of aligned buttons.

    Like Blender's aligned columns, only the outer corners of a block are rounded;
    spacers split a block into separately rounded parts.
    """
    def spacer(row):
        return all(item['kind'] == 'SEPARATOR' for item, _ in row)

    result = []
    for r, row in enumerate(rows):
        top = r == 0 or spacer(rows[r - 1])
        bottom = r == len(rows) - 1 or spacer(rows[r + 1])
        corners = []
        for c, (item, _) in enumerate(row):
            left = c == 0 or row[c - 1][0]['kind'] == 'SEPARATOR'
            right = c == len(row) - 1 or row[c + 1][0]['kind'] == 'SEPARATOR'
            corners.append((bottom and left, bottom and right, top and right, top and left))
        result.append(corners)
    return result


def build_groups(sectors, center, ui_scale, button_scale, boxed, measure):
    groups = []
    height, gap, padding = UNIT * button_scale * ui_scale, 0, (5 if boxed else 0) * ui_scale
    for sector in sectors:
        rows = []
        for item in sector['items']:
            if not rows or not item['inline']:
                rows.append([])
            rows[-1].append((item, button_width(item, height, ui_scale, measure)))
        if not rows:
            continue
        widths = [sum(w for _, w in row) + gap * (len(row) - 1) for row in rows]
        width = max(widths) + 2 * padding
        block_height = len(rows) * height + gap * (len(rows) - 1) + 2 * padding
        dx, dy = VECTORS[sector['direction']]
        distance = sector['distance'] * ui_scale
        x = center[0] + dx * distance - (width if dx < 0 else width / 2 if dx == 0 else 0)
        y = center[1] + dy * distance - (block_height if dy < 0 else block_height / 2 if dy == 0 else 0)
        group = {**sector, 'rect': (x, y, width, block_height), 'buttons': []}
        corners = round_corners(rows)
        for index, row in enumerate(rows):
            by = y + block_height - padding - height - index * (height + gap)
            bx = x + padding
            extra = (width - 2 * padding - widths[index]) / len(row)
            for column, (item, natural) in enumerate(row):
                button = {**item, 'rect': (bx, by, natural + extra, height),
                          'direction': sector['direction'], 'corners': corners[index][column]}
                group['buttons'].append(button)
                bx += natural + extra + gap
        groups.append(group)
    return groups


def build_flyout(items, anchor, side, ui_scale, measure, bounds, margin=8):
    """A vertical Blender-style menu beside its anchor button.

    The first row lines up with the anchor. The list opens on ``side`` ('RIGHT' or
    'LEFT'), flips when there is no room and is always kept inside ``bounds``.
    """
    height, padding, spacer, gap = UNIT * ui_scale, 4 * ui_scale, 7 * ui_scale, 2 * ui_scale
    buttons = [i for i in items if i['kind'] != 'SEPARATOR']
    icon_column = 20 * ui_scale if any(i['has_icon'] for i in buttons) else 0
    arrow_column = 16 * ui_scale if any(i['kind'] in NESTED_KINDS for i in buttons) else 0
    text_width = max([min(measure(i['name']), 320 * ui_scale) for i in buttons] or [0])
    width = max(6 * UNIT * ui_scale, text_width + icon_column + arrow_column + 16 * ui_scale) + 2 * padding
    heights = [spacer if i['kind'] == 'SEPARATOR' else height for i in items]
    total = sum(heights) + 2 * padding
    ax, ay, aw, ah = anchor
    right_x, left_x = ax + aw + gap, ax - width - gap
    if side == 'RIGHT' and right_x + width > bounds[0] - margin and left_x >= margin:
        side = 'LEFT'
    elif side == 'LEFT' and left_x < margin and right_x + width <= bounds[0] - margin:
        side = 'RIGHT'
    x = right_x if side == 'RIGHT' else left_x
    x = max(margin, min(x, bounds[0] - margin - width))
    y = ay + ah + padding - total
    y = max(margin, min(y, bounds[1] - margin - total))
    top = y + total - padding
    rows = []
    for item, row_height in zip(items, heights):
        top -= row_height
        rows.append({**item, 'rect': (x + padding, top, width - 2 * padding, row_height)})
    return {'rect': (x, y, width, total), 'buttons': rows, 'side': side,
            'icon_column': icon_column}


def fit_groups(groups, center, region_width, region_height, margin=12):
    """Move/scale the whole wheel, preserving all directions and relative distances."""
    if not groups:
        return center, 1
    left = min(g['rect'][0] for g in groups)
    bottom = min(g['rect'][1] for g in groups)
    right = max(g['rect'][0] + g['rect'][2] for g in groups)
    top = max(g['rect'][1] + g['rect'][3] for g in groups)
    # Include the center title/marker even when all buttons are in one direction.
    left, bottom = min(left, center[0] - 35), min(bottom, center[1] - 35)
    right, top = max(right, center[0] + 35), max(top, center[1] + 35)
    factor = min(1, max(1, region_width - 2 * margin) / (right - left),
                 max(1, region_height - 2 * margin) / (top - bottom))
    left, bottom = center[0] + (left - center[0]) * factor, center[1] + (bottom - center[1]) * factor
    right, top = center[0] + (right - center[0]) * factor, center[1] + (top - center[1]) * factor
    sx = max(margin - left, min(0, region_width - margin - right))
    sy = max(margin - bottom, min(0, region_height - margin - top))

    def transform(rect):
        x, y, w, h = rect
        return (center[0] + (x - center[0]) * factor + sx,
                center[1] + (y - center[1]) * factor + sy, w * factor, h * factor)

    for group in groups:
        group['rect'] = transform(group['rect'])
        for button in group['buttons']:
            button['rect'] = transform(button['rect'])
    return (center[0] + sx, center[1] + sy), factor
