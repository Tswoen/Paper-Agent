<script setup lang="ts">
import { ChevronLeft, History, LoaderCircle, MessageSquareText, Plus, Settings, Trash2 } from "lucide-vue-next";
import { computed } from "vue";
import { RouterLink, useRoute } from "vue-router";

import type { SessionStatus, SessionSummary } from "../types/sessions";

const props = defineProps<{
  collapsed: boolean;
  sessions: SessionSummary[];
  selectedKey: string;
  loadingSessions: boolean;
  creatingSession: boolean;
}>();

const emit = defineEmits<{
  toggle: [];
  createSession: [];
  selectSession: [sessionKey: string];
  removeSession: [sessionKey: string];
}>();

const route = useRoute();

const groupedSessions = computed(() => {
  const groups = [
    { key: "today", label: "今天", sessions: [] as SessionSummary[] },
    { key: "week", label: "本周", sessions: [] as SessionSummary[] },
    { key: "earlier", label: "更早", sessions: [] as SessionSummary[] },
  ];

  for (const session of props.sessions) {
    const bucket = sessionBucket(session.updated_at);
    const group = groups.find((item) => item.key === bucket) ?? groups[2];
    group.sessions.push(session);
  }

  return groups.filter((group) => group.sessions.length > 0);
});

const compactSessions = computed(() => props.sessions.slice(0, 6));

function sessionBucket(value: string) {
  const updatedAt = new Date(value);
  if (Number.isNaN(updatedAt.getTime())) return "earlier";
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const updatedStart = new Date(updatedAt.getFullYear(), updatedAt.getMonth(), updatedAt.getDate()).getTime();
  const dayGap = Math.floor((todayStart - updatedStart) / 86_400_000);
  if (dayGap <= 0) return "today";
  if (dayGap < 7) return "week";
  return "earlier";
}

function formatUpdatedAt(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "刚刚";
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return new Intl.DateTimeFormat("zh-CN", { hour: "2-digit", minute: "2-digit" }).format(date);
  }
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric" }).format(date);
}

function statusLabel(status: SessionStatus) {
  if (status === "running") return "运行中";
  if (status === "cancel_requested") return "正在停止";
  if (status === "cancelled") return "已停止";
  if (status === "completed") return "已完成";
  if (status === "failed") return "失败";
  return "未开始";
}
</script>

<template>
  <aside class="sidebar" :data-collapsed="collapsed">
    <div class="sidebar-head">
      <RouterLink class="brand-lockup" to="/sessions" aria-label="Paper Agent 首页">
        <span class="brand-mark">PA</span>
        <span v-if="!collapsed" class="brand-copy"><strong>Paper Agent</strong></span>
      </RouterLink>
      <button
        class="icon-button sidebar-collapse-button"
        type="button"
        :aria-label="collapsed ? '展开导航' : '收起导航'"
        @click="emit('toggle')"
      >
        <ChevronLeft :size="15" :class="{ rotated: collapsed }" />
      </button>
    </div>

    <button
      class="sidebar-new-research"
      type="button"
      :disabled="creatingSession"
      :aria-label="creatingSession ? '正在创建研究' : '新建研究'"
      @click="emit('createSession')"
    >
      <LoaderCircle v-if="creatingSession" class="spinning" :size="15" />
      <Plus v-else :size="16" />
      <span v-if="!collapsed">新建研究</span>
    </button>

    <section class="sidebar-history" aria-label="历史会话">
      <div v-if="!collapsed" class="sidebar-history-head">
        <h2>最近研究</h2>
      </div>

      <div v-if="collapsed" class="sidebar-history-compact">
        <button
          v-for="session in compactSessions"
          :key="session.key"
          class="sidebar-session-mini"
          type="button"
          :class="{ active: session.key === selectedKey }"
          :data-status="session.status"
          :aria-label="`打开会话：${session.title}`"
          @click="emit('selectSession', session.key)"
        >
          <MessageSquareText :size="16" />
        </button>
      </div>

      <template v-else>
        <div v-if="loadingSessions" class="sidebar-history-state">
          <LoaderCircle class="spinning" :size="16" />
          <span>正在加载历史…</span>
        </div>

        <div v-else-if="!sessions.length" class="sidebar-history-state">
          <History :size="16" />
          <span>暂无历史，先开始一个研究主题。</span>
        </div>

        <div v-else class="sidebar-session-list">
          <div v-for="group in groupedSessions" :key="group.key" class="sidebar-session-group">
            <span class="sidebar-session-group-title">{{ group.label }}</span>
            <div
              v-for="session in group.sessions"
              :key="session.key"
              class="sidebar-session-item"
              role="button"
              tabindex="0"
              :class="{ active: session.key === selectedKey }"
              :data-status="session.status"
              @click="emit('selectSession', session.key)"
              @keydown.enter.prevent="emit('selectSession', session.key)"
              @keydown.space.prevent="emit('selectSession', session.key)"
            >
              <span class="sidebar-session-accent" aria-hidden="true"></span>
              <span class="sidebar-session-main">
                <span class="sidebar-session-title">{{ session.title || "未命名会话" }}</span>
                <span class="sidebar-session-meta">
                  <span class="sidebar-session-status-dot" aria-hidden="true"></span>
                  <span>{{ statusLabel(session.status) }}</span>
                  <span>·</span>
                  <span>{{ formatUpdatedAt(session.updated_at) }}</span>
                </span>
              </span>
              <button
                class="sidebar-session-delete"
                type="button"
                aria-label="删除会话"
                @click.stop="emit('removeSession', session.key)"
              >
                <Trash2 :size="13" />
              </button>
            </div>
          </div>
        </div>
      </template>
    </section>

    <div class="sidebar-bottom">
      <RouterLink
        class="sidebar-settings-link"
        :class="{ active: route.name === 'settings' }"
        to="/settings"
      >
        <Settings :size="16" />
        <span v-if="!collapsed">系统设置</span>
      </RouterLink>
      <div v-if="!collapsed" class="sidebar-local-status"><span aria-hidden="true"></span>本地工作区 · 已保存</div>
    </div>
  </aside>
</template>
