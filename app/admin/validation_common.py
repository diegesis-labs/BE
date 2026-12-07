"""두 묶음(책, 음악)의 검증이 함께 쓰는 검사(docs/AI_CONTRACT.md 2절과 5절, ADR-066).

책 묶음의 검증(app/admin/validation.py)과 음악 묶음의 검증이 이 모듈의 것을 가져다 쓴다. 같은
규칙을 한 곳에만 두어, 한쪽의 규칙만 고쳐지는 일이 없게 하기 위해서다(ADR-066). 여기에 있는 것은
다음과 같다.

- 종류와 규격 버전 번호의 확인(kind_or_version_error). 기대하는 bundle_type은 부르는 쪽이 넘긴다.
- 필드 하나의 검사. 필수 필드와 타입, 저장할 수 없는 글자, 평가 라벨.
- 벡터 하나의 검사와 정규화(check_vector).
- 묶음을 검사하는 도구(BundleChecker). 오류, 무시한 필드, 정규화한 수를 찾은 순서대로 모으고,
  embedding_models를 등록된 모델과 대조하고, files.embeddings와의 짝을 보고, 줄의 id를 검사하고,
  벡터 파일을 검사하고, 어댑터가 읽지 못한 파일과 줄을 다룬다. 묶음마다의 검사기가 이것을
  이어받는다.
- 어댑터의 읽기 오류 가운데 응답할 것을 고르는 일(spec_read_errors).
- reason에 받은 값을 적는 도구(show, show_many).

벡터 파일이 가리키는 것(책은 장면, 음악은 구간)의 낱말은 부르는 쪽이 noun으로 넘긴다. reason의
조사는 받침이 있는 낱말에 맞춰 적었으므로, noun은 받침으로 끝나는 낱말이어야 한다. 묶음마다의
규칙(책 ID, 문장, 챕터, 장면의 범위, 곡과 구간의 규칙)은 이 모듈에 두지 않는다.

지키는 것:

- 순수 함수다. 데이터베이스, 파일, 네트워크, 시각, 난수, 설정을 쓰지 않고, 받은 값을 바꾸지 않는다.
  같은 입력에는 오류의 순서까지 같은 결과를 낸다. 그래서 출력의 순서를 집합의 순서에 맡기지 않는다.
- app/의 모듈 가운데 app/core/ports.py만 import한다. 묶음마다의 검증 모듈을 import하지
  않는다(ADR-048).
- 한 곳이 어긋나서 검사할 수 없게 된 항목은 건너뛴다. 고칠 곳 하나가 오류 하나로 보이게 하기
  위해서다. 어댑터가 읽지 못한 줄과 파일(ReadBundle.errors)도 같다.
- reason에는 어긋난 필드의 이름과 받은 값을 적는다. 받은 값의 문자열은 앞부분만 적는다. 벡터 파일의
  오류에는 문제가 된 항목의 ID를 적는다.
- 규격에 없는 필드는 오류가 아니다. 그 이름만 모은다(ADR-044).
- 저장하는 문자열에 U+0000이나 짝이 없는 서로게이트가 있으면 그 자리의 오류로 낸다. 데이터베이스가
  저장하지 못하는 글자라서, 통과시키면 저장하다가 위치 없는 500이 되기 때문이다. 짝이 없는
  서로게이트는 UTF-8로 나타낼 수도 없다(docs/AI_CONTRACT.md 2절).
- 벡터의 길이는 표준 라이브러리의 math로 계산하고, 받은 값의 정밀도를 그대로 둔다. 32비트 실수로
  반올림하는 것은 저장할 때 데이터베이스의 일이다(ADR-045, ADR-046).
"""

import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeGuard, cast

from app.core.ports import BundleError, EmbeddingModelInfo, JsonLine, ReadBundle, VectorRow

MANIFEST_FILE = "manifest.json"
# gems에 쓸 수 있는 아홉 값(docs/AI_CONTRACT.md 2절). 안내 문구에는 이 순서로 적는다.
GEMS_DIMENSIONS = (
    "wonder",
    "transcendence",
    "tenderness",
    "nostalgia",
    "peacefulness",
    "power",
    "joyful_activation",
    "tension",
    "sadness",
)
_GEMS = frozenset(GEMS_DIMENSIONS)
# 벡터의 길이가 1에서 이만큼 넘게 벗어나면 정규화한다. 이만큼 이하로 벗어난 벡터는 받은 값 그대로
# 둔다(docs/AI_CONTRACT.md 2절, ADR-045).
NORM_TOLERANCE = 0.001

# manifest.json의 embedding_models의 항목에서 규격에 있는 필드(docs/AI_CONTRACT.md 4절과 3.1절).
_MODEL_FIELDS = frozenset({"name", "dim"})

# 데이터베이스가 저장하지 못하는 글자. U+0000은 text와 JSONB에 담기지 않고, 짝이 없는 서로게이트는
# UTF-8로 인코딩되지 않는다. JSON의 \u0000이나 \ud800 같은 이스케이프로 묶음에 들어올 수 있다.
UNSTORABLE_CHARACTER = re.compile(r"[\x00\ud800-\udfff]")

