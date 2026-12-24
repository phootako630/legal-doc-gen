# 配置读取：阿里云百炼的域名（DASHSCOPE_HOST）一处改动，OCR 与备用模型一起切换
import runpy
from pathlib import Path

import dotenv
import pytest

CONFIG = Path(__file__).resolve().parents[1] / "app" / "config.py"
OCR_PATH = "/api/v1/services/aigc/multimodal-generation/generation"


@pytest.fixture
def load(monkeypatch):
    """按给定的 DASHSCOPE_HOST 重新执行 config.py，返回其中的变量；不读开发机上的 .env，也不动已导入的 config。"""

    def _load(host: str | None) -> dict:
        monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
        if host is None:
            monkeypatch.delenv("DASHSCOPE_HOST", raising=False)
        else:
            monkeypatch.setenv("DASHSCOPE_HOST", host)
        return runpy.run_path(str(CONFIG))

    return _load


@pytest.mark.parametrize("host", [None, "", "  "])
def test_dashscope_defaults_to_international_site(load, host):
    cfg = load(host)
    assert cfg["DASHSCOPE_BASE_URL"] == f"https://dashscope-intl.aliyuncs.com{OCR_PATH}"
    assert cfg["LLM_FALLBACK_BASE_URL"] == "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"


@pytest.mark.parametrize(
    "host", ["dashscope.aliyuncs.com", "https://dashscope.aliyuncs.com/", " dashscope.aliyuncs.com "]
)
def test_dashscope_host_switches_ocr_and_fallback_together(load, host):
    cfg = load(host)
    assert cfg["DASHSCOPE_BASE_URL"] == f"https://dashscope.aliyuncs.com{OCR_PATH}"
    assert cfg["LLM_FALLBACK_BASE_URL"] == "https://dashscope.aliyuncs.com/compatible-mode/v1"
