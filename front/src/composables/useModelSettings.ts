import { computed, reactive, ref } from "vue";

import {
  getSettings,
  previewProviderModels,
  saveChatSettings,
  testModelConnectivity,
} from "../api/settings";
import { pushToast } from "../stores/notifications";
import type {
  ChatSettings,
  ProviderModelsPayload,
  SettingsPayload,
  VendorPreset,
} from "../types/settings";

/** “自定义”预设的固定 ID：表示地址不由任何预设填充。 */
export const CUSTOM_PRESET_ID = "custom";
/** 还没有任何配置时，接口协议的默认选项。 */
const DEFAULT_BACKEND = "openai_compat";

// 接口协议的展示名：后端按注册表键名生成标签，这里换成使用者更眼熟的写法。
const BACKEND_LABELS: Record<string, string> = {
  openai: "OpenAI",
  openai_compat: "OpenAI 兼容",
  anthropic: "Anthropic",
  anthropic_compat: "Anthropic 兼容",
};

export interface ModelSettingsForm {
  presetId: string;
  backend: string;
  apiBase: string;
  apiKey: string;
  model: string;
}

export interface ConnectivityState {
  tone: "success" | "warning" | "danger";
  text: string;
}

/**
 * “模型服务”表单的全部状态与动作：回填、切换预设、拉取模型列表、保存、测试连接。
 *
 * 中文说明：
 * 这里不依赖任何界面，设置页只负责把 form 画出来并调用这里的动作；
 * 以后重做 UI 时整个文件原样搬走即可。
 */
