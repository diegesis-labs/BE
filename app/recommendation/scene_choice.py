"""화면에 걸친 장면 가운데 하나를 고르는 순수 함수(ADR-070, ADR-072).

고르는 규칙은 docs/ARCHITECTURE.md 3절의 3번과 같으며, 아래의 순서로 견준다.

1. 직접 언급 장면이 먼저다. 언급된 곡이 하나라도 있는 장면(mentioned_tracks가 비어 있지 않은
   장면)이 있으면 그 가운데에서만 고르고, 하나도 없으면 받은 장면 전체에서 고른다. 그 곡을 가리키는
   쌍(MentionedTrack.refs)이 있는지는 보지 않는다(ADR-042, ADR-072).
2. 보이는 범위와 겹치는 문장이 가장 많은 장면이다. 장면과 보이는 범위가 함께 덮는 문장만 세며,
   장면의 시작과 끝, 범위의 시작과 끝이 모두 그 수에 든다. 장면 전체의 길이로 세지 않는다.
3. 그 수가 같으면 먼저 시작하는 장면(start_sentence_idx가 작은 쪽)이다.
4. 그래도 같으면 장면 ID(UUID)의 크기 비교에서 작은 쪽이다.

보이는 범위와 한 문장도 겹치지 않는 장면은 1번보다 먼저 빼므로, 직접 언급 장면이어도 고르지
않는다. 겹치는 장면이 하나도 남지 않으면(빈 목록 포함) None이다.

네 규칙이 모든 입력에서 장면 하나를 정하므로, 입력의 순서와 관계없이 같은 장면을 고른다. 이
함수는 데이터베이스, 파일, 네트워크, 시각, 난수, 설정을 쓰지 않고, 받은 목록과 장면을 바꾸지
않으며, 받은 장면 가운데 하나를 그대로 돌려준다. 겹치는 장면을 찾는 일(SceneReader)과 곡을 그대로
둘지의 판단(service)은 이 함수가 하지 않는다(ADR-070).
"""

from collections.abc import Sequence

from app.core.ports import SceneSpan


def choose_scene(
    scenes: Sequence[SceneSpan], first_sentence_idx: int, last_sentence_idx: int
) -> SceneSpan | None:
    """scenes 가운데 고른 장면 하나. 고를 장면이 없으면 None이다.

    first_sentence_idx와 last_sentence_idx는 화면에 보이는 첫 문장과 마지막 문장의 문장 인덱스이며
    둘 다 범위에 든다.
    """
    visible = [
        (scene, count)
        for scene in scenes
        if (count := _visible_sentence_count(scene, first_sentence_idx, last_sentence_idx)) > 0
    ]
    mentioned = [(scene, count) for scene, count in visible if scene.mentioned_tracks]
    pool = mentioned or visible
    if not pool:
        return None
    chosen, _ = min(
        pool,
        key=lambda item: (-item[1], item[0].start_sentence_idx, item[0].id),
    )
    return chosen


def _visible_sentence_count(
    scene: SceneSpan, first_sentence_idx: int, last_sentence_idx: int
) -> int:
    """장면과 보이는 범위가 함께 덮는 문장의 수. 겹치지 않으면 0이다."""
    start = max(scene.start_sentence_idx, first_sentence_idx)
    end = min(scene.end_sentence_idx, last_sentence_idx)
    return max(0, end - start + 1)
