from __future__ import annotations

import asyncio
import copy
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from src.llm import LLMProvider, LLMResponse, make_provider
from src.llm.config import (
    AgentConfig,
    EmbeddingProfile,
    ModelConfig,
    ProviderConfig,
    SystemConfig,
    _embedding_profiles_from_dict,
    _provider_from_dict,
)
from src.llm.registry import PROVIDERS, ProviderSpec, match_provider_backend
from src.repositories.settings.json import SettingsRepository


JsonObject = dict[str, Any]

# 常见厂商预设：只负责把“接口协议 + 默认地址”填进设置页表单，不参与任何运行时逻辑。
# 中文说明：OpenAI 兼容的厂商统一走 openai_compat，只有 OpenAI / Anthropic 官方使用各自的协议类型；
# 地址值需要和各厂商文档中的 base_url 保持一致（SDK 会在后面自行拼接 /chat/completions）。
VENDOR_PRESETS: tuple[JsonObject, ...] = (
    {"id": "custom", "label": "自定义", "backend": None, "api_base": None},
    # 中文说明：OpenAI / Anthropic 官方的地址直接取注册表里的默认值，避免两处各写一份之后不一致。
    {"id": "openai", "label": "OpenAI", "backend": "openai", "api_base": PROVIDERS["openai"].default_api_base},
    {"id": "deepseek", "label": "DeepSeek", "backend": "openai_compat", "api_base": "https://api.deepseek.com"},
    {"id": "anthropic", "label": "Anthropic", "backend": "anthropic", "api_base": PROVIDERS["anthropic"].default_api_base},
    {"id": "moonshot", "label": "Moonshot Kimi", "backend": "openai_compat", "api_base": "https://api.moonshot.cn/v1"},
    {"id": "zhipu", "label": "智谱 GLM", "backend": "openai_compat", "api_base": "https://open.bigmodel.cn/api/paas/v4"},
    {"id": "dashscope", "label": "阿里云百炼", "backend": "openai_compat", "api_base": "https://dashscope.aliyuncs.com/compatible-mode/v1"},
    {"id": "volcengine", "label": "火山方舟", "backend": "openai_compat", "api_base": "https://ark.cn-beijing.volces.com/api/v3"},
    {"id": "siliconflow", "label": "硅基流动", "backend": "openai_compat", "api_base": "https://api.siliconflow.cn/v1"},
    {"id": "openrouter", "label": "OpenRouter", "backend": "openai_compat", "api_base": "https://openrouter.ai/api/v1"},
    {"id": "ollama", "label": "Ollama（本地）", "backend": "openai_compat", "api_base": "http://127.0.0.1:11434/v1"},
)

# 模型目录预览使用的临时名称，只存在于内存里的临时配置，不会写进配置文件。
_PREVIEW_PROVIDER_NAME = "__preview__"
# 中文说明：默认模型没有引用任何有效 Provider 时，保存只能新建一个；往配置里加一项必须有键名，
# 这是全代码唯一会凭空产生 Provider 名字的地方。已有配置永远走不到这里，更不会被改名。
FALLBACK_PROVIDER_NAME = "default"

# 连通性探针的单次预算：推理模型的思考 token 也计入 max_tokens，
# 16 这类极小预算会被思考吃光、正文留空，表现为“接口成功但返回内容为空”。
CONNECTIVITY_PROBE_MAX_TOKENS = 256
# 首次预算被思考吃光时换这个更大的预算再试一次；只重试一次，避免探针反复刷额度。
CONNECTIVITY_PROBE_RETRY_MAX_TOKENS = 1024


class SettingsError(Exception):
    """设置接口的业务错误，HTTP 层会统一转换成错误响应。"""

    def __init__(self, message: str, status: int = 400):
        """初始化设置业务异常。"""

        super().__init__(message)
        self.status = status


def settings_payload(repo: SettingsRepository, agent_name: str | None = None) -> JsonObject:
    """返回给前端的完整设置快照。

    中文说明：
    配置不完整时（例如只保存了 Provider、还没有 default_agent），页面仍然要展示
    已经保存的部分：Provider 和嵌入模型照常返回，智能体列表留空。这样设置页
    永远不会因为“还没配完”而打不开，用户可以在网页里逐步补全配置。
    """

    data = _normalized_config(repo.load())
    system = repo.system()
    try:
        config = ModelConfig.from_dict(data, system)
    except ValueError:
        # default_agent 缺失时 from_dict 会拒绝构建；但 Provider 和嵌入模型
        # 不依赖 default_agent，单独解析出来用于展示，智能体部分暂时留空。
        config = ModelConfig(
            providers={
                name: _provider_from_dict(name, value)
                for name, value in (data.get("providers") or {}).items()
            },
            agents={},
            embedding_profiles=_embedding_profiles_from_dict(data, system),
            system=system,
        )

    try:
        resolved_agent_name = _resolve_agent_name(config, agent_name)
        active_agent = config.resolve_agent(resolved_agent_name)
        provider_config = config.providers.get(active_agent.provider, ProviderConfig())
        agent_payload = _agent_payload(resolved_agent_name, active_agent, provider_config)
        agent_items = _agent_items(config)
    except (ValueError, SettingsError):
        # 还没有 default_agent 时智能体没有可展示内容，先留空。
        agent_payload = None
        resolved_agent_name = ""
        agent_items = []

    return {
        "agent": agent_payload,
        "active_agent": resolved_agent_name,
        "agents": agent_items,
        "providers": _provider_items(config),
        "provider_types": _provider_type_items(),
        "embedding_profiles": _embedding_items(config),
        "defaults": {
            "llm": _dataclass_like(system.llm),
            "embedding": _dataclass_like(system.embedding),
        },
        # 中文注释：当前实现保存后下一轮请求即可生效，不需要进程重启。
        "requires_restart": False,
        "restart_required_sections": [],
        "apply_state": "applied_next_request",
        "runtime_capabilities": {
            "agent_model_settings": True,
            "embedding_profiles": True,
            "provider_model_catalog": True,
            "configured_model_connectivity_test": True,
        },
        "surface": "model_settings",
        # 中文注释：chat 是设置页单卡表单的回填数据，presets 是服务商预设；两者都只是既有配置的另一种视图。
        "chat": _chat_payload(config),
        "presets": [dict(preset) for preset in VENDOR_PRESETS],
    }


