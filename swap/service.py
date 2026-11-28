"""换片返修业务规则。

独立于 HTTP 的纯业务写函数；调用方负责 SQLite 写事务的提交与回滚，
与 rework/archive 子系统的事务边界约定保持一致。
"""
import json
from dataclasses import dataclass

from assembly.placement import Face
from assembly.storage import get_layout
from proofs.storage import get_proof
from swap import storage
from swap.engine import (
    SwapGeometryError, _visible_in_interval, enumerate_face_strokes,
    other_face_visibility, resolve_window, window_impact,
)
from swap.models import SegmentKind, SwapStatus, WindowState, draft_data, window_data


class SwapConflict(Exception):
    def __init__(self, message, *, payload=None):
        super().__init__(message)
        self.payload = payload or {}


class SwapInput(ValueError):
    pass


@dataclass(frozen=True)
class StrokeRecord:
    key: str
    slot: str
    revision_id: int
    pattern: str
    stroke_index: int
    face: str
    start: list
    end: list
    visible: bool
    fragments: list
    opposite: dict | None


def _layout(db, work):
    layout = get_layout(db, work)
    if layout is None:
        raise SwapConflict('找不到工作装配')
    return layout


def _point_field(fields, name):
    value = fields.get(name)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as error:
            raise SwapInput(f'{name} 须为 JSON 坐标数组') from error
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SwapInput(f'{name} 须为两个坐标')
    return list(value)


def _integer(fields, name):
    value = fields.get(name)
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.lstrip('+-').isdigit():
            try:
                value = int(stripped)
            except ValueError as error:
                raise SwapInput(f'{name} 须为整数') from error
    if type(value) is not int:
        raise SwapInput(f'{name} 须为整数')
    return value


def _slot(fields, name):
    value = fields.get(name)
    if value not in ('A', 'B'):
        raise SwapInput(f'{name} 须为片位 A 或 B')
    return value


def _face(value):
    try:
        return Face(value)
    except ValueError as error:
        raise SwapInput('请选择正面 front 或反面 back') from error


def browse_strokes(db, work, face):
    """在两面间翻看具名笔段，并附带另一面的同笔露出情况。"""
    face = _face(face)
    layout = _layout(db, work)
    views = enumerate_face_strokes(db, layout, face)
    records = []
    for view in views:
        opposite = other_face_visibility(
            db, layout, face, view.slot, view.revision_id, view.stroke_index,
        )
        records.append(StrokeRecord(
            key=view.key, slot=view.slot, revision_id=view.revision_id,
            pattern=view.pattern, stroke_index=view.stroke_index, face=face.value,
            start=[str(view.stroke.start.x), str(view.stroke.start.y)],
            end=[str(view.stroke.end.x), str(view.stroke.end.y)],
            visible=view.visible,
            fragments=[
                {'start': [str(segment.start[0]), str(segment.start[1])],
                 'end': [str(segment.end[0]), str(segment.end[1])]}
                for segment in view.fragments
            ],
            opposite=opposite,
        ))
    return layout, tuple(records)


def _cross_face(db, layout, face, resolved):
    target = resolved['target']
    return other_face_visibility(
        db, layout, face, target.slot, target.revision_id, target.stroke_index,
    )


def _window_has_exposed(resolved):
    """窗口在本面是否含正长度的已露（已签）段。"""
    target = resolved['target']
    return bool(_visible_in_interval(
        target.fragments, resolved['low'], resolved['high'], target.stroke,
    ))


def _requires_receipt(resolved, cross_face):
    # 来自另一片：同形覆盖线的旧签一定不可接续。
    if not resolved['same_physical']:
        return True
    opposite = Face(resolved['face']).opposite()
    # 窗口所在面的该笔原本露出（有正长度已签露段），且同一实物笔段在另一面
    # 也原本露出：翻面后该段原本露出，另一面的旧签不可用于此窗，须回执复签。
    if not _window_has_exposed(resolved):
        return False
    # 典型情形：在反面改笔（旧背签），而该笔在正面已签露；正面已签可保留，
    # 旧背签不可用于该窗。
    if cross_face and cross_face.get('visible') and opposite == Face.BACK:
        return True
    return False


def _continuation(resolved, cross_face):
    if not resolved['same_physical']:
        return '覆盖线同形但来自另一片，原签不可接续，须凭实样回执复签。'
    if _requires_receipt(resolved, cross_face):
        return '同一实物笔段在另一面原本露出，该面旧签不可用于此窗，须凭实样回执复签。'
    if resolved['reusable']:
        return '同一实物笔段且本面露出段可保留，可接续原签。'
    return '窗口本面原本被遮，换片后才露出的部分经承认可先出纸。'