export function useModelSettings() {
  const loading = ref(false);
  const saving = ref(false);
  const fetchingModels = ref(false);
  const testing = ref(false);
  const settings = ref<SettingsPayload | null>(null);
  const modelOptions = ref<string[]>([]);
  const connectivity = ref<ConnectivityState | null>(null);
  const form = reactive<ModelSettingsForm>({
    presetId: CUSTOM_PRESET_ID,
    backend: DEFAULT_BACKEND,
    apiBase: "",
    apiKey: "",
    model: "",
  });
  // 最近一次加载或保存后的表单快照，用来判断有没有未保存的修改。
  let savedSnapshot = "";

  const presets = computed<VendorPreset[]>(() => settings.value?.presets ?? []);
  const configured = computed(() => settings.value?.chat.configured ?? false);
  const roleOverrides = computed(
    () => settings.value?.chat.role_overrides ?? [],
  );
  const dirty = computed(() => snapshot() !== savedSnapshot);

  function snapshot(): string {
    // 预设只是地址的另一种写法，不参与“有没有改动”的判断。
    return JSON.stringify({
      backend: form.backend,
      apiBase: form.apiBase.trim(),
      apiKey: form.apiKey.trim(),
      model: form.model.trim(),
    });
  }

  // 按 Base URL 反查预设；查不到就显示“自定义”。
  function matchPreset(): string {
    const apiBase = form.apiBase.trim();
    return (
      presets.value.find((item) => item.api_base && item.api_base === apiBase)?.id ??
      CUSTOM_PRESET_ID
    );
  }

  function applyChat(next: ChatSettings | null): void {
    form.backend = next?.backend || DEFAULT_BACKEND;
    form.apiBase = next?.api_base ?? "";
    form.apiKey = next?.api_key ?? "";
    form.model = next?.model ?? "";
    form.presetId = matchPreset();
  }

  function backendLabel(backend: string): string {
    const fallback = settings.value?.provider_types.find((item) => item.name === backend)?.label;
    return BACKEND_LABELS[backend] ?? fallback ?? backend;
  }

  async function load(): Promise<void> {
    loading.value = true;
    try {
      settings.value = await getSettings();
      applyChat(settings.value.chat);
      savedSnapshot = snapshot();
      modelOptions.value = [];
      connectivity.value = null;
    } catch (error) {
      handleError(error, "加载模型配置失败");
    } finally {
      loading.value = false;
    }
  }

  // 选择预设后只填充接口协议和 Base URL，密钥与模型保持不变。
  function selectPreset(id: string): void {
    form.presetId = id;
    const preset = presets.value.find((item) => item.id === id);
    if (preset?.backend && preset.api_base) {
      form.backend = preset.backend;
      form.apiBase = preset.api_base;
    }
  }

  // 手动改地址后重新反查预设，避免下拉框停留在已经对不上的厂商上。
  function onApiBaseInput(): void {
    form.presetId = matchPreset();
  }

  async function fetchModels(): Promise<void> {
    if (!form.backend) {
      pushToast({
        tone: "error",
        title: "缺少接口协议",
        description: "请先选择接口协议。",
      });
      return;
    }
    fetchingModels.value = true;
    try {
      // 中文注释：这里用的是表单里当前填写的值，不需要先保存。
      const payload = await previewProviderModels({
        backend: form.backend,
        api_base: emptyToUndefined(form.apiBase),
        api_key: emptyToUndefined(form.apiKey),
        // 当前编辑的是哪个已保存的 Provider：值由后端回填给出，前端不写死任何名字。
        provider_name: settings.value?.chat.provider_name || undefined,
      });
      modelOptions.value =
        payload.status === "available"
          ? payload.models.map((item) => item.id)
          : [];
      describeCatalog(payload);
    } catch (error) {
      handleError(error, "拉取模型列表失败");
    } finally {
      fetchingModels.value = false;
    }
  }

  function describeCatalog(payload: ProviderModelsPayload): void {
    if (payload.status === "available") {
      pushToast({
        tone: "success",
        title: "模型列表已更新",
        description: `共 ${payload.model_count} 个可选模型。`,
      });
      return;
    }
    pushToast({
      tone: payload.status === "error" ? "error" : "info",
      title: "未能获取模型列表",
      description: payload.message || "该服务没有返回模型列表。",
    });
  }

  async function save(): Promise<void> {
    const model = form.model.trim();
    if (!model) {
      pushToast({
        tone: "error",
        title: "缺少模型名称",
        description: "请选择或填写要使用的模型。",
      });
      return;
    }
    saving.value = true;
    try {
      settings.value = await saveChatSettings({
        backend: form.backend,
        api_base: form.apiBase.trim(),
        api_key: form.apiKey.trim(),
        model,
      });
      applyChat(settings.value.chat);
      savedSnapshot = snapshot();
      connectivity.value = null;
      pushToast({
        tone: "success",
        title: "配置已保存",
        description: `${model} 已写回配置文件，下一次请求直接生效。`,
      });
    } catch (error) {
      handleError(error, "保存模型配置失败");
    } finally {
      saving.value = false;
    }
  }

  async function testConnection(): Promise<void> {
    // 中文注释：测试的是已保存的配置，走现有的连通性接口；默认模型的名称由后端快照给出。
    const agentName = settings.value?.active_agent;
    if (!agentName) {
      pushToast({
        tone: "info",
        title: "还没有可测试的配置",
        description: "请先填写并保存模型服务。",
      });
      return;
    }
    testing.value = true;
    connectivity.value = null;
    try {
      const payload = await testModelConnectivity("agent", agentName);
      if (payload.status === "passed") {
        connectivity.value = {
          tone: "success",
          text: `连接正常 · ${payload.model} · ${payload.latency_ms}ms`,
        };
        return;
      }
      connectivity.value =
        payload.status === "not_configured"
          ? { tone: "warning", text: "尚未配置完整" }
          : { tone: "danger", text: `连接失败：${payload.message}` };
    } catch (error) {
      handleError(error, "执行模型连通性测试失败");
    } finally {
      testing.value = false;
    }
  }

  return {
    loading,
    saving,
    fetchingModels,
    testing,
    settings,
    form,
    presets,
    configured,
    roleOverrides,
    modelOptions,
    connectivity,
    dirty,
    load,
    selectPreset,
    onApiBaseInput,
    backendLabel,
    fetchModels,
    save,
    testConnection,
  };
}

function emptyToUndefined(value: string): string | undefined {
  const normalized = value.trim();
  return normalized ? normalized : undefined;
}

function handleError(error: unknown, title: string): void {
  pushToast({
    tone: "error",
    title,
    description: error instanceof Error ? error.message : "未知错误",
  });
}
