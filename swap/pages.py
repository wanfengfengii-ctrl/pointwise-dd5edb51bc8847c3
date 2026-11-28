from swap.models import SegmentKind, WindowState, finalization_data, output_data, window_data
from swap.service import (
    SwapConflict, SwapInput, acknowledge_window, browse_strokes, draft_detail, finalize,
    list_drafts, output_windows, read_finalization, save_window,
)
from proofs.web import InputError, esc, hidden, link, problem, reply, text, url_for


def _stroke_record(record):
    visible = '露出' if record.visible else '被遮'
    opposite = record.opposite or {}
    other = '另一面：' + ('露出' if opposite.get('visible') else '被遮/无此笔')
    return (
        f'<tr><td>{esc(record.key)}</td><td>{esc(record.slot)}</td>'
        f'<td>{record.revision_id}</td><td>{record.stroke_index}</td>'
        f'<td>{visible}</td><td>{esc(other)}</td></tr>'
    )


def render_stroke_browser(db, fields):
    work = text(fields, 'work', '工作号')
    face = fields.get('face', 'front')
    try:
        layout, records = browse_strokes(db, work, face)
    except SwapInput as error:
        raise InputError(str(error)) from error
    except SwapConflict as error:
        return problem(409, str(error), title='换片返修', payload=error.payload)
    from assembly.placement import Face
    face_enum = Face(face)
    rows = ''.join(_stroke_record(record) for record in records)
    table = (
        '<table><thead><tr><th>具名笔段</th><th>片位</th><th>修订</th>'
        '<th>笔序号</th><th>本面</th><th>另一面</th></tr></thead><tbody>'
        + rows + '</tbody></table>'
    )
    payload = {
        'work': work, 'face': face_enum.value,
        'layout_version': layout.version,
        'strokes': [record.__dict__ for record in records],
    }
    flip = face_enum.opposite().value
    fragment = (
        f'<p>工作 {esc(work)} · 装配版次 {layout.version} · 当前面 {face_enum.label}</p>'
        + table
        + '<p>' + link(url_for('/swap/strokes', work=work, face=flip), f'翻至{Face(flip).label}翻看') + '</p>'
        + '<h2>圈定返修窗口</h2>' + _window_form(work, face_enum.value, layout.version)
        + '<p>' + link(url_for('/swap/drafts', work=work), '查看两面换片草案') + '</p>'
    )
    return reply('双面笔段翻看', payload, fragment)


def _window_form(work, face, version):
    return (
        '<form id="swap-window" method="post" action="/swap/windows">'
        + hidden('work', work) + hidden('face', face) + hidden('base_layout_version', version)
        + '<fieldset><legend>旧纸（被改笔段）</legend>'
        '<label>片位<input name="target_slot" value="A" required></label>'
        '<label>修订号<input type="number" name="target_revision_id" required></label>'
        '<label>笔序号<input type="number" name="target_stroke_index" min="0" required></label>'
        '</fieldset><fieldset><legend>新纸（覆盖线来源）</legend>'
        '<label>片位<input name="source_slot" value="B" required></label>'
        '<label>修订号<input type="number" name="source_revision_id" required></label>'
        '<label>笔序号<input type="number" name="source_stroke_index" min="0" required></label>'
        '</fieldset>'
        '<label>窗口起点（本面坐标，JSON）<input name="start" value=\'[6, 3]\' required></label>'
        '<label>窗口终点（本面坐标，JSON）<input name="end" value=\'[10, 3]\' required></label>'
        '<button>保存换片窗口草案</button></form>'
    )


def handle_save_window(db, fields):
    try:
        detail, window_id = save_window(db, fields)
    except SwapInput as error:
        return problem(422, str(error), title='换片窗口')
    except SwapConflict as error:
        return problem(409, str(error), title='换片冲突', payload=error.payload)
    return reply(
        '换片草案已保存', {'draft': detail, 'window_id': window_id},
        f'<p>窗口 {window_id} 已保存到 {esc(detail["face"])} 面草案。</p>'
        + link(f'/swap/drafts/{detail["id"]}', '查看该面影响范围')
        + ' ' + link(url_for('/swap/drafts', work=detail['work']), '两面草案总览'),
        status=201,
    )


def _impact_fragment(impact):
    head = (
        f'<h3>窗口 {impact["window_id"]} · {esc(impact["continuation"])}</h3>'
        f'<p>原签接续：{"可接续" if impact["reusable"] else "不可接续"} · '
        f'须实样回执：{"是" if impact["requires_receipt"] else "否"}</p>'
    )
    blocks = []
    for kind in SegmentKind:
        segments = impact['grouped'][kind.value]
        rows = ''.join(
            f'<tr><td>{esc(", ".join(seg["start"]))}</td><td>{esc(", ".join(seg["end"]))}</td>'
            f'<td>{esc(seg["paper"])}</td><td>{esc(seg["stroke"])}</td></tr>'
            for seg in segments
        ) or '<tr><td colspan="4">无</td></tr>'
        blocks.append(
            f'<h4>{kind.label}</h4><table><thead><tr><th>端点一</th><th>端点二</th>'
            f'<th>纸别</th><th>实际笔段</th></tr></thead><tbody>{rows}</tbody></table>'
        )
    return head + ''.join(blocks)


