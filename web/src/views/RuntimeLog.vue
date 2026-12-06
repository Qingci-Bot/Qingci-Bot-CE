<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import AppSelect from '../components/form/AppSelect.vue';
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue';
import { useWebSocket } from '../composables/useWebSocket';
import { useAppStore } from '../stores/app';

// 运行日志：实时查看框架运行日志（ERROR/WARN/INFO），支持按级别过滤与清屏
const MAX_ENTRIES = 500;

const store = useAppStore();
const wsConnected = ref(false);
const entries = ref([]);
const levelFilter = ref('ALL');
const autoScroll = ref(true);
const containerRef = ref(null);

// 采集开关状态：关闭时不建立 WS 连接，改为提示"关闭后运行日志页无数据"
const runLogEnabled = computed(
  () => (store.config.log && store.config.log.run_log_enabled) !== false,
);

const LEVELS = ['ALL', 'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'];

const { connect, disconnect } = useWebSocket('/api/ws/runlog', {
  onOpen: () => {
    wsConnected.value = true;
  },
  onClose: () => {
    wsConnected.value = false;
  },
  onMessage: (event) => {
    let data;
    try {
      data = JSON.parse(event.data);
    } catch (e) {
      console.warn('运行日志解析失败:', e);
      return;
    }
    if (!data || data.type === 'ping') return;
    if (data.type === 'snapshot') {
      // 新连接：用服务端环形缓冲快照初始化历史
      entries.value = (data.entries || []).slice(-MAX_ENTRIES);
      return;
    }
    if (data.entry) {
      entries.value.push(data.entry);
      if (entries.value.length > MAX_ENTRIES) entries.value.shift();
    }
  },
});

// 连接状态用于显示：wsConnected 由 onOpen/onClose 维护，此处无需额外逻辑
function getLevelClass(level) {
  return String(level || '').toUpperCase();
}

// 级别过滤结果：用 computed 而非函数，模板里要在 v-if 与 v-for 各用一次，
// 函数式写法等于每次渲染都全量过滤两遍（日志上限 MAX_ENTRIES 条时明显掉帧）。
const filtered = computed(() => {
  if (levelFilter.value === 'ALL') return entries.value;
  return entries.value.filter((e) => String(e.level || '').toUpperCase() === levelFilter.value);
});

function clearScreen() {
  entries.value = [];
}

function toggleAutoScroll() {
  autoScroll.value = !autoScroll.value;
}

// 自动滚动到底部：新日志到达或切换级别时若开启自动滚动则跟随
function scrollToBottom() {
  if (!autoScroll.value || !containerRef.value) return;
  nextTick(() => {
    if (containerRef.value) containerRef.value.scrollTop = containerRef.value.scrollHeight;
  });
}
watch(() => filtered.value[filtered.value.length - 1], scrollToBottom);
onMounted(scrollToBottom);

onMounted(async () => {
  // 确保配置已加载（采集开关可能在 `store.config` 中尚未就绪）
  if (!store.configLoaded) {
    try {
      await store.fetchConfig();
    } catch (e) {
      // 配置拉取失败不阻塞页面渲染，仅按当前开关状态处理
    }
  }
  // 采集已关闭时直接返回：既不给"实时推送中"的误导，也避免无谓建立连接
  if (!runLogEnabled.value) return;
  connect();
});

onUnmounted(() => {
  disconnect();
});
</script>

<template>
  <div class="page-header">
    <h1>运行日志</h1>
    <p>实时查看框架运行日志（运行日志采集开关位于系统设置 → 日志）</p>
  </div>

  <div class="page-body">
    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">
          运行日志
          <span class="tag tag-status" :class="wsConnected ? 'tag-perm' : 'tag-danger'">
            {{ runLogEnabled ? (wsConnected ? '实时推送中' : '推送断开') : '采集已关闭' }}
          </span>
        </div>
        <div class="runlog-actions">
          <label class="level-filter">
            级别
            <AppSelect v-model="levelFilter" :options="LEVELS" aria-label="日志级别筛选" />
          </label>
          <button class="btn btn-secondary btn-sm" @click="toggleAutoScroll">
            {{ autoScroll ? '自动滚动：开' : '自动滚动：关' }}
          </button>
          <button class="btn btn-secondary btn-sm" @click="clearScreen">清屏</button>
        </div>
      </div>

      <div ref="containerRef" class="runlog-container">
        <div v-if="filtered.length === 0" class="empty-state">
          <div class="icon">⌘</div>
          <div v-if="runLogEnabled">暂无运行日志，Bot 启动后自动产生</div>
          <div v-else>运行日志采集已关闭，可在「系统设置」→「日志」中重新开启</div>
        </div>
        <div v-for="(log, i) in filtered" :key="i" class="log-line">
          <span class="ln-time">{{ log.time }}</span>
          <span class="ln-level" :class="getLevelClass(log.level)">{{ log.level }}</span>
          <span class="ln-name">{{ log.name }}</span>
          <span class="ln-msg">{{ log.message }}</span>
          <span v-if="log.event_id" class="ln-event">{{ log.event_id }}</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tag-status {
  margin-left: 10px;
}
.runlog-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.level-filter {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-secondary);
}
.level-filter select {
  padding: 4px 8px;
  border: 1px solid var(--border-color);
  border-radius: 6px;
  background: rgba(15, 23, 42, 0.6);
  color: var(--text-primary);
  font-size: 13px;
}
.runlog-container {
  min-height: 360px;
  max-height: calc(100vh - 320px);
  overflow-y: auto;
  padding: 8px 0;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.6;
  border-top: 1px solid var(--border-color);
}
.log-line {
  display: flex;
  /* 消息可能折成多行：用 flex-start 让时间/级别/名称贴首行，
     baseline 在多行时会按最后一行对齐，视觉上像"错位" */
  align-items: flex-start;
  gap: 10px;
  padding: 1px 12px;
  white-space: pre-wrap;
  /* overflow-wrap 而非 word-break: break-all —— 后者会把英文单词从中间
     切断（"threshold" 变成 "thres hold"），排查日志时极难读 */
  overflow-wrap: anywhere;
  content-visibility: auto;
  contain-intrinsic-size: auto none auto 28px;
}
.log-line:hover {
  background: rgba(255, 255, 255, 0.03);
}
.ln-time {
  color: var(--text-muted);
  flex-shrink: 0;
}
.ln-level {
  flex-shrink: 0;
  width: 60px;
  font-weight: 600;
}
.ln-level.INFO {
  color: var(--blue, #38bdf8);
}
.ln-level.DEBUG {
  color: var(--text-muted);
}
.ln-level.WARNING {
  color: #fbbf24;
}
.ln-level.ERROR,
.ln-level.CRITICAL {
  color: #f87171;
}
.ln-name {
  color: var(--text-secondary);
  flex-shrink: 0;
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ln-msg {
  color: var(--text-primary);
  flex: 1;
  min-width: 0;
}
.ln-event {
  color: #d4a72c;
  background: rgba(251, 191, 36, 0.12);
  border-radius: 4px;
  padding: 0 4px;
  font-size: 11px;
  /* 事件 ID 可能很长：限宽 + 省略号，绝不能溢出到相邻行造成文字重叠 */
  flex-shrink: 0;
  max-width: 22ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