# reason에 받은 값을 적을 때 문자열은 이 글자 수까지, 목록의 값은 이 개수까지만 적는다.
_SHOWN_CHARS = 40
_SHOWN_ITEMS = 5

# 필드가 없는 것과 null로 적은 것을 가르는 표시.
MISSING = object()

Report = Callable[[str], None]


@dataclass(frozen=True)
class IgnoredField:
    """규격에 없어서 읽지 않은 필드 하나(docs/API.md 4.9절의 ignored_fields의 항목)."""

    file: str
    field: str


@dataclass(frozen=True)
class NormalizedEmbeddings:
    """길이가 1이 아니어서 정규화한 벡터가 있는 파일 하나와 그 수(normalized_embeddings의 항목)."""

    file: str
    count: int


# --- 종류와 규격 버전 번호 ----------------------------------------------------------------


def kind_or_version_error(
    manifest: object, *, bundle_type: str, bundle_name: str, accepted: int
) -> BundleError | None:
    """manifest.json으로 그 종류의 묶음과 받는 규격 버전 번호임을 확인할 수 없으면 그 오류 하나.

    bundle_type은 기대하는 manifest.json의 bundle_type이고, bundle_name은 reason에 적을 그 묶음의
    이름이다(예: "book"과 "책 묶음"). accepted는 받는 규격 버전 번호다(ADR-049). 종류를 먼저 보고,
    종류가 맞을 때에만 번호를 본다.
    """

    def stop(reason: str) -> BundleError:
        return BundleError(file=MANIFEST_FILE, reason=reason)

    expected = f"이 경로는 {bundle_name}({bundle_type})만 받습니다."
    if not isinstance(manifest, dict):
        return stop(f"manifest.json의 값이 객체가 아닙니다(받은 값: {show(manifest)}).")
    received_type = manifest.get("bundle_type", MISSING)
    if received_type is MISSING:
        return stop(f"필수 필드 bundle_type이 없습니다. {expected}")
    if received_type != bundle_type:
        return stop(f"받을 수 없는 bundle_type({show(received_type)})입니다. {expected}")
    version = manifest.get("schema_version_no", MISSING)
    if version is MISSING:
        return stop(f"필수 필드 schema_version_no가 없습니다. 받는 번호는 {accepted}입니다.")
    if not is_integer(version):
        return stop(
            f"schema_version_no의 타입이 맞지 않습니다(기대: 정수, 받은 값: {show(version)}). "
            f"받는 번호는 {accepted}입니다."
        )
    if version != accepted:
        return stop(
            f"받을 수 없는 schema_version_no({show(version)})입니다. 받는 번호는 {accepted}입니다."
        )
    return None


# --- 검사의 중간 결과 ---------------------------------------------------------------------


@dataclass(frozen=True)
class ModelList:
    """manifest.json의 embedding_models를 읽은 것.

    - accepted: 등록된 모델과 이름과 차원이 맞는 모델. 이름에서 차원으로 가며 적힌 순서다.
    - named: 이름을 읽을 수 있는 모델의 이름. 두 번 적힌 이름은 한 번이다.
    - unregistered: named 가운데 등록되지 않은 이름. 있는지만 보므로 집합이다.
    - complete: 목록을 읽었고, 비어 있지 않으며, 모든 항목의 이름을 읽었다. 거짓이면
      files.embeddings와의 짝을 보지 않는다. 짝이 안 맞는 것이 embedding_models의 그 문제 때문일 수
      있기 때문이다.
    """

    accepted: Mapping[str, int]
    named: Sequence[str]
    unregistered: frozenset[str]
    complete: bool


@dataclass(frozen=True)
class ModelFile:
    """검사할 벡터 파일 하나.

    dim은 값의 수를 견줄 차원이다. 모델이 등록된 것과 이름과 차원이 맞을 때에만 있다. 등록되지
    않았거나, 차원이 등록된 값과 다르거나, 차원을 읽을 수 없어 manifest.json의 오류가 난 모델은
    None이며, 그 벡터 파일의 값의 수를 견주지 않는다. 그 오류에서 따라 나오는 오류이기 때문이다.
    """

    file: str
    dim: int | None


@dataclass(frozen=True)
class ItemIds:
    """JSONL 파일에서 읽은 항목(장면이나 구간)의 ID. 벡터 파일이 가리키는 항목을 견주는 데 쓴다.

    - known: id를 읽은 항목의 ID. 처음 나온 줄의 순서이며 한 번씩이다. 이 항목들에 벡터가 없다는
      것은 complete와 관계없이 견준다. 다른 줄의 ID를 몰라도 판정할 수 있기 때문이다.
    - complete: 파일의 모든 줄을 읽었고 모든 줄의 id를 문자열로 읽었으며 그 문자열에 저장할 수 없는
      글자가 없다. 거짓이면 항목의 ID를 다 알 수 없으므로 "없는 항목을 가리킨다"를 견주지 않는다.
    - repeated: 두 줄 이상에 나온 ID. 겹친 줄의 항목이 원래 어느 ID였는지 알 수 없으므로, 있으면
      "없는 항목을 가리킨다"를 견주지 않고, 그 ID의 행이 여럿인 것도 오류로 내지 않는다.
    - too_long: 바이트 수의 상한을 넘는 ID. 그 줄의 오류이므로 known에 넣지 않지만, 읽은 ID이므로
      complete를 거짓으로 만들지 않는다. 벡터 파일의 그 ID의 행은 "없는 항목을 가리킨다"가 아니다.
      벡터 파일에 그 ID의 행이 없으면, 그 항목을 다른 ID로 가리켰을 수 있으므로 "없는 항목을
      가리킨다"를 견주지 않는다.
    """

    known: Sequence[str]
    complete: bool
    repeated: frozenset[str]
    too_long: frozenset[str]