def save_window(db, fields):
    work = fields.get('work')
    if not isinstance(work, str) or not work.strip():
        raise SwapInput('请输入工作号')
    work = work.strip()
    face = _face(fields.get('face'))
    layout = _layout(db, work)
    target_slot = _slot(fields, 'target_slot')
    source_slot = _slot(fields, 'source_slot')
    target_revision_id = _integer(fields, 'target_revision_id')
    source_revision_id = _integer(fields, 'source_revision_id')
    target_stroke_index = _integer(fields, 'target_stroke_index')
    source_stroke_index = _integer(fields, 'source_stroke_index')
    if min(target_stroke_index, source_stroke_index) < 0:
        raise SwapInput('笔段序号不能为负')
    start = _point_field(fields, 'start')
    end = _point_field(fields, 'end')

    try:
        resolved = resolve_window(
            db, layout, face, target_slot, target_revision_id, target_stroke_index,
            start, end, source_slot, source_revision_id, source_stroke_index,
        )
    except SwapGeometryError as error:
        raise SwapInput(str(error)) from error

    draft, _ = storage.upsert_draft(db, work, face.value, layout.version)
    if draft.status == SwapStatus.FINALIZED.value:
        raise SwapConflict('该面换片草案已定样，不能再追加窗口')
    resolved['window_start'] = start
    resolved['window_end'] = end
    window_id = storage.insert_window(db, draft, resolved)
    return draft_detail(db, draft.id), window_id


def _resolve_stored(db, layout, draft, window):
    return resolve_window(
        db, layout, draft.face,
        window.target_slot, window.target_revision_id, window.target_stroke_index,
        window.start, window.end,
        window.source_slot, window.source_revision_id, window.source_stroke_index,
    )


def _recompute(db, layout, draft, window):
    resolved = _resolve_stored(db, layout, draft, window)
    cross_face = _cross_face(db, layout, draft.face, resolved)
    segments = window_impact(db, layout, resolved)
    grouped = {kind.value: [] for kind in SegmentKind}
    for segment in segments:
        grouped[segment['kind']].append(segment)
    return {
        'window_id': window.id,
        'face': draft.face,
        'reusable': window.reusable,
        'requires_receipt': _requires_receipt(resolved, cross_face),
        'continuation': _continuation(resolved, cross_face),
        'cross_face': cross_face,
        'segments': segments,
        'grouped': grouped,
    }


def draft_detail(db, draft_id):
    draft = storage.get_draft(db, draft_id)
    if draft is None:
        raise LookupError('找不到换片草案')
    layout = _layout(db, draft.work)
    impacts = [_recompute(db, layout, draft, window) for window in draft.windows]
    data = draft_data(draft)
    data['impacts'] = impacts
    return data


def get_draft_for_face(db, work, face):
    draft = storage.get_draft_for_face(db, work, _face(face).value)
    if draft is None:
        return None
    return draft_detail(db, draft.id)


def list_drafts(db, work):
    return [draft_detail(db, draft.id) for draft in storage.list_drafts(db, work)]


def acknowledge_window(db, window_id):
    window = storage.get_window(db, window_id)
    if window is None:
        raise LookupError('找不到换片窗口')
    if window.state == WindowState.OUTPUT.value:
        raise SwapConflict('该窗已出纸，不能重复承认', payload={'window': window_data(window)})
    if window.state == WindowState.ACKNOWLEDGED.value:
        return window
    draft = storage.get_draft(db, window.draft_id)
    layout = _layout(db, draft.work)
    resolved = _resolve_stored(db, layout, draft, window)
    cross_face = _cross_face(db, layout, draft.face, resolved)
    if _requires_receipt(resolved, cross_face):
        raise SwapConflict(
            _continuation(resolved, cross_face),
            payload={'window': window_data(window), 'cross_face': cross_face,
                     'requires_receipt': True},
        )
    storage.update_window_state(db, window_id, WindowState.ACKNOWLEDGED)
    return storage.get_window(db, window_id)


def _validate_receipt(db, work, proof_id):
    proof = get_proof(db, proof_id)
    if proof is None:
        raise SwapConflict('找不到实样回执出样')
    if proof.layout.work != work:
        raise SwapConflict('实样回执须来自同一工作')
    prior = [item.receipt_proof_id for item in storage.list_outputs(db, work)
             if item.receipt_proof_id is not None]
    if proof.id <= max(prior, default=0):
        raise SwapConflict('实样回执须晚于本轮之前的回执')
    return proof


