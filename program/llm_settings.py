"""Report settings for the local demo. The HTTP API only returns public fields."""
import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
from dotenv.parser import parse_stream
from config import PROJECT_ROOT


SETTINGS_FILE = PROJECT_ROOT / "env" / ".env"
LEGACY_FILE = Path.home() / "Library" / "Application Support" / "MetroPT Demo" / "llm.json"
ENV_KEYS = {"OpenAI": "OPENAI_API_KEY", "Anthropic": "ANTHROPIC_API_KEY"}
_lock = threading.Lock()


def _read_env():
    old_file = PROJECT_ROOT / ".env"
    if not SETTINGS_FILE.exists() and old_file.is_file():
        SETTINGS_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        old_file.rename(SETTINGS_FILE)
    try:
        content = SETTINGS_FILE.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        content = ""
        if LEGACY_FILE.is_file():
            old = json.loads(LEGACY_FILE.read_text(encoding="utf-8"))
            provider = old["provider"]
            content = _assign("LLM_PROVIDER", provider) + _assign("LLM_MODEL", old["model"])
            if old["api_key"]:
                content += _assign(ENV_KEYS[provider], old["api_key"])
    bindings = list(parse_stream(StringIO(content)))
    if any(entry.error for entry in bindings):
        raise ValueError(".env 파일의 변수 선언 형식을 확인하세요.")
    values = {entry.key: entry.value for entry in bindings if entry.key}
    return bindings, values


def _assign(name, value):
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"{name}='{escaped}'\n"


def _public(values):
    configured = [p for p, env in ENV_KEYS.items() if values.get(env) or os.getenv(env)]
    return {"provider": values.get("LLM_PROVIDER") or "OpenAI",
            "model": values.get("LLM_MODEL") or "", "configured": configured}


def read_settings():
    with _lock:
        return _public(_read_env()[1])


@dataclass(frozen=True)
class ModelSettings:
    provider: str
    model: str
    api_key: str = field(repr=False)


def read_model_settings():
    """Resolve one server-side credential snapshot for the entire question."""
    with _lock:
        _, values = _read_env()
        public = _public(values)
        provider = public["provider"]
        env = ENV_KEYS.get(provider)
        key = (values.get(env) or os.getenv(env)) if env else None
        if not key or not public["model"]:
            raise ValueError("설정 버튼에서 제공자, 모델 ID와 API 키를 먼저 저장해 주세요.")
        return ModelSettings(provider, public["model"], key)


def save_settings(payload):
    if not isinstance(payload, dict):
        raise ValueError("설정 형식을 확인하세요.")
    provider, model, key = (payload.get(field, "") for field in ("provider", "model", "api_key"))
    if not isinstance(provider, str) or provider not in ENV_KEYS:
        raise ValueError("제공자를 선택하세요.")
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", model):
        raise ValueError("제공자가 발급한 모델 ID를 확인하세요.")
    if not isinstance(key, str) or (key and not re.fullmatch(r"[!-~]{1,2048}", key)):
        raise ValueError("API 키에 공백이 있는지 확인하세요.")
    with _lock:
        bindings, values = _read_env()
        env = ENV_KEYS[provider]
        if not (key or values.get(env) or os.getenv(env)):
            raise ValueError("선택한 제공자의 API 키를 입력하세요.")
        updates = {"LLM_PROVIDER": provider, "LLM_MODEL": model}
        if key:
            updates[env] = key
        content = "".join(entry.original.string for entry in bindings if entry.key not in updates)
        if content and not content.endswith("\n"):
            content += "\n"
        content += "".join(_assign(name, value) for name, value in updates.items())
        # mkstemp creates the file with owner-only permissions before the key is written.
        SETTINGS_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".env.tmp-", dir=SETTINGS_FILE.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(content)
            os.replace(name, SETTINGS_FILE)
        finally:
            Path(name).unlink(missing_ok=True)
        return _public({**values, **updates})
