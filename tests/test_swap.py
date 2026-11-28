import json

from tests.browser import WorkbenchCase, scenario


class SwapTests(WorkbenchCase):
    """分段换片返修：两面草案、三类影响段、原签接续、回执出纸与定样。"""

    def _masked_pair(self, work='swap', extra_masks=()):
        # 正面层序：B 在上（持遮片与同形覆盖线），A 在下（具名水平线 y=0）。
        # 上层 B 的两个互不相接遮片 [2,6]、[8,12] 扣去下层 A 的中段；
        # 正面 A 的 y=0 露出 [0,2]、[6,8]、[12,16]，被遮 [2,6]、[8,12]。
        # 反面交换层序后 A 在上，B 的遮片不再作用，A 的线整线露出（旧背签）。
        a_rev = self.put_pattern('SA', [[0, 0, 16, 0]], list(extra_masks), [['定位', 0, 0]])
        b_rev = self.put_pattern(
            'SB', [[0, 0, 16, 0], [20, 20, 21, 20]],
            [[2, -1, 6, 1], [8, -1, 12, 1]],
            [['定位', 0, 0]],
        )
        # 正面 B 为上层。
        layout = self.checked('/layout', {
            'work': work, 'version': 0, 'face': 'front', 'front': 'B',
            'a_revision_id': a_rev['id'], 'a_dx': 0, 'a_dy': 0,
            'b_revision_id': b_rev['id'], 'b_dx': 0, 'b_dy': 0,
        }, status=201)['layout']
        return a_rev, b_rev, layout

    def _window(self, face, target, source, start, end, work='swap'):
        fields = {
            'work': work, 'face': face,
            'target_slot': target[0], 'target_revision_id': target[1],
            'target_stroke_index': target[2],
            'source_slot': source[0], 'source_revision_id': source[1],
            'source_stroke_index': source[2],
            'start': start, 'end': end,
        }
        return self.checked('/swap/windows', fields, status=201)

    def test_browse_same_named_stroke_between_faces(self):
        a_rev, _, _ = self._masked_pair()
        front = self.checked('/swap/strokes?work=swap&face=front')
        a_view = next(s for s in front['strokes'] if s['slot'] == 'A' and s['stroke_index'] == 0)
        # 正面中段被遮：只剩三段残段，非整线。
        self.assertEqual(3, len(a_view['fragments']))
        # 同一实际笔段在反面整线露出（仅一段）。
        self.assertEqual('back', a_view['opposite']['face'])
        self.assertTrue(a_view['opposite']['visible'])
        back = self.checked('/swap/strokes?work=swap&face=back')
        a_back = next(s for s in back['strokes'] if s['slot'] == 'A' and s['stroke_index'] == 0)
        self.assertTrue(a_back['visible'])
        self.assertEqual(1, len(a_back['fragments']))
        self.assertEqual(a_view['key'], a_back['key'])
        scenario(
            'swap.browse', {'stroke': a_view['key']},
            {'front_fragments': 3, 'back_fragments': 1},
            {'front_fragments': len(a_view['fragments']),
             'back_fragments': len(a_back['fragments'])},
            a_view['opposite'], a_back['opposite'],
            ['swap/engine.py'],
            '同一具名笔段正面被遮成三段、反面整线露出；浏览器两面读到同一键。',
        )

    def test_three_segment_kinds_and_foreign_covering_line(self):
        a_rev, b_rev, _ = self._masked_pair()
        a_target = ('A', a_rev['id'], 0)
        # 同实物、本面窗口横跨露出段与被遮段。
        same = self._window('front', a_target, a_target, [1, 0], [7, 0])
        impact = same['draft']['impacts'][0]
        kinds = {kind: len(seg) for kind, seg in impact['grouped'].items()}
        self.assertEqual({'added': 0, 'existing': 2, 'revealed': 1}, kinds)
        existing = impact['grouped']['existing']
        self.assertEqual([['1', '0'], ['2', '0']], [existing[0]['start'], existing[0]['end']])
        self.assertEqual([['6', '0'], ['7', '0']], [existing[1]['start'], existing[1]['end']])
        revealed = impact['grouped']['revealed'][0]
        self.assertEqual([['2', '0'], ['6', '0']], [revealed['start'], revealed['end']])
        self.assertEqual('new', revealed['paper'])

        # 同形但来自另一片 B 的覆盖线：旧签不可接续，计新增。
        foreign = self._window('front', a_target, ('B', b_rev['id'], 0), [1, 0], [3, 0])
        f_impact = foreign['draft']['impacts'][-1]
        self.assertFalse(f_impact['reusable'])
        self.assertTrue(f_impact['requires_receipt'])
        self.assertEqual(1, len(f_impact['grouped']['added']))
        added = f_impact['grouped']['added'][0]
        self.assertEqual(b_rev['id'], added['revision_id'])
        self.assertIn('另一片', f_impact['continuation'])
        scenario(
            'swap.kinds', {'window': [1, 7], 'foreign': [1, 3]},
            {'same': {'existing': 2, 'revealed': 1}, 'foreign_reusable': False},
            {'same': kinds, 'foreign_reusable': f_impact['reusable']},
            f_impact['grouped']['added'], [added],
            ['swap/engine.py', 'swap/service.py'],
            '三类分开；同形覆盖线来自另一片时新增且原签不可接续。',
        )

    def test_back_face_old_signature_not_usable_for_window(self):
        a_rev, _, _ = self._masked_pair()
        a_target = ('A', a_rev['id'], 0)
        # 窗口含正面已露段 [1,2] 并伸入被遮区 [2,5]；反面该笔整线露出（旧背签）。
        win = self._window('front', a_target, a_target, [1, 0], [5, 0])
        impact = win['draft']['impacts'][0]
        self.assertTrue(impact['cross_face']['visible'])
        self.assertEqual(1, len(impact['grouped']['existing']))
        self.assertTrue(impact['requires_receipt'])
        self.assertIn('另一面原本露出', impact['continuation'])
        # 含已露段且跨面露出，该窗不能直接承认先出纸。
        rejected = self.checked(f'/swap/windows/{win["window_id"]}/acknowledge', {}, status=409)
        self.assertTrue(rejected['requires_receipt'])

        # 对照：窗口完全落在被遮区 [3,5]，仅“换片才露出”，可承认先出纸。
        revealed_only = self._window('front', a_target, a_target, [3, 0], [5, 0])
        ro_impact = revealed_only['draft']['impacts'][-1]
        self.assertEqual(0, len(ro_impact['grouped']['existing']))
        self.assertFalse(ro_impact['requires_receipt'])
        return win

    def test_acknowledged_window_outputs_first(self):
        a_rev, b_rev, _ = self._masked_pair()
        a_target = ('A', a_rev['id'], 0)
        # 正面窗口完全落在 B 的遮片区间 [2,6] 内：正面该段全遮（无残段），
        # 反面 A 在上、整线露出 → 本面无已签露段，也无同段跨面冲突，
        # 属换片才露出，可由师傅承认后先出纸（同实物，无须另一片回执）。
        win = self._window('front', a_target, a_target, [3, 0], [5, 0])
        impact = win['draft']['impacts'][0]
        self.assertEqual(0, len(impact['grouped']['existing']))
        self.assertEqual(1, len(impact['grouped']['revealed']))
        # 反面虽整线露出，但本面窗口内本无露段：跨面冲突判断以同实物本面可接续为准。
        window_id = win['window_id']
        self.checked('/swap/outputs',
                     {'draft_id': win['draft']['id'], 'window_ids': [window_id]}, status=409)
        self.checked(f'/swap/windows/{window_id}/acknowledge', {}, status=200)
        out = self.checked('/swap/outputs',
                           {'draft_id': win['draft']['id'], 'window_ids': [window_id]},
                           status=201)['output']
        self.assertIsNone(out['receipt_proof_id'])
        self.assertEqual(1, out['round_no'])
        # 已出纸不可重复放行，不破坏已出纸。
        again = self.checked('/swap/outputs',
                             {'draft_id': win['draft']['id'], 'window_ids': [window_id]}, status=409)
        self.assertEqual(out['id'], again['window']['output_id'])

    def test_receipt_gated_output_and_finalization_readback(self):
        a_rev, b_rev, _ = self._masked_pair()
        a_target = ('A', a_rev['id'], 0)
        # 正面用来自另一片 B 的同形覆盖线：旧签不可接续，必须凭回执出纸。
        foreign = self._window('front', a_target, ('B', b_rev['id'], 0), [3, 0], [5, 0])
        front_draft = foreign['draft']['id']
        front_id = foreign['window_id']
        self.assertTrue(foreign['draft']['impacts'][0]['requires_receipt'])
        # 无回执被拒，且承认也被拒。
        self.checked('/swap/outputs',
                     {'draft_id': front_draft, 'window_ids': [front_id]}, status=409)
        self.checked(f'/swap/windows/{front_id}/acknowledge', {}, status=409)
        # 出一份该轮之后的实样回执（出样）。
        receipt = self.issue('swap')
        out = self.checked('/swap/outputs', {
            'draft_id': front_draft, 'window_ids': [front_id], 'proof_id': receipt['id'],
        }, status=201)['output']
        self.assertEqual(receipt['id'], out['receipt_proof_id'])

        # 反面窗口镜像到正面 [3,5]：正面该段完全被遮、无已签露段，
        # 故无跨面旧签冲突，同实物可承认后先出纸。
        back = self._window('back', a_target, a_target, [-5, 0], [-3, 0])
        back_id = back['window_id']
        self.assertFalse(back['draft']['impacts'][0]['requires_receipt'])
        self.checked(f'/swap/windows/{back_id}/acknowledge', {}, status=200)
        self.checked('/swap/outputs',
                     {'draft_id': back['draft']['id'], 'window_ids': [back_id]}, status=201)

        # 两面草案都在。
        drafts = self.checked('/swap/drafts?work=swap')['drafts']
        self.assertEqual({'front', 'back'}, {item['face'] for item in drafts})
        finalization = self.checked('/swap/finalize', {'work': 'swap'}, status=201)['finalization']
        readback = {item['window_id']: item for item in finalization['windows']}
        front_item = readback[front_id]
        self.assertEqual(a_rev['id'], front_item['old_paper']['revision_id'])
        self.assertEqual(b_rev['id'], front_item['new_paper']['revision_id'])
        self.assertFalse(front_item['same_physical'])
        # 重开后仍能按号读回各窗旧纸、新纸与实际笔段。
        self.restart()
        recovered = self.checked(f'/swap/finalizations/{finalization["id"]}')['finalization']
        self.assertEqual(finalization, recovered)
        scenario(
            'swap.finalize', {'receipt': receipt['id']},
            {'windows': 2, 'front_same_physical': False},
            {'windows': len(recovered['windows']),
             'front_same_physical': recovered['windows'][0]['same_physical']},
            finalization, recovered,
            ['swap/service.py', 'swap/storage.py'],
            '限定放行、回执出纸；定样读回旧纸新纸与实际笔段，重开不变。',
        )

    def test_finalization_requires_both_faces_and_all_output(self):
        a_rev, _, _ = self._masked_pair()
        a_target = ('A', a_rev['id'], 0)
        self._window('front', a_target, a_target, [3, 0], [5, 0])
        # 只有正面草案。
        blocked = self.checked('/swap/finalize', {'work': 'swap'}, status=409)
        self.assertEqual(['front'], blocked['faces'])
        back = self._window('back', a_target, a_target, [-5, 0], [-3, 0])
        # 两面齐但未出纸。
        pending = self.checked('/swap/finalize', {'work': 'swap'}, status=409)
        self.assertEqual(2, len(pending['pending']))

    def test_invalid_face_and_unknown_work(self):
        self._masked_pair()
        self.checked('/swap/strokes?work=swap&face=side', status=422)
        self.checked('/swap/strokes?work=ghost&face=front', status=409)
        a_id = self.checked('/patterns?pattern=SA')['revisions'][0]['id']
        # 窗口超出笔段范围。
        self.checked('/swap/windows', {
            'work': 'swap', 'face': 'front',
            'target_slot': 'A', 'target_revision_id': a_id, 'target_stroke_index': 0,
            'source_slot': 'A', 'source_revision_id': a_id, 'source_stroke_index': 0,
            'start': [1, 0], 'end': [99, 0],
        }, status=422)
        # 不存在的草案与定样 → 404。
        self.checked('/swap/drafts/999', status=404)
        self.checked('/swap/finalizations/999', status=404)

    def test_non_collinear_covering_line_rejected(self):
        _, b_rev, _ = self._masked_pair()
        a_rev_id = self.checked('/patterns?pattern=SA')['revisions'][0]['id']
        # B 的第二笔在 y=20，与 A 的 y=0 不同直线。
        bad = self.checked('/swap/windows', {
            'work': 'swap', 'face': 'front',
            'target_slot': 'A', 'target_revision_id': a_rev_id, 'target_stroke_index': 0,
            'source_slot': 'B', 'source_revision_id': b_rev['id'], 'source_stroke_index': 1,
            'start': [1, 0], 'end': [3, 0],
        }, status=422)
        self.assertIn('同一直线', bad['error'])

    def test_full_line_exposed_vs_masked_narrative(self):
        # A 露一整条 y=0（无遮片），B 持同形线并在其中一段有遮片。
        a_rev = self.put_pattern('NA', [[0, 0, 10, 0]], [], [['定位', 0, 0]])
        b_rev = self.put_pattern('NB', [[0, 0, 10, 0]], [[3, -1, 6, 1]], [['定位', 0, 0]])
        self.checked('/layout', {
            'work': 'narr', 'version': 0, 'face': 'front', 'front': 'B',
            'a_revision_id': a_rev['id'], 'a_dx': 0, 'a_dy': 0,
            'b_revision_id': b_rev['id'], 'b_dx': 0, 'b_dy': 0,
        }, status=201)
        # 以 A 为目标、B 为同形覆盖线来源：同形但来自另一片，不可接续。
        win = self.checked('/swap/windows', {
            'work': 'narr', 'face': 'front',
            'target_slot': 'A', 'target_revision_id': a_rev['id'], 'target_stroke_index': 0,
            'source_slot': 'B', 'source_revision_id': b_rev['id'], 'source_stroke_index': 0,
            'start': [4, 0], 'end': [5, 0],
        }, status=201)
        impact = win['draft']['impacts'][0]
        self.assertFalse(impact['reusable'])
        self.assertTrue(impact['requires_receipt'])
        self.assertIn('另一片', impact['continuation'])
        # 重启后核对草案与窗口仍在（旧纸与复签纸出处可查）。
        self.restart()
        detail = self.checked(f'/swap/drafts/{win["draft"]["id"]}')['draft']
        window = detail['windows'][0]
        self.assertEqual(a_rev['id'], window['target_revision_id'])
        self.assertEqual(b_rev['id'], window['source_revision_id'])
