"""换片几何与影响范围计算。

复用现有投影（proofs.projection）与遮挡（proofs.occlusion）口径：
正面按保存的前后次序，反面水平镜像并交换层序；上层遮片只扣下层笔画。
本模块在其之上为每条具名笔段保留实物出处（片位、修订、笔序号），
并计算换片窗口的三类影响段与原签接续结论。
"""
from dataclasses import dataclass
from fractions import Fraction

from assembly.placement import Face, placements_for_face
from patterns.geometry import Stroke
from patterns.storage import get_revision
from proofs.occlusion import visible_fragments
from proofs.projection import _project_mask, _project_point
from swap.models import SegmentKind


class SwapGeometryError(ValueError):
    pass


@dataclass(frozen=True)
class StrokeView:
    """一条具名实际笔段在某一面观察坐标下的视图。"""

    key: str                 # 全局具名键：片位:修订号:笔序号
    slot: str
    revision_id: int
    pattern: str
    stroke_index: int
    face: str
    stroke: Stroke           # 该面观察坐标下的投影整笔（分数点）
    fragments: tuple         # VisibleSegment 序列
    masks: tuple             # 该层在该面的遮片

    @property
    def visible(self):
        return bool(self.fragments)


def stroke_key(slot, revision_id, stroke_index):
    return f'{slot}:{revision_id}:{stroke_index}'


def _project_stroke(stroke, placement, face):
    return Stroke(
        _project_point(stroke.start, placement, face),
        _project_point(stroke.end, placement, face),
    )


def enumerate_face_strokes(db, layout, face):
    """枚举某一面上各片位的具名笔段及露/遮残段。"""
    face = Face(face)
    ordered = placements_for_face(layout.placements, face)
    top_placement = ordered[0]
    top_revision = get_revision(db, top_placement.revision_id)
    if top_revision is None:
        raise SwapGeometryError(f'找不到修订 {top_placement.revision_id}')
    # 与 compose_face 一致：只有顶层的遮片扣下层笔画。
    blocking_masks = tuple(
        _project_mask(item, top_placement, face) for item in top_revision.masks
    )
    views = []
    for placement in ordered:
        revision = get_revision(db, placement.revision_id)
        if revision is None:
            raise SwapGeometryError(f'找不到修订 {placement.revision_id}')
        strokes = tuple(_project_stroke(item, placement, face) for item in revision.strokes)
        applied_masks = () if placement.slot == top_placement.slot else blocking_masks
        for index, stroke in enumerate(strokes):
            fragments = visible_fragments(stroke, applied_masks)
            views.append(StrokeView(
                stroke_key(placement.slot, placement.revision_id, index),
                placement.slot, placement.revision_id, revision.pattern, index,
                face.value, stroke, fragments, applied_masks,
            ))
    return tuple(views)


def _find_view(views, slot, revision_id, stroke_index):
    wanted = stroke_key(slot, revision_id, stroke_index)
    for view in views:
        if view.key == wanted:
            return view
    raise SwapGeometryError('该面找不到所选具名笔段')


def _fraction_point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SwapGeometryError('端点须为两个坐标')
    try:
        return Fraction(value[0]), Fraction(value[1])
    except (ValueError, TypeError, ZeroDivisionError) as error:
        raise SwapGeometryError('端点坐标须为数值') from error


def _parameter_at(stroke, point):
    """求 point 在投影笔画直线上的参数 t（point 已确认共线）。"""
    x, y = point
    dx = stroke.end.x - stroke.start.x
    dy = stroke.end.y - stroke.start.y
    if dx != 0:
        return (x - stroke.start.x) / dx
    return (y - stroke.start.y) / dy


def _point_on(stroke, t):
    return (
        stroke.start.x + t * (stroke.end.x - stroke.start.x),
        stroke.start.y + t * (stroke.end.y - stroke.start.y),
    )


def _supporting_line(start, end):
    x0, y0 = start
    x1, y1 = end
    if x1 == x0:
        return None, x0
    slope = (y1 - y0) / (x1 - x0)
    return slope, y0 - slope * x0


def _collinear(point, line):
    slope, intercept = line
    x, y = point
    if slope is None:
        return x == intercept
    return y == slope * x + intercept


def _interval_of(stroke, start, end):
    line = _supporting_line((stroke.start.x, stroke.start.y), (stroke.end.x, stroke.end.y))
    for point in (start, end):
        if not _collinear(point, line):
            raise SwapGeometryError('窗口端点须落在所选笔段的直线上')
    t0 = _parameter_at(stroke, start)
    t1 = _parameter_at(stroke, end)
    low, high = sorted((t0, t1))
    if low >= high:
        raise SwapGeometryError('窗口须有正长度')
    if low < 0 or high > 1:
        raise SwapGeometryError('窗口不能超出笔段范围')
    return low, high, line


def _same_line(left, right):
    return _supporting_line((left.start.x, left.start.y), (left.end.x, left.end.y)) == \
        _supporting_line((right.start.x, right.start.y), (right.end.x, right.end.y))