def _draft_fragment(detail):
    state_labels = {item.value: item.label for item in WindowState}
    windows = ''.join(
        f'<li>窗口 {w["id"]} · {esc(w["stroke"])} · 状态 {state_labels[w["state"]]} '
        f'· 原签{"可接续" if w["reusable"] else "不可接续"}'
        + (f' · 出纸 {w["output_id"]}' if w["output_id"] else '') + '</li>'
        for w in detail['windows']
    )
    impacts = ''.join(_impact_fragment(impact) for impact in detail['impacts'])
    actions = []
    for window in detail['windows']:
        if window['state'] == WindowState.PENDING.value:
            actions.append(
                f'<form method="post" action="/swap/windows/{window["id"]}/acknowledge">'
                f'<button>承认窗口 {window["id"]}（可先出纸）</button></form>'
            )
    return (
        f'<p>草案 {detail["id"]} · 工作 {esc(detail["work"])} · 面 {esc(detail["face"])} '
        f'· 状态 {esc(detail["status"])}</p><ul>{windows}</ul>'
        + ''.join(actions)
        + '<h3>各窗影响范围（三类分开）</h3>' + impacts
    )


def render_draft_detail(db, draft_id):
    detail = draft_detail(db, draft_id)
    return reply(f'换片草案 {draft_id}', {'draft': detail}, _draft_fragment(detail))


def render_draft_list(db, work):
    details = list_drafts(db, work)
    payload = {'work': work, 'drafts': details}
    if not details:
        fragment = '<p>该工作还没有换片草案。</p>'
    else:
        fragment = '<ul>' + ''.join(
            '<li>' + link(f'/swap/drafts/{item["id"]}',
                          f'草案 {item["id"]} · {item["face"]} 面 · {len(item["windows"])} 窗') + '</li>'
            for item in details
        ) + '</ul>'
    fragment += (
        '<h2>限定范围放行</h2>' + _output_form(work, details)
        + '<h2>最终定样</h2>'
        + f'<form method="post" action="/swap/finalize">{hidden("work", work)}'
        '<button>两面窗口出纸齐全后定样</button></form>'
        + '<p>' + link(url_for('/swap/strokes', work=work), '回到双面笔段翻看') + '</p>'
    )
    return reply('换片草案总览', payload, fragment)


def _output_form(work, details):
    draft_options = ''.join(
        f'<option value="{item["id"]}">草案 {item["id"]} · {item["face"]} 面</option>'
        for item in details
    )
    return (
        '<form id="swap-output" method="post" action="/swap/outputs">'
        f'<label>面草案<select name="draft_id">{draft_options}</select></label>'
        '<label>放行窗口号（JSON 数组）<input name="window_ids" value="[1]" required></label>'
        '<label>实样回执出样号（须回执的窗才填）<input type="number" name="proof_id"></label>'
        '<button>按限定范围出纸</button></form>'
    )


def handle_acknowledge(db, window_id, fields):
    try:
        window = acknowledge_window(db, window_id)
    except SwapInput as error:
        return problem(422, str(error), title='窗口承认')
    except SwapConflict as error:
        return problem(409, str(error), title='窗口承认', payload=error.payload)
    draft_id = window.draft_id
    return reply(
        '窗口已承认', {'window': window_data(window)},
        f'<p>窗口 {window_id} 已承认，可先出纸。</p>'
        + link(f'/swap/drafts/{draft_id}', '回到该面草案'),
    )


def handle_output(db, fields):
    try:
        output = output_windows(db, fields)
    except SwapInput as error:
        return problem(422, str(error), title='限定放行')
    except SwapConflict as error:
        return problem(409, str(error), title='放行冲突', payload=error.payload)
    return reply(
        '已出纸', {'output': output_data(output)},
        f'<p>出纸批次 {output.id} · 第 {output.round_no} 轮 · 窗口 {esc(output.window_ids)}'
        + (f' · 回执出样 {output.receipt_proof_id}' if output.receipt_proof_id else '') + '</p>'
        + link(url_for('/swap/drafts', work=output.work), '回到草案总览'),
        status=201,
    )


def handle_finalize(db, fields):
    work = text(fields, 'work', '工作号')
    try:
        finalization = finalize(db, work)
    except SwapInput as error:
        return problem(422, str(error), title='换片定样')
    except SwapConflict as error:
        return problem(409, str(error), title='换片定样冲突', payload=error.payload)
    return _finalization_reply(finalization, status=201)


def _finalization_reply(finalization, status=200):
    rows = ''.join(
        f'<tr><td>{item["window_id"]}</td><td>{esc(item["face"])}</td>'
        f'<td>{esc(item["old_paper"]["slot"])}·{item["old_paper"]["revision_id"]}·'
        f'{item["old_paper"]["stroke_index"]}</td>'
        f'<td>{esc(item["new_paper"]["slot"])}·{item["new_paper"]["revision_id"]}·'
        f'{item["new_paper"]["stroke_index"]}</td>'
        f'<td>{esc(item["old_paper"]["stroke"])}</td><td>{esc(item["new_paper"]["stroke"])}</td>'
        f'<td>{"同实物" if item["same_physical"] else "另一片"}</td>'
        f'<td>{item["output_id"]}</td></tr>'
        for item in finalization.windows
    )
    table = (
        '<table><thead><tr><th>窗</th><th>面</th><th>旧纸</th><th>新纸</th>'
        '<th>旧实际笔段</th><th>新实际笔段</th><th>出处</th><th>出纸批次</th></tr></thead>'
        f'<tbody>{rows}</tbody></table>'
    )
    fragment = (
        f'<p>换片定样号 {finalization.id} · 工作 {esc(finalization.work)} '
        f'· 共 {len(finalization.windows)} 窗</p>' + table
        + '<p>各窗旧纸、新纸与实际笔段均可读回。</p>'
    )
    return reply(f'换片定样 {finalization.id}',
                 {'finalization': finalization_data(finalization)}, fragment, status=status)


def render_finalization(db, finalization_id):
    finalization = read_finalization(db, finalization_id)
    return _finalization_reply(finalization)
