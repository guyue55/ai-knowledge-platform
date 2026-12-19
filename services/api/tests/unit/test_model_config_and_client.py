"""租户模型配置解析、MRL 768 维归一化、URL 安全校验与 API Key 脱敏单元测试。"""

import math

import pytest

from api.rag.model_client import normalize_embedding_to_768, validate_model_base_url
from api.rag.model_config import mask_api_key


def test_normalize_embedding_truncates_and_l2_normalizes() -> None:
    raw = [1.0] * 1024
    aligned = normalize_embedding_to_768(raw)
    assert len(aligned) == 768
    norm = math.sqrt(sum(v * v for v in aligned))
    assert math.isclose(norm, 1.0, rel_tol=1e-5)


def test_normalize_embedding_rejects_short_vector() -> None:
    with pytest.raises(ValueError, match="小于索引要求"):
        normalize_embedding_to_768([0.1] * 384)


def test_validate_model_base_url_blocks_non_http_schemes() -> None:
    assert validate_model_base_url("http://127.0.0.1:11434/v1/") == "http://127.0.0.1:11434/v1"
    assert validate_model_base_url("https://api.example.com/v1") == "https://api.example.com/v1"
    with pytest.raises(ValueError, match="http:// 或 https://"):
        validate_model_base_url("file:///etc/passwd")
    with pytest.raises(ValueError, match="http:// 或 https://"):
        validate_model_base_url("ftp://127.0.0.1/v1")


def test_mask_api_key_hides_secret() -> None:
    assert mask_api_key("") == ""
    assert mask_api_key("short") == "****"
    assert mask_api_key("sk-1234567890abcdef") == "sk-1****cdef"
