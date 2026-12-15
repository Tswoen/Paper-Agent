<script setup lang="ts">
import {
  ArrowUpRight,
  CircleAlert,
  CircleCheck,
  Eye,
  EyeOff,
  LoaderCircle,
  PlugZap,
  RefreshCw,
  Save,
  SearchCheck,
  TriangleAlert,
} from "lucide-vue-next";
import { computed, onMounted, ref } from "vue";

import StatusPill from "../components/StatusPill.vue";
import { useModelSettings } from "../composables/useModelSettings";

// 中文说明：页面本身不持有任何业务状态，回填、拉取模型列表、保存、测试连接都在 composable 里；
// 这里只负责把表单画出来，以后重做 UI 时只需替换模板和下方的 scoped 样式。
const {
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
} = useModelSettings();

const showApiKey = ref(false);
const providerTypes = computed(() => settings.value?.provider_types ?? []);
const defaultApiBase = computed(
  () => providerTypes.value.find((item) => item.name === form.backend)?.default_api_base || "",
);

// 中文说明：测试连接测试的是“已保存”的配置。有未保存改动时按钮直接写“保存并测试”，
// 并允许点击（先保存再调用）；文案、悬停提示、禁用状态都从这一处推导，避免三处判断走样。
const testAction = computed(() => {
  if (testing.value) {
    return {
      label: "测试中...",
      title: "正在用已保存的配置发起真实调用，请稍候",
      disabled: true,
    };
  }
  if (dirty.value) {
    return {
      label: "保存并测试",
      title: "有未保存的修改：点击会先保存，再用新配置发起一次最小真实调用",
      disabled: saving.value,
    };
  }
  if (!configured.value) {
    return {
      label: "测试连接",
      title: "当前保存的配置不完整（缺少 Base URL 或 API Key），请补全并保存后再测试",
      disabled: true,
    };
  }
  return {
    label: "测试连接",
    title: "用已保存的配置发起一次最小真实调用",
    disabled: saving.value,
  };
});

onMounted(load);

function onPresetChange(event: Event) {
  selectPreset((event.target as HTMLSelectElement).value);
}
</script>

<template>
  <section class="page-shell settings-view">
    <header class="hero-card">
      <div class="hero-copy">
        <span class="eyebrow">Runtime Configuration</span>
        <h1>模型设置</h1>
        <p>填写一次模型服务信息，保存后下一次请求直接生效。</p>
      </div>
      <div class="hero-actions">
        <button class="button secondary" type="button" :disabled="loading" @click="load">
          <RefreshCw :size="16" :class="{ spinning: loading }" />
          重新加载
        </button>
        <a class="button ghost-link" href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer">
          API 文档
          <ArrowUpRight :size="16" />
        </a>
      </div>
    </header>

    <section v-if="loading && !settings" class="loading-card">
      <LoaderCircle class="spinning" :size="20" />
      <span>正在读取模型配置...</span>
    </section>

    <template v-else>
      <form class="service-card" @submit.prevent="save">
        <div class="card-head">
          <div class="card-title">
            <h2>模型服务</h2>
            <p>检索、阅读、分析、写作等所有节点共用的模型。</p>
          </div>
          <StatusPill
            :tone="configured ? 'success' : 'warning'"
            :label="configured ? '已配置' : '待配置'"
          />
        </div>

        <div class="form-row">
          <label class="row-label" for="settings-preset">服务商预设</label>
          <div class="row-control">
            <select
              id="settings-preset"
              class="field"
              :value="form.presetId"
              @change="onPresetChange"
            >
              <option v-for="preset in presets" :key="preset.id" :value="preset.id">
                {{ preset.label }}
              </option>
            </select>
            <p class="row-hint">选择后自动填充接口协议和 Base URL，不影响密钥和模型。</p>
          </div>
        </div>

        <div class="form-row">
          <label class="row-label" for="settings-backend">接口协议</label>
          <div class="row-control">
            <select id="settings-backend" v-model="form.backend" class="field">
              <option v-for="item in providerTypes" :key="item.name" :value="item.name">
                {{ backendLabel(item.name) }}
              </option>
            </select>
          </div>
        </div>

        <div class="form-row">
          <label class="row-label" for="settings-api-base">Base URL</label>
          <div class="row-control">
            <input
              id="settings-api-base"
              v-model="form.apiBase"
              class="field"
              type="text"
              spellcheck="false"
              :placeholder="defaultApiBase || 'https://api.example.com/v1'"
              @input="onApiBaseInput"
            />
          </div>
        </div>

        <div class="form-row">
          <label class="row-label" for="settings-api-key">API Key</label>
          <div class="row-control">
            <div class="inline-control">
              <input
                id="settings-api-key"
                v-model="form.apiKey"
                class="field"
                :type="showApiKey ? 'text' : 'password'"
                autocomplete="off"
                placeholder="输入可用于该服务的密钥"
              />
              <button class="button secondary" type="button" @click="showApiKey = !showApiKey">
                <component :is="showApiKey ? EyeOff : Eye" :size="16" />
                {{ showApiKey ? "隐藏" : "显示" }}
              </button>
            </div>
          </div>
        </div>

        <div class="form-row">
          <label class="row-label" for="settings-model">模型</label>
          <div class="row-control">
            <div class="inline-control">
              <!-- 中文说明：拉到模型列表后变成下拉框，直接从全部模型里选；之前是可自由填写的输入框。 -->
              <select v-if="hasModelList" id="settings-model" v-model="form.model" class="field">
                <option v-if="currentModelMissingFromList" :value="form.model">
                  {{ form.model }}（当前，不在列表中）
                </option>
                <option v-for="item in modelOptions" :key="item" :value="item">{{ item }}</option>
              </select>
              <input
                v-else
                id="settings-model"
                v-model="form.model"
                class="field"
                type="text"
                spellcheck="false"
                placeholder="填写模型名称，或点击右侧按钮拉取"
              />
              <button
                class="button secondary"
                type="button"
                :disabled="fetchingModels"
                @click="fetchModels"
              >
                <SearchCheck :size="16" :class="{ spinning: fetchingModels }" />
                {{ fetchingModels ? "拉取中..." : "拉取模型列表" }}
              </button>
            </div>
            <p v-if="catalogMessage" class="catalog-note" :data-tone="catalogMessage.tone">
              {{ catalogMessage.text }}
            </p>
            <p v-else-if="fetchingModels" class="row-hint">正在向服务商获取模型列表...</p>
            <p v-else class="row-hint">
              点击右侧按钮拉取该服务提供的全部模型；不支持列模型的服务可以直接填写。
            </p>
          </div>
        </div>

        <p v-if="roleOverrides.length" class="notice">
          <TriangleAlert :size="15" />
          <span>
            配置文件里另有 {{ roleOverrides.length }} 个独立配置的模型档位（{{ roleOverrides.join("、") }}），它们不跟随此处的模型。
          </span>
        </p>

        <div class="card-foot">
          <span
            v-if="connectivity && !dirty"
            class="connectivity"
            :data-tone="connectivity.tone"
          >
            <component :is="connectivity.tone === 'success' ? CircleCheck : CircleAlert" :size="15" />
            {{ connectivity.text }}
          </span>
          <span v-else-if="dirty" class="connectivity">有未保存的修改，点“保存并测试”一步完成</span>
          <span v-else-if="!configured" class="connectivity" data-tone="warning">
            配置不完整，请填写 Base URL / API Key 并保存
          </span>
          <span v-else class="connectivity">保存后下一次请求直接生效</span>
          <div class="foot-actions">
            <button
              class="button secondary"
              type="button"
              :disabled="testAction.disabled"
              :title="testAction.title"
              @click="testConnection"
            >
              <PlugZap :size="16" />
              {{ testAction.label }}
            </button>
            <button class="button primary" type="submit" :disabled="saving">
              <Save :size="16" />
              {{ saving ? "保存中..." : "保存" }}
            </button>
          </div>
        </div>
      </form>
    </template>

    <footer class="page-footer">
      <span>Minimal control surface for papers agents runtime.</span>
      <span>{{ new Date().getFullYear() }}</span>
    </footer>
  </section>