# 파일을 읽지 못했거나 어느 파일인지 알 수 없을 때의 ID. 아무것도 모르는 것으로 친다.
UNKNOWN_ITEM_IDS = ItemIds(known=(), complete=False, repeated=frozenset(), too_long=frozenset())


@dataclass(frozen=True)
class VectorFileCheck:
    """벡터 파일 하나를 검사한 결과.

    vectors는 오류가 없는 벡터를 항목의 ID에서 정규화를 마친 값으로 담는다. normalized는 그 가운데
    정규화한 벡터의 수다.
    """

    vectors: Mapping[str, Sequence[float]]
    normalized: int


def read_item_ids(
    lines: Sequence[JsonLine], *, has_unread_lines: bool, max_id_bytes: int
) -> ItemIds:
    """JSONL 파일의 줄에서 항목의 ID를 읽는다. 줄의 다른 필드에 오류가 있어도 id만 본다.

    저장할 수 없는 글자가 든 ID는 읽지 못한 ID로 친다(known에 넣지 않고 complete를 거짓으로 한다).
    벡터 파일은 그 항목을 다른 ID로 가리킬 수 있으므로(Parquet의 문자열은 짝이 없는 서로게이트를
    담지 못한다), 견주면 그 ID의 오류에서 "없는 항목을 가리킨다"와 "항목에 벡터가 없다"가 따라
    나온다.

    UTF-8로 max_id_bytes를 넘는 ID는 too_long에 따로 둔다. Parquet에 그대로 담기는 문자열이므로,
    벡터 파일이 그 ID를 그대로 가리키면 다른 행이 없는 항목을 가리키는지 견줄 수 있다.
    """
    known: dict[str, None] = {}
    too_long: dict[str, None] = {}
    repeated: dict[str, None] = {}
    complete = not has_unread_lines
    for line in sorted(lines, key=lambda line: line.line_no):
        value = line.value
        item_id = cast("Mapping[str, object]", value).get("id") if isinstance(value, dict) else None
        if not isinstance(item_id, str) or UNSTORABLE_CHARACTER.search(item_id):
            complete = False
        elif item_id in known or item_id in too_long:
            repeated[item_id] = None
        elif not fits_id_bytes(item_id, max_id_bytes):
            too_long[item_id] = None
        else:
            known[item_id] = None
    return ItemIds(
        known=tuple(known),
        complete=complete,
        repeated=frozenset(repeated),
        too_long=frozenset(too_long),
    )


def fits_id_bytes(item_id: str, max_id_bytes: int) -> bool:
    """항목의 ID가 UTF-8로 max_id_bytes 이하인가. 저장할 수 있는 글자만 든 ID에 쓴다."""
    return len(item_id.encode()) <= max_id_bytes


# --- 묶음을 검사하는 도구 -----------------------------------------------------------------


