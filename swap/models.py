from dataclasses import asdict, dataclass, field
from enum import StrEnum


class SwapStatus(StrEnum):
    DRAFT = 'draft'
    FINALIZED = 'finalized'

    @property
    def label(self):
        return '草案' if self is SwapStatus.DRAFT else '已定样'


class WindowState(StrEnum):
    """窗口在一面上的放行状态。"""

    PENDING = 'pending'              # 尚未承认，等待该轮实样回执
    ACKNOWLEDGED = 'acknowledged'    # 经承认，可先出纸
    OUTPUT = 'output'                # 已出纸

    @property
    def label(self):
        return {
            WindowState.PENDING: '待回执',
            WindowState.ACKNOWLEDGED: '已承认',
            WindowState.OUTPUT: '已出纸',
        }[self]


class SegmentKind(StrEnum):
    """窗口换片后，受影响线段的三类口径。"""

    ADDED = 'added'                  # 新增：换入片才有的线
    EXISTING = 'existing'            # 已露旧段：两面本来就露出且已签认
    REVEALED = 'revealed'            # 因换片才露出（原被遮）

    @property
    def label(self):
        return {
            SegmentKind.ADDED: '新增',
            SegmentKind.EXISTING: '已露旧段',
            SegmentKind.REVEALED: '因换片才露出',
        }[self]


@dataclass(frozen=True)
class SwapWindow:
    """一面上的一个换片窗口。

    stroke 为具名笔段键（实际笔段），start/end 是该面观察坐标下的分数端点，
    source_revision_id 是拟换入的新纸修订，source_slot 是新纸来源片位。
    """

    id: int
    draft_id: int
    face: str
    stroke: str
    start: tuple[str, str]
    end: tuple[str, str]
    target_slot: str
    target_revision_id: int
    target_stroke_index: int
    source_slot: str
    source_revision_id: int
    source_stroke_index: int
    reusable: bool
    state: str
    output_id: int | None = None

    def key(self):
        return self.stroke


@dataclass(frozen=True)
class SwapDraft:
    id: int
    work: str
    face: str
    base_layout_version: int
    status: str
    windows: tuple[SwapWindow, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class SwapOutput:
    id: int
    draft_id: int
    work: str
    round_no: int
    receipt_proof_id: int | None
    window_ids: tuple[int, ...]


@dataclass(frozen=True)
class SwapFinalization:
    id: int
    work: str
    draft_ids: tuple[int, ...]
    round_no: int
    windows: tuple[dict, ...]


def window_data(window):
    data = asdict(window)
    return data


def draft_data(draft):
    return {
        'id': draft.id,
        'work': draft.work,
        'face': draft.face,
        'base_layout_version': draft.base_layout_version,
        'status': draft.status,
        'windows': [window_data(window) for window in draft.windows],
    }


def output_data(output):
    return asdict(output)


def finalization_data(finalization):
    return asdict(finalization)
