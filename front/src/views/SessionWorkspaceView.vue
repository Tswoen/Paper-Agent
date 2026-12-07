<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import {
  CheckCircle2,
  CircleDot,
  FileDown,
  Gauge,
  History,
  LoaderCircle,
  PackageOpen,
  Square,
  Timer,
  Upload,
} from "lucide-vue-next";

import { ApiRequestError, cancelSessionRun, createSession, fetchSessionThread, startSessionRun, subscribeSessionRun } from "../api/sessions";
import SessionComposer from "../components/session/SessionComposer.vue";
import ExecutionFlowStatus from "../components/session/ExecutionFlowStatus.vue";
import MarkdownDocument from "../components/MarkdownDocument.vue";
import TraceDrawer from "../components/session/TraceDrawer.vue";
import StatusPill from "../components/StatusPill.vue";
import { buildExecutionFlow } from "../lib/execution-flow";
import { createReadableId } from "../lib/random-id";
import { SessionStreamAggregator } from "../lib/session-stream-aggregator";
import { pushToast } from "../stores/notifications";
import type {
  SessionRuntimeEvent,
  SessionConstraints,
  SessionSummary,
  SessionThread,
  SessionTimelineSnapshot,
} from "../types/sessions";

const props = defineProps<{
  sessions: SessionSummary[];
  selectedKey: string;
  creatingSession: boolean;
}>();

const emit = defineEmits<{
  "update:selectedKey": [sessionKey: string];
  refreshSessions: [];
}>();

const selectedSessionKey = ref("");
const selectedTitle = ref("新的研究主题");
const selectedRunStartedAt = ref<string | null>(null);
const draft = ref("");
const constraints = ref<SessionConstraints>({});
const threadLoading = ref(false);
const sending = ref(false);
const cancelling = ref(false);
const activeRunId = ref<string | null>(null);
const streamSource = ref<EventSource | null>(null);
const manualClose = ref(false);
const timelineSnapshot = ref<SessionTimelineSnapshot | null>(null);
const traceDrawerOpen = ref(false);
function flattenRuntimeEvents(
  events: SessionTimelineSnapshot["runtimeEvents"],
): SessionTimelineSnapshot["runtimeEvents"] {
  return events.flatMap((event) => [event, ...flattenRuntimeEvents(event.children)]);
}

const executionFlow = computed(() => buildExecutionFlow(timelineSnapshot.value));
const resumeAvailable = computed(() => {
  if (!["failed", "cancelled", "interrupted"].includes(currentStatus.value)) return false;
  const roots = (timelineSnapshot.value?.runtimeEvents ?? []).filter(
    (event) => !executionFlow.value.threadId || event.threadId === executionFlow.value.threadId,
  );
  return flattenRuntimeEvents(roots).some((event) => event.resumeAvailable);
});
const latestUserPrompt = computed(() => {
  const messages = timelineSnapshot.value?.messages ?? [];
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (message.role === "user" && message.content.trim()) return message.content.trim();
  }
  return "";
});

const currentStageLabel = computed(() => {
  const active = executionFlow.value.stages.find((stage) => stage.key === executionFlow.value.activeStageKey);
  if (active) return active.title;
  if (currentStatus.value === "completed") return "全部完成";
  return "等待开始";
});

const aggregator = new SessionStreamAggregator();

const selectedSummary = computed(() => props.sessions.find((session) => session.key === selectedSessionKey.value));
const currentStatus = computed(() => timelineSnapshot.value?.status ?? selectedSummary.value?.status ?? "created");
const isRunning = computed(() => timelineSnapshot.value?.isStreaming ?? false);
const isBlankWorkspace = computed(() => !selectedSessionKey.value && !timelineSnapshot.value);

const shouldShowTimeline = computed(() => {
  return Boolean(
    sending.value ||
      isRunning.value ||
      selectedRunStartedAt.value ||
      selectedSummary.value?.run_started_at ||
      hasTimelineContent(timelineSnapshot.value),
  );
});

/**
 * 中文注释：欢迎页只在“还没有开始执行”的时候展示。
 * 这里不能只看有没有 selectedSessionKey，因为点击左侧新建会话后，后端已经有了会话编号，
 * 但用户还没有输入研究主题，所以页面仍然应该显示中间的大输入框。
 */
