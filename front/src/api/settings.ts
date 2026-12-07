import type {
  ChatSettingsPayload,
  ModelConnectivityPayload,
  ProviderModelsPayload,
  ProviderModelsPreviewPayload,
  SettingsPayload,
} from "../types/settings";

type JsonObject = Record<string, unknown>;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  const data = (await response.json().catch(() => ({}))) as {
    error?: { message?: string };
  } & T;

  if (!response.ok) {
    throw new Error(data.error?.message || "请求失败");
  }

  return data as T;
}

export function getSettings(): Promise<SettingsPayload> {
  return request<SettingsPayload>("/api/settings");
}

/** 一次性保存“模型服务”表单，后端只改表单拥有的字段。 */
export function saveChatSettings(
  chat: ChatSettingsPayload,
): Promise<SettingsPayload> {
  return request<SettingsPayload>("/api/settings", {
    method: "PUT",
    body: JSON.stringify({ chat }),
  });
}

/** 用尚未保存的连接信息拉取模型列表，不会写配置文件。 */
export function previewProviderModels(
  payload: ProviderModelsPreviewPayload,
): Promise<ProviderModelsPayload> {
  return request<ProviderModelsPayload>(
    "/api/settings/provider-models/preview",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
  );
}

export function saveProvider(
  name: string,
  payload: JsonObject,
): Promise<SettingsPayload> {
  return request<SettingsPayload>(`/api/settings/providers/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteProvider(name: string): Promise<SettingsPayload> {
  return request<SettingsPayload>(`/api/settings/providers/${encodeURIComponent(name)}`, {
    method: "DELETE",
  });
}

export function saveAgent(
  name: string,
  payload: JsonObject,
): Promise<SettingsPayload> {
  return request<SettingsPayload>(`/api/settings/agents/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteAgent(name: string): Promise<SettingsPayload> {
  return request<SettingsPayload>(`/api/settings/agents/${encodeURIComponent(name)}`, {
    method: "DELETE",
  });
}

export function saveEmbeddingProfile(
  name: string,
  payload: JsonObject,
): Promise<SettingsPayload> {
  return request<SettingsPayload>(
    `/api/settings/embedding-profiles/${encodeURIComponent(name)}`,
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
  );
}

export function getProviderModels(
  provider: string,
): Promise<ProviderModelsPayload> {
  return request<ProviderModelsPayload>(
    `/api/settings/provider-models?provider=${encodeURIComponent(provider)}`,
  );
}

export function testModelConnectivity(
  targetType: "agent" | "embedding_profile",
  name: string,
): Promise<ModelConnectivityPayload> {
  return request<ModelConnectivityPayload>("/api/settings/model-connectivity", {
    method: "POST",
    body: JSON.stringify({
      target_type: targetType,
      name,
    }),
  });
}
