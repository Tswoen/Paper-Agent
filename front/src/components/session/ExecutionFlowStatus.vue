<script setup lang="ts">
import { Check, CircleStop, Clock3, LoaderCircle, RotateCcw, TriangleAlert } from "lucide-vue-next";
import { computed } from "vue";

import type { ExecutionStageItem, ExecutionStageKey, ExecutionStageStatus } from "../../lib/execution-flow";

const props = defineProps<{
  stages: ExecutionStageItem[];
  activeStageKey: ExecutionStageKey | null;
  loading: boolean;
  resumeAvailable: boolean;
}>();

const emit = defineEmits<{
  resume: [];
}>();

const activePosition = computed(() => {
  const index = props.stages.findIndex((stage) => stage.key === props.activeStageKey);
  if (index >= 0) return index + 1;
  const completed = props.stages.filter((stage) => stage.status === "completed").length;
  return completed === 0 ? 1 : Math.min(props.stages.length, completed);
});

function statusIcon(status: ExecutionStageStatus) {
  if (status === "completed") return Check;
  if (status === "failed") return TriangleAlert;
  if (status === "cancelled") return CircleStop;
  if (status === "running") return LoaderCircle;
  return Clock3;
}

function statusLabel(status: ExecutionStageStatus) {
  if (status === "completed") return "已完成";
  if (status === "failed") return "失败";
  if (status === "cancelled") return "已停止";
  if (status === "running") return "运行中";
  return "等待";
}
</script>

<template>
  <section class="execution-flow-card" aria-labelledby="execution-flow-title">
    <header class="execution-flow-head">
      <div>
        <span class="eyebrow">Execution Flow</span>
        <h2 id="execution-flow-title">执行流程</h2>
        <p>按真实工作流顺序展示，详细动作可在轨迹中查看。</p>
      </div>
      <span class="execution-flow-position">阶段 {{ activePosition }} / {{ stages.length }}</span>
    </header>

    <div v-if="loading" class="session-empty execution-flow-empty">
      <LoaderCircle class="spinning" :size="18" />
      <span>正在载入执行状态…</span>
    </div>

    <ol v-else class="execution-stages">
      <li
        v-for="stage in stages"
        :key="stage.key"
        class="execution-stage"
        :data-status="stage.status"
      >
        <span class="execution-stage-marker" aria-hidden="true">
          <component
            :is="statusIcon(stage.status)"
            :size="14"
            :class="{ spinning: stage.status === 'running' }"
          />
        </span>
        <div class="execution-stage-copy">
          <div class="execution-stage-title-line">
            <strong>{{ stage.title }}</strong>
            <span class="execution-stage-state">{{ statusLabel(stage.status) }}</span>
          </div>
          <p>{{ stage.summary }}</p>
        </div>
        <time v-if="stage.elapsed" class="execution-stage-time">{{ stage.elapsed }}</time>
      </li>
    </ol>

    <button
      v-if="resumeAvailable"
      class="button execution-flow-resume"
      type="button"
      @click="emit('resume')"
    >
      <RotateCcw :size="15" />
      从失败位置继续
    </button>
  </section>
</template>

<style scoped>
.execution-flow-card {
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 24px 26px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: rgba(255, 255, 255, 0.86);
  box-shadow: var(--shadow-sm);
}
.execution-flow-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  margin-bottom: 20px;
}
.execution-flow-head h2,
.execution-flow-head p {
  margin: 0;
}
.execution-flow-head h2 {
  margin-top: 3px;
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
}
.execution-flow-head p {
  margin-top: 6px;
  color: var(--text-faint);
  font-size: var(--text-xs);
}
.execution-flow-position {
  flex: 0 0 auto;
  padding-top: 3px;
  color: var(--text-faint);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
}
.execution-flow-empty {
  min-height: 180px;
}
.execution-stages {
  display: grid;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}
.execution-stage {
  position: relative;
  display: grid;
  grid-template-columns: 28px minmax(0, 1fr) auto;
  gap: 13px;
  min-height: 66px;
  padding: 2px 0 16px;
}
.execution-stage:not(:last-child)::before {
  position: absolute;
  top: 28px;
  bottom: 0;
  left: 13px;
  width: 1px;
  content: "";
  background: var(--border);
}
.execution-stage-marker {
  position: relative;
  z-index: 1;
  width: 27px;
  height: 27px;
  display: grid;
  place-items: center;
  border: 1px solid var(--border-strong);
  border-radius: 50%;
  background: #fbfcfa;
  color: var(--text-faint);
}
.execution-stage[data-status="completed"] .execution-stage-marker {
  border-color: #bfd6c7;
  background: #edf5f0;
  color: var(--success);
}
.execution-stage[data-status="running"] .execution-stage-marker {
  border-color: #a7c9c0;
  background: var(--accent-soft);
  color: var(--accent);
  /* 中文说明：当前阶段加一圈外环，让视线在长列表里能直接落到正在执行的节点。 */
  box-shadow: 0 0 0 3px var(--accent-soft);
}
.execution-stage[data-status="failed"] .execution-stage-marker {
  border-color: #e2c2bd;
  background: #fbefed;
  color: var(--danger);
}
.execution-stage[data-status="cancelled"] .execution-stage-marker {
  border-color: #d8ddd8;
  background: #f3f5f2;
  color: var(--text-faint);
}
.execution-stage-copy {
  min-width: 0;
  padding-top: 2px;
}
.execution-stage-title-line {
  display: flex;
  align-items: center;
  gap: 9px;
}
.execution-stage-title-line strong {
  font-size: var(--text-xs);
  font-weight: var(--weight-bold);
}
.execution-stage-state {
  color: var(--text-faint);
  font-size: var(--text-xs);
}
.execution-stage[data-status="running"] .execution-stage-state {
  color: var(--accent);
}
.execution-stage[data-status="failed"] .execution-stage-state {
  color: var(--danger);
}
.execution-stage-copy p {
  margin: 5px 0 0;
  color: var(--text-soft);
  font-size: var(--text-xs);
  line-height: 1.65;
}
.execution-stage-time {
  padding-top: 5px;
  color: var(--text-faint);
  font-family: var(--font-mono);
  font-size: var(--text-xs);
}
.execution-flow-resume {
  align-self: flex-start;
  margin-top: 10px;
}
@media (max-width: 720px) {
  .execution-flow-card {
    padding: 20px 17px;
  }
  .execution-flow-head p {
    max-width: 230px;
  }
  .execution-stage {
    grid-template-columns: 28px minmax(0, 1fr);
  }
  .execution-stage-time {
    display: none;
  }
}
</style>
