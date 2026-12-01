"""`.gitignore`가 레포에 들어가면 안 되는 파일을 빼는지 확인하는 테스트.

운영 로그인 점검은 mkcert로 만든 `localhost`의 인증서와 개인 키를 쓴다(docs/ADR.md의 ADR-035).
개인 키를 커밋하지 않는 것이 규칙이고 점검의 안내는 그 파일을 레포 밖에 두게 하지만, 사람이
레포 안에서 mkcert를 돌리면 `git add -A` 한 번으로 키가 공개 레포에 올라간다. 그래서 mkcert가
만드는 이름의 파일은 레포 어디에 있어도 git이 무시해야 한다(1차 리뷰 BEH-3).

`git check-ignore --no-index`는 파일이 없어도, 그리고 이미 추적되는 파일이라도 `.gitignore`의
규칙만으로 판정한다.
"""

import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def is_ignored(path: str) -> bool:
    completed = subprocess.run(
        ["git", "check-ignore", "--no-index", "--quiet", path],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    # 0은 무시함, 1은 무시하지 않음이다. 그 밖의 코드는 git이 판정하지 못한 것이다.
    assert completed.returncode in (0, 1), completed.stderr
    return completed.returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "localhost+1.pem",
        "localhost+1-key.pem",
        "phases/2-deploy/localhost+1-key.pem",
    ],
)
def test_mkcert가_만드는_인증서와_개인_키는_커밋되지_않는다(path: str) -> None:
    assert is_ignored(path)


@pytest.mark.parametrize("path", ["samples/books.json", "samples/unsu-joeun-nal.zip"])
def test_견본의_본문_파일과_만든_예시_묶음은_커밋되지_않는다(path: str) -> None:
    """견본의 본문과 그것으로 만든 zip은 레포에 두지 않는다(E3의 "범위 밖", D-58)."""
    assert is_ignored(path)
