import type {
  SessionTimelineSnapshot,
  UIRuntimeTimelineEvent,
} from "../types/sessions";

export type ExecutionStageKey =
  | "search"
  | "read"
  | "analyse"
  | "write_outline"
  | "write"
  | "compose_reply";

export type ExecutionStageStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export interface ExecutionStageDefinition {
  key: ExecutionStageKey;
  title: string;
  pendingText: string;
}

export interface ExecutionStageItem extends ExecutionStageDefinition {
  status: ExecutionStageStatus;
  summary: string;
  elapsed: string;
  eventId: string | null;
}

export interface ExecutionFlowView {
  stages: ExecutionStageItem[];
  activeStageKey: ExecutionStageKey | null;
  completedCount: number;
  candidateCount: number | null;
  directionCount: number | null;
  threadId: string | null;
}

export const EXECUTION_STAGES: readonly ExecutionStageDefinition[] = [
  { key: "search", title: "论文检索", pendingText: "等待开始检索。" },
  { key: "read", title: "论文阅读", pendingText: "等待论文检索完成。" },
  { key: "analyse", title: "论文分析", pendingText: "等待论文阅读完成。" },
  { key: "write_outline", title: "写作大纲", pendingText: "等待论文分析完成。" },
  { key: "write", title: "正文写作", pendingText: "等待写作大纲生成。" },
  { key: "compose_reply", title: "回复整理", pendingText: "等待正文写作完成。" },
];

const TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled", "skipped", "discarded"]);

function eventTime(event: UIRuntimeTimelineEvent): number {
  const value = event.completedAt ?? event.updatedAt ?? event.createdAt;
  const parsed = value ? new Date(value).getTime() : 0;
  return Number.isFinite(parsed) ? parsed : 0;
}

function latestEvent(events: UIRuntimeTimelineEvent[]): UIRuntimeTimelineEvent | null {
  return events.reduce<UIRuntimeTimelineEvent | null>((latest, event) => {
    if (!latest) return event;
    return eventTime(event) >= eventTime(latest) ? event : latest;
  }, null);
}

function activeThreadId(snapshot: SessionTimelineSnapshot | null): string | null {
  if (!snapshot) return null;
  const roots = snapshot.runtimeEvents.filter((event) => !event.parentId);
  return latestEvent(roots.filter((event) => Boolean(event.threadId)))?.threadId ?? null;
}

function normalizeStatus(status: string): ExecutionStageStatus {
  if (status === "completed" || status === "skipped") return "completed";
  if (status === "failed") return "failed";
  if (status === "cancelled" || status === "cancel_requested") return "cancelled";
  if (status === "running" || status === "pending") return "running";
  return "pending";
}

