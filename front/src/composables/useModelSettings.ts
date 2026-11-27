import { computed, reactive, ref, watch } from "vue";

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

/** 模型列表的拉取结果，常驻显示在模型栏下方。 */
export interface CatalogMessage {
  tone: "success" | "danger";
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
  const catalogMessage = ref<CatalogMessage | null>(null);
  const connectivity = ref<ConnectivityState | null>(null);
  const form = reactive<ModelSettingsForm>({
    presetId: CUSTOM_PRESET_ID,
    backend: DEFAULT_BACKEND,
    apiBase: "",
    apiKey: "",
    model: "",
  });
  // 最近一次加载或保存后的表单快照，用来判断有没有未保存的修改。
  // 中文注释：必须是响应式的 ref。如果只是普通变量，保存后再把相同值写回表单时
  // 不会触发任何响应式依赖变化，dirty 计算属性会一直返回缓存的 true，
  // 表现为保存完仍显示“有未保存的修改”、按钮一直停在“保存并测试”。
  const savedSnapshot = ref("");
  // 当前模型列表是用哪一份连接信息拉到的；连接信息一变，旧列表就不再可信。
  let fetchedFor = "";

  const presets = computed<VendorPreset[]>(() => settings.value?.presets ?? []);
  const configured = computed(() => settings.value?.chat.configured ?? false);
  const roleOverrides = computed(
    () => settings.value?.chat.role_overrides ?? [],
  );
  const dirty = computed(() => snapshot() !== savedSnapshot.value);

  // 连接信息的签名：协议、地址、密钥任意一项变化，都会让已拉取的模型列表失效。
  const connectionSignature = computed(
    () =>
      JSON.stringify({
        backend: form.backend,
        apiBase: form.apiBase.trim(),
        apiKey: form.apiKey.trim(),
      }),
  );

  // 拉到模型列表后，模型栏从输入框变成下拉框，直接从全部模型里选。
  const hasModelList = computed(() => modelOptions.value.length > 0);
  // 正在使用的模型不在服务商返回的列表里时，下拉框要把它留在最上面，不能弄丢。
  const currentModelMissingFromList = computed(() => {
    const model = form.model.trim();
    return hasModelList.value && model !== "" && !modelOptions.value.includes(model);
  });

  watch(connectionSignature, (next) => {
    if (fetchedFor && fetchedFor !== next) {
      resetCatalog();
    }
  });

  function snapshot(): string {
    // 预设只是地址的另一种写法，不参与“有没有改动”的判断。
    return JSON.stringify({
      backend: form.backend,
      apiBase: form.apiBase.trim(),
      apiKey: form.apiKey.trim(),
      model: form.model.trim(),
    });
  }

  function resetCatalog(): void {
    modelOptions.value = [];
    catalogMessage.value = null;
    fetchedFor = "";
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
      savedSnapshot.value = snapshot();
      resetCatalog();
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
    // 中文注释：这里用的是表单里当前填写的值，不需要先保存。
    const signature = connectionSignature.value;
    fetchingModels.value = true;
    catalogMessage.value = null;
    try {
      const payload = await previewProviderModels({
        backend: form.backend,
        api_base: emptyToUndefined(form.apiBase),
        api_key: emptyToUndefined(form.apiKey),
        // 当前编辑的是哪个已保存的 Provider：值由后端回填给出，前端不写死任何名字。
        provider_name: settings.value?.chat.provider_name || undefined,
      });
      if (connectionSignature.value !== signature) {
        // 请求期间连接信息被改过，这份结果已经对不上表单，丢弃。
        return;
      }
      if (payload.status === "available" && payload.models.length > 0) {
        modelOptions.value = payload.models.map((item) => item.id);
        fetchedFor = signature;
        catalogMessage.value = {
          tone: "success",
          text: `已获取 ${payload.models.length} 个模型，请在下拉框中选择。`,
        };
        return;
      }
      resetCatalog();
      catalogMessage.value = { tone: "danger", text: describeCatalogFailure(payload) };
    } catch (error) {
      resetCatalog();
      catalogMessage.value = {
        tone: "danger",
        text: `拉取模型列表失败：${error instanceof Error ? error.message : "未知错误"}`,
      };
    } finally {
      fetchingModels.value = false;
    }
  }

  function describeCatalogFailure(payload: ProviderModelsPayload): string {
    const detail = payload.message || "服务没有返回模型列表";
    if (payload.status === "available") {
      return `${detail}，请直接填写模型名称。`;
    }
    if (payload.status === "unsupported") {
      return detail;
    }
    return `未能获取模型列表：${detail}`;
  }

  /** 把表单写回配置文件；返回是否保存成功，供“保存并测试”决定要不要继续。 */
  async function save(): Promise<boolean> {
    const model = form.model.trim();
    if (!model) {
      pushToast({
        tone: "error",
        title: "缺少模型名称",
        description: "请选择或填写要使用的模型。",
      });
      return false;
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
      savedSnapshot.value = snapshot();
      connectivity.value = null;
      pushToast({
        tone: "success",
        title: "配置已保存",
        description: `${model} 已写回配置文件，下一次请求直接生效。`,
      });
      return true;
    } catch (error) {
      handleError(error, "保存模型配置失败");
      return false;
    } finally {
      saving.value = false;
    }
  }

  async function testConnection(): Promise<void> {
    // 中文注释：正在测试或正在保存时忽略重复点击，避免连点触发两次保存/两次探针。
    if (testing.value || saving.value) {
      return;
    }
    // 中文注释：测试永远针对“已保存”的配置。表单还有未保存改动时先落盘，
    // 否则测的还是旧模型，用户会以为测试没生效。
    if (dirty.value && !(await save())) {
      return;
    }
    // 中文注释：走现有的连通性接口；默认模型的名称由后端快照给出。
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
    hasModelList,
    currentModelMissingFromList,
    catalogMessage,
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