def update_agent_settings(repo: SettingsRepository, patch: JsonObject) -> JsonObject:
    """更新默认 agent 的配置。"""

    data = _normalized_config(repo.load())
    name = str(patch.get("name") or patch.get("agent") or patch.get("agent_name") or patch.get("agentName") or "default_agent").strip()
    if not name:
        raise SettingsError("agent name is required")

    agents = _agents(data)
    raw_agent = agents.setdefault(name, {})
    _apply_agent_patch(raw_agent, patch)
    _validate_agent(data, raw_agent)
    repo.save(data)
    return settings_payload(repo, name)


def create_or_update_agent(repo: SettingsRepository, name: str, patch: JsonObject) -> JsonObject:
    """按名称创建或更新一个 agent 配置。"""

    body = dict(patch)
    body["name"] = name
    return update_agent_settings(repo, body)


def update_provider_settings(repo: SettingsRepository, name: str, patch: JsonObject) -> JsonObject:
    """更新 provider 配置。"""

    data = _normalized_config(repo.load())
    provider = _providers(data).setdefault(name, {})
    if "backend" in patch or "provider_type" in patch or "providerType" in patch:
        backend = str(patch.get("backend") or patch.get("provider_type") or patch.get("providerType") or "").strip()
        if not backend:
            raise SettingsError("provider backend is required")
        try:
            match_provider_backend(backend)
        except ValueError as exc:
            raise SettingsError(str(exc), 404) from exc
        provider["backend"] = backend
    if "api_key" in patch or "apiKey" in patch:
        provider["api_key"] = patch.get("api_key", patch.get("apiKey"))
    if "api_key_env" in patch or "apiKeyEnv" in patch:
        provider["api_key_env"] = patch.get("api_key_env", patch.get("apiKeyEnv"))
    if "api_base" in patch or "apiBase" in patch:
        provider["api_base"] = patch.get("api_base", patch.get("apiBase"))
    if "extra_headers" in patch or "extraHeaders" in patch:
        provider["extra_headers"] = dict(patch.get("extra_headers") or patch.get("extraHeaders") or {})
    if "extra_body" in patch or "extraBody" in patch:
        provider["extra_body"] = dict(patch.get("extra_body") or patch.get("extraBody") or {})
    # 这些字段只影响模型调用方式，不改变 provider 的基础鉴权信息。
    # 支持两种命名，是为了让配置文件和前端表单都能自然传值。
    _apply_optional_provider_field(provider, patch, "timeout_s", "timeoutS")
    _apply_optional_provider_field(provider, patch, "max_retries", "maxRetries")
    _apply_optional_provider_field(provider, patch, "max_concurrency", "maxConcurrency")
    _apply_optional_provider_field(provider, patch, "include_stream_usage", "includeStreamUsage")
    repo.save(data)
    return settings_payload(repo)


def delete_provider_settings(repo: SettingsRepository, name: str) -> JsonObject:
    """删除一个 provider 配置，并清理引用它的智能体和嵌入模型。

    中文说明：
    如果某个智能体或嵌入模型还引用着被删的 Provider，配置里会留下悬空引用，
    之后跑任务时会报“找不到 Provider”的怪错，所以删除时一起清掉。
    """

    data = _normalized_config(repo.load())
    if name not in _providers(data):
        raise SettingsError(f"unknown provider: {name}", 404)

    del _providers(data)[name]
    agents = _agents(data)
    for agent_name in [n for n, a in agents.items() if a.get("provider") == name]:
        del agents[agent_name]
    profiles = _embedding_profiles(data)
    for profile_name in [n for n, p in profiles.items() if p.get("provider") == name]:
        del profiles[profile_name]

    repo.save(data)
    return settings_payload(repo)


def delete_agent_settings(repo: SettingsRepository, name: str) -> JsonObject:
    """删除一个智能体配置。

    中文说明：
    default_agent 是所有节点运行时的默认兜底档位，删掉后配置就解析不出来、任务也跑不起来，
    所以这类智能体不允许删除。其它智能体（比如 luna_agent、solar_agent）删掉后会自动
    回退到 default_agent，可以放心删除。
    """

    data = _normalized_config(repo.load())
    if name not in _agents(data):
        raise SettingsError(f"unknown agent: {name}", 404)
    if name == "default_agent":
        raise SettingsError(
            "default_agent 是系统运行必需的默认档位（所有节点都用它兜底），不能删除。"
        )
    del _agents(data)[name]
    repo.save(data)
    return settings_payload(repo)


def update_embedding_profile(repo: SettingsRepository, name: str, patch: JsonObject) -> JsonObject:
    """更新嵌入模型配置。"""

    data = _normalized_config(repo.load())
    profile = _embedding_profiles(data).setdefault(name, {})
    allowed = {
        "label": "label",
        "provider": "provider",
        "model": "model_name",
        "model_name": "model_name",
        "modelName": "model_name",
        "dimensions": "dimensions",
        "batch_size": "batch_size",
        "batchSize": "batch_size",
    }
    for incoming, target in allowed.items():
        if incoming in patch:
            profile[target] = patch[incoming]
    _validate_embedding(data, profile)
    repo.save(data)
    return settings_payload(repo)