class BundleChecker:
    """종류와 버전을 통과한 묶음 하나를 검사하는 도구. 묶음마다의 검사기가 이것을 이어받는다.

    찾은 오류를 errors에 찾은 순서대로 모은다. 규격에 없는 필드와 파일별로 정규화한 벡터의 수도
    찾은 순서대로 모은다. 순서를 집합에 맡기지 않으므로 같은 입력에는 언제나 같은 순서다.

    noun은 벡터 파일이 가리키는 항목의 낱말이며(책은 "장면", 음악은 "구간") reason에 쓴다. 받침으로
    끝나는 낱말이어야 한다.
    """

    def __init__(
        self, bundle: ReadBundle, registered_models: Sequence[EmbeddingModelInfo], *, noun: str
    ) -> None:
        self._bundle = bundle
        self._registered = {model.name: model.dim for model in registered_models}
        self._noun = noun
        # 어댑터가 오류를 올린 파일. 읽지 못한 파일마다 읽기 오류 전체를 훑지 않도록 한 번 모은다.
        self._files_with_read_errors = frozenset(error.file for error in bundle.errors)
        self.errors: list[BundleError] = []
        # 값은 쓰지 않는다. 처음 넣은 순서를 지키며 겹치는 것을 한 번만 담으려고 dict를 쓴다.
        self._ignored: dict[IgnoredField, None] = {}
        self._normalized: dict[str, int] = {}

    def ignored_fields(self) -> tuple[IgnoredField, ...]:
        """규격에 없는 필드. 파일마다 같은 필드는 한 번이며 찾은 순서다."""
        return tuple(self._ignored)

    def normalized_embeddings(self) -> tuple[NormalizedEmbeddings, ...]:
        """정규화한 벡터가 있는 벡터 파일과 그 수. 수가 0인 파일은 담지 않는다."""
        return tuple(
            NormalizedEmbeddings(file=file, count=count)
            for file, count in self._normalized.items()
            if count > 0
        )

    def reporter(self, file: str, line_no: int | None = None) -> Report:
        """그 파일(과 줄)의 오류를 errors에 더하는 report."""

        def report(reason: str) -> None:
            self.errors.append(BundleError(file=file, reason=reason, line_no=line_no))

        return report

    # --- manifest.json ------------------------------------------------------------------

    def check_embedding_models(self, manifest: Mapping[str, object], report: Report) -> ModelList:
        """manifest.json의 embedding_models를 검사하고 등록된 모델과 이름과 차원을 글자 그대로
        견준다(ADR-043). 빈 목록, 두 번 적은 모델, 등록되지 않은 모델, 차원이 다른 모델은 오류다."""
        items = required_list(manifest, "embedding_models", "embedding_models", report)
        if items is None:
            return ModelList(accepted={}, named=[], unregistered=frozenset(), complete=False)
        if not items:
            report(
                "embedding_models가 빈 목록입니다. "
                f"모든 {self._noun}에 벡터가 있어야 하므로 모델을 하나 이상 적어야 합니다."
            )
            return ModelList(accepted={}, named=[], unregistered=frozenset(), complete=False)
        accepted: dict[str, int] = {}
        named: dict[str, None] = {}
        unregistered: set[str] = set()
        complete = True
        for position, item in enumerate(items):
            path = f"embedding_models.{position}"
            model = as_object(item, path, report)
            if model is None:
                complete = False
                continue
            name = required_str(model, "name", f"{path}.name", report)
            dim = required_int(model, "dim", f"{path}.dim", report)
            if name is None:
                complete = False
                continue
            if name in named:
                report(f"임베딩 모델({show(name)})을 embedding_models에 두 번 적었습니다.")
                continue
            named[name] = None
            registered_dim = self._registered.get(name)
            if registered_dim is None:
                report(f"등록되지 않은 임베딩 모델({show(name)})입니다.")
                unregistered.add(name)
            elif dim is not None and dim != registered_dim:
                report(
                    f"임베딩 모델({show(name)})의 dim({dim})이 "
                    f"등록된 차원({registered_dim})과 다릅니다."
                )
            elif dim is not None:
                accepted[name] = dim
        return ModelList(
            accepted=accepted,
            named=list(named),
            unregistered=frozenset(unregistered),
            complete=complete,
        )

    def check_embedding_files(
        self, files: Mapping[str, object], models: ModelList, report: Report
    ) -> Mapping[str, ModelFile]:
        """manifest.json의 files.embeddings를 검사하고 embedding_models와의 짝을 본다.

        files는 manifest.json의 files 객체다. embedding_models에서 이름을 읽은 모델 가운데
        files.embeddings에 파일 이름이 문자열로 적힌 것을, 모델의 이름에서 검사할 벡터 파일로 가는
        값으로 돌려준다. embedding_models에 적힌 순서다.
        """
        embeddings = required_object(files, "embeddings", "files.embeddings", report)
        model_files: dict[str, ModelFile] = {}
        if embeddings is None:
            return model_files
        for name in models.named:
            # 짝은 embedding_models를 다 읽었을 때에만 견준다. 그리고 등록되지 않은 이름은 대개
            # 이름을 잘못 적은 것이므로, 그 이름의 파일이 없다는 오류를 따로 내지 않는다.
            pairs_checked = models.complete and name not in models.unregistered
            file_name = embeddings.get(name, MISSING)
            if file_name is MISSING:
                if pairs_checked:
                    report(f"files.embeddings에 임베딩 모델({show(name)})의 벡터 파일이 없습니다.")
            elif not isinstance(file_name, str):
                if pairs_checked:
                    report(type_mismatch(f"files.embeddings의 {show(name)}", "문자열", file_name))
            else:
                # manifest.json의 오류가 난 모델의 벡터 파일도 값은 검사한다. 차원만 견주지 않는다.
                model_files[name] = ModelFile(file=file_name, dim=models.accepted.get(name))
        if models.complete:
            # 이름의 수에 비례하는 시간에 끝내도록 집합으로 찾는다. 목록에서 찾으면 제곱이 된다.
            named = frozenset(models.named)
            for name in embeddings:
                if name not in named:
                    report(
                        f"files.embeddings에 embedding_models에 없는 임베딩 모델({show(name)})이 "
                        "있습니다."
                    )
        return model_files

    # --- JSONL 줄의 id ------------------------------------------------------------------

    def check_item_id(
        self,
        item: Mapping[str, object],
        line_no: int,
        first_line_of: dict[str, int],
        report: Report,
        *,
        max_id_bytes: int,
    ) -> str | None:
        """줄의 id를 검사한다. 저장하는 필수 문자열이며, UTF-8로 max_id_bytes 이하이고 묶음 안에서
        겹치지 않아야 한다.

        처음 본 id는 first_line_of에 그 줄 번호와 함께 적는다. 겹친 id는 뒤의 줄에 오류 하나를 내고
        reason에 앞의 줄 번호를 적는다. 읽은 id를 돌려주되, 없거나 문자열이 아니거나 저장할 수 없는
        글자가 있거나 너무 길면 None이다. 너무 긴 id도 first_line_of에는 적는다. 같은 id가 또 나오면
        겹친 것이기 때문이다.
        """
        item_id = required_text(item, "id", "id", report)
        too_long = item_id is not None and not fits_id_bytes(item_id, max_id_bytes)
        if item_id is not None and too_long:
            report(
                f"id가 UTF-8로 {len(item_id.encode()):,}바이트입니다. "
                f"{self._noun}의 id는 {max_id_bytes}바이트 이하여야 합니다."
            )
        if item_id is not None:
            if item_id in first_line_of:
                report(
                    f"id({show(item_id)})가 "
                    f"{first_line_of[item_id]}번째 줄의 {self._noun}과 중복됩니다. "
                    f"{self._noun}의 id는 묶음 안에서 겹치지 않아야 합니다."
                )
            else:
                first_line_of[item_id] = line_no
        if too_long:
            return None
        return item_id

    # --- 벡터 파일 ----------------------------------------------------------------------

    def check_vectors(
        self, model_files: Mapping[str, ModelFile], ids: ItemIds
    ) -> dict[str, Mapping[str, Sequence[float]]] | None:
        """모델마다 벡터 파일을 검사하고 정규화한 수를 파일별로 센다.

        모든 벡터 파일을 읽었고 벡터 파일의 오류가 없으면, 모델 이름에서 항목 ID별 벡터로 가는 값을
        돌려준다. 어댑터가 읽지 못한 벡터 파일은 검사하지 않는다. 어댑터가 이미 그 오류를 올렸다.
        두 모델이 같은 파일을 가리키면 같은 차원으로는 한 번만 검사하고 한 번만 센다.
        """
        errors_before = len(self.errors)
        checked: dict[tuple[str, int | None], VectorFileCheck | None] = {}
        embeddings: dict[str, Mapping[str, Sequence[float]]] = {}
        complete = True
        for model, target in model_files.items():
            key = (target.file, target.dim)
            if key not in checked:
                rows = self.read_vector_rows(target.file)
                result = None if rows is None else self.check_vector_file(target, rows, ids)
                checked[key] = result
                if result is not None and target.file not in self._normalized:
                    self._normalized[target.file] = result.normalized
            result = checked[key]
            if result is None:
                complete = False
                continue
            embeddings[model] = result.vectors
        if not complete or len(self.errors) > errors_before:
            return None
        return embeddings

    def check_vector_file(
        self, target: ModelFile, rows: Sequence[VectorRow], ids: ItemIds
    ) -> VectorFileCheck:
        """벡터 파일 하나를 검사한다. 오류는 file이 그 파일이고 line_no가 없다.

        따라 나오는 오류를 만들지 않도록:

        - 항목의 ID를 다 알 수 없거나(ids.complete가 거짓) 항목의 ID가 겹치면, 행이 없는 항목을
          가리키는지 견주지 않는다. 너무 긴 항목 ID(ids.too_long) 가운데 이 파일에 행이 없는 것이
          있어도 견주지 않는다. 그 항목을 다른 ID로 가리킨 행이 있을 수 있기 때문이다. 너무 긴 ID의
          행은 없는 항목을 가리키는 행이 아니다.
        - 이 파일에 id를 읽을 수 없는 행이 있으면, 벡터가 없는 항목이 있는지 견주지 않는다. 그 행이
          그 항목의 벡터일 수 있기 때문이다. 벡터가 없는지는 id를 읽은 항목(ids.known)에 대해서만
          견주므로, 항목의 ID를 다 알 수 없어도 견준다.
        - 같은 항목의 행이 여럿이면 오류 하나를 내고 앞의 행만 검사한다. 없는 항목을 가리키는 행은
          그 오류 하나만 낸다. 값의 문제는 벡터 하나에 오류 하나다.
        """
        noun = self._noun
        report = self.reporter(target.file)
        counts: dict[str, int] = {}
        unreadable_ids: list[object] = []
        for row in rows:
            if isinstance(row.id, str):
                counts[row.id] = counts.get(row.id, 0) + 1
            else:
                unreadable_ids.append(row.id)
        if unreadable_ids:
            report(
                f"id 열에 문자열이 아닌 값({show_many(unreadable_ids)})이 있습니다. "
                f"id 열에는 {noun}의 ID를 적어야 합니다."
            )

        known = set(ids.known)
        check_targets = (
            ids.complete and not ids.repeated and all(item_id in counts for item_id in ids.too_long)
        )
        vectors: dict[str, list[float]] = {}
        normalized = 0
        seen: set[str] = set()
        for row in rows:
            item_id = row.id
            if not isinstance(item_id, str) or item_id in seen:
                continue
            seen.add(item_id)
            if check_targets and item_id not in known and item_id not in ids.too_long:
                report(
                    f"없는 {noun}({show(item_id)})을 가리키는 행이 있습니다. "
                    f"{noun} 파일에 그 id의 {noun}이 없습니다."
                )
                continue
            if counts[item_id] > 1 and item_id not in ids.repeated:
                report(
                    f"{noun} {show(item_id)}의 벡터가 {counts[item_id]}개 있습니다. "
                    f"{noun}마다 하나씩 있어야 합니다."
                )
            checked = check_vector(item_id, row.embedding, target.dim, report, noun=noun)
            if checked is not None:
                vectors[item_id], was_normalized = checked
                if was_normalized:
                    normalized += 1

        if not unreadable_ids:
            for item_id in ids.known:
                if item_id not in counts:
                    report(
                        f"{noun} {show(item_id)}의 벡터가 없습니다. "
                        f"모든 {noun}에 모델마다 벡터가 하나씩 있어야 합니다."
                    )
        return VectorFileCheck(vectors=vectors, normalized=normalized)

    # --- 규격에 없는 필드 ---------------------------------------------------------------

    def note_ignored(
        self, file: str, value: Mapping[str, object], known: frozenset[str], prefix: str
    ) -> None:
        """value의 필드 가운데 known에 없는 것을 무시한 필드로 담는다. 이름은 prefix로 시작한다."""
        for key in value:
            if key not in known:
                self._ignored.setdefault(IgnoredField(file=file, field=f"{prefix}{key}"), None)

    def note_embedding_models_ignored(self, manifest: Mapping[str, object]) -> None:
        """manifest.json의 embedding_models의 항목마다 규격에 없는 필드를 담는다.

        이름은 embedding_models.으로 시작하며 목록의 인덱스는 적지 않는다.
        """
        models = manifest.get("embedding_models")
        if isinstance(models, list):
            for model in cast("list[object]", models):
                if isinstance(model, dict):
                    self.note_ignored(
                        MANIFEST_FILE,
                        cast("Mapping[str, object]", model),
                        _MODEL_FIELDS,
                        "embedding_models.",
                    )

    # --- 읽은 파일 ----------------------------------------------------------------------

    def read_lines(self, name: str) -> Sequence[JsonLine] | None:
        """manifest.json에 적힌 JSONL 파일의 줄. 어댑터가 읽지 못했으면 None이다."""
        lines = self._bundle.jsonl_files.get(name)
        if lines is None:
            self.report_if_unread_silently(name)
        return lines

    def read_vector_rows(self, name: str) -> Sequence[VectorRow] | None:
        """manifest.json에 적힌 벡터 파일의 행. 어댑터가 읽지 못했으면 None이다."""
        rows = self._bundle.vector_files.get(name)
        if rows is None:
            self.report_if_unread_silently(name)
        return rows

    def report_if_unread_silently(self, name: str) -> None:
        """어댑터는 읽지 못한 파일의 오류를 errors에 담는다(app/core/ports.py).

        그 약속과 달리 오류 없이 파일이 빠져 있으면 그 파일의 오류를 낸다. 오류도 결과도 없는
        검증이나, 벡터가 빠진 결과를 돌려주지 않기 위해서다.
        """
        if name not in self._files_with_read_errors:
            self.reporter(name)("묶음에서 이 파일을 읽지 못했습니다.")

    def unread_line_nos(self, name: str) -> list[int]:
        """어댑터가 읽지 못한 그 파일의 줄 번호. 겹치는 번호는 한 번이다."""
        line_nos: dict[int, None] = {}
        for error in self._bundle.errors:
            if error.file == name and error.line_no is not None:
                line_nos[error.line_no] = None
        return list(line_nos)


