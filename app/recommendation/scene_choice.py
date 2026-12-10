"""화면에 걸친 장면 가운데 하나를 고르는 순수 함수(ADR-070, ADR-072)."""

from collections.abc import Sequence

from app.core.ports import SceneSpan


def choose_scene(
    scenes: Sequence[SceneSpan], first_sentence_idx: int, last_sentence_idx: int
) -> SceneSpan | None:
    raise NotImplementedError