def output_windows(db, fields):
    draft_id = _integer(fields, 'draft_id')
    draft = storage.get_draft(db, draft_id)
    if draft is None:
        raise LookupError('找不到换片草案')
    raw_ids = fields.get('window_ids')
    if isinstance(raw_ids, str):
        raw_ids = json.loads(raw_ids)
    if not isinstance(raw_ids, list) or not raw_ids:
        raise SwapInput('请给出限定放行的窗口')
    window_ids = []
    for value in raw_ids:
        if type(value) is not int:
            raise SwapInput('窗口号须为整数')
        window_ids.append(value)
    receipt_proof_id = fields.get('proof_id')
    if receipt_proof_id is not None:
        receipt_proof_id = _integer(fields, 'proof_id')

    layout = _layout(db, draft.work)
    round_no = storage.next_round(db, draft.work)
    selected = []
    for window_id in window_ids:
        window = storage.get_window(db, window_id)
        if window is None or window.draft_id != draft.id:
            raise SwapInput('窗口不属于该面换片草案')
        if window.state == WindowState.OUTPUT.value:
            # 不破坏已出纸：试摆冲突直接拒绝，原出纸保持不变。
            raise SwapConflict(
                '窗口已出纸，不能重复放行',
                payload={'window': window_data(window), 'output_id': window.output_id},
            )
        resolved = _resolve_stored(db, layout, draft, window)
        cross_face = _cross_face(db, layout, draft.face, resolved)
        needs_receipt = _requires_receipt(resolved, cross_face)
        if needs_receipt:
            if receipt_proof_id is None:
                raise SwapConflict(
                    '该窗旧签不可接续，须凭该轮之后的实样回执才能出纸',
                    payload={'window': window_data(window), 'requires_receipt': True},
                )
        elif window.state != WindowState.ACKNOWLEDGED.value:
            raise SwapConflict('该窗须先经承认才能出纸',
                               payload={'window': window_data(window)})
        selected.append((window, needs_receipt))

    if any(needs for _, needs in selected):
        if receipt_proof_id is None:
            raise SwapConflict('存在须回执的窗口，请提供实样回执出样号')
        receipt_id = _validate_receipt(db, draft.work, receipt_proof_id).id
    else:
        receipt_id = None

    output = storage.insert_output(db, draft, round_no, window_ids, receipt_id)
    for window_id in window_ids:
        storage.update_window_state(db, window_id, WindowState.OUTPUT, output.id)
    return storage.get_output(db, output.id)


def finalize(db, work):
    if not isinstance(work, str) or not work.strip():
        raise SwapInput('请输入工作号')
    work = work.strip()
    drafts = storage.list_drafts(db, work)
    faces = {draft.face for draft in drafts}
    if faces != {'front', 'back'}:
        raise SwapConflict('须先保存正、背两份换片草案才能定样',
                           payload={'faces': sorted(faces)})
    windows = [window for draft in drafts for window in draft.windows]
    not_output = [window.id for window in windows if window.state != WindowState.OUTPUT.value]
    if not_output:
        raise SwapConflict('仍有窗口未出纸，不能定样', payload={'pending': sorted(not_output)})

    layout = _layout(db, work)
    snapshot_windows = []
    for draft in drafts:
        for window in draft.windows:
            resolved = _resolve_stored(db, layout, draft, window)
            snapshot_windows.append({
                'window_id': window.id,
                'face': draft.face,
                'state': window.state,
                'output_id': window.output_id,
                'old_paper': {
                    'slot': window.target_slot,
                    'revision_id': window.target_revision_id,
                    'stroke_index': window.target_stroke_index,
                    'stroke': resolved['target'].key,
                },
                'new_paper': {
                    'slot': window.source_slot,
                    'revision_id': window.source_revision_id,
                    'stroke_index': window.source_stroke_index,
                    'stroke': resolved['source'].key,
                },
                'same_physical': resolved['same_physical'],
                'reusable': window.reusable,
                'start': window.start,
                'end': window.end,
            })
    rounds = [item.round_no for item in storage.list_outputs(db, work)]
    finalization_id = storage.insert_finalization(
        db, work, [draft.id for draft in drafts], max(rounds, default=1),
        {'windows': snapshot_windows},
    )
    for draft in drafts:
        storage.mark_draft_finalized(db, draft.id)
    return storage.get_finalization(db, finalization_id)


def read_finalization(db, finalization_id):
    finalization = storage.get_finalization(db, finalization_id)
    if finalization is None:
        raise LookupError('找不到换片定样')
    return finalization