def spec_read_errors(bundle: ReadBundle, files_fields: frozenset[str]) -> tuple[BundleError, ...]:
    """어댑터의 읽기 오류(ReadBundle.errors) 가운데 응답할 것. 규격에 없는 키에만 적힌 파일의 오류를
    뺀다. 순서는 그대로다.

    files_fields는 그 종류의 규격이 manifest.json의 files에 두는 키다. 어댑터는 묶음의 종류를 보지
    않고 두 묶음의 키에 적힌 파일을 모두 읽으므로(ADR-048), errors에는 규격에 없는 키가 가리키는
    파일의 오류도 들어 있다. 그 키는 무시한 필드이고, 규격에 없는 필드가 있어도 적재는 실패하지
    않는다(docs/AI_CONTRACT.md 2절). 그래서 그 파일을 읽지 못했다고 묶음을 거부하지 않는다. 규격에
    있는 키도 같은 이름을 가리키면 그 파일의 오류로 남긴다.

    다만 규격에 있는 벡터 키(files.embeddings)만 같은 이름을 가리키고 그 파일을 벡터 파일로는
    읽었으면(vector_files에 있음), 그 이름의 오류는 규격에 없는 키로 JSONL로 읽다 난 것이므로
    뺀다. 오류에는 파일의 이름만 있고 어느 키로 읽다 났는지는 없기 때문이다.
    """
    manifest = bundle.manifest
    files = (
        cast("Mapping[str, object]", manifest).get("files") if isinstance(manifest, dict) else None
    )
    if not isinstance(files, dict):
        return tuple(bundle.errors)
    in_spec: set[str] = set()
    in_spec_vectors: set[str] = set()
    outside: set[str] = set()
    for key, value in cast("Mapping[str, object]", files).items():
        if isinstance(value, str):
            (in_spec if key in files_fields else outside).add(value)
        elif isinstance(value, dict) and key in files_fields:
            # files.embeddings. 모델의 이름에서 벡터 파일의 이름으로 간다.
            names = cast("Mapping[str, object]", value).values()
            in_spec_vectors.update(name for name in names if isinstance(name, str))
    unread_vectors = in_spec_vectors - bundle.vector_files.keys()
    ignored = outside - in_spec - unread_vectors
    return tuple(error for error in bundle.errors if error.file not in ignored)


