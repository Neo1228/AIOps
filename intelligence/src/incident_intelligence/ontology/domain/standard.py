"""패키지에 포함된 표준 온톨로지 (`ontology/data/*.toml`). 한 번 읽어 재사용.

데이터 파일은 이 패키지의 정의 일부(열거형과 같은 정적 상수): 프로세스 경계 밖 의존이 아니므로 어댑터가 아니라 도메인에서 읽는다.
다른 경로의 파일은 `ontology.adapters.toml_ontology`.
"""

import tomllib
from functools import lru_cache
from importlib import resources

from incident_intelligence.ontology.domain.model import Ontology

DATA_FILES = ("schema.toml", "observability.toml", "topology.toml")


@lru_cache(maxsize=1)
def standard_ontology() -> Ontology:
    data = resources.files("incident_intelligence.ontology").joinpath("data")
    documents = [tomllib.loads(data.joinpath(name).read_text(encoding="utf-8")) for name in DATA_FILES]
    return Ontology.from_documents(documents)