def resolve_window(db, layout, face, target_slot, target_revision_id, target_stroke_index,
                   start, end, source_slot, source_revision_id, source_stroke_index):
    """解析并校验一个换片窗口，返回几何结论。"""
    face = Face(face)
    start, end = _fraction_point(start), _fraction_point(end)
    views = enumerate_face_strokes(db, layout, face)
    target = _find_view(views, target_slot, target_revision_id, target_stroke_index)
    source = _find_view(views, source_slot, source_revision_id, source_stroke_index)
    low, high, line = _interval_of(target.stroke, start, end)

    # 覆盖线同形校验：来源笔段在该面的投影与窗口同一直线、同两端。
    if not _same_line(target.stroke, source.stroke):
        raise SwapGeometryError('覆盖线与窗口不在同一直线，不能同形接续')
    s_low, s_high, _ = _interval_of(source.stroke, start, end)
    if (s_low, s_high) != (low, high):
        raise SwapGeometryError('覆盖线端点须与窗口完全重合')

    # 目标窗口在换片前是否露出（有正长度残段落入窗口）。
    was_visible = _interval_has_visible(target.fragments, low, high, target.stroke)
    # 实物出处是否一致：来源片位即原片，且为同一实际笔段。
    same_physical = (
        source.slot == target.slot
        and source.revision_id == target.revision_id
        and source.stroke_index == target.stroke_index
    )
    # reusable 表示出处一致（同一实物笔段），正面已签露段可保留；
    # 能否“先出纸”另由 service 的跨面回执规则判定。来自另一片则不可接续。
    reusable = same_physical
    return {
        'face': face.value,
        'target': target,
        'source': source,
        'low': low,
        'high': high,
        'line': line,
        'was_visible': was_visible,
        'same_physical': same_physical,
        'reusable': reusable,
    }


def _interval_has_visible(fragments, low, high, stroke):
    for fragment in fragments:
        f_low = _parameter_at(stroke, fragment.start)
        f_high = _parameter_at(stroke, fragment.end)
        if min(high, f_high) > max(low, f_low):
            return True
    return False


def _visible_in_interval(fragments, low, high, stroke):
    """返回窗口 (low, high) 内原本可见的子区间参数列表。"""
    spans = []
    for fragment in fragments:
        f_low = _parameter_at(stroke, fragment.start)
        f_high = _parameter_at(stroke, fragment.end)
        overlap_low, overlap_high = max(low, f_low), min(high, f_high)
        if overlap_high > overlap_low:
            spans.append((overlap_low, overlap_high))
    return spans


def _segment_payload(stroke, t_low, t_high, kind, view, paper):
    start = _point_on(stroke, t_low)
    end = _point_on(stroke, t_high)
    return {
        'kind': kind.value,
        'start': [str(start[0]), str(start[1])],
        'end': [str(end[0]), str(end[1])],
        'stroke': view.key,
        'slot': view.slot,
        'revision_id': view.revision_id,
        'stroke_index': view.stroke_index,
        'paper': paper,
    }


def _complement(spans, low, high):
    """窗口内去掉已露子区间后的补集（即原本被遮的部分）。"""
    result = []
    cursor = low
    for span_low, span_high in sorted(spans):
        if span_low > cursor:
            result.append((cursor, span_low))
        cursor = max(cursor, span_high)
    if cursor < high:
        result.append((cursor, high))
    return result


def window_impact(db, layout, resolved):
    """计算一个窗口在其所在面的三类影响段。

    旧纸（目标笔段）窗口内：
      * 原本露出的正长残段 → 已露旧段；
      * 原本被遮、换片后由新纸覆盖线露出 → 因换片才露出；
    新纸（来源覆盖线）在窗口内的整段：
      * 与旧露段同形同位，来源为另一实物时另计为新增覆盖。
    """
    face = Face(resolved['face'])
    target, source = resolved['target'], resolved['source']
    low, high = resolved['low'], resolved['high']
    segments = []

    visible_spans = _visible_in_interval(target.fragments, low, high, target.stroke)
    for span_low, span_high in visible_spans:
        segments.append(_segment_payload(
            target.stroke, span_low, span_high, SegmentKind.EXISTING, target, 'old',
        ))
    for span_low, span_high in _complement(visible_spans, low, high):
        # 原本被遮：换入新纸覆盖线后才露出。
        segments.append(_segment_payload(
            source.stroke, span_low, span_high, SegmentKind.REVEALED, source, 'new',
        ))

    if not resolved['same_physical']:
        # 同形但来自另一片：覆盖线整体作为新增，旧背签不可接续。
        # 同一实物笔段的换纸不产生新增，只区分已露旧段与换片才露出。
        segments.append(_segment_payload(
            source.stroke, low, high, SegmentKind.ADDED, source, 'new',
        ))

    order = {SegmentKind.ADDED: 0, SegmentKind.EXISTING: 1, SegmentKind.REVEALED: 2}
    segments.sort(key=lambda item: (order[SegmentKind(item['kind'])], item['start'], item['end']))
    return tuple(segments)


def other_face_visibility(db, layout, face, target_slot, target_revision_id, target_stroke_index):
    """返回同一实际笔段在另一面的露出情况，供跨面冲突核对。"""
    opposite = Face(face).opposite()
    views = enumerate_face_strokes(db, layout, opposite)
    try:
        view = _find_view(views, target_slot, target_revision_id, target_stroke_index)
    except SwapGeometryError:
        return None
    return {
        'face': opposite.value,
        'stroke': view.key,
        'visible': view.visible,
        'fragments': [
            {'start': [str(p[0]), str(p[1])], 'end': [str(q[0]), str(q[1])]}
            for p, q in ((segment.start, segment.end) for segment in view.fragments)
        ],
    }