# --- 벡터 하나의 검사와 정규화 ------------------------------------------------------------


def check_vector(
    item_id: str, embedding: object, dim: int | None, report: Report, *, noun: str
) -> tuple[list[float], bool] | None:
    """벡터 하나를 검사하고 정규화한다. 문제가 있으면 오류 하나를 내고 None을 돌려준다.

    맞으면 (저장할 값, 정규화했는가)를 돌려준다. 길이가 1에서 NORM_TOLERANCE 이하로 벗어난 벡터는
    받은 값 그대로 두고, 넘게 벗어난 벡터만 길이로 나눈다. dim이 None이면 값의 수를 견주지 않는다.
    받은 목록을 바꾸지 않고 언제나 새 목록을 돌려준다. noun은 그 벡터가 가리키는 항목의 낱말이다.
    """
    label = f"{noun} {show(item_id)}의 벡터"
    if isinstance(embedding, str | bytes) or not isinstance(embedding, Sequence):
        report(f"{label}가 실수의 목록이 아닙니다(받은 값: {show(embedding)}).")
        return None
    items = cast("Sequence[object]", embedding)
    wrong = [item for item in items if not is_number(item)]
    if wrong:
        report(f"{label}에 실수가 아닌 값({show_many(wrong)})이 있습니다.")
        return None
    if dim is not None and len(items) != dim:
        report(f"{label}에 든 값의 수({len(items)})가 manifest.json에 적힌 차원({dim})과 다릅니다.")
        return None
    values = [as_float(cast("int | float", item)) for item in items]
    if not all(math.isfinite(value) for value in values):
        report(f"{label}에 NaN이나 무한대가 있습니다.")
        return None
    largest = max((abs(value) for value in values), default=0.0)
    if largest == 0:
        report(f"{label}의 길이가 0입니다. 길이가 0인 벡터는 정규화할 수 없습니다.")
        return None
    if abs(math.hypot(*values) - 1) <= NORM_TOLERANCE:
        return values, False
    # 가장 큰 값으로 먼저 나눈다. 값이 아주 크거나 작아도 길이를 구하다 넘치거나 0이 되지 않는다.
    scaled = [value / largest for value in values]
    length = math.hypot(*scaled)
    return [value / length for value in scaled], True


