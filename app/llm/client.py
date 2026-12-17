"""Một điểm truy cập dùng chung cho API tương thích OpenAI."""

from openai import OpenAI

from app.core.config import get_setting


def get_llm_model() -> str:
    """Trả về tên model đã cấu hình trong .env."""
    model = get_setting("LLM_MODEL", "frob/qwen3.5-instruct:4b")
    if not model:
        raise RuntimeError("Thiếu LLM_MODEL trong .env")
    return model


def get_llm_temperature() -> float:
    """Đọc temperature từ LLM_TEMPERATURE trong .env (mặc định 0.0 để ổn định trích xuất)."""
    raw = get_setting("LLM_TEMPERATURE")
    if raw is None or not raw.strip():
        return 0.0
    try:
        return float(raw)
    except ValueError as error:
        raise ValueError(f"LLM_TEMPERATURE không hợp lệ: {raw!r}") from error


def get_llm_num_ctx() -> int | None:
    """Đọc độ dài ngữ cảnh num_ctx từ LLM_NUM_CTX trong .env (None nếu để trống)."""
    raw = get_setting("LLM_NUM_CTX")
    if raw is None or not raw.strip():
        return None
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"LLM_NUM_CTX không hợp lệ: {raw!r}") from error
    if value <= 0:
        raise ValueError(f"LLM_NUM_CTX phải > 0: {value}")
    return value


def get_llm_timeout_seconds() -> float:
    """Đọc timeout mỗi lời gọi LLM từ LLM_TIMEOUT_SECONDS (mặc định 300 giây)."""
    raw = get_setting("LLM_TIMEOUT_SECONDS")
    if raw is None or not raw.strip():
        return 300.0
    try:
        value = float(raw)
    except ValueError as error:
        raise ValueError(f"LLM_TIMEOUT_SECONDS không hợp lệ: {raw!r}") from error
    if value <= 0:
        raise ValueError(f"LLM_TIMEOUT_SECONDS phải > 0: {value}")
    return value


def get_llm_client(timeout: float | None = None) -> OpenAI:
    """Tạo client từ cấu hình để mọi script dùng cùng một endpoint."""
    base_url = get_setting("LLM_BASE_URL", "http://localhost:11434/v1")
    api_key = get_setting("LLM_API_KEY", "ollama")
    if not base_url:
        raise RuntimeError("Thiếu LLM_BASE_URL trong .env")
    resolved_timeout = timeout if timeout is not None else get_llm_timeout_seconds()
    return OpenAI(base_url=base_url, api_key=api_key or "ollama", timeout=resolved_timeout)
