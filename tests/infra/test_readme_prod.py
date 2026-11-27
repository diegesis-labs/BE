"""README의 운영 절차가 버전을 정하는 파일과 맞는지 확인하는 테스트.

PostgreSQL의 버전은 `compose.yaml`의 `db` 서비스의 이미지에만 적는다(docs/DEVELOPMENT.md 1절).
그런데 README의 "운영 환경을 처음 세우기"는 Neon 프로젝트를 만드는 명령에 `--pg-version`을 숫자로
적어야 한다. 운영의 PostgreSQL을 로컬과 테스트의 버전과 같게 두기로 했으므로(docs/ADR.md의
ADR-034), 그 숫자가 compose.yaml의 이미지와 같은지를 여기서 대조한다. compose.yaml의 이미지를 올리고
README를 고치지 않으면 이 테스트가 빨개진다.
"""

import re
from pathlib import Path

from tests.support.postgres import db_image

README = Path(__file__).resolve().parents[2] / "README.md"

PG_VERSION_FLAG = re.compile(r"--pg-version[ =](\S+)")
IMAGE_PG_MAJOR = re.compile(r"-pg(\d+)$")


def compose_pg_major() -> str:
    image = db_image()
    match = IMAGE_PG_MAJOR.search(image)
    assert match, f"compose.yaml의 db 이미지에서 PostgreSQL의 주 버전을 읽지 못했다: {image}"
    return match.group(1)


def test_readme의_neon_프로젝트는_compose의_postgresql과_같은_버전으로_만든다() -> None:
    versions = PG_VERSION_FLAG.findall(README.read_text(encoding="utf-8"))

    # 명령이 사라지거나 꼴이 바뀌어 하나도 찾지 못하면, 대조하지 않고 통과하게 된다.
    assert versions, "README에서 --pg-version을 찾지 못했다"
    assert set(versions) == {compose_pg_major()}
