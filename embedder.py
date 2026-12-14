"""로컬 임베딩 — OpenAI 없이, 크롤러 러너의 CPU 에서 돈다.

2026-12-14 OpenAI 크레딧이 0 이 되면서 임베딩이 전부 실패했다(429). 그 결과 Stage 2
사건 매칭과 사이트의 "비슷한 사례"가 꺼져 있었다. Anthropic API 에는 임베딩이 없으므로
fastembed(ONNX) 로 공개 다국어 모델을 직접 돌린다. 추가 비용 0, 외부 키 없음.

모델 선택 근거는 embedding_eval.py 결과(PR 설명) — 실제 사건 쌍을 Sonnet 으로 판정해
AUC·F1 을 쟀다.

이 모듈은 실패해도 예외를 밖으로 던지지 않는다. None 을 돌려주고, 호출하는 쪽이
NULL 로 저장한다(영벡터 금지 — event_matcher.get_embedding 주석 참고).
"""
from __future__ import annotations

import os

import numpy as np

from config import EMBEDDING_MODEL, EMBEDDING_PREFIX

_model = None


def _load():
    global _model
    if _model is None:
        from fastembed import TextEmbedding  # 무거운 import 는 처음 쓸 때만

        cache_dir = os.environ.get("FASTEMBED_CACHE_PATH") or None
        _model = TextEmbedding(model_name=EMBEDDING_MODEL, cache_dir=cache_dir)
    return _model


def encode(texts: list[str]) -> list[list[float]]:
    """정규화된 벡터 목록. 길이는 config.EMBEDDING_DIMENSIONS."""
    model = _load()
    out = []
    for v in model.embed([EMBEDDING_PREFIX + t for t in texts]):
        v = np.asarray(v, dtype=np.float32)
        n = float(np.linalg.norm(v))
        out.append((v / n).tolist() if n > 0 else v.tolist())
    return out
