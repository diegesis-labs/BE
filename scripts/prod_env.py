"""운영의 값을 `.env.prod`에서 읽어 확인하고, Secret Manager에 올려 Cloud Run에 거는 스크립트(껍데기)."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

PROJECT = "diegesis-front"
REGION = "asia-southeast1"
SERVICE = "diegesis-be"
JOB = "diegesis-be-migrate"
RUNTIME_SERVICE_ACCOUNT = "be-run@diegesis-front.iam.gserviceaccount.com"
SECRET_PREFIX = "diegesis-be-"
DEFAULT_ENV_FILE = Path(__file__).resolve().parent.parent / ".env.prod"


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


class Runner(Protocol):
    def __call__(self, args: Sequence[str], *, stdin: str | None = None) -> CommandResult: ...


def subprocess_runner(args: Sequence[str], *, stdin: str | None = None) -> CommandResult:
    raise NotImplementedError


def main(argv: Sequence[str] | None = None, *, runner: Runner = subprocess_runner) -> int:
    raise NotImplementedError
