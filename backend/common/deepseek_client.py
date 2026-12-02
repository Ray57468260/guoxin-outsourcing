import json
import logging

import requests

from common.deepseek_credentials import get_deepseek_config


logger = logging.getLogger("ledger.ai")


class DeepSeekError(RuntimeError):
    pass


class DeepSeekConfigurationError(DeepSeekError):
    pass


class DeepSeekAuthenticationError(DeepSeekError):
    pass


def _error_message(response):
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
        if message:
            return message
    if isinstance(payload, dict) and payload.get("message"):
        return str(payload["message"]).strip()
    if response.status_code == 401:
        return "DeepSeek API Key 无效或已过期。"
    if response.status_code == 429:
        return "DeepSeek 调用过于频繁，请稍后重试。"
    return f"DeepSeek 接口返回 {response.status_code}。"


class DeepSeekClient:
    def __init__(self, config=None, session=None):
        self.config = config or get_deepseek_config()
        self.session = session or requests.Session()

    def _headers(self):
        return {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

    def _completion_response(self, messages, *, max_tokens, stream, thinking, effort, timeout):
        if not self.config.configured:
            raise DeepSeekConfigurationError("DeepSeek 配置不完整，请到「凭据配置」填写 API 地址、Key 和模型。")
        payload = {
            "model": self.config.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "stream": stream,
            "thinking": {"type": "enabled" if thinking else "disabled"},
        }
        if thinking:
            payload["reasoning_effort"] = effort if effort in {"low", "medium", "high"} else "high"
        try:
            return self.session.post(
                f"{self.config.base_url}/chat/completions",
                headers=self._headers(), json=payload, timeout=timeout, stream=stream,
            )
        except requests.RequestException as exc:
            logger.warning("DeepSeek connection failed: %s", exc.__class__.__name__)
            raise DeepSeekError("连接 DeepSeek 失败，请检查网络后重试。") from exc

    def _raise_for_status(self, response):
        if response.status_code == 401:
            raise DeepSeekAuthenticationError(_error_message(response))
        if response.status_code >= 400:
            raise DeepSeekError(_error_message(response))

    def _usage(self, usage):
        usage = usage if isinstance(usage, dict) else {}
        return {
            "prompt_tokens": usage.get("prompt_tokens") or 0,
            "completion_tokens": usage.get("completion_tokens") or 0,
            "total_tokens": usage.get("total_tokens") or 0,
        }

    def chat(self, messages, *, temperature=0.3, max_tokens=8192, thinking=True, effort="high", timeout=120):
        response = self._completion_response(
            messages, max_tokens=max_tokens, stream=False, thinking=thinking, effort=effort, timeout=timeout,
        )
        self._raise_for_status(response)
        try:
            data = response.json()
        except ValueError as exc:
            raise DeepSeekError("DeepSeek 返回了无法解析的响应。") from exc
        choices = data.get("choices") or []
        if not choices:
            raise DeepSeekError("DeepSeek 没有返回内容。")
        message = choices[0].get("message") or {}
        content = str(message.get("content") or "").strip() or str(message.get("reasoning_content") or "").strip()
        if not content:
            raise DeepSeekError("DeepSeek 没有返回内容。")
        return {
            "content": content,
            "finish_reason": choices[0].get("finish_reason"),
            "model": data.get("model") or self.config.model,
            "usage": self._usage(data.get("usage")),
        }

    def stream_chat(self, messages, *, max_tokens=8192, thinking=True, effort="high", timeout=(20, 180)):
        response = self._completion_response(
            messages, max_tokens=max_tokens, stream=True, thinking=thinking, effort=effort, timeout=timeout,
        )
        try:
            self._raise_for_status(response)
            content_parts = []
            reasoning_parts = []
            model = self.config.model
            usage = {}
            for raw in response.iter_lines(decode_unicode=True):
                if not raw:
                    continue
                line = raw.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    payload = json.loads(data)
                except ValueError:
                    logger.warning("DeepSeek stream chunk skipped")
                    continue
                if not isinstance(payload, dict):
                    continue
                model = payload.get("model") or model
                if isinstance(payload.get("usage"), dict):
                    usage = payload["usage"]
                choices = payload.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                reasoning = str(delta.get("reasoning_content") or "")
                piece = str(delta.get("content") or "")
                if reasoning:
                    reasoning_parts.append(reasoning)
                    yield {"type": "reasoning", "content": reasoning}
                if piece:
                    content_parts.append(piece)
                    yield {"type": "delta", "content": piece}
            content = "".join(content_parts).strip()
            reasoning = "".join(reasoning_parts).strip()
            if not content:
                content = reasoning
            if not content:
                raise DeepSeekError("DeepSeek 没有返回内容。")
            yield {
                "type": "done",
                "content": content,
                "reasoning": reasoning,
                "model": model,
                "usage": self._usage(usage),
            }
        finally:
            response.close()

    def upload_file(
        self,
        data,
        filename,
        *,
        purpose="text_recognition",
        content_type="",
        expires_seconds=3600,
        timeout=(20, 240),
    ):
        if not self.config.configured:
            raise DeepSeekConfigurationError("DeepSeek 配置不完整，请到「凭据配置」填写 API 地址、Key 和模型。")
        form_data = [("purpose", purpose)]
        if expires_seconds:
            form_data.append(("expires_after[anchor]", "created_at"))
            form_data.append(("expires_after[seconds]", str(int(expires_seconds))))
        try:
            response = self.session.post(
                f"{self.config.base_url}/files",
                headers={"Authorization": f"Bearer {self.config.api_key}"},
                data=form_data,
                files={"file": (filename or "attachment", data, content_type or "application/octet-stream")},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            logger.warning("DeepSeek file upload failed: %s", exc.__class__.__name__)
            raise DeepSeekError("上传附件到 DeepSeek 失败，请检查网络后重试。") from exc
        self._raise_for_status(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise DeepSeekError("DeepSeek 文件上传返回了无法解析的响应。") from exc
        file_id = str((payload if isinstance(payload, dict) else {}).get("id") or "").strip()
        if not file_id:
            raise DeepSeekError("DeepSeek 未返回有效的文件编号。")
        return {"id": file_id, "filename": payload.get("filename") or filename, "purpose": payload.get("purpose") or purpose}

    def ping(self):
        if not self.config.configured:
            raise DeepSeekConfigurationError("DeepSeek 配置不完整，请到「凭据配置」填写 API 地址、Key 和模型。")
        try:
            response = self.session.get(
                f"{self.config.base_url}/models",
                headers={"Authorization": f"Bearer {self.config.api_key}"},
                timeout=20,
            )
        except requests.RequestException as exc:
            raise DeepSeekError("连接 DeepSeek 失败，请检查网络后重试。") from exc
        self._raise_for_status(response)
        data = response.json() if response.content else {}
        models = [item.get("id") for item in (data.get("data") or []) if item.get("id")]
        return {"models": models, "model": self.config.model}
