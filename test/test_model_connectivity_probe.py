import unittest

from src.repositories.settings.json import SettingsRepository
from src.services.settings import (
    CONNECTIVITY_PROBE_MAX_TOKENS,
    CONNECTIVITY_PROBE_RETRY_MAX_TOKENS,
    async_model_connectivity_payload,
)


class _ScriptedCompletions:
    """按顺序返回预设响应，并记录每次请求的参数。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


class _ScriptedClient:
    """模拟 OpenAI SDK 的 chat.completions.create，不会发起任何网络请求。"""

    def __init__(self, responses):
        completions = _ScriptedCompletions(responses)
        self.calls = completions.calls
        self.chat = type("Chat", (), {"completions": completions})()


def _make_repo():
    """构造一份不落盘的模型配置，Provider 用 openai 后端以复现 max_completion_tokens。

    中文说明：system 默认值对齐 config/system.yaml（温度不配置），
    这样探针的请求形态与真实运行一致，也才能验证“探针不强塞 temperature”。
    """

    return SettingsRepository(
        initial={
            "providers": {
                "gw": {
                    "backend": "openai",
                    "api_key": "sk-test",
                    "api_base": "http://gateway.local/v1",
                }
            },
            "agents": {
                "default_agent": {
                    "provider": "gw",
                    "model_name": "deepseek-v4.1-flash-1017",
                }
            },
            "embedding_profiles": {},
        },
        system={"defaults": {"llm": {"temperature": None, "max_tokens": None}}},
    )


def _truncated_response(reasoning_tokens: int = 16):
    """模拟“预算被思考吃光”：HTTP 成功、正文为空、finish_reason=length。"""

    return {
        "choices": [{"message": {"content": ""}, "finish_reason": "length"}],
        "usage": {
            "completion_tokens": reasoning_tokens,
            "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
        },
    }


def _ok_response(text: str = "OK"):
    """模拟正常回答。"""

    return {
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
        "usage": {
            "completion_tokens": 3,
            "completion_tokens_details": {"reasoning_tokens": None},
        },
    }


class ModelConnectivityProbeTest(unittest.IsolatedAsyncioTestCase):
    """设置页连通性探针的行为测试。

    中文说明：
    1. 首次预算被思考 token 吃光时，应自动换更大预算重试一次；
    2. 重试仍为空，要给出能定位问题的失败原因（finish_reason / 思考 token 数）；
    3. 正文正常或空正文不属于“截断”时，不要浪费第二次请求。
    """

    async def test_retries_with_bigger_budget_when_content_truncated(self):
        """首次被截断、重试成功时，结果应为通过，且第二次预算更大。"""

        client = _ScriptedClient([_truncated_response(), _ok_response()])

        payload = await async_model_connectivity_payload(
            _make_repo(), "agent", "default_agent", client=client
        )

        self.assertEqual(payload["status"], "passed")
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(client.calls[0]["max_completion_tokens"], CONNECTIVITY_PROBE_MAX_TOKENS)
        self.assertEqual(client.calls[1]["max_completion_tokens"], CONNECTIVITY_PROBE_RETRY_MAX_TOKENS)

    async def test_reports_truncation_when_retry_is_still_empty(self):
        """两次都被截断时，失败原因要写清 finish_reason 和思考 token 数。"""

        client = _ScriptedClient([_truncated_response(), _truncated_response()])

        payload = await async_model_connectivity_payload(
            _make_repo(), "agent", "default_agent", client=client
        )

        self.assertEqual(payload["status"], "failed")
        self.assertEqual(len(client.calls), 2)
        self.assertIn("finish_reason=length", payload["message"])
        self.assertIn("思考 token", payload["message"])
        self.assertIn("16", payload["message"])

    async def test_does_not_retry_when_empty_answer_is_not_truncated(self):
        """空正文且 finish_reason=stop 说明不是预算问题，重试没有意义。"""

        client = _ScriptedClient(
            [
                {
                    "choices": [{"message": {"content": ""}, "finish_reason": "stop"}],
                    "usage": {"completion_tokens": 0},
                }
            ]
        )

        payload = await async_model_connectivity_payload(
            _make_repo(), "agent", "default_agent", client=client
        )

        self.assertEqual(payload["status"], "failed")
        self.assertEqual(len(client.calls), 1)
        self.assertIn("finish_reason=stop", payload["message"])

    async def test_single_request_when_content_is_present(self):
        """正常返回时应只发起一次请求，不做无谓重试，也不强塞 temperature。"""

        client = _ScriptedClient([_ok_response()])

        payload = await async_model_connectivity_payload(
            _make_repo(), "agent", "default_agent", client=client
        )

        self.assertEqual(payload["status"], "passed")
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(payload["message"], "模型已成功返回内容")
        # 中文注释：部分网关（如 Kimi 系）只接受 temperature=1，
        # 探针强塞 temperature 会把可用模型误判成不可用，所以这里必须不发送。
        self.assertNotIn("temperature", client.calls[0])


if __name__ == "__main__":
    unittest.main()