const shouldShowWelcomeComposer = computed(() => !threadLoading.value && !shouldShowTimeline.value);

const statusText = computed(() => {
  if (cancelling.value || currentStatus.value === "cancel_requested") {
    return "正在停止";
  }
  if (sending.value) {
    return "正在连接";
  }
  if (isRunning.value) {
    return "运行中";
  }
  if (isBlankWorkspace.value) {
    return "准备输入";
  }
  return "准备就绪";
});

const compactUpdatedAt = computed(() => {
  const value = selectedSummary.value?.updated_at;
  if (!value) {
    return "等待开始";
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
});

/**
 * 右侧统计栏直接从当前时间线计算数据，避免再增加一套后端统计接口。
 * 事件数量、完成数量和 token 总数都能从已经加载的会话快照中得到。
 */
const timelineStats = computed(() => {
  const scopedRoots = (timelineSnapshot.value?.runtimeEvents ?? []).filter(
    (event) => !executionFlow.value.threadId || event.threadId === executionFlow.value.threadId,
  );
  const events = flattenRuntimeEvents(scopedRoots);
  // 每个节点可能既有自身调用用量，也有子节点用量；两者相加才是真实总量。
  const inputTokens = events.reduce((total, event) => total + (event.ownInputTokens ?? 0), 0);
  const outputTokens = events.reduce((total, event) => total + (event.ownOutputTokens ?? 0), 0);
  const rootTimes = scopedRoots
    .map((event) => event.createdAt)
    .filter((value): value is string => Boolean(value))
    .sort();
  const startedAt = selectedRunStartedAt.value ?? selectedSummary.value?.run_started_at ?? rootTimes[0];
  const endAt = currentStatus.value === "running" ? undefined : selectedSummary.value?.updated_at;

  return {
    total: executionFlow.value.stages.length,
    completed: executionFlow.value.completedCount,
    inputTokens,
    outputTokens,
    duration: formatDuration(startedAt, endAt),
    candidateCount: executionFlow.value.candidateCount,
    directionCount: executionFlow.value.directionCount,
  };
});

const taskStatusLabel = computed(() => {
  if (currentStatus.value === "completed") return "已完成";
  if (currentStatus.value === "running") return "执行中";
  if (currentStatus.value === "cancel_requested") return "正在停止";
  if (currentStatus.value === "cancelled") return "已停止";
  if (currentStatus.value === "failed") return "执行失败";
  return "等待开始";
});

/**
 * 右侧只展示工作流最后生成的论文，检索结果和阅读笔记等中间文件不放在这里。
 * 后端用 final_review 标记最终论文，这样会话里保存再多其他产物，页面也不会把它们混在一起。
 */
const ARTIFACT_PRIORITY = [
  "final_review",
  "writing",
  "writing_outline",
  "paper_analysis_report",
  "paper_read_manifest",
  "paper_search_manifest",
];

const visibleArtifacts = computed(() => {
  const artifacts = [...(timelineSnapshot.value?.artifacts ?? [])];
  const preferred = artifacts.filter((artifact) => ARTIFACT_PRIORITY.includes(artifact.artifact_type));
  return preferred
    .sort((left, right) => {
      const priority = ARTIFACT_PRIORITY.indexOf(left.artifact_type) - ARTIFACT_PRIORITY.indexOf(right.artifact_type);
      if (priority !== 0) return priority;
      return new Date(right.created_at).getTime() - new Date(left.created_at).getTime();
    })
    .slice(0, 3);
});

function formatDuration(start: string | null | undefined, end: string | null | undefined) {
  if (!start) return "--";
  const startTime = new Date(start).getTime();
  const endTime = end ? new Date(end).getTime() : Date.now();
  if (!Number.isFinite(startTime) || !Number.isFinite(endTime) || endTime < startTime) return "--";
  const seconds = Math.max(1, Math.round((endTime - startTime) / 1000));
  const minutes = Math.floor(seconds / 60);
  const remainingSeconds = seconds % 60;
  return minutes > 0 ? `${minutes}分${remainingSeconds}秒` : `${remainingSeconds}秒`;
}

function formatNumber(value: number) {
  return value.toLocaleString("zh-CN");
}

function formatArtifactSize(size: number) {
  if (!size) return "文件大小未知";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / 1024 / 1024).toFixed(1)} MB`;
}

function artifactUrlFor(artifactId: string) {
  if (!selectedSessionKey.value || !artifactId) return "#";
  return `/api/sessions/${encodeURIComponent(selectedSessionKey.value)}/artifacts/${encodeURIComponent(artifactId)}`;
}

const finalResultMarkdown = computed(() => {
  const messages = timelineSnapshot.value?.messages ?? [];
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const message = messages[i];
    if (message.role === "assistant" && message.content.trim()) {
      return message.content;
    }
  }
  return "";
});

watch(
  () => props.selectedKey,
  async (sessionKey) => {
    if (!sessionKey) {
      resetToBlankWorkspace();
      return;
    }
    await selectSession(sessionKey);
  },
  { immediate: true },
);

onBeforeUnmount(() => {
  closeStream(true);
});

/** 加载指定会话的线程快照并重建前端时间线。 */
async function selectSession(sessionKey: string) {
  if (!sessionKey || sessionKey === selectedSessionKey.value) {
    return;
  }

  closeStream(true);
  activeRunId.value = null;
  cancelling.value = false;
  traceDrawerOpen.value = false;
  selectedSessionKey.value = sessionKey;
  constraints.value = {};
  threadLoading.value = true;
  try {
    const thread = await fetchSessionThread(sessionKey);
    // 中文注释：用户连续点击多个历史会话时，旧请求可能比新请求更晚返回；这时直接丢掉旧结果，避免页面跳回上一条。
    if (selectedSessionKey.value !== sessionKey) {
      return;
    }
    hydrateThread(thread);
  } catch (error) {
    // 中文注释：404 通常表示左侧历史里这条会话已经被后端删掉或清理了，继续停在这里只会反复报错。
    if (error instanceof ApiRequestError && error.status === 404 && selectedSessionKey.value === sessionKey) {
      resetToBlankWorkspace();
      emit("update:selectedKey", "");
      emit("refreshSessions");
      handleError(error, "会话不存在，已回到空白工作台");
      return;
    }
    handleError(error, "加载会话线程失败");
  } finally {
    // 中文注释：只关闭当前这次选择对应的加载状态，避免旧请求影响用户后来点开的新会话。
    if (selectedSessionKey.value === sessionKey) {
      threadLoading.value = false;
    }
  }
}

/**
 * 中文注释：新窗口或新会话还没有真正执行时，中间只保留输入区。
 * 这样用户第一眼看到的是“要研究什么”，不会被空时间线卡片打断思路。
 */
function resetToBlankWorkspace() {
  closeStream(true);
  traceDrawerOpen.value = false;
  selectedSessionKey.value = "";
  selectedTitle.value = "新的研究主题";
  constraints.value = {};
  selectedRunStartedAt.value = null;
  timelineSnapshot.value = null;
  sending.value = false;
  cancelling.value = false;
  activeRunId.value = null;
  threadLoading.value = false;
}

/** 提交当前主题，必要时自动创建会话，并接入对应的 SSE 流。 */
async function submitTopic() {
  const content = draft.value.trim();
  if (!content || sending.value || isRunning.value) {
    return;
  }

  sending.value = true;
  const submittedContent = content;
  draft.value = "";

  try {
    const sessionKey = await ensureActiveSession();
    const turnId = createReadableId();
    aggregator.addOptimisticUserMessage(submittedContent, turnId);
    syncSnapshot();
    const accepted = await startSessionRun(sessionKey, {
      content: submittedContent,
      turn_id: turnId,
      constraints: { ...constraints.value },
    });
    emit("refreshSessions");
    activeRunId.value = accepted.run_id;
    openStream(sessionKey, accepted.stream_url);
  } catch (error) {
    draft.value = submittedContent;
    await reloadCurrentThread();
    handleError(error, "启动工作流失败");
    sending.value = false;
  }
}

/** 中文注释：继续执行时，前端只告诉后端“恢复当前会话”，具体恢复位置由后端从历史里查。 */
async function resumeLatestCheckpoint() {
  if (!selectedSessionKey.value || sending.value || isRunning.value) {
    return;
  }

  sending.value = true;
  const content = "继续上次失败的位置";
  try {
    const turnId = createReadableId();
    aggregator.addOptimisticUserMessage(content, turnId);
    syncSnapshot();
    const accepted = await startSessionRun(selectedSessionKey.value, {
      content,
      turn_id: turnId,
      resume_from_last_checkpoint: true,
    });
    emit("refreshSessions");
    activeRunId.value = accepted.run_id;
    openStream(selectedSessionKey.value, accepted.stream_url);
  } catch (error) {
    await reloadCurrentThread();
    handleError(error, "继续执行失败");
    sending.value = false;
  }
}

/** 为实时流建立 EventSource 订阅，并把后端发来的每条消息交给前端聚合器整理。 */
function openStream(sessionKey: string, streamUrl: string) {
  closeStream(true);
  manualClose.value = false;
  streamSource.value = subscribeSessionRun(streamUrl, {
    onOpen: () => {
      sending.value = false;
    },
    onEvent: async (event) => {
      aggregator.apply(event);
      syncSnapshot();
      if (event.run_started_at) {
        selectedRunStartedAt.value = event.run_started_at;
      }
      if (event.event === "turn_end") {
        await handleRunFinished(sessionKey, event);
      }
    },
    onError: async () => {
      if (manualClose.value) {
        return;
      }
      closeStream(true);
      sending.value = false;
      pushToast({
        tone: "error",
        title: "流式连接已中断",
        description: "正在尝试使用最新线程快照恢复页面状态。",
      });
      await reloadCurrentThread();
      emit("refreshSessions");
    },
  });
}

/** 向后端发送真正的停止请求；这里只关闭 SSE 会让后台任务继续运行。 */
async function cancelActiveRun() {
  const runId = activeRunId.value;
  if (!selectedSessionKey.value || !runId || cancelling.value) {
    return;
  }

  cancelling.value = true;
  try {
    await cancelSessionRun(selectedSessionKey.value, runId);
  } catch (error) {
    cancelling.value = false;
    handleError(error, "停止工作流失败");
  }
}

/** 当 run 结束时刷新线程和列表，确保左侧历史与中间时间线都展示落库后的结果。 */
async function handleRunFinished(sessionKey: string, event: SessionRuntimeEvent) {
  closeStream(true);
  sending.value = false;
  cancelling.value = false;
  activeRunId.value = null;
  await reloadCurrentThread();
  emit("refreshSessions");
  if (event.status === "failed") {
    pushToast({
      tone: "error",
      title: "工作流执行失败",
      description: event.message ?? event.content ?? "请查看时间线中的错误信息。",
    });
    return;
  }
  if (event.status === "cancelled") {
    pushToast({
      tone: "info",
      title: "工作流已停止",
      description: "已保留停止前已经完成的结果。",
    });
    return;
  }
  pushToast({
    tone: "success",
    title: "工作流已完成",
    description: "最新检索结果和产物清单已同步到当前会话。",
  });
  if (selectedSessionKey.value !== sessionKey) {
    emit("update:selectedKey", sessionKey);
  }
}

/** 若当前还没有活动会话，则自动创建一个空会话再继续提交流程。 */
async function ensureActiveSession() {
  if (selectedSessionKey.value) {
    return selectedSessionKey.value;
  }
  const payload = await createSession();
  hydrateThread(emptyThreadFromSummary(payload.session));
  selectedSessionKey.value = payload.session.key;
  emit("update:selectedKey", payload.session.key);
  emit("refreshSessions");
  return payload.session.key;
}

/** 关闭当前 EventSource，避免切换会话后仍然消费旧流。 */
function closeStream(markAsManual: boolean) {
  manualClose.value = markAsManual;
  if (streamSource.value) {
    streamSource.value.close();
    streamSource.value = null;
  }
}

/** 使用线程快照重建视图状态，并同步标题和时间线。 */
function hydrateThread(thread: SessionThread) {
  selectedTitle.value = thread.title || "会话时间线";
  selectedRunStartedAt.value = thread.run_started_at;
  aggregator.hydrate(thread);
  syncSnapshot();
}

/** 把聚合器当前快照写回响应式状态，驱动页面刷新。 */
function syncSnapshot() {
  timelineSnapshot.value = aggregator.snapshot();
  selectedRunStartedAt.value = timelineSnapshot.value.runStartedAt;
}

/** 重新拉取当前会话线程，用于 run 完成或断流后的状态修复。 */
async function reloadCurrentThread() {
  if (!selectedSessionKey.value) {
    return;
  }
  const thread = await fetchSessionThread(selectedSessionKey.value);
  hydrateThread(thread);
}

/** 根据会话摘要构造一个空线程，便于新建会话后立即切换 UI。 */
function emptyThreadFromSummary(summary: SessionSummary): SessionThread {
  return {
    key: summary.key,
    title: summary.title,
    status: summary.status,
    messages: [],
    events: [],
    artifacts: [],
    has_pending_tool_calls: false,
    run_started_at: summary.run_started_at,
  };
}

/**
 * 中文注释：中间时间线现在只展示“执行过程”。
 * 消息内容和产物文件虽然还会保存在会话里，但页面不再展示它们，所以这里只看真正会显示出来的执行事件。
 */
function hasTimelineContent(snapshot: SessionTimelineSnapshot | null) {
  return Boolean(snapshot?.runtimeEvents.length);
}

function statusTone(status: string) {
  if (status === "completed") {
    return "success";
  }
  if (status === "running") {
    return "warning";
  }
  if (status === "failed") {
    return "danger";
  }
  return "neutral";
}

function statusLabel(status: string) {
  if (status === "running") {
    return "运行中";
  }
  if (status === "completed") {
    return "已完成";
  }
  if (status === "failed") {
    return "失败";
  }
  return "准备中";
}

/** 统一把异常转换为 toast，减少页面分散的错误处理分支。 */
function handleError(error: unknown, title: string) {
  const description = error instanceof Error ? error.message : "未知错误";
  pushToast({
    tone: "error",
    title,
    description,
  });
}
</script>

<template>
  <section
    class="page-shell session-workspace-shell"
    :data-timeline-visible="shouldShowTimeline"
    :data-welcome-visible="shouldShowWelcomeComposer"
  >
    <header v-if="!shouldShowWelcomeComposer" class="session-topbar">
      <div class="session-topbar-copy">
        <span class="eyebrow">Research Session</span>
        <h1>{{ selectedTitle }}</h1>
        <p>{{ isRunning ? statusText : taskStatusLabel }} · {{ compactUpdatedAt }}</p>
      </div>
      <div class="session-topbar-actions">
        <button class="button compact session-trace-button" type="button" @click="traceDrawerOpen = true">
          <History :size="14" />
          轨迹
        </button>
        <StatusPill :tone="statusTone(currentStatus)" :label="taskStatusLabel" />
        <button
          v-if="activeRunId"
          class="icon-button session-stop-button"
          type="button"
          :disabled="cancelling"
          :aria-label="cancelling ? '正在停止' : '停止当前任务'"
          :title="cancelling ? '正在停止' : '停止当前任务'"
          @click="cancelActiveRun"
        >
          <LoaderCircle v-if="cancelling" class="spinning" :size="15" />
          <Square v-else :size="14" />
        </button>
      </div>
    </header>

    <section class="session-workbench">
      <div class="session-main-column">
        <div class="session-content-area">
          <SessionComposer
            v-if="shouldShowWelcomeComposer"
            v-model="draft"
            variant="welcome"
            heading="今天想研究什么？"
            helper-text="提出一个研究问题，剩下的交给 Paper Agent。"
            placeholder="输入研究主题或问题……"
            :rows="2"
            :running="isRunning"
            :sending="sending || props.creatingSession"
            :cancellable="Boolean(activeRunId)"
            :cancelling="cancelling"
            :status-text="statusText"
            v-model:constraints="constraints"
            @submit="submitTopic"
            @cancel="cancelActiveRun"
          />

          <template v-else-if="shouldShowTimeline">
            <div v-if="latestUserPrompt" class="session-user-prompt">{{ latestUserPrompt }}</div>
            <ExecutionFlowStatus
              :stages="executionFlow.stages"
              :active-stage-key="executionFlow.activeStageKey"
              :loading="threadLoading"
              :resume-available="resumeAvailable"
              @resume="resumeLatestCheckpoint"
            />
          </template>

          <section v-if="finalResultMarkdown" class="session-final-result">
            <div class="session-final-result-head">
              <div><span class="eyebrow">Research Result</span><h3>最终综述</h3></div>
            </div>
            <MarkdownDocument class="session-final-result-body" :content="finalResultMarkdown" />
          </section>

          <div v-else-if="threadLoading" class="session-empty session-workbench-loading">
            <LoaderCircle class="spinning" :size="18" />
            <span>正在准备会话工作台…</span>
          </div>
        </div>

        <SessionComposer
          v-if="!shouldShowWelcomeComposer"
          v-model="draft"
          placeholder="补充要求，或等待当前任务完成……"
          :running="isRunning"
          :sending="sending || props.creatingSession"
          :cancellable="Boolean(activeRunId)"
          :cancelling="cancelling"
          :status-text="statusText"
          v-model:constraints="constraints"
          @submit="submitTopic"
          @cancel="cancelActiveRun"
        />
      </div>

      <aside v-if="shouldShowTimeline" class="session-insights" aria-label="任务概览">
        <section class="insight-card insight-status-card">
          <div class="insight-card-heading"><h2>当前任务</h2><Gauge :size="15" /></div>
          <div class="insight-status-value">
            <span class="insight-status-icon" :data-status="currentStatus">
              <LoaderCircle v-if="isRunning" class="spinning" :size="22" />
              <CheckCircle2 v-else-if="currentStatus === 'completed'" :size="22" />
              <CircleDot v-else :size="22" />
            </span>
            <div><strong>{{ currentStageLabel }}</strong><span>{{ taskStatusLabel }}</span></div>
          </div>
        </section>

        <section class="insight-card">
          <div class="insight-card-heading"><h2>本次运行</h2><Timer :size="15" /></div>
          <div class="insight-metric-grid">
            <div><strong>{{ timelineStats.duration }}</strong><span>已运行</span></div>
            <div><strong>{{ timelineStats.completed }} / {{ timelineStats.total }}</strong><span>完成阶段</span></div>
            <div><strong>{{ timelineStats.candidateCount ?? '—' }}</strong><span>候选论文</span></div>
            <div><strong>{{ timelineStats.directionCount ?? '—' }}</strong><span>研究方向</span></div>
          </div>
        </section>

        <section class="insight-card">
          <div class="insight-card-heading"><h2>Token 使用量</h2><Upload :size="15" /></div>
          <div class="insight-token-total">{{ formatNumber(timelineStats.inputTokens + timelineStats.outputTokens) }}</div>
          <div class="insight-token-breakdown">
            <div><span>输入</span><strong>{{ formatNumber(timelineStats.inputTokens) }}</strong></div>
            <div><span>输出</span><strong>{{ formatNumber(timelineStats.outputTokens) }}</strong></div>
          </div>
        </section>

        <section class="insight-card insight-output-card">
          <div class="insight-card-heading"><h2>阶段产物</h2><PackageOpen :size="15" /></div>
          <template v-if="visibleArtifacts.length">
            <a
              v-for="artifact in visibleArtifacts"
              :key="artifact.id"
              :href="artifactUrlFor(artifact.id)"
              target="_blank"
              rel="noreferrer"
              class="insight-artifact"
            >
              <span class="insight-artifact-icon"><FileDown :size="15" /></span>
              <span><strong>{{ artifact.name }}</strong><small>{{ formatArtifactSize(artifact.size) }} · 点击打开</small></span>
            </a>
          </template>
          <div v-else class="insight-no-output"><PackageOpen :size="17" /><span>运行过程中产生的文件会显示在这里</span></div>
        </section>
      </aside>
    </section>

    <TraceDrawer
      v-if="traceDrawerOpen && selectedSessionKey"
      :key="selectedSessionKey"
      :session-key="selectedSessionKey"
      @close="traceDrawerOpen = false"
    />
  </section>
</template>