def as_float(value: int | float) -> float:
    """정수도 실수로 받는다. 실수로 나타낼 수 없을 만큼 큰 정수는 무한대로 친다."""
    try:
        return float(value)
    except OverflowError:
        return math.inf if value > 0 else -math.inf


# --- 필드 하나의 검사 ---------------------------------------------------------------------


@dataclass(frozen=True)
class Kind:
    """필수 필드가 가져야 하는 값의 종류."""

    label: str
    accepts: Callable[[object], bool]


def is_integer(value: object) -> TypeGuard[int]:
    # bool은 int의 하위 타입이다. true를 정수로 받지 않도록 먼저 거른다.
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: object) -> TypeGuard[int | float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


STRING = Kind("문자열", lambda value: isinstance(value, str))
INTEGER = Kind("정수", is_integer)
BOOLEAN = Kind("true 또는 false", lambda value: isinstance(value, bool))
OBJECT = Kind("객체", lambda value: isinstance(value, dict))
LIST = Kind("목록", lambda value: isinstance(value, list))


def type_mismatch(path: str, expected: str, value: object) -> str:
    return f"{path}의 타입이 맞지 않습니다(기대: {expected}, 받은 값: {show(value)})."


def required(
    container: Mapping[str, object], key: str, path: str, kind: Kind, report: Report
) -> object:
    """필수 필드의 값. 없거나 종류가 다르면(null 포함) 오류를 내고 None을 돌려준다."""
    value = container.get(key, MISSING)
    if value is MISSING:
        report(f"필수 필드 {path}이(가) 없습니다.")
        return None
    if not kind.accepts(value):
        report(type_mismatch(path, kind.label, value))
        return None
    return value


def required_str(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> str | None:
    value = required(container, key, path, STRING, report)
    return value if isinstance(value, str) else None


def required_text(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> str | None:
    """저장하는 필수 문자열. 없거나 문자열이 아니거나 저장할 수 없는 글자가 있으면 None이다."""
    value = required_str(container, key, path, report)
    return None if value is None else storable(value, path, report)


def storable(value: str, path: str, report: Report) -> str | None:
    """value에 저장할 수 없는 글자가 있으면 오류를 내고 None을, 없으면 value를 돌려준다.

    reason에는 받은 값 대신 그 글자의 위치와 코드 포인트를 적는다. 문장의 본문과 캡션을 reason에
    적지 않으면서도 긴 문장에서 고칠 곳을 찾을 수 있게 하기 위해서다.
    """
    found = UNSTORABLE_CHARACTER.search(value)
    if found is None:
        return value
    report(
        f"{path}의 {found.start() + 1}번째 글자(U+{ord(found.group()):04X})는 저장할 수 없습니다. "
        "U+0000과 짝이 없는 서로게이트는 쓸 수 없습니다."
    )
    return None


def required_int(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> int | None:
    value = required(container, key, path, INTEGER, report)
    return value if is_integer(value) else None


def required_object(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> Mapping[str, object] | None:
    value = required(container, key, path, OBJECT, report)
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else None


def required_list(
    container: Mapping[str, object], key: str, path: str, report: Report
) -> list[object] | None:
    value = required(container, key, path, LIST, report)
    return cast("list[object]", value) if isinstance(value, list) else None


def as_object(value: object, what: str, report: Report) -> Mapping[str, object] | None:
    """줄이나 목록의 항목이 객체이면 그것을, 아니면 오류를 내고 None을 돌려준다."""
    if not isinstance(value, dict):
        report(type_mismatch(what, "객체", value))
        return None
    return cast("Mapping[str, object]", value)


# --- 평가 라벨(ADR-041) -------------------------------------------------------------------


def optional_unit_interval(item: Mapping[str, object], key: str, report: Report) -> float | None:
    """valence와 arousal. 없거나 null이면 None이고, 있으면 -1 이상 1 이하의 수여야 한다(ADR-041)."""
    value = item.get(key)
    if value is None:
        return None
    if not is_number(value):
        report(type_mismatch(key, "실수 또는 null", value))
        return None
    if not -1 <= value <= 1:
        report(f"{key}({show(value)})이(가) -1 이상 1 이하가 아닙니다.")
        return None
    return float(value)


def optional_tags(item: Mapping[str, object], report: Report) -> tuple[str, ...] | None:
    """tags. 없거나 null이면 None이고, 있으면 문자열이 하나 이상인 목록이어야 한다(ADR-041)."""
    items = optional_non_empty_list(item, "tags", report)
    if items is None:
        return None
    wrong = [each for each in items if not isinstance(each, str)]
    if wrong:
        report(f"tags에 문자열이 아닌 값({show_many(wrong)})이 있습니다.")
        return None
    tags = cast("list[str]", items)
    stored = [storable(tag, f"tags.{position}", report) for position, tag in enumerate(tags)]
    if None in stored:
        return None
    return tuple(tags)


def optional_gems(item: Mapping[str, object], report: Report) -> tuple[str, ...] | None:
    """gems. 없거나 null이면 None이다.

    있으면 아홉 값 가운데에서 겹치지 않게 하나 이상 고른 목록이어야 한다(ADR-041).
    """
    items = optional_non_empty_list(item, "gems", report)
    if items is None:
        return None
    not_allowed = [each for each in items if not (isinstance(each, str) and each in _GEMS)]
    counts: dict[str, int] = {}
    for each in items:
        if isinstance(each, str) and each in _GEMS:
            counts[each] = counts.get(each, 0) + 1
    repeated = [each for each, count in counts.items() if count > 1]
    if not_allowed:
        report(
            f"gems에 쓸 수 없는 값({show_many(not_allowed)})이 있습니다. "
            f"쓸 수 있는 값은 {', '.join(GEMS_DIMENSIONS)}입니다."
        )
    if repeated:
        report(f"gems에 같은 값({show_many(repeated)})이 두 번 이상 있습니다.")
    if not_allowed or repeated:
        return None
    return tuple(cast("list[str]", items))


def optional_non_empty_list(
    item: Mapping[str, object], key: str, report: Report
) -> list[object] | None:
    """값을 적으면 하나 이상 있어야 하는 목록. 없거나 null이면 None이다."""
    value = item.get(key)
    if value is None:
        return None
    if not isinstance(value, list):
        report(type_mismatch(key, "문자열의 목록 또는 null", value))
        return None
    if not value:
        report(f"{key}가 빈 목록입니다. 값을 적으면 하나 이상 있어야 합니다.")
        return None
    return cast("list[object]", value)


# --- reason에 값을 적기 -------------------------------------------------------------------


def show(value: object) -> str:
    """reason에 적을 받은 값. 문자열은 앞부분만, 객체와 목록은 종류만 적는다.

    본문과 캡션이 reason을 채우지 않게 하고, 깊게 중첩된 값을 펼치지 않기 위해서다.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        try:
            return str(value)
        except ValueError:  # 자릿수가 너무 많은 정수는 문자열로 바꿀 수 없다.
            return "자릿수가 매우 많은 정수"
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, str):
        shown = value if len(value) <= _SHOWN_CHARS else value[:_SHOWN_CHARS] + "…"
        # 짝이 없는 서로게이트는 UTF-8로 응답할 수 없으므로 \ud800 같은 글자로 바꿔 적는다.
        return json.dumps(shown, ensure_ascii=False).encode("utf-8", "backslashreplace").decode()
    if isinstance(value, dict):
        return "객체"
    if isinstance(value, list):
        return "목록"
    return type(value).__name__


def show_many(values: Sequence[object]) -> str:
    shown = ", ".join(show(value) for value in values[:_SHOWN_ITEMS])
    rest = len(values) - _SHOWN_ITEMS
    return shown if rest <= 0 else f"{shown} 외 {rest}개"
