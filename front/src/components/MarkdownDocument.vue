<script setup lang="ts">
import { computed } from "vue";

import { renderMarkdown } from "../lib/markdown";

const props = defineProps<{
  content: string;
}>();

const rendered = computed(() => renderMarkdown(props.content));
</script>

<template>
  <article v-if="rendered" class="markdown-document" role="document" v-html="rendered"></article>
  <p v-else class="markdown-empty">暂无可显示的正文。</p>
</template>

<style scoped>
.markdown-document {
  color: var(--text-soft);
  font-size: var(--text-sm);
  line-height: 1.9;
  overflow-wrap: anywhere;
}
.markdown-document :deep(h1),
.markdown-document :deep(h2),
.markdown-document :deep(h3),
.markdown-document :deep(h4),
.markdown-document :deep(h5),
.markdown-document :deep(h6) {
  color: var(--text);
  line-height: 1.45;
  letter-spacing: -0.02em;
}
.markdown-document :deep(h1) {
  margin: 0 0 1.2em;
  font-size: var(--text-xl);
  font-weight: var(--weight-bold);
}
.markdown-document :deep(h2) {
  margin: 2em 0 0.8em;
  padding-bottom: 0.45em;
  border-bottom: 1px solid var(--border);
  font-size: var(--text-lg);
  font-weight: var(--weight-bold);
}
.markdown-document :deep(h3) {
  margin: 1.7em 0 0.65em;
  font-size: var(--text-md);
  font-weight: var(--weight-bold);
}
.markdown-document :deep(h4),
.markdown-document :deep(h5),
.markdown-document :deep(h6) {
  margin: 1.4em 0 0.55em;
  font-size: var(--text-base);
  font-weight: var(--weight-bold);
}
.markdown-document :deep(p) {
  margin: 0.75em 0;
}
.markdown-document :deep(ul),
.markdown-document :deep(ol) {
  margin: 0.75em 0;
  padding-left: 1.55em;
}
.markdown-document :deep(li + li) {
  margin-top: 0.35em;
}
.markdown-document :deep(strong) {
  color: var(--text);
  font-weight: var(--weight-bold);
}
.markdown-document :deep(em) {
  color: var(--text);
}
.markdown-document :deep(a) {
  color: var(--accent);
  text-decoration: underline;
  text-decoration-color: color-mix(in srgb, var(--accent) 35%, transparent);
  text-underline-offset: 0.18em;
}
.markdown-document :deep(a:hover) {
  text-decoration-color: var(--accent);
}
.markdown-document :deep(blockquote) {
  margin: 1em 0;
  padding: 0.3em 0 0.3em 1em;
  border-left: 3px solid #b9d2c7;
  color: var(--text-soft);
  background: #f7faf7;
}
.markdown-document :deep(blockquote p) {
  margin: 0.4em 0;
}
.markdown-document :deep(code) {
  padding: 0.12em 0.36em;
  border-radius: 5px;
  background: #eef3ee;
  color: #354c3f;
  font-family: var(--font-mono);
  font-size: 0.88em;
}
.markdown-document :deep(pre) {
  margin: 1em 0;
  padding: 13px 15px;
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: #f5f8f4;
}
.markdown-document :deep(pre code) {
  padding: 0;
  background: transparent;
  color: #344239;
  font-size: var(--text-xs);
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.markdown-document :deep(table) {
  display: block;
  width: max-content;
  max-width: 100%;
  margin: 1em 0;
  overflow-x: auto;
  border-collapse: collapse;
  font-size: var(--text-xs);
}
.markdown-document :deep(th),
.markdown-document :deep(td) {
  min-width: 110px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  text-align: left;
  vertical-align: top;
}
.markdown-document :deep(th) {
  background: #f2f6f2;
  color: var(--text);
  font-weight: var(--weight-bold);
}
.markdown-document :deep(hr) {
  margin: 1.8em 0;
  border: 0;
  border-top: 1px solid var(--border);
}
.markdown-document :deep(img) {
  max-width: 100%;
  height: auto;
  border-radius: 8px;
}
.markdown-empty {
  margin: 0;
  padding: 20px;
  color: var(--text-faint);
  font-size: var(--text-xs);
}
</style>