def save_chat_settings(repo: SettingsRepository, patch: JsonObject) -> JsonObject:
    """一次性保存设置页“模型服务”表单。

    中文说明：
    表单上的字段在配置文件里分属两处：协议、地址、密钥属于 Provider，模型属于 agent。
    这里按“只改表单拥有的字段”的原则原地合并，文件里的其它内容（超时、额外请求头、
    reasoning_effort、按角色覆盖的 agent、embedding 配置、其它 Provider）一律不动，
    避免一次保存把用户手调过的参数悄悄抹掉。整个过程一次读、一次写，不会留下半套配置。
    """

    chat = patch.get("chat")
    if not isinstance(chat, dict):
        raise SettingsError("chat is required")
    backend = str(chat.get("backend") or "").strip()
    if not backend:
        raise SettingsError("backend is required")
    try:
        spec = match_provider_backend(backend)
    except ValueError as exc:
        raise SettingsError(str(exc), 404) from exc
    api_base = str(chat.get("api_base") or "").strip()
    if not api_base and not spec.default_api_base:
        raise SettingsError(f"{backend} 没有默认地址，请填写 Base URL")
    model = str(chat.get("model") or "").strip()
    if not model:
        raise SettingsError("model is required")

    data = _normalized_config(repo.load())
    agents = _agents(data)
    agent = agents.get("default_agent")
    if not isinstance(agent, dict):
        # 中文注释：还没有默认模型时由接口代为创建，使用者在页面上不需要知道这个名字。
        agent = {"label": "Default Agent"}
        agents["default_agent"] = agent
    providers = _providers(data)
    # 中文注释：目标 Provider 就是默认模型当前引用的那个，原地更新，不新建、不改名，
    # 代码里不需要知道它叫什么；只有引用缺失或失效时才使用兜底名新建。
    provider_name = str(agent.get("provider") or "").strip()
    if provider_name not in providers:
        provider_name = FALLBACK_PROVIDER_NAME
    provider = providers.setdefault(provider_name, {})
    if not isinstance(provider, dict):
        raise SettingsError(f"provider config must be an object: {provider_name}")

    provider["backend"] = backend
    provider["api_base"] = api_base
    api_key = chat.get("api_key")
    if isinstance(api_key, str) and api_key.strip():
        # 中文注释：密钥留空表示“不修改”，避免输入框没有回填时把已有密钥清掉。
        provider["api_key"] = api_key.strip()
    agent["provider"] = provider_name
    agent["model_name"] = model

    repo.save(data)
    return settings_payload(repo)