</template>

<style scoped>
/*
 * 中文说明：页面布局样式只写在这里，不再往全局 styles.css 追加。
 * 颜色、圆角、阴影一律使用 :root 里已有的变量，这样重做 UI 时调整变量即可，
 * 本页面会自动跟随；按钮、输入框、标签胶囊复用全局的基础样式。
 */
.settings-view {
  max-width: 1080px;
  margin: 0 auto;
}

.settings-view .hero-card {
  align-items: center;
}

.settings-view .hero-copy h1 {
  font-size: var(--text-xl);
  line-height: 1.25;
  letter-spacing: 0;
}

.loading-card {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 18px;
  padding: 22px 28px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-md);
  color: var(--text-soft);
}

.service-card {
  margin-top: 18px;
  padding: 24px 28px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface);
  box-shadow: var(--shadow-md);
  backdrop-filter: blur(12px);
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--border);
}

.card-title h2 {
  margin: 0;
  font-size: var(--text-md);
}

.card-title p {
  margin: 4px 0 0;
  font-size: var(--text-base);
  color: var(--text-soft);
}

.form-row {
  display: grid;
  grid-template-columns: 150px minmax(0, 1fr);
  align-items: start;
  gap: 16px;
  padding: 16px 0;
  border-bottom: 1px solid var(--border);
}

.row-label {
  padding-top: 14px;
  font-size: var(--text-base);
  color: var(--text-soft);
}

.row-control {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.row-hint {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-faint);
}

/* 模型列表的拉取结果常驻显示在这里，不依赖会自动消失的提示。 */
.catalog-note {
  margin: 0;
  font-size: var(--text-sm);
  color: var(--text-faint);
}

.catalog-note[data-tone="success"] {
  color: var(--success);
}

.catalog-note[data-tone="danger"] {
  color: var(--danger);
}

.inline-control {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
}

/* 让输入框旁边的按钮和输入框等高，避免一个圆一个矮。 */
.inline-control .button {
  align-self: stretch;
}

.notice {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 16px 0 0;
  padding: 10px 12px;
  border-radius: var(--radius-sm);
  background: var(--warning-soft);
  color: var(--warning);
  font-size: var(--text-base);
}

.card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding-top: 18px;
}

.connectivity {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: var(--text-base);
  color: var(--text-faint);
}

.connectivity[data-tone="success"] {
  color: var(--success);
}

.connectivity[data-tone="warning"] {
  color: var(--warning);
}

.connectivity[data-tone="danger"] {
  color: var(--danger);
}

.foot-actions {
  display: flex;
  flex-shrink: 0;
  gap: 10px;
}

@media (max-width: 720px) {
  .form-row {
    grid-template-columns: 1fr;
    gap: 8px;
  }

  .row-label {
    padding-top: 0;
  }

  .card-foot {
    flex-direction: column;
    align-items: stretch;
  }

  .foot-actions {
    justify-content: flex-end;
  }
}
</style>
