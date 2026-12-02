"""Send report-chat prompts using the provider selected in the dashboard."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ModelError(Exception):
    pass


def generate_text(settings, instructions, content):
    prompt = json.dumps(content, ensure_ascii=False)
    headers = {"Content-Type": "application/json"}
    if settings.provider == "OpenAI":
        url = "https://api.openai.com/v1/responses"
        headers["Authorization"] = f"Bearer {settings.api_key}"
        payload = {"model": settings.model, "instructions": instructions, "input": prompt,
                   "store": False}
    elif settings.provider == "Anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers.update({"x-api-key": settings.api_key, "anthropic-version": "2023-06-01"})
        payload = {"model": settings.model, "system": instructions, "max_tokens": 1024,
                   "messages": [{"role": "user", "content": prompt}]}
    else:
        raise ModelError("설정에서 지원하는 제공자를 선택해 주세요.")
    request = Request(url, data=json.dumps(payload).encode(), headers=headers)
    try:
        with urlopen(request, timeout=60) as response:
            result = json.load(response)
        if settings.provider == "OpenAI":
            blocks = [part for item in result["output"] if item.get("type") == "message"
                      for part in item["content"] if part.get("type") == "output_text"]
            complete = result.get("status") == "completed"
        else:
            blocks = [part for part in result["content"] if part.get("type") == "text"]
            complete = result.get("stop_reason") == "end_turn"
        text = "\n".join(block["text"] for block in blocks).strip()
        if complete and text:
            return text
    except HTTPError as error:
        with error:
            hint = {400: "모델 ID와 요청 지원 여부", 401: "API 키", 403: "모델 접근 권한",
                    404: "모델 ID", 429: "사용 한도와 결제 상태"}.get(error.code, "제공자 상태")
            raise ModelError(f"{settings.provider} 호출 실패 (HTTP {error.code}). {hint}를 확인해 주세요.") from None
    except (URLError, TimeoutError, OSError) as error:
        raise ModelError(f"{settings.provider}에 연결할 수 없습니다. 네트워크 연결을 확인해 주세요.") from error
    except (ValueError, KeyError, AttributeError, TypeError):
        pass
    raise ModelError(f"{settings.provider}에서 완성된 텍스트 응답을 받지 못했습니다.")
