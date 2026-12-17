"""Gọi model, xác thực JSON bằng Pydantic và thử lại lỗi cấu trúc có giới hạn."""

import json
import re
from collections.abc import Sequence

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from app.core.config import get_setting
from app.extraction.schema import (
    ContractTermsExtraction,
    ExtractedField,
    PartyExtraction,
    RawExtraction,
    VerifiedField,
)
from app.llm.client import (
    get_llm_client,
    get_llm_model,
    get_llm_num_ctx,
    get_llm_temperature,
)
from app.llm.prompts import (
    PARTY_FIELDS,
    TERMS_FIELDS,
    build_agent_retry_messages,
    build_extraction_messages,
    build_party_extraction_messages,
    build_retry_extraction_messages,
    build_terms_extraction_messages,
)


class ExtractionError(RuntimeError):
    """Lỗi trích xuất kèm các output thô để lưu phục vụ gỡ lỗi."""

    def __init__(self, message: str, raw_outputs: list[str]):
        super().__init__(message)
        self.raw_outputs = raw_outputs


def _clean_json_text(text: str) -> str:
    """Lọc bỏ các khối markdown ```json nếu mô hình trả về kèm định dạng."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _get_disable_thinking_setting() -> bool:
    raw = get_setting("LLM_DISABLE_THINKING")
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _build_chat_kwargs(
    *,
    model: str,
    messages: list[dict[str, str]],
    temperature: float,
    num_ctx: int | None,
    disable_thinking: bool | None = None,
) -> dict:
    """Tạo tham số gọi Chat Completions; giữ nguyên extra_body tối giản khi chỉ có num_ctx."""
    kwargs: dict = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    should_disable_thinking = (
        _get_disable_thinking_setting() if disable_thinking is None else bool(disable_thinking)
    )
    extra_body: dict = {}
    if num_ctx is not None and int(num_ctx) > 0:
        extra_body["options"] = {"num_ctx": int(num_ctx)}
    if should_disable_thinking:
        # Trên Ollama v1 endpoint, reasoning_effort='none' tắt thinking của các model Qwen3.5.
        kwargs["reasoning_effort"] = "none"
    if extra_body:
        kwargs["extra_body"] = extra_body
    return kwargs


def _run_schema_extraction(
    *,
    schema_cls: type[BaseModel],
    messages_builder,
    chunks: Sequence[dict[str, int | None | str]],
    client: OpenAI | None = None,
    model: str | None = None,
    max_retries: int = 2,
    temperature: float | None = None,
    num_ctx: int | None = None,
    disable_thinking: bool | None = None,
    error_label: str = "Model",
) -> tuple[BaseModel, list[str]]:
    """Thực thi vòng gọi LLM + validate Pydantic với retry lỗi JSON tối đa max_retries lần."""
    if max_retries < 0:
        raise ValueError("max_retries không được âm")
    llm_client = client or get_llm_client()
    llm_model = model or get_llm_model()
    resolved_temp = get_llm_temperature() if temperature is None else float(temperature)
    resolved_num_ctx = get_llm_num_ctx() if num_ctx is None else num_ctx
    raw_outputs: list[str] = []
    validation_error: str | None = None

    for attempt in range(max_retries + 1):
        kwargs = _build_chat_kwargs(
            model=llm_model,
            messages=messages_builder(chunks, validation_error),
            temperature=resolved_temp,
            num_ctx=resolved_num_ctx,
            disable_thinking=disable_thinking,
        )
        response = llm_client.chat.completions.create(**kwargs)
        raw_output = response.choices[0].message.content or ""
        raw_outputs.append(raw_output)
        try:
            cleaned = _clean_json_text(raw_output)
            parsed_json = json.loads(cleaned)
            return schema_cls.model_validate(parsed_json), raw_outputs
        except (json.JSONDecodeError, ValidationError) as error:
            validation_error = str(error)
            if attempt == max_retries:
                break

    raise ExtractionError(
        f"{error_label} không trả JSON đúng schema sau {max_retries + 1} lần gọi.",
        raw_outputs,
    )


def extract_fields(
    chunks: Sequence[dict[str, int | None | str]],
    client: OpenAI | None = None,
    model: str | None = None,
    max_retries: int = 2,
    temperature: float | None = None,
    num_ctx: int | None = None,
    disable_thinking: bool | None = None,
) -> tuple[RawExtraction, list[str]]:
    """Gọi LLM (single-agent) và xác thực JSON 7 trường với Pydantic."""
    result, raw_outputs = _run_schema_extraction(
        schema_cls=RawExtraction,
        messages_builder=build_extraction_messages,
        chunks=chunks,
        client=client,
        model=model,
        max_retries=max_retries,
        temperature=temperature,
        num_ctx=num_ctx,
        disable_thinking=disable_thinking,
        error_label="Model",
    )
    assert isinstance(result, RawExtraction)
    return result, raw_outputs


def extract_party_fields(
    chunks: Sequence[dict[str, int | None | str]],
    client: OpenAI | None = None,
    model: str | None = None,
    max_retries: int = 2,
    temperature: float | None = None,
    num_ctx: int | None = None,
    disable_thinking: bool | None = None,
) -> tuple[PartyExtraction, list[str]]:
    """Gọi party_extraction_agent trích xuất 4 trường định danh các bên."""
    result, raw_outputs = _run_schema_extraction(
        schema_cls=PartyExtraction,
        messages_builder=build_party_extraction_messages,
        chunks=chunks,
        client=client,
        model=model,
        max_retries=max_retries,
        temperature=temperature,
        num_ctx=num_ctx,
        disable_thinking=disable_thinking,
        error_label="party_extraction_agent",
    )
    assert isinstance(result, PartyExtraction)
    return result, raw_outputs


def extract_terms_fields(
    chunks: Sequence[dict[str, int | None | str]],
    client: OpenAI | None = None,
    model: str | None = None,
    max_retries: int = 2,
    temperature: float | None = None,
    num_ctx: int | None = None,
    disable_thinking: bool | None = None,
) -> tuple[ContractTermsExtraction, list[str]]:
    """Gọi contract_terms_extraction_agent trích xuất 3 trường điều khoản hợp đồng."""
    result, raw_outputs = _run_schema_extraction(
        schema_cls=ContractTermsExtraction,
        messages_builder=build_terms_extraction_messages,
        chunks=chunks,
        client=client,
        model=model,
        max_retries=max_retries,
        temperature=temperature,
        num_ctx=num_ctx,
        disable_thinking=disable_thinking,
        error_label="contract_terms_extraction_agent",
    )
    assert isinstance(result, ContractTermsExtraction)
    return result, raw_outputs


def merge_agent_extractions(
    party: PartyExtraction,
    terms: ContractTermsExtraction,
) -> RawExtraction:
    """Ghép kết quả từ 2 agent chuyên trách bằng code thuần, kiểm tra rõ ràng quyền sở hữu field."""
    payload: dict[str, ExtractedField] = {}
    for field_name in PARTY_FIELDS:
        payload[field_name] = getattr(party, field_name)
    for field_name in TERMS_FIELDS:
        if field_name in payload:
            raise ValueError(f"Xung đột quyền sở hữu trường khi ghép kết quả: {field_name}")
        payload[field_name] = getattr(terms, field_name)
    return RawExtraction(**payload)


def extract_retry_fields(
    chunks: Sequence[dict[str, int | None | str]],
    failed_fields: Sequence[VerifiedField],
    client: OpenAI | None = None,
    model: str | None = None,
    max_retries: int = 2,
    temperature: float | None = None,
    num_ctx: int | None = None,
    disable_thinking: bool | None = None,
    agent_role: str | None = None,
) -> tuple[dict[str, ExtractedField], list[str]]:
    """Chỉ gọi LLM trích xuất lại các trường lỗi và validate từng trường bằng ExtractedField."""
    if max_retries < 0:
        raise ValueError("max_retries không được âm")
    if not failed_fields:
        return {}, []

    if agent_role is not None:
        if agent_role not in {"party", "terms"}:
            raise ValueError(f"agent_role không hợp lệ: {agent_role!r}")
        allowed = set(PARTY_FIELDS if agent_role == "party" else TERMS_FIELDS)
        invalid = [vf.name for vf in failed_fields if vf.name not in allowed]
        if invalid:
            raise ValueError(
                f"Agent '{agent_role}' không sở hữu các trường: {', '.join(invalid)}"
            )

    llm_client = client or get_llm_client()
    llm_model = model or get_llm_model()
    resolved_temp = get_llm_temperature() if temperature is None else float(temperature)
    resolved_num_ctx = get_llm_num_ctx() if num_ctx is None else num_ctx
    target_names = [field.name for field in failed_fields]
    raw_outputs: list[str] = []
    validation_error: str | None = None

    for attempt in range(max_retries + 1):
        messages = (
            build_agent_retry_messages(agent_role, chunks, failed_fields, validation_error)
            if agent_role is not None
            else build_retry_extraction_messages(chunks, failed_fields, validation_error)
        )
        kwargs = _build_chat_kwargs(
            model=llm_model,
            messages=messages,
            temperature=resolved_temp,
            num_ctx=resolved_num_ctx,
            disable_thinking=disable_thinking,
        )
        response = llm_client.chat.completions.create(**kwargs)
        raw_output = response.choices[0].message.content or ""
        raw_outputs.append(raw_output)
        try:
            cleaned = _clean_json_text(raw_output)
            parsed_json = json.loads(cleaned)
            if not isinstance(parsed_json, dict):
                raise ValueError("Phản hồi retry phải là một JSON object.")
            missing = [name for name in target_names if name not in parsed_json]
            if missing:
                raise ValueError(f"Thiếu các trường cần retry: {', '.join(missing)}")

            validated: dict[str, ExtractedField] = {}
            for name in target_names:
                raw_field = parsed_json[name]
                if raw_field is None:
                    validated[name] = ExtractedField(value=None, quote=None)
                else:
                    validated[name] = ExtractedField.model_validate(raw_field)
            return validated, raw_outputs
        except (json.JSONDecodeError, ValidationError, ValueError) as error:
            validation_error = str(error)
            if attempt == max_retries:
                break

    raise ExtractionError(
        f"Model không trả JSON retry đúng schema sau {max_retries + 1} lần gọi.",
        raw_outputs,
    )
