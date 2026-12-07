"""README의 절에 적힌 SQL을 읽어 실제 데이터베이스에서 실행하는 도구.

README의 SQL(허용 목록, 임베딩 모델, 곡을 검색에서 빼고 되돌리기, 곡 지우기, 예시 책과 예시 음악
지우기)은 사람이 운영에서도 그대로 실행한다. 그래서 그 SQL을 확인하는 테스트는 SQL을 자기 안에 옮겨
적지 않고, README에서 읽어서 실행한다. 옮겨 적으면 README가 스키마와 어긋나도 테스트가 통과하기
때문이다(E1 S1.6, E3 S3.7, E5 S5.8 "못 박을 것").

- 절은 줄 번호가 아니라 제목으로 찾는다. README의 다른 절이 바뀌면 줄 번호가 밀리기 때문이다. 코드
  블록 안에서 `#`으로 시작하는 줄(셸의 주석)은 제목으로 보지 않는다.
- 그 절의 `sql` 블록을 `BEGIN`과 `COMMIT`을 포함해 적힌 그대로, 적힌 순서대로 실행한다. 블록
  하나를 asyncpg의 `execute`에 인자 없이 넘기면, asyncpg는 여러 문장을 한 번에 보내는 방식
  (simple query)으로 실행한다.
- 그 절에 `sql` 블록이 하나도 없거나 그 제목의 절이 없으면 실패한다. 제목이 바뀌거나 블록이
  사라졌을 때 아무것도 실행하지 않고 통과하면 안 되기 때문이다.
- 실행하는 연결과 결과를 읽는 연결을 나눈다. `COMMIT`이 빠져 트랜잭션이 열린 채로 남으면, 다른
  연결에서는 바뀐 내용이 보이지 않아 실패한다.
- README를 일부러 틀리게 바꾼 문서(`mutate`)로 같은 확인을 돌려, 확인이 실패하는지도 본다. README가
  스키마나 의도와 어긋나면 그 테스트가 빨개져야 하기 때문이다.

이 도구의 테스트는 같은 폴더의 test_readme.py에 있다.
"""

import re
from collections.abc import Sequence
from pathlib import Path

import asyncpg

README = Path(__file__).resolve().parents[2] / "README.md"

FENCE = "```"
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*$")


def read_readme() -> str:
    return README.read_text(encoding="utf-8")


def section_lines(markdown: str, title: str) -> list[str]:
    """제목이 `title`인 절의 줄. 제목 다음 줄부터, 수준이 같거나 높은 다음 제목의 앞까지다.

    그보다 낮은 수준의 제목(하위 절)은 절 안에 든다. 그런 제목이 없거나 둘 이상이면 ValueError다.
    """
    lines = markdown.splitlines()
    headings: list[tuple[int, int, str]] = []  # (줄의 위치, 수준, 제목)
    in_code = False
    for index, line in enumerate(lines):
        if line.strip().startswith(FENCE):
            in_code = not in_code
            continue
        if in_code:
            continue
        match = HEADING.match(line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2)))

    found = [heading for heading in headings if heading[2] == title]
    if len(found) != 1:
        raise ValueError(f"제목이 {title!r}인 절이 {len(found)}개 있습니다. 하나여야 합니다.")
    start, level, _ = found[0]
    end = next(
        (index for index, other_level, _ in headings if index > start and other_level <= level),
        len(lines),
    )
    return lines[start + 1 : end]


def code_blocks(lines: Sequence[str]) -> list[tuple[str, str]]:
    """줄들 안의 코드 블록. (여는 줄의 언어 표시, 내용)을 적힌 순서대로 돌려준다."""
    blocks: list[tuple[str, str]] = []
    info: str | None = None
    body: list[str] = []
    for line in lines:
        stripped = line.strip()
        if info is None:
            if stripped.startswith(FENCE):
                info = stripped.removeprefix(FENCE).strip()
                body = []
        elif stripped == FENCE:
            blocks.append((info, "\n".join(body)))
            info = None
        else:
            body.append(line)
    if info is not None:
        raise ValueError("닫히지 않은 코드 블록이 있습니다.")
    return blocks


def mutate(markdown: str, title: str, pattern: str, replacement: str) -> str:
    """제목이 `title`인 절 안에서만 `pattern`(여러 줄 모드의 정규식)을 바꾼 문서.

    바뀐 곳이 없으면 실패한다. README가 바뀌어 이 변형이 아무것도 바꾸지 못하면, 틀린 문서로
    확인하는 테스트가 README 그대로를 확인하게 되기 때문이다.
    """
    section = "\n".join(section_lines(markdown, title))
    changed, count = re.subn(pattern, replacement, section, flags=re.MULTILINE)
    assert count >= 1, f"{title!r} 절에 {pattern!r}이(가) 없습니다."
    assert markdown.count(section) == 1
    return markdown.replace(section, changed)


def section_sql(markdown: str, title: str) -> list[str]:
    """제목이 `title`인 절에 있는 `sql` 블록들. 절이 없거나 블록이 하나도 없으면 ValueError다."""
    blocks = [body for info, body in code_blocks(section_lines(markdown, title)) if info == "sql"]
    if not blocks:
        raise ValueError(f"{title!r} 절에 sql 블록이 없습니다.")
    return blocks


def plain_dsn(url: str) -> str:
    """asyncpg가 받는 주소. 테스트의 주소는 SQLAlchemy 형식(postgresql+asyncpg://)이다."""
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def fetch(url: str, sql: str) -> list[tuple[object, ...]]:
    """새 연결로 `sql`을 실행해 결과의 행을 튜플로 돌려준다."""
    conn = await asyncpg.connect(plain_dsn(url))
    try:
        return [tuple(row) for row in await conn.fetch(sql)]
    finally:
        await conn.close()


async def run_blocks(url: str, blocks: Sequence[str]) -> list[str]:
    """새 연결에서 블록마다 인자 없이 `execute`로 실행하고, 그동안 서버가 보낸 경고를 돌려준다.

    블록이 실패하면 그 예외(asyncpg.PostgresError)를 그대로 올린다. 연결을 닫으면 끝나지 않은
    트랜잭션은 되돌려진다.
    """
    warnings: list[str] = []

    def listen(_connection: object, message: object) -> None:
        severity = getattr(message, "severity_en", None) or getattr(message, "severity", "")
        if severity == "WARNING":
            warnings.append(str(message))

    conn = await asyncpg.connect(plain_dsn(url))
    conn.add_log_listener(listen)
    try:
        for block in blocks:
            await conn.execute(block)
        # 경고는 다음 질의의 응답보다 먼저 온다. 그래서 질의를 하나 더 보내 앞의 경고를 모두 받는다.
        await conn.fetchval("SELECT 1")
    finally:
        await conn.close()
    return warnings
