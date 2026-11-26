import asyncio
import tempfile
import unittest

from fastapi.testclient import TestClient

from src.api import GatewayConfig, create_app
from src.graph.checkpointing import build_checkpoint_bundle
from src.llm.config import CheckpointSettings
from src.repositories.sessions.sqlite import SQLiteSessionRepository
from src.repositories.settings.json import SettingsRepository
# 中文说明：_build_preview_config 是预览接口里“拼临时配置”的纯函数，直接测它才能断言合并规则。
from src.services.settings import (
    FALLBACK_PROVIDER_NAME,
    _build_preview_config,
    preview_provider_models,
    provider_models_payload,
)


class _FakeModels:
    """模拟 provider 模型目录接口。"""

    def list(self):
        """返回固定的模型目录数据。

        中文说明：
        这里不访问任何真实远端服务，只返回稳定的假数据，确保测试专注于
        payload 解析和只读行为本身。
        """

        return {"data": [{"id": "gpt-test", "owned_by": "test"}]}


class _FakeClient:
    """模拟模型目录客户端。"""

    models = _FakeModels()


class SettingsFastApiTest(unittest.TestCase):
    """设置接口测试。

    中文说明：
    这一组测试覆盖设置快照读取、agent 保存、校验错误以及只读模型目录查询，
    用于验证新的 settings 分层结构没有破坏原有 API 行为。
    """

    def _client(self):
        """构造测试用设置仓储与 FastAPI 客户端。"""

        repo = SettingsRepository(
            initial={
                "providers": {
                    "openai": {"api_key": "sk-test", "api_base": "https://api.openai.com/v1"},
                    "anthropic_compat": {"api_key": "ak-test", "api_base": "https://proxy.example/v1"},
                },
                "agents": {
                    "default_agent": {
                        "model_name": "gpt-5-mini",
                        "provider": "openai",
                        "max_tokens": 100,
                        "context_window_tokens": 8192,
                    }
                },
                "embedding_profiles": {
                    "default_embedding": {
                        "model_name": "text-embedding-3-small",
                        "provider": "openai",
                    }
                },
            }
        )
        # 中文注释：测试必须使用临时会话仓储，避免 create_app 初始化默认 data/ 目录，
        # 也避免对真实会话执行 recover_interrupted_runs 对账。
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        sessions = SQLiteSessionRepository(storage_root=temp_dir.name)
        checkpoint_bundle = build_checkpoint_bundle(CheckpointSettings(backend="memory"))
        app = create_app(
            settings_repo=repo,
            sessions_repo=sessions,
            config=GatewayConfig(),
            checkpoint_bundle=checkpoint_bundle,
        )
        return repo, TestClient(app)

    def test_get_settings_returns_full_snapshot(self):
        """验证读取设置接口时会返回完整快照。"""

        _, client = self._client()

        response = client.get("/api/settings")
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["agent"]["resolved_provider"], "openai")
        self.assertTrue(payload["providers"][0]["name"])
        self.assertTrue(payload["agents"][0]["is_default"])
        self.assertTrue(payload["embedding_profiles"][0]["is_default"])

    def test_create_agent_configuration_returns_named_agent(self):
        """验证创建命名 agent 后响应中会切换到该 agent。"""

        _, client = self._client()

        response = client.post(
            "/api/settings/agents/proxy-claude",
            json={"label": "Proxy Claude", "provider": "anthropic_compat", "model_name": "anthropic_compat/claude-test"},
        )
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["active_agent"], "proxy-claude")
        self.assertEqual(payload["agent"]["resolved_provider"], "anthropic_compat")

    def test_missing_agent_model_is_rejected(self):
        """验证缺少模型名的 agent 配置会被拒绝。"""

        _, client = self._client()

        response = client.put("/api/settings/agents/broken", json={"provider": "openai"})
        payload = response.json()

        self.assertEqual(response.status_code, 400)
        self.assertIn("model_name", payload["error"]["message"])

    def test_provider_models_payload_is_read_only(self):
        """验证 provider 模型目录查询不会修改仓储数据。"""

        repo, _ = self._client()
        before = repo.load()

        payload = provider_models_payload(repo, "openai", client=_FakeClient())

        self.assertEqual(payload["status"], "available")
        self.assertEqual(payload["models"][0]["id"], "gpt-test")
        self.assertEqual(repo.load(), before)

    def test_get_settings_returns_chat_form_and_presets(self):
        """验证设置快照里带有单卡表单的回填数据和服务商预设。"""

        _, client = self._client()

        response = client.get("/api/settings")
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["chat"]["provider_name"], "openai")
        self.assertEqual(payload["chat"]["backend"], "openai")
        self.assertEqual(payload["chat"]["api_key"], "sk-test")
        self.assertEqual(payload["chat"]["model"], "gpt-5-mini")
        self.assertTrue(payload["chat"]["configured"])
        self.assertEqual(payload["chat"]["role_overrides"], [])
        self.assertEqual(payload["presets"][0]["id"], "custom")
        self.assertTrue(any(preset["id"] == "deepseek" for preset in payload["presets"]))

    def test_save_chat_merges_only_form_fields(self):
        """验证一次性保存只改表单拥有的字段，其它配置原样保留。"""

        repo, client = self._client()
        before = repo.load()

        response = client.put(
            "/api/settings",
            json={"chat": {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "sk-new", "model": "gpt-5"}},
        )
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(payload["chat"]["model"], "gpt-5")
        self.assertEqual(payload["chat"]["api_key"], "sk-new")
        after = repo.load()
        agent = after["agents"]["default_agent"]
        self.assertEqual(agent["provider"], "openai")
        self.assertEqual(agent["model_name"], "gpt-5")
        # 表单没有的字段不能被保存动作抹掉。
        self.assertEqual(agent["max_tokens"], 100)
        self.assertEqual(agent["context_window_tokens"], 8192)
        self.assertEqual(after["embedding_profiles"], before["embedding_profiles"])
        self.assertEqual(after["embedding_profiles"]["default_embedding"]["provider"], "openai")

    def test_save_chat_keeps_hidden_fields_and_role_overrides(self):
        """验证页面上看不见的调参字段、按角色覆盖的 agent 不会被保存动作改动。"""

        repo, client = self._client()
        data = repo.load()
        data["providers"]["openai"].update({"timeout_s": 240, "max_retries": 0})
        data["agents"]["default_agent"]["reasoning_effort"] = "none"
        data["agents"]["luna_agent"] = {"provider": "openai", "model_name": "gpt-5-mini"}
        repo.save(data)

        response = client.put(
            "/api/settings",
            json={"chat": {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "", "model": "gpt-5"}},
        )
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        after = repo.load()
        provider = after["providers"]["openai"]
        self.assertEqual(provider["timeout_s"], 240)
        self.assertEqual(provider["max_retries"], 0)
        # 密钥留空表示不修改。
        self.assertEqual(provider["api_key"], "sk-test")
        self.assertEqual(after["agents"]["default_agent"]["reasoning_effort"], "none")
        self.assertEqual(after["agents"]["luna_agent"]["model_name"], "gpt-5-mini")
        self.assertEqual(payload["chat"]["role_overrides"], ["luna_agent"])

    def test_save_chat_creates_default_agent_and_provider(self):
        """验证配置里还没有默认模型时，保存会代为创建 default_agent 与 default Provider。"""

        repo, client = self._client()
        repo.save({"providers": {}, "agents": {}, "embedding_profiles": {}})

        response = client.put(
            "/api/settings",
            json={"chat": {"backend": "openai_compat", "api_base": "https://api.deepseek.com", "api_key": "sk-ds", "model": "deepseek-chat"}},
        )
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        after = repo.load()
        self.assertEqual(after["providers"][FALLBACK_PROVIDER_NAME]["backend"], "openai_compat")
        self.assertEqual(after["providers"][FALLBACK_PROVIDER_NAME]["api_base"], "https://api.deepseek.com")
        self.assertEqual(after["agents"]["default_agent"]["provider"], FALLBACK_PROVIDER_NAME)
        self.assertEqual(after["agents"]["default_agent"]["model_name"], "deepseek-chat")
        self.assertTrue(payload["chat"]["configured"])
        self.assertEqual(payload["chat"]["provider_name"], FALLBACK_PROVIDER_NAME)

    def test_save_chat_rejects_invalid_payload_without_writing(self):
        """验证非法表单会被拒绝，且配置文件保持原样。"""

        repo, client = self._client()
        before = repo.load()
        cases = [
            ({}, 400),
            ({"chat": {"backend": "nope", "api_base": "https://example.com/v1", "api_key": "k", "model": "m"}}, 404),
            ({"chat": {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "k", "model": ""}}, 400),
            ({"chat": {"backend": "openai_compat", "api_base": "", "api_key": "k", "model": "m"}}, 400),
        ]
        for body, status in cases:
            with self.subTest(body=body):
                response = client.put("/api/settings", json=body)
                self.assertEqual(response.status_code, status)
                self.assertIn("message", response.json()["error"])
        self.assertEqual(repo.load(), before)

    def test_preview_provider_models_is_read_only(self):
        """验证不落盘的模型目录预览会返回目录，且不会读写配置文件。"""

        repo, _ = self._client()
        before = repo.load()

        payload = asyncio.run(
            preview_provider_models(
                repo,
                {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "sk-test", "provider_name": "openai"},
                client=_FakeClient(),
            )
        )

        self.assertEqual(payload["status"], "available")
        self.assertEqual(payload["models"][0]["id"], "gpt-test")
        self.assertEqual(payload["model_count"], 1)
        self.assertNotIn("api_key", payload)
        self.assertEqual(repo.load(), before)

    def test_preview_provider_models_rejects_invalid_payload(self):
        """验证预览接口的入参校验，不合法时不会访问远端服务。"""

        _, client = self._client()
        cases = [
            ({}, 400),
            ({"backend": "nope", "api_key": "k"}, 404),
            ({"backend": "openai_compat", "api_key": "k"}, 400),
        ]
        for body, status in cases:
            with self.subTest(body=body):
                response = client.post("/api/settings/provider-models/preview", json=body)
                self.assertEqual(response.status_code, status)

    def test_save_chat_updates_referenced_provider_in_place(self):
        """验证保存只原地更新默认模型引用的那个 Provider：不新建、不改名、不碰其它 Provider。"""

        repo, client = self._client()
        data = repo.load()
        data["providers"]["my_gateway"] = {"api_key": "sk-old", "api_base": "https://gateway.example/v1", "timeout_s": 240}
        data["providers"]["emb_only"] = {"api_key": "sk-emb", "api_base": "https://embedding.example/v1"}
        data["agents"]["default_agent"]["provider"] = "my_gateway"
        repo.save(data)
        emb_before = dict(data["providers"]["emb_only"])

        response = client.put(
            "/api/settings",
            json={"chat": {"backend": "openai_compat", "api_base": "https://gateway.example/v1", "api_key": "sk-new", "model": "m"}},
        )
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        after = repo.load()
        self.assertEqual(set(after["providers"]), {"openai", "anthropic_compat", "my_gateway", "emb_only"})
        gateway = after["providers"]["my_gateway"]
        self.assertEqual(gateway["backend"], "openai_compat")
        self.assertEqual(gateway["api_key"], "sk-new")
        self.assertEqual(gateway["timeout_s"], 240)
        self.assertEqual(after["providers"]["emb_only"], emb_before)
        self.assertEqual(after["agents"]["default_agent"]["provider"], "my_gateway")
        self.assertEqual(payload["chat"]["provider_name"], "my_gateway")

    def test_save_chat_falls_back_to_new_provider_without_touching_others(self):
        """验证默认模型的引用失效时只新建兜底 Provider，不会占用或改写已有的其它 Provider。"""

        repo, client = self._client()
        data = repo.load()
        data["agents"]["default_agent"]["provider"] = "ghost"
        repo.save(data)
        others_before = {name: dict(value) for name, value in data["providers"].items()}

        response = client.put(
            "/api/settings",
            json={"chat": {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "sk-new", "model": "gpt-5"}},
        )
        payload = response.json()

        self.assertEqual(response.status_code, 200)
        after = repo.load()
        self.assertIn(FALLBACK_PROVIDER_NAME, after["providers"])
        self.assertNotIn("ghost", after["providers"])
        for name, value in others_before.items():
            self.assertEqual(after["providers"][name], value)
        self.assertEqual(after["agents"]["default_agent"]["provider"], FALLBACK_PROVIDER_NAME)
        self.assertEqual(payload["chat"]["provider_name"], FALLBACK_PROVIDER_NAME)

    def test_chat_role_overrides_lists_every_non_default_agent(self):
        """验证“不跟随设置页”的档位按配置推导：默认模型之外的都列出，不依赖写死的档位名。"""

        repo, client = self._client()
        data = repo.load()
        data["agents"]["zeta_agent"] = {"provider": "openai", "model_name": "z"}
        data["agents"]["alpha_agent"] = {"provider": "openai", "model_name": "a"}
        repo.save(data)

        payload = client.get("/api/settings").json()

        self.assertEqual(payload["chat"]["role_overrides"], ["zeta_agent", "alpha_agent"])
        self.assertNotIn("default_agent", payload["chat"]["role_overrides"])

    def test_preview_merges_saved_extra_fields_for_same_endpoint(self):
        """地址没变时，预览应带上已保存 Provider 的额外请求头、请求体和密钥环境变量。"""

        saved = {
            "backend": "openai",
            "api_key": "sk-old",
            "api_base": "https://gateway.example/v1",
            "api_key_env": "GATEWAY_API_KEY",
            "extra_headers": {"X-Internal-Token": "abc123"},
            "extra_body": {"gateway": {"plan": "internal"}},
        }

        # 末尾多一个斜杠仍然算同一个服务。
        config, _ = _build_preview_config(
            {"backend": "openai", "api_base": "https://gateway.example/v1/", "api_key": "sk-new"}, saved
        )
        entry = next(iter(config.providers.values()))

        self.assertEqual(entry.extra_headers, {"X-Internal-Token": "abc123"})
        self.assertEqual(entry.extra_body, {"gateway": {"plan": "internal"}})
        self.assertEqual(entry.api_key_env, "GATEWAY_API_KEY")
        # 表单上的密钥优先于已保存的密钥。
        self.assertEqual(entry.api_key, "sk-new")
        self.assertEqual(entry.api_base, "https://gateway.example/v1/")

    def test_preview_drops_saved_extra_fields_when_endpoint_changes(self):
        """地址变了就不带已保存的额外请求头，避免把内网令牌发给别家。"""

        saved = {
            "backend": "openai_compat",
            "api_key": "sk-old",
            "api_base": "http://gateway.internal:8317/v1",
            "api_key_env": "GATEWAY_API_KEY",
            "extra_headers": {"X-Internal-Token": "abc123"},
            "extra_body": {"gateway": {"plan": "internal"}},
        }

        config, _ = _build_preview_config(
            {"backend": "openai_compat", "api_base": "https://api.deepseek.com", "api_key": "sk-new"}, saved
        )
        entry = next(iter(config.providers.values()))

        self.assertEqual(entry.extra_headers, {})
        self.assertEqual(entry.extra_body, {})
        self.assertIsNone(entry.api_key_env)
        self.assertEqual(entry.api_base, "https://api.deepseek.com")
        self.assertEqual(entry.api_key, "sk-new")

    def test_preview_uses_default_endpoint_of_saved_provider(self):
        """已保存的 Provider 没写地址时，按它所用协议的默认地址判断是否同一个服务。"""

        saved = {"backend": "openai", "api_key": "sk-old", "extra_headers": {"X-Title": "papers-agents"}}

        config, _ = _build_preview_config(
            {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "sk-new"}, saved
        )
        entry = next(iter(config.providers.values()))

        self.assertEqual(entry.extra_headers, {"X-Title": "papers-agents"})

    def test_preview_without_saved_provider_uses_form_values_only(self):
        """没有 provider_name（或名字对不上）时，只使用表单上的值。"""

        config, spec = _build_preview_config(
            {"backend": "openai", "api_base": "https://api.openai.com/v1", "api_key": "sk-new"}, None
        )
        entry = next(iter(config.providers.values()))

        self.assertEqual(entry.extra_headers, {})
        self.assertEqual(entry.extra_body, {})
        self.assertIsNone(entry.api_key_env)
        self.assertEqual(spec.name, "openai")
