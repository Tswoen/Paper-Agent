import unittest

from src.llm import ModelConfig, StreamCallbacks, make_provider
from src.llm.registry import PROVIDERS


class _Create:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class FakeOpenAIClient:
    def __init__(self, response):
        create = _Create(response)
        self.calls = create.calls
        self.chat = type("Chat", (), {})()
        self.chat.completions = type("Completions", (), {"create": create.create})()


class FakeAnthropicClient:
    def __init__(self, response):
        create = _Create(response)
        self.calls = create.calls
        self.messages = type("Messages", (), {"create": create.create})()


class LLMAdaptersTest(unittest.IsolatedAsyncioTestCase):
    async def test_openai_compat_uses_sdk_chat_completion_request(self):
        client = FakeOpenAIClient({"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})
        config = ModelConfig.from_dict(
            {
                "providers": {"openai": {"api_key": "k"}},
                "agents": {"default_agent": {"model_name": "gpt-5-mini", "provider": "openai", "max_tokens": 100, "temperature": 0.7}},
            }
        )

        snapshot = make_provider(config, client=client)
        response = await snapshot.provider.chat([{"role": "user", "content": "hi"}])

        self.assertEqual(response.content, "ok")
        kwargs = client.calls[0]
        self.assertEqual(kwargs["max_completion_tokens"], 100)
        self.assertNotIn("temperature", kwargs)

    async def test_anthropic_converts_tools_and_system_message(self):
        client = FakeAnthropicClient(
            {
                "content": [{"type": "text", "text": "ok"}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 1},
            }
        )
        config = ModelConfig.from_dict(
            {
                "providers": {"anthropic": {"api_key": "k"}},
                "agents": {"default_agent": {"model_name": "claude-3-5-sonnet-latest", "provider": "anthropic", "max_tokens": 50}},
            }
        )

        snapshot = make_provider(config, client=client)
        response = await snapshot.provider.chat(
            [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}],
            tools=[{"type": "function", "function": {"name": "search", "parameters": {"type": "object"}}}],
        )

        self.assertEqual(response.content, "ok")
        kwargs = client.calls[0]
        self.assertEqual(kwargs["system"], "be brief")
        self.assertEqual(kwargs["tools"][0]["input_schema"], {"type": "object"})

    def test_anthropic_compat_accepts_custom_base(self):
        config = ModelConfig.from_dict(
            {
                "providers": {"anthropic_compat": {"api_key": "k", "apiBase": "https://proxy.example/v1"}},
                "agents": {"default_agent": {"model_name": "anthropic_compat/claude-test", "provider": "anthropic_compat"}},
            }
        )

        snapshot = make_provider(config, client=FakeAnthropicClient({"content": []}))

        self.assertEqual(snapshot.provider.api_base, "https://proxy.example/v1")

    async def test_anthropic_default_base_matches_sdk_route(self):
        """不填写 api_base 时，anthropic 后端应落到域名根，SDK 自己再拼接 /v1/messages。

        中文说明：
        适配器把 api_base 直接作为 SDK 的 base_url，而 SDK 固定在后面拼 /v1/messages；
        注册表默认值如果带上了路径，请求就会变成 /v1/messages/v1/messages。
        这里只构造客户端、不发起任何网络请求。
        """

        config = ModelConfig.from_dict(
            {
                "providers": {"anthropic": {"api_key": "k"}},
                "agents": {"default_agent": {"model_name": "claude-test", "provider": "anthropic"}},
            }
        )

        snapshot = make_provider(config)
        try:
            self.assertEqual(snapshot.provider.api_base, PROVIDERS["anthropic"].default_api_base)
            # 与 SDK _build_url 的拼接规则一致：base_url 的路径 + 去掉首斜杠的接口路径。
            base = snapshot.provider.client.base_url
            request_url = base.copy_with(raw_path=base.raw_path + b"v1/messages")
            self.assertEqual(str(request_url), "https://api.anthropic.com/v1/messages")
        finally:
            await snapshot.aclose()

    def test_stream_callback_contract_is_stable(self):
        seen = []
        callbacks = StreamCallbacks(on_content_delta=seen.append)
        callbacks.on_content_delta("x")
        self.assertEqual(seen, ["x"])


if __name__ == "__main__":
    unittest.main()