async def preview_provider_models(
    repo: SettingsRepository,
    payload: JsonObject,
    *,
    client: Any | None = None,
) -> JsonObject:
    """用表单里尚未保存的连接信息拉取模型目录，只读取配置文件、绝不写入。

    中文说明：
    设置页需要“先看到有哪些模型再保存”，尤其是切换服务商时密钥还没落盘。
    这里用请求里的连接信息在内存中拼一份临时配置去拉目录，返回结构与
    provider-models 接口保持一致，前端可以直接复用同一套类型；密钥不会出现在返回值里。
    额外请求头 / 请求体是表单上没有的高级字段，所以请求里可以带上 provider_name，
    由这里从已保存的 Provider 里把它们取出来补上；为了避免把内网令牌发给别家，
    只有表单里的地址和已保存的地址指向同一个服务时才补，见 _build_preview_config。
    """

    config, spec = _build_preview_config(payload, _saved_provider(repo, payload))
    try:
        _, resolved = config.resolve_provider_config(config.agents["default_agent"])
    except ValueError as exc:
        return _models_status(_PREVIEW_PROVIDER_NAME, "missing_api_base", str(exc))
    if _provider_requires_key(spec) and not resolved.api_key:
        return _models_status(_PREVIEW_PROVIDER_NAME, "not_configured", "请先填写 API Key 再拉取模型列表")

    snapshot = None
    try:
        if client is not None:
            # 测试或特殊调用方可以继续传假 client，正式路径统一走 provider.list_models。
            raw_models = client.models.list()
            if hasattr(raw_models, "__await__"):
                raw_models = await raw_models
            models = _parse_model_list(raw_models)
        else:
            snapshot = make_provider(config, "default_agent")
            models = await snapshot.provider.list_models()
    except NotImplementedError:
        return _models_status(_PREVIEW_PROVIDER_NAME, "unsupported", "该服务不支持列出模型，请直接手填模型名称")
    except Exception as exc:
        return _models_status(_PREVIEW_PROVIDER_NAME, "error", str(exc))
    finally:
        if snapshot is not None:
            await snapshot.aclose()

    return {
        "provider": _PREVIEW_PROVIDER_NAME,
        "label": "预览",
        "status": "available",
        "catalog_kind": spec.backend,
        "models": models,
        "model_count": len(models),
        "message": "",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def provider_models_payload(repo: SettingsRepository, provider: str, client: Any | None = None) -> JsonObject:
    """读取指定 provider 的模型目录载荷。"""

    # 中文注释：这是旧同步入口，只给还没迁移的测试或调用方过渡使用；新路由会直接 await async_provider_models_payload。
    return _run_async_for_legacy(async_provider_models_payload(repo, provider, client=client))


async def async_provider_models_payload(repo: SettingsRepository, provider: str, client: Any | None = None) -> JsonObject:
    """异步读取指定 provider 的模型目录载荷。"""

    data = _normalized_config(repo.load())
    config = ModelConfig.from_dict(data, repo.system())
    if provider not in config.providers:
        raise SettingsError(f"unknown provider: {provider}", 404)
    provider_config = config.providers.get(provider, ProviderConfig())
    spec = match_provider_backend(provider_config.backend)
    api_base = provider_config.api_base or spec.default_api_base
    if not api_base:
        return _models_status(provider, "missing_api_base", "provider requires api_base before model catalog can be fetched")
    if _provider_requires_key(spec) and not provider_config.api_key:
        return _models_status(provider, "not_configured", "provider api_key is not configured")

    snapshot = None
    try:
        if client is not None:
            # 测试或特殊调用方可以继续传假 client；正式路径统一走 provider.list_models。
            raw_models = client.models.list()
            if hasattr(raw_models, "__await__"):
                raw_models = await raw_models
            models = _parse_model_list(raw_models)
        else:
            config.agents.setdefault(
                "__model_catalog__",
                AgentConfig(provider=provider, model_name="__model_catalog__"),
            )
            snapshot = make_provider(config, "__model_catalog__")
            models = await snapshot.provider.list_models()
    except NotImplementedError:
        return _models_status(provider, "unsupported", "provider model catalog is not supported")
    except Exception as exc:
        return _models_status(provider, "error", str(exc))
    finally:
        if snapshot is not None:
            await snapshot.aclose()

    return {
        "provider": provider,
        "label": _provider_label(provider),
        "status": "available",
        "catalog_kind": spec.backend,
        "models": models,
        "model_count": len(models),
        "message": "",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def model_connectivity_payload(
    repo: SettingsRepository,
    target_type: str,
    name: str,
    *,
    client: Any | None = None,
    embedding_client: Any | None = None,
) -> JsonObject:
    """按当前保存的模型配置做一次最小真实调用，用来判断这条配置能不能用。"""

    # 中文注释：这是旧同步入口，只做临时兼容；FastAPI 路由已经改用 async_model_connectivity_payload。
    return _run_async_for_legacy(
        async_model_connectivity_payload(
            repo,
            target_type,
            name,
            client=client,
            embedding_client=embedding_client,
        )
    )


async def async_model_connectivity_payload(
    repo: SettingsRepository,
    target_type: str,
    name: str,
    *,
    client: Any | None = None,
    embedding_client: Any | None = None,
) -> JsonObject:
    """按当前保存的模型配置做一次最小真实异步调用。"""

    normalized_target = str(target_type or "").strip()
    target_name = str(name or "").strip()
    if not normalized_target:
        raise SettingsError("target_type is required")
    if not target_name:
        raise SettingsError("name is required")

    data = _normalized_config(repo.load())
    config = ModelConfig.from_dict(data, repo.system())

    if normalized_target == "agent":
        if target_name not in config.agents:
            raise SettingsError(f"unknown agent: {target_name}", 404)
        return await _test_agent_connectivity(config, target_name, client=client)
    if normalized_target == "embedding_profile":
        if target_name not in config.embedding_profiles:
            raise SettingsError(f"unknown embedding profile: {target_name}", 404)
        return await _test_embedding_connectivity(config, target_name, client=embedding_client)
    raise SettingsError(f"unsupported target_type: {normalized_target}")


def _run_async_for_legacy(awaitable: Any) -> Any:
    """让旧同步入口临时运行新的 async 实现。"""

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # 中文注释：旧同步测试或旧同步服务调用时通常没有事件循环，可以安全地临时跑一次。
        return asyncio.run(awaitable)
    # 中文注释：如果已经在 FastAPI 这类 async 环境中，必须直接 await async_* 函数，不能再走同步桥。
    if hasattr(awaitable, "close"):
        awaitable.close()
    raise RuntimeError("当前环境已经有事件循环，请改用 async_provider_models_payload / async_model_connectivity_payload")


def _normalized_config(data: JsonObject) -> JsonObject:
    """把原始配置标准化成统一内部结构。"""

    data = copy.deepcopy(data)
    data.setdefault("providers", {})
    data.setdefault("agents", {})
    data.setdefault("embedding_profiles", data.pop("embeddingProfiles", {}))
    return data


def _probe_content_missing(response: LLMResponse) -> bool:
    """判断探针结果是不是“接口成功但没有正文”，且值得换更大预算重试。

    中文说明：
    1. finish_reason=length 说明预算被用光；推理模型的思考 token 也算进 max_tokens，
       所以“只问一句 OK”同样可能因为思考而把正文挤成空；
    2. finish_reason=None 说明上游返回 200 但 choices 为空这类畸形响应，重试一次成本很低；
    3. finish_reason=stop 的空正文重试没有意义，直接按失败上报并把原因写清楚。
    """

    if not response.ok:
        return False
    if str(response.content or "").strip():
        return False
    return response.finish_reason in {"length", None}


def _describe_empty_content(response: LLMResponse) -> str:
    """把“接口成功但正文为空”翻译成能定位问题的一句话。"""

    finish_reason = response.finish_reason or "unknown"
    usage = response.usage if isinstance(response.usage, dict) else {}
    budget = usage.get("completion_tokens")
    details = usage.get("completion_tokens_details")
    reasoning_tokens = details.get("reasoning_tokens") if isinstance(details, dict) else None
    if finish_reason == "length":
        parts = ["finish_reason=length"]
        if isinstance(budget, int):
            parts.append(f"completion_tokens={budget}")
        if isinstance(reasoning_tokens, int):
            parts.append(f"其中思考 token={reasoning_tokens}")
        detail = "，".join(parts)
        return (
            "模型接口返回成功，但正文为空："
            f"回答被长度上限截断（{detail}），可稍后重试或换用非推理模型"
        )
    if isinstance(reasoning_tokens, int) and reasoning_tokens > 0:
        return (
            "模型接口返回成功，但正文为空："
            f"只产出了 {reasoning_tokens} 个思考 token（finish_reason={finish_reason}）"
        )
    return f"模型接口返回成功，但正文为空（finish_reason={finish_reason}）"


async def _probe_chat(provider: LLMProvider, messages: list[JsonObject]) -> LLMResponse:
    """按探测预算发起一次对话；空正文属于截断/畸形响应时，换更大预算再试一次。

    中文说明：
    1. 首次预算偏小是为了省钱，但推理模型的思考 token 也计入 max_tokens，
       很容易把正文挤成空，所以空正文且 finish_reason 为 length/None 时才重试；
    2. 只重试一次：重试结果无论是成功还是报错，都比“成功但空正文”更有信息量。
    """

    response = await provider.chat(messages, max_tokens=CONNECTIVITY_PROBE_MAX_TOKENS)
    if not _probe_content_missing(response):
        return response
    return await provider.chat(messages, max_tokens=CONNECTIVITY_PROBE_RETRY_MAX_TOKENS)


async def _test_agent_connectivity(config: ModelConfig, name: str, *, client: Any | None = None) -> JsonObject:
    """对指定智能体配置发起一次最小对话请求。

    中文说明：
    1. 这里只问一句“请只回复 OK”，尽量减少 token 消耗；
    2. 只要模型能正常返回任意非空文本，就说明这条配置是可用的；
    3. 如果连 provider 都组装不起来，说明是配置问题，状态会标成 not_configured；
    4. 预算不能给得太小：推理模型的思考 token 也算进 max_tokens，16 这种预算会被
       思考吃光而正文留空，看起来像“接口成功但内容为空”；预算与重试策略见 _probe_chat；
    5. 不覆盖 temperature：部分网关只接受特定温度（如 Kimi 系只允许 1），
       探针强塞 temperature=0 会把可用模型误判成不可用，因此沿用 agent 的生成参数。
    """

    agent = config.resolve_agent(name)
    started_at = perf_counter()
    try:
        snapshot = make_provider(config, name, client=client)
    except Exception as exc:
        return _connectivity_payload(
            target_type="agent",
            name=name,
            provider=agent.provider,
            model=agent.model_name,
            status="not_configured",
            message=f"当前智能体配置还不能发起调用：{exc}",
            latency_ms=_elapsed_ms(started_at),
        )

    try:
        # 中文注释：探针不覆盖 temperature，沿用当前 agent 的生成参数（未配置时不发送）。
        # 很多严格网关只接受特定温度（例如 Kimi 系只允许 1），强塞 0 会把可用模型误判成不可用。
        response = await _probe_chat(
            snapshot.provider,
            [{"role": "user", "content": "请只回复 OK"}],
        )
        if not response.ok:
            detail = response.content.strip() or "模型没有返回成功结果"
            return _connectivity_payload(
                target_type="agent",
                name=name,
                provider=agent.provider,
                model=agent.model_name,
                status="failed",
                message=detail,
                latency_ms=_elapsed_ms(started_at),
                error_kind=response.error_kind,
                error_status_code=response.error_status_code,
                finish_reason=response.finish_reason,
            )

        content = response.content.strip()
        if not content:
            return _connectivity_payload(
                target_type="agent",
                name=name,
                provider=agent.provider,
                model=agent.model_name,
                status="failed",
                message=_describe_empty_content(response),
                latency_ms=_elapsed_ms(started_at),
                finish_reason=response.finish_reason,
            )

        return _connectivity_payload(
            target_type="agent",
            name=name,
            provider=agent.provider,
            model=agent.model_name,
            status="passed",
            message="模型已成功返回内容",
            latency_ms=_elapsed_ms(started_at),
            finish_reason=response.finish_reason,
        )
    finally:
        # 中文注释：设置页测试是短生命周期调用，完成后立即关闭 provider 自己创建的连接池。
        await snapshot.aclose()


async def _test_embedding_connectivity(config: ModelConfig, name: str, *, client: Any | None = None) -> JsonObject:
    """对指定嵌入模型配置发起一次最小 embedding 请求。

    中文说明：
    1. 这里不会去拉 provider 的模型目录；
    2. 而是直接调用当前 profile 绑定的 model_name；
    3. 只要返回了一条非空向量，就说明这条嵌入配置能真正参与索引和检索。
    """

    profile = config.resolve_embedding_profile(name)
    started_at = perf_counter()
    try:
        # 这里和阅读节点使用同一套 provider 装配方式，避免设置页通过、真实索引却失败。
        snapshot = make_provider(
            config,
            embedding_profile_name=name,
            client=client,
            timeout_s=float(max(1, config.system.read.download_timeout_seconds)),
        )
    except Exception as exc:
        return _connectivity_payload(
            target_type="embedding_profile",
            name=name,
            provider=profile.provider,
            model=profile.model_name,
            status="not_configured",
            message=f"当前嵌入配置还不能发起调用：{exc}",
            latency_ms=_elapsed_ms(started_at),
        )

    try:
        try:
            response = await snapshot.provider.embed(["连通性测试"], dimensions=profile.dimensions)
        except NotImplementedError as exc:
            return _connectivity_payload(
                target_type="embedding_profile",
                name=name,
                provider=profile.provider,
                model=profile.model_name,
                status="failed",
                message=f"当前 provider 不支持 embedding：{exc}",
                latency_ms=_elapsed_ms(started_at),
            )
        except Exception as exc:
            return _connectivity_payload(
                target_type="embedding_profile",
                name=name,
                provider=profile.provider,
                model=profile.model_name,
                status="failed",
                message=f"嵌入模型调用失败：{exc}",
                latency_ms=_elapsed_ms(started_at),
            )

        if not response.ok:
            detail = response.content.strip() or response.error_code or response.error_type or response.error_kind or "模型没有返回成功结果"
            return _connectivity_payload(
                target_type="embedding_profile",
                name=name,
                provider=profile.provider,
                model=profile.model_name,
                status="failed",
                message=f"嵌入模型调用失败：{detail}",
                latency_ms=_elapsed_ms(started_at),
                error_kind=response.error_kind,
                error_status_code=response.error_status_code,
                finish_reason=response.finish_reason,
            )

        vector = response.embeddings[0] if response.embeddings else None
        if not isinstance(vector, list) or not vector:
            return _connectivity_payload(
                target_type="embedding_profile",
                name=name,
                provider=profile.provider,
                model=profile.model_name,
                status="failed",
                message="嵌入模型返回的向量为空或格式不正确",
                latency_ms=_elapsed_ms(started_at),
                finish_reason=response.finish_reason,
            )

        return _connectivity_payload(
            target_type="embedding_profile",
            name=name,
            provider=profile.provider,
            model=profile.model_name,
            status="passed",
            message=f"嵌入模型已成功返回 {len(vector)} 维向量",
            latency_ms=_elapsed_ms(started_at),
            vector_dimensions=len(vector),
        )
    finally:
        # 中文注释：设置页测试结束后释放 provider 自己创建的异步连接，避免出现未关闭连接警告。
        await snapshot.aclose()


def _apply_optional_provider_field(provider: JsonObject, patch: JsonObject, snake_name: str, camel_name: str) -> None:
    """把 provider 的可选运行控制字段写回配置。"""

    if snake_name in patch:
        provider[snake_name] = patch[snake_name]
    elif camel_name in patch:
        provider[snake_name] = patch[camel_name]


def _providers(data: JsonObject) -> JsonObject:
    """返回 provider 配置字典，并在缺失时补空对象。"""

    return data.setdefault("providers", {})


def _agents(data: JsonObject) -> JsonObject:
    """返回 agent 配置字典，并在缺失时补空对象。"""

    return data.setdefault("agents", {})


def _embedding_profiles(data: JsonObject) -> JsonObject:
    """返回 embedding profile 配置字典，并在缺失时补空对象。"""

    return data.setdefault("embedding_profiles", {})


def _resolve_agent_name(config: ModelConfig, requested: str | None) -> str:
    """根据请求参数与默认值解析当前生效的 agent 名称。"""

    if config.default_agent not in config.agents:
        raise SettingsError("default_agent must be configured")
    if requested and requested in config.agents:
        return requested
    return config.default_agent


def _agent_payload(name: str, agent: AgentConfig, provider_config: ProviderConfig) -> JsonObject:
    """构造当前活动 agent 的前端响应结构。"""

    return {
        "name": name,
        "label": agent.label or name,
        "description": _agent_description(name, agent),
        "model": agent.model_name,
        "model_name": agent.model_name,
        "provider": agent.provider,
        "resolved_provider": agent.provider,
        "has_api_key": bool(provider_config.api_key),
        "max_tokens": agent.max_tokens,
        "context_window_tokens": agent.context_window_tokens,
        "temperature": agent.temperature,
        "reasoning_effort": agent.reasoning_effort,
    }


def _agent_items(config: ModelConfig) -> list[JsonObject]:
    """构造全部 agent 列表响应。"""

    return [
        _agent_item(name, agent, name == config.default_agent)
        for name, agent in config.agents.items()
    ]


def _agent_item(name: str, agent: AgentConfig, is_default: bool) -> JsonObject:
    """构造单个 agent 的列表项结构。"""

    return {
        "name": name,
        "label": agent.label or name,
        "description": _agent_description(name, agent),
        "is_default": is_default,
        "model": agent.model_name,
        "model_name": agent.model_name,
        "provider": agent.provider,
        "resolved_provider": agent.provider,
        "max_tokens": agent.max_tokens,
        "context_window_tokens": agent.context_window_tokens,
        "temperature": agent.temperature,
        "reasoning_effort": agent.reasoning_effort,
        "reasoning_effort_values": ["none", "low", "medium", "high"],
    }


def _agent_description(name: str, agent: AgentConfig) -> str:
    """返回列表中展示的 Agent 作用说明。"""

    if agent.description and agent.description.strip():
        return agent.description.strip()

    # 没有单独写说明时，根据内置的三个角色给出清晰的默认提示。
    descriptions = {
        "luna_agent": "基础能力，适合简单任务，价格最低。",
        "default_agent": "中等能力，适合大多数任务，默认使用，价格适中。",
        "solar_agent": "最高能力，适合最难任务，价格最高。",
    }
    return descriptions.get(name.lower(), "通用模型能力，适合按需分配任务。")


def _saved_provider(repo: SettingsRepository, payload: JsonObject) -> JsonObject | None:
    """按请求里的 provider_name 只读取已保存的 Provider；名字为空或不存在时返回 None。"""

    provider_name = str(payload.get("provider_name") or "").strip()
    if not provider_name:
        return None
    saved = (_normalized_config(repo.load()).get("providers") or {}).get(provider_name)
    return saved if isinstance(saved, dict) else None


def _build_preview_config(payload: JsonObject, saved_provider: JsonObject | None) -> tuple[ModelConfig, ProviderSpec]:
    """用表单值拼一份只存在于内存的临时配置，返回它和对应的协议规格。

    中文说明：
    额外请求头 / 请求体里可能带着网关的访问令牌，所以只有表单里的地址和已保存的地址
    指向同一个服务时才复用；地址一变就不带，避免把内网令牌发给别家。
    """

    backend = str(payload.get("backend") or "").strip()
    if not backend:
        raise SettingsError("backend is required")
    try:
        spec = match_provider_backend(backend)
    except ValueError as exc:
        raise SettingsError(str(exc), 404) from exc
    api_base = str(payload.get("api_base") or "").strip()
    if not api_base and not spec.default_api_base:
        raise SettingsError(f"{backend} 没有默认地址，请填写 Base URL")
    api_key = payload.get("api_key")
    api_key_env = payload.get("api_key_env")
    entry: JsonObject = {
        "backend": spec.name,
        "api_key": str(api_key).strip() if api_key else None,
        "api_key_env": str(api_key_env).strip() if api_key_env else None,
        "api_base": api_base or None,
        "extra_headers": dict(payload.get("extra_headers") or {}),
        "extra_body": dict(payload.get("extra_body") or {}),
    }
    if saved_provider is not None and _same_endpoint(saved_provider, api_base or spec.default_api_base):
        # 表单上没有这两个高级字段，所以直接取已保存的；表单值若显式携带则优先。
        entry["extra_headers"] = {**dict(saved_provider.get("extra_headers") or {}), **entry["extra_headers"]}
        entry["extra_body"] = {**dict(saved_provider.get("extra_body") or {}), **entry["extra_body"]}
        if not entry["api_key_env"]:
            entry["api_key_env"] = str(saved_provider.get("api_key_env") or "").strip() or None
    # 中文注释：ModelConfig 要求必须存在 default_agent，所以临时 agent 沿用这个名字，但它只活在内存里。
    config = ModelConfig.from_dict(
        {
            "providers": {_PREVIEW_PROVIDER_NAME: entry},
            "agents": {
                "default_agent": {"provider": _PREVIEW_PROVIDER_NAME, "model_name": "__model_catalog__"},
            },
        },
        SystemConfig(),
    )
    return config, spec


def _same_endpoint(saved_provider: JsonObject, form_api_base: str) -> bool:
    """判断表单里的地址和已保存 Provider 的地址是否指向同一个服务，末尾斜杠不参与比较。"""

    saved_api_base = str(saved_provider.get("api_base") or "").strip()
    if not saved_api_base:
        # 已保存的 Provider 没写地址时，按它所用协议的默认地址来判断。
        try:
            saved_api_base = match_provider_backend(str(saved_provider.get("backend") or "").strip()).default_api_base
        except ValueError:
            return False
    form_api_base = form_api_base.strip()
    if not form_api_base or not saved_api_base:
        return False
    return saved_api_base.rstrip("/") == form_api_base.rstrip("/")


def _chat_payload(config: ModelConfig) -> JsonObject:
    """构造设置页“模型服务”表单的回填数据。

    中文说明：
    表单只关心“默认模型用的是哪个 Provider、什么协议、什么地址、什么模型”，
    这里把这些信息收拢成一个对象，前端就不需要知道 default_agent 这个内部命名。
    """

    agent = config.agents.get("default_agent")
    provider_name = str(agent.provider).strip() if agent is not None and agent.provider else ""
    provider_config = config.providers.get(provider_name) if provider_name and provider_name != "auto" else None
    backend = provider_config.backend if provider_config is not None else "openai_compat"
    try:
        spec = match_provider_backend(backend)
    except ValueError:
        spec = None
    return {
        "provider_name": provider_name if provider_config is not None else "",
        "backend": backend,
        "api_base": provider_config.api_base if provider_config is not None else None,
        "api_key": provider_config.api_key if provider_config is not None else None,
        "model": agent.model_name if agent is not None else None,
        "configured": provider_config is not None and spec is not None and _provider_configured(spec, provider_config),
        # 中文注释：默认模型之外的所有档位都不跟随设置页，直接按配置推导，不写死任何档位名。
        "role_overrides": [name for name in config.agents if name != config.default_agent],
    }


def _embedding_items(config: ModelConfig) -> list[JsonObject]:
    """构造全部 embedding profile 列表响应。"""

    return [
        _embedding_item(name, profile, name == config.default_embedding_profile)
        for name, profile in config.embedding_profiles.items()
    ]


def _embedding_item(name: str, profile: EmbeddingProfile, is_default: bool) -> JsonObject:
    """构造单个 embedding profile 的列表项结构。"""

    return {
        "name": name,
        "label": profile.label or name,
        "is_default": is_default,
        "provider": profile.provider,
        "model": profile.model_name,
        "model_name": profile.model_name,
        "dimensions": profile.dimensions,
        "batch_size": profile.batch_size,
    }


def _provider_items(config: ModelConfig) -> list[JsonObject]:
    """构造全部 provider 的前端响应列表。"""

    items = []
    for name, provider_config in sorted(config.providers.items()):
        spec = match_provider_backend(provider_config.backend)
        configured = _provider_configured(spec, provider_config)
        # 中文注释：管理端需要“可直接回填到表单”的原始配置值，避免前端只能看到脱敏摘要。
        editable_config = {
            "backend": provider_config.backend,
            "api_key": provider_config.api_key,
            "api_key_env": provider_config.api_key_env,
            "api_base": provider_config.api_base,
            "extra_headers": provider_config.extra_headers,
            "extra_body": provider_config.extra_body,
            "timeout_s": provider_config.timeout_s,
            "max_retries": provider_config.max_retries,
            "max_concurrency": provider_config.max_concurrency,
            "include_stream_usage": provider_config.include_stream_usage,
        }
        items.append(
            {
                "name": name,
                "label": _provider_label(name),
                "configured": configured,
                "auth_type": "api_key",
                "api_key_required": _provider_requires_key(spec),
                "api_key_hint": _api_key_hint(provider_config.api_key),
                "api_key_env": provider_config.api_key_env,
                "api_base": provider_config.api_base,
                "default_api_base": spec.default_api_base,
                "model_selectable": True,
                "provider_type": provider_config.backend,
                "backend": spec.backend,
                "oauth_login_supported": False,
                "editable_config": editable_config,
            }
        )
    return items


def _apply_agent_patch(agent: JsonObject, patch: JsonObject) -> None:
    """把请求补丁映射到内部 agent 配置字段。"""

    allowed = {
        "label": "label",
        "provider": "provider",
        "model": "model_name",
        "model_name": "model_name",
        "modelName": "model_name",
        "max_tokens": "max_tokens",
        "maxTokens": "max_tokens",
        "context_window_tokens": "context_window_tokens",
        "contextWindowTokens": "context_window_tokens",
        "temperature": "temperature",
        "reasoning_effort": "reasoning_effort",
        "reasoningEffort": "reasoning_effort",
    }
    for incoming, target in allowed.items():
        if incoming in patch:
            agent[target] = patch[incoming]


def _validate_agent(data: JsonObject, agent: JsonObject) -> None:
    """校验 agent 配置是否完整且引用了合法 provider。"""

    provider = agent.get("provider")
    model_name = agent.get("model_name") or agent.get("model")
    if not provider:
        raise SettingsError("agent provider is required")
    if not model_name:
        raise SettingsError("agent model_name is required")
    _validate_provider_for_save(data, str(provider))


def _validate_embedding(data: JsonObject, profile: JsonObject) -> None:
    """校验 embedding profile 配置是否完整。"""

    provider = profile.get("provider")
    model_name = profile.get("model_name") or profile.get("model")
    if not provider:
        raise SettingsError("embedding provider is required")
    if not model_name:
        raise SettingsError("embedding model_name is required")
    _validate_provider_for_save(data, str(provider))


def _validate_provider_for_save(data: JsonObject, provider: str | None) -> None:
    """校验引用的 provider 是否存在且已完成基础配置。"""

    if not provider or provider == "auto":
        return
    if "default_agent" not in (data.get("agents") or {}):
        # 中文注释：default_agent 是所有节点运行时的默认兜底档位，必须先存在。
        # 这里提前给一个能看懂的中文提示，避免用户拿到让人摸不着头脑的英文报错。
        raise SettingsError(
            "系统要求先存在名为 default_agent 的智能体（所有节点运行必需的默认档位），"
            "请先把智能体名称填成 default_agent 再保存"
        )
    config = ModelConfig.from_dict(data)
    if provider not in config.providers:
        raise SettingsError(f"unknown provider: {provider}", 404)
    provider_config = config.providers.get(provider, ProviderConfig())
    spec = match_provider_backend(provider_config.backend)
    if not _provider_configured(spec, provider_config):
        raise SettingsError(f"provider is not configured: {provider}")


def _provider_configured(spec: ProviderSpec, config: ProviderConfig) -> bool:
    """判断 provider 是否已具备最基本的可用条件。"""

    if spec.default_api_base or config.api_base:
        return bool(config.api_key) if _provider_requires_key(spec) else True
    return False


def _provider_requires_key(spec: ProviderSpec) -> bool:
    """判断指定 provider backend 是否需要 API Key。"""

    return spec.backend in {"openai_compat", "anthropic"}


def _api_key_hint(api_key: str | None) -> str | None:
    """把 API Key 转成脱敏后的提示文本。"""

    if not api_key:
        return None
    return f"{api_key[:4]}...{api_key[-4:]}" if len(api_key) > 8 else "configured"


def _provider_label(name: str) -> str:
    """把 provider 名称转换成更友好的展示标签。"""

    return name.replace("_", " ").title()


def _provider_type_items() -> list[JsonObject]:
    """返回全部 provider 类型说明。"""

    items = []
    for name, spec in PROVIDERS.items():
        items.append(
            {
                "name": name,
                "label": _provider_label(name),
                "backend": spec.backend,
                "default_api_base": spec.default_api_base,
                "api_key_required": _provider_requires_key(spec),
            }
        )
    return items


def _connectivity_payload(
    *,
    target_type: str,
    name: str,
    provider: str,
    model: str,
    status: str,
    message: str,
    latency_ms: int,
    error_kind: str | None = None,
    error_status_code: int | None = None,
    finish_reason: str | None = None,
    vector_dimensions: int | None = None,
) -> JsonObject:
    """把连通性测试结果整理成统一结构，方便前端直接展示。"""

    return {
        "target_type": target_type,
        "name": name,
        "provider": provider,
        "model": model,
        "status": status,
        "message": message,
        "latency_ms": latency_ms,
        "error_kind": error_kind,
        "error_status_code": error_status_code,
        "finish_reason": finish_reason,
        "vector_dimensions": vector_dimensions,
        "tested_at": datetime.now(timezone.utc).isoformat(),
    }


def _elapsed_ms(started_at: float) -> int:
    """把一次测试的耗时转换成毫秒，前端展示更直观。"""

    return max(0, int((perf_counter() - started_at) * 1000))


def _models_status(provider: str, status: str, message: str) -> JsonObject:
    """构造模型目录拉取失败或受限时的统一响应结构。"""

    return {
        "provider": provider,
        "label": _provider_label(provider),
        "status": status,
        "catalog_kind": "unknown",
        "models": [],
        "model_count": 0,
        "message": message,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def _parse_model_list(response: Any) -> list[JsonObject]:
    """把 provider 返回的模型目录解析成统一列表结构。"""

    raw = response.model_dump() if hasattr(response, "model_dump") else response
    data = raw.get("data", raw) if isinstance(raw, dict) else raw
    models = []
    for item in data or []:
        model = item.model_dump() if hasattr(item, "model_dump") else item
        model_id = model.get("id") if isinstance(model, dict) else str(model)
        models.append(
            {
                "id": model_id,
                "label": model_id,
                "owned_by": model.get("owned_by") if isinstance(model, dict) else None,
                "context_window": model.get("context_window") if isinstance(model, dict) else None,
            }
        )
    return models


def _dataclass_like(value: Any) -> JsonObject:
    """把 dataclass 风格对象转成普通字典。"""

    return {
        key: getattr(value, key)
        for key in getattr(value, "__dataclass_fields__", {})
    }
