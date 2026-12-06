"""README의 SQL을 읽어 실행하는 도구(tests/support/readme.py)의 테스트."""

import pytest

from tests.support.readme import code_blocks, mutate, run_blocks, section_lines, section_sql

TITLE = "찾는 절"


def test_section_is_found_by_title_and_ends_at_next_heading_of_same_level() -> None:
    markdown = "\n".join(
        [
            "# 문서",
            "## 앞 절",
            "앞",
            "## 찾는 절",
            "본문",
            "### 하위 절",
            "하위",
            "## 다음 절",
            "다음",
        ]
    )

    assert section_lines(markdown, "찾는 절") == ["본문", "### 하위 절", "하위"]


def test_hash_lines_in_code_blocks_are_not_headings() -> None:
    # README의 셸 블록에는 `# macOS의 터미널` 같은 주석이 있다. 이것을 제목으로 보면 절이 일찍
    # 끝나거나, 같은 글자의 주석을 절로 잘못 찾는다.
    markdown = "\n".join(
        [
            "## 찾는 절",
            "```bash",
            "# 셸의 주석",
            "```",
            "```sql",
            "SELECT 1;",
            "```",
            "## 다음 절",
            "```bash",
            "# 찾는 절",
            "```",
        ]
    )

    assert code_blocks(section_lines(markdown, "찾는 절")) == [
        ("bash", "# 셸의 주석"),
        ("sql", "SELECT 1;"),
    ]


def test_indented_code_blocks_in_list_items_are_read() -> None:
    # README는 목록의 항목 안에 들여 쓴 코드 블록을 둔다. 그 안의 `#` 줄도 제목이 아니다.
    markdown = "\n".join(
        [
            "## 찾는 절",
            "1. 실행합니다.",
            "   ```bash",
            "   # 셸의 주석",
            "   uv run x",
            "   ```",
            "## 다음 절",
        ]
    )

    assert code_blocks(section_lines(markdown, "찾는 절")) == [
        ("bash", "   # 셸의 주석\n   uv run x"),
    ]


@pytest.mark.parametrize("count", [0, 2])
def test_section_title_must_appear_exactly_once(count: int) -> None:
    markdown = "\n".join(["## 다른 절", "본문", *(["## 찾는 절", "본문"] * count)])

    with pytest.raises(ValueError, match="찾는 절"):
        section_lines(markdown, "찾는 절")


def test_section_sql_returns_only_sql_blocks_of_the_section_in_order() -> None:
    markdown = "\n".join(
        [
            f"## {TITLE}",
            "```bash",
            "psql",
            "```",
            "```sql",
            "SELECT 1;",
            "SELECT 2;",
            "```",
            "```sql",
            "SELECT 3;",
            "```",
            "## 다음 절",
            "```sql",
            "SELECT 4;",
            "```",
        ]
    )

    assert section_sql(markdown, TITLE) == ["SELECT 1;\nSELECT 2;", "SELECT 3;"]


@pytest.mark.parametrize(
    "markdown",
    [
        pytest.param(
            f"## {TITLE}\n```bash\npsql\n```\n## 다음 절\n```sql\nSELECT 1;\n```",
            id="no-sql-block",
        ),
        pytest.param("## 다른 이름의 절\n```sql\nSELECT 1;\n```", id="renamed-title"),
    ],
)
def test_section_sql_fails_when_nothing_would_run(markdown: str) -> None:
    with pytest.raises(ValueError):
        section_sql(markdown, TITLE)


def test_mutate_changes_only_the_section() -> None:
    markdown = "\n".join(
        [
            "## 앞 절",
            "```sql",
            "DELETE FROM books;",
            "```",
            f"## {TITLE}",
            "```sql",
            "DELETE FROM books WHERE id = 'a';",
            "```",
            "## 다음 절",
            "DELETE FROM books WHERE id = 'b';",
        ]
    )

    changed = mutate(markdown, TITLE, r"^DELETE FROM books\b.*$", "DELETE FROM book;")

    assert changed == markdown.replace("DELETE FROM books WHERE id = 'a';", "DELETE FROM book;")


def test_mutate_fails_when_nothing_is_changed() -> None:
    # 바꿀 글자가 그 절에 없으면, 틀린 문서로 확인하는 테스트가 README 그대로를 확인하게 된다.
    markdown = f"## 앞 절\nDELETE FROM books;\n## {TITLE}\nSELECT 1;\n"

    with pytest.raises(AssertionError):
        mutate(markdown, TITLE, r"DELETE FROM books", "DELETE FROM book")


def test_unclosed_code_block_fails() -> None:
    with pytest.raises(ValueError, match="닫히지 않은"):
        code_blocks(["```sql", "SELECT 1;"])


@pytest.mark.integration
async def test_run_blocks_reports_server_warnings(clean_db: str) -> None:
    # README의 SQL을 확인하는 테스트의 `warnings == []`가 빈 검출기 때문에 통과하는 것이 아님을
    # 확인한다. 트랜잭션 밖의 COMMIT에는 PostgreSQL이 경고("there is no transaction in progress")를
    # 보낸다.
    assert await run_blocks(clean_db, ["SELECT 1;"]) == []
    assert len(await run_blocks(clean_db, ["SELECT 1;", "COMMIT;"])) == 1
