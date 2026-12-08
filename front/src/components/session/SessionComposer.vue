<script setup lang="ts">
import { ArrowUp, LoaderCircle, Square } from "lucide-vue-next";
import { computed } from "vue";

import type { SessionConstraints } from "../../types/sessions";

const props = withDefaults(
  defineProps<{
    modelValue: string;
    running: boolean;
    sending: boolean;
    cancellable?: boolean;
    cancelling?: boolean;
    statusText: string;
    variant?: "default" | "welcome";
    heading?: string;
    helperText?: string;
    placeholder?: string;
    rows?: number;
    constraints: SessionConstraints;
  }>(),
  {
    variant: "default",
    heading: "今天想研究什么？",
    helperText: "",
    placeholder: "输入研究主题或问题……",
    rows: 1,
    cancellable: false,
    cancelling: false,
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: string];
  "update:constraints": [value: SessionConstraints];
  submit: [];
  cancel: [];
}>();

const isWelcomeVariant = computed(() => props.variant === "welcome");
const isDisabled = computed(() => props.running || props.sending);
const sendDisabled = computed(
  () => props.cancelling || (!props.cancellable && (props.running || props.sending || !props.modelValue.trim())),
);

function onKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
    event.preventDefault();
    if (!sendDisabled.value) emit("submit");
  }
}

function activatePrimaryAction() {
  if (props.cancellable) emit("cancel");
  else emit("submit");
}
</script>

<template>
  <section
    class="session-composer-card"
    :data-variant="props.variant"
    :aria-busy="running || sending"
  >
    <template v-if="isWelcomeVariant">
      <header class="session-welcome-heading">
        <p class="session-welcome-eyebrow">AI research workspace</p>
        <h2>{{ props.heading }}</h2>
        <p v-if="props.helperText">{{ props.helperText }}</p>
      </header>

      <div class="session-welcome-prompt-card">
        <label class="sr-only" for="research-topic-input">研究主题</label>
        <textarea
          id="research-topic-input"
          class="session-composer-textarea"
          :value="props.modelValue"
          :rows="props.rows"
          :placeholder="props.placeholder"
          :disabled="isDisabled"
          autofocus
          @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
          @keydown="onKeydown"
        />
        <div class="session-composer-footer">
          <span>Enter 换行 · Ctrl / ⌘ + Enter 发送</span>
          <button
            class="session-composer-send"
            type="button"
            :disabled="sendDisabled"
            :aria-label="props.cancellable ? '停止当前任务' : '开始研究'"
            @click="activatePrimaryAction"
          >
            <LoaderCircle v-if="props.cancelling || (props.running && props.cancellable)" class="spinning" :size="19" />
            <Square v-else-if="props.cancellable" :size="15" />
            <ArrowUp v-else :size="18" />
          </button>
        </div>
      </div>
      <p class="session-welcome-note">研究过程与产物将自动保存在本地工作区</p>
    </template>

    <template v-else>
      <label class="sr-only" for="followup-input">补充要求</label>
      <textarea
        id="followup-input"
        class="session-composer-textarea"
        :value="props.modelValue"
        :rows="props.rows"
        :placeholder="props.placeholder"
        :disabled="isDisabled"
        @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
        @keydown="onKeydown"
      />
      <button
        class="session-composer-send"
        type="button"
        :disabled="sendDisabled"
        :aria-label="props.cancellable ? '停止当前任务' : '发送'"
        @click="activatePrimaryAction"
      >
        <LoaderCircle v-if="props.cancelling" class="spinning" :size="18" />
        <Square v-else-if="props.cancellable" :size="14" />
        <ArrowUp v-else :size="17" />
      </button>
    </template>
  </section>
</template>

<style scoped>
.session-composer-card {
  position: relative;
  z-index: 20;
  width: min(100%, 760px);
  justify-self: center;
  border: 1px solid var(--border);
  background: rgba(255, 255, 255, 0.95);
  box-shadow: 0 8px 30px rgba(33, 48, 39, 0.05);
}
.session-composer-card[data-variant="default"] {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: end;
  gap: 10px;
  padding: 10px;
  border-radius: 20px;
}
.session-composer-card[data-variant="welcome"] {
  display: grid;
  justify-items: center;
  width: min(100%, 760px);
  padding: 0;
  border: 0;
  background: transparent;
  box-shadow: none;
}
.session-welcome-heading {
  width: 100%;
  margin-bottom: 120px;
  text-align: center;
}
.session-welcome-eyebrow {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 18px;
  color: var(--accent);
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
  letter-spacing: 0.13em;
  text-transform: uppercase;
}
.session-welcome-eyebrow::before {
  width: 6px;
  height: 6px;
  content: "";
  border-radius: 50%;
  background: var(--accent);
}
.session-welcome-heading h2 {
  margin: 0;
  color: var(--text);
  font-size: clamp(var(--text-display-sm), 2.5vw, var(--text-display-lg));
  font-weight: var(--weight-bold);
  letter-spacing: -0.035em;
}
.session-welcome-heading > p:last-child {
  margin: 11px 0 0;
  color: var(--text-soft);
  font-size: var(--text-sm);
}
.session-welcome-prompt-card {
  width: 100%;
  padding: 15px 16px 12px;
  border: 1px solid var(--border-strong);
  border-radius: 22px;
  background: rgba(255, 255, 255, 0.96);
  box-shadow: 0 9px 30px rgba(33, 48, 39, 0.045);
}
.session-welcome-prompt-card:focus-within {
  border-color: #a5c9bc;
  box-shadow: 0 0 0 3px rgba(22, 124, 116, 0.06);
}
.session-composer-textarea {
  width: 100%;
  min-height: 35px;
  max-height: 160px;
  resize: none;
  padding: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--text);
  font-size: var(--text-sm);
  line-height: 1.7;
}
.session-composer-card[data-variant="default"] .session-composer-textarea {
  min-height: 30px;
  max-height: 90px;
}
.session-composer-textarea::placeholder {
  color: var(--text-faint);
}
.session-composer-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 8px;
}
.session-composer-footer > span {
  color: var(--text-faint);
  font-size: var(--text-xs);
}
.session-composer-send {
  width: 36px;
  height: 36px;
  display: inline-grid;
  place-items: center;
  flex: 0 0 auto;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  transition: background 150ms ease, transform 150ms ease;
}
.session-composer-send:hover:not(:disabled) {
  background: #0d685f;
  transform: translateY(-1px);
}
.session-composer-send:disabled {
  background: #dfe6e0;
  color: #95a099;
}
.session-welcome-note {
  margin: 11px 0 0;
  color: var(--text-faint);
  font-size: var(--text-xs);
  text-align: center;
}
@media (max-width: 720px) {
  .session-welcome-heading {
    margin-bottom: 92px;
  }
  .session-welcome-heading h2 {
    font-size: var(--text-xl);
  }
  .session-composer-footer > span {
    display: none;
  }
}
</style>