function numericMetadata(event: UIRuntimeTimelineEvent, key: string): number | null {
  const value = event.metadata[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function countChildren(
  event: UIRuntimeTimelineEvent,
  predicate: (child: UIRuntimeTimelineEvent) => boolean,
): { done: number; total: number } {
  const children = event.children.filter(predicate);
  const declaredTotal = children.reduce((max, child) => Math.max(max, child.total ?? 0), 0);
  return {
    done: children.filter((child) => TERMINAL_STATUSES.has(child.status)).length,
    total: Math.max(children.length, declaredTotal),
  };
}

function formatElapsed(start: string | null, end: string | null, now: number): string {
  if (!start) return "";
  const startTime = new Date(start).getTime();
  const endTime = end ? new Date(end).getTime() : now;
  if (!Number.isFinite(startTime) || !Number.isFinite(endTime) || endTime < startTime) return "";
  const seconds = Math.max(1, Math.round((endTime - startTime) / 1000));
  return `${Math.floor(seconds / 60).toString().padStart(2, "0")}:${(seconds % 60).toString().padStart(2, "0")}`;
}

function stageSummary(
  key: ExecutionStageKey,
  status: ExecutionStageStatus,
  event: UIRuntimeTimelineEvent,
  pendingText: string,
): string {
  if (status === "pending") return pendingText;
  if (status === "failed") return event.showContent || "该阶段执行失败。";
  if (status === "cancelled") return "该阶段已停止。";

  if (key === "search") {
    const selected = numericMetadata(event, "selected_paper_count");
    if (status === "completed") {
      return selected !== null ? `已筛选 ${selected} 篇候选论文。` : "已完成候选论文检索与相关性筛选。";
    }
    return "正在生成检索条件并筛选候选论文。";
  }

  if (key === "read") {
    const paperCount = countChildren(event, (child) => String(child.metadata.event_key ?? "").startsWith("paper:"));
    if (paperCount.total > 0) {
      return `已处理 ${paperCount.done} / ${paperCount.total} 篇论文。`;
    }
    return status === "completed" ? "论文阅读已完成。" : "正在阅读候选论文。";
  }

  if (key === "analyse") {
    const directions = countChildren(event, (child) => String(child.metadata.event_key ?? "").startsWith("subtopic:"));
    const total = numericMetadata(event, "subtopic_count") ?? directions.total;
    if (total > 0) {
      return `已分析 ${Math.min(directions.done, total)} / ${total} 个研究方向。`;
    }
    return status === "completed" ? "论文分析已完成。" : "正在综合研究方向。";
  }

  if (key === "write_outline") {
    const chapters = numericMetadata(event, "chapter_count");
    return status === "completed" && chapters !== null
      ? `已生成 ${chapters} 章写作大纲。`
      : status === "completed" ? "写作大纲已生成。" : "正在生成写作大纲。";
  }

  if (key === "write") {
    const sections = countChildren(event, (child) => String(child.metadata.event_key ?? "").startsWith("writing_section:"));
    const total = numericMetadata(event, "section_count") ?? sections.total;
    if (total > 0) {
      return `已完成 ${Math.min(sections.done, total)} / ${total} 个小节。`;
    }
    return status === "completed" ? "正文、摘要与参考文献已完成。" : "正在撰写正文。";
  }

  return status === "completed" ? "最终论文已整理并保存。" : "正在整理并保存最终论文。";
}

export function buildExecutionFlow(
  snapshot: SessionTimelineSnapshot | null,
  now: number = Date.now(),
): ExecutionFlowView {
  const threadId = activeThreadId(snapshot);
  const roots = (snapshot?.runtimeEvents ?? []).filter(
    (event) => !event.parentId && (!threadId || event.threadId === threadId),
  );

  const stages = EXECUTION_STAGES.map((definition) => {
    const candidates = roots.filter((event) => event.metadata.node_key === definition.key);
    const event = latestEvent(candidates);
    const status = event ? normalizeStatus(event.status) : "pending";
    return {
      ...definition,
      status,
      summary: event ? stageSummary(definition.key, status, event, definition.pendingText) : definition.pendingText,
      elapsed: event ? formatElapsed(event.createdAt, event.completedAt, now) : "",
      eventId: event?.id ?? null,
    } satisfies ExecutionStageItem;
  });

  const active = stages.find((stage) => stage.status === "running")
    ?? stages.find((stage) => stage.status === "failed")
    ?? stages.find((stage) => stage.status === "cancelled")
    ?? null;
  const searchEvent = latestEvent(roots.filter((event) => event.metadata.node_key === "search"));
  const analyseEvent = latestEvent(roots.filter((event) => event.metadata.node_key === "analyse"));
  const readChildren = searchEvent
    ? searchEvent.children.filter((child) => String(child.metadata.event_key ?? "").startsWith("paper:"))
    : [];
  const analysisChildren = analyseEvent
    ? analyseEvent.children.filter((child) => String(child.metadata.event_key ?? "").startsWith("subtopic:"))
    : [];

  return {
    stages,
    activeStageKey: active?.key ?? null,
    completedCount: stages.filter((stage) => stage.status === "completed").length,
    candidateCount: searchEvent
      ? numericMetadata(searchEvent, "selected_paper_count") ?? numericMetadata(searchEvent, "raw_paper_count") ?? (readChildren.length || null)
      : null,
    directionCount: analyseEvent
      ? numericMetadata(analyseEvent, "subtopic_count") ?? (analysisChildren.length || null)
      : null,
    threadId,
  };
}
