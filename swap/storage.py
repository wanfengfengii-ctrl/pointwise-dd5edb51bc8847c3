import json

from swap.models import (
    SwapDraft, SwapFinalization, SwapOutput, SwapStatus, SwapWindow, WindowState,
)


def create_swap_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS swap_drafts (
            id INTEGER PRIMARY KEY,
            work TEXT NOT NULL REFERENCES layouts(work),
            face TEXT NOT NULL CHECK (face IN ('front', 'back')),
            base_layout_version INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('draft', 'finalized')),
            UNIQUE (work, face)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS swap_windows (
            id INTEGER PRIMARY KEY,
            draft_id INTEGER NOT NULL REFERENCES swap_drafts(id),
            face TEXT NOT NULL,
            stroke TEXT NOT NULL,
            start TEXT NOT NULL,
            "end" TEXT NOT NULL,
            target_slot TEXT NOT NULL,
            target_revision_id INTEGER NOT NULL,
            target_stroke_index INTEGER NOT NULL,
            source_slot TEXT NOT NULL,
            source_revision_id INTEGER NOT NULL,
            source_stroke_index INTEGER NOT NULL,
            reusable INTEGER NOT NULL CHECK (reusable IN (0, 1)),
            state TEXT NOT NULL CHECK (state IN ('pending', 'acknowledged', 'output')),
            output_id INTEGER
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS swap_windows_by_draft ON swap_windows (draft_id, id)')
    db.execute('''
        CREATE TABLE IF NOT EXISTS swap_outputs (
            id INTEGER PRIMARY KEY,
            draft_id INTEGER NOT NULL REFERENCES swap_drafts(id),
            work TEXT NOT NULL,
            round_no INTEGER NOT NULL CHECK (round_no > 0),
            receipt_proof_id INTEGER,
            window_ids TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS swap_finalizations (
            id INTEGER PRIMARY KEY,
            work TEXT NOT NULL REFERENCES layouts(work),
            draft_ids TEXT NOT NULL,
            round_no INTEGER NOT NULL,
            snapshot TEXT NOT NULL
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS swap_finalizations_by_work ON swap_finalizations (work, id)')


# ---------------------------------------------------------------- drafts

def _window_row(row):
    return SwapWindow(
        id=row['id'],
        draft_id=row['draft_id'],
        face=row['face'],
        stroke=row['stroke'],
        start=json.loads(row['start']),
        end=json.loads(row['end']),
        target_slot=row['target_slot'],
        target_revision_id=row['target_revision_id'],
        target_stroke_index=row['target_stroke_index'],
        source_slot=row['source_slot'],
        source_revision_id=row['source_revision_id'],
        source_stroke_index=row['source_stroke_index'],
        reusable=bool(row['reusable']),
        state=row['state'],
        output_id=row['output_id'],
    )


def _windows_for(db, draft_id):
    rows = db.execute('SELECT * FROM swap_windows WHERE draft_id = ? ORDER BY id', (draft_id,))
    return tuple(_window_row(row) for row in rows)


def _draft_row(db, row):
    if row is None:
        return None
    return SwapDraft(
        id=row['id'], work=row['work'], face=row['face'],
        base_layout_version=row['base_layout_version'], status=row['status'],
        windows=_windows_for(db, row['id']),
    )


def get_draft(db, draft_id):
    row = db.execute('SELECT * FROM swap_drafts WHERE id = ?', (draft_id,)).fetchone()
    return _draft_row(db, row)


def get_draft_for_face(db, work, face):
    row = db.execute(
        'SELECT * FROM swap_drafts WHERE work = ? AND face = ?', (work, face)
    ).fetchone()
    return _draft_row(db, row)


def list_drafts(db, work):
    rows = db.execute('SELECT * FROM swap_drafts WHERE work = ? ORDER BY face', (work,))
    return [_draft_row(db, row) for row in rows]


def upsert_draft(db, work, face, base_layout_version):
    existing = get_draft_for_face(db, work, face)
    if existing is not None:
        return existing, False
    cursor = db.execute(
        '''INSERT INTO swap_drafts (work, face, base_layout_version, status)
           VALUES (?, ?, ?, ?)''',
        (work, face, base_layout_version, SwapStatus.DRAFT.value),
    )
    return get_draft(db, cursor.lastrowid), True


def mark_draft_finalized(db, draft_id):
    db.execute('UPDATE swap_drafts SET status = ? WHERE id = ?',
               (SwapStatus.FINALIZED.value, draft_id))


def insert_window(db, draft, geometry):
    cursor = db.execute(
        '''INSERT INTO swap_windows (
               draft_id, face, stroke, start, "end",
               target_slot, target_revision_id, target_stroke_index,
               source_slot, source_revision_id, source_stroke_index,
               reusable, state)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (
            draft.id, geometry['face'], geometry['target'].key,
            json.dumps([str(v) for v in geometry['window_start']]),
            json.dumps([str(v) for v in geometry['window_end']]),
            geometry['target'].slot, geometry['target'].revision_id, geometry['target'].stroke_index,
            geometry['source'].slot, geometry['source'].revision_id, geometry['source'].stroke_index,
            1 if geometry['reusable'] else 0, WindowState.PENDING.value,
        ),
    )
    return cursor.lastrowid


def get_window(db, window_id):
    row = db.execute('SELECT * FROM swap_windows WHERE id = ?', (window_id,)).fetchone()
    return None if row is None else _window_row(row)


def update_window_state(db, window_id, state, output_id=None):
    db.execute('UPDATE swap_windows SET state = ?, output_id = ? WHERE id = ?',
               (state.value if hasattr(state, 'value') else state, output_id, window_id))


# ---------------------------------------------------------------- outputs

def _output_row(row):
    return SwapOutput(
        id=row['id'], draft_id=row['draft_id'], work=row['work'],
        round_no=row['round_no'], receipt_proof_id=row['receipt_proof_id'],
        window_ids=tuple(json.loads(row['window_ids'])),
    )


def get_output(db, output_id):
    row = db.execute('SELECT * FROM swap_outputs WHERE id = ?', (output_id,)).fetchone()
    return None if row is None else _output_row(row)


def list_outputs(db, work):
    rows = db.execute('SELECT * FROM swap_outputs WHERE work = ? ORDER BY id', (work,))
    return [_output_row(row) for row in rows]


def next_round(db, work):
    row = db.execute('SELECT COALESCE(MAX(round_no), 0) + 1 AS n FROM swap_outputs WHERE work = ?',
                     (work,)).fetchone()
    return row['n']


def insert_output(db, draft, round_no, window_ids, receipt_proof_id):
    cursor = db.execute(
        '''INSERT INTO swap_outputs (draft_id, work, round_no, receipt_proof_id, window_ids)
           VALUES (?, ?, ?, ?, ?)''',
        (draft.id, draft.work, round_no, receipt_proof_id, json.dumps(list(window_ids))),
    )
    return get_output(db, cursor.lastrowid)


# ----------------------------------------------------------- finalizations

def insert_finalization(db, work, draft_ids, round_no, snapshot):
    cursor = db.execute(
        '''INSERT INTO swap_finalizations (work, draft_ids, round_no, snapshot)
           VALUES (?, ?, ?, ?)''',
        (work, json.dumps(list(draft_ids)), round_no,
         json.dumps(snapshot, ensure_ascii=False, sort_keys=True)),
    )
    return cursor.lastrowid


def get_finalization(db, finalization_id):
    row = db.execute('SELECT * FROM swap_finalizations WHERE id = ?',
                     (finalization_id,)).fetchone()
    if row is None:
        return None
    snapshot = json.loads(row['snapshot'])
    return SwapFinalization(
        id=row['id'], work=row['work'], draft_ids=tuple(json.loads(row['draft_ids'])),
        round_no=row['round_no'], windows=tuple(snapshot['windows']),
    )
