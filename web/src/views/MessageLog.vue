<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { ref, onMounted, onUnmounted } from 'vue';
import { useWebSocket } from '../composables/useWebSocket';
import { useAppStore } from '../stores/app';

const store = useAppStore();
const keyword = ref('');

// 分页加载：首屏 50 条，「加载更多」按 offset 追加。
// 实时推送的记录没有 id（广播发生在入库之前），用 message_id+时间+角色合成 key。
const PAGE_SIZE = 50;
const hasMore = ref(false);
const loadingMore = ref(false);

// 会话记录
const activeTab = ref('messages');
const sessions = ref([]);
const currentSession = ref('');
const sessionMessages = ref([]);
const messagesError = ref('');
const sessionsError = ref('');

function logKey(log) {
  if (log.id != null) return log.id;
  return `${log.created_at}-${log.message_id ?? 'noid'}-${log.role}`;
}

const {
  connected: wsConnected,
  connect: connectWebSocket,
  disconnect: disconnectWebSocket,
} = useWebSocket('/api/ws/log', {
  onMessage: (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data?.type === 'ping') return;
      if (!keyword.value) {
        store.addLog(data);
      }
    } catch (e) {
      console.warn('WebSocket 消息解析失败:', e);
    }
  },
});

onMounted(() => {
  search();
  connectWebSocket();
});

onUnmounted(() => {
  disconnectWebSocket();
});

function switchTab(tab) {
  activeTab.value = tab;
  if (tab === 'sessions' && sessions.value.length === 0) {
    loadSessions();
  }
}

async function loadSessions() {
  sessionsError.value = '';
  try {
    const data = await store.apiFetch('/api/log/sessions');
    sessions.value = data.sessions || [];
  } catch (e) {
    sessionsError.value = e.message || '会话列表加载失败';
    console.warn('会话列表加载失败:', e);
  }
}

async function openSession(key) {
  try {
    const data = await store.apiFetch(`/api/log/sessions/messages?key=${encodeURIComponent(key)}`);
    sessionMessages.value = data.messages || [];
    currentSession.value = key;
  } catch (e) {
    console.warn('会话消息加载失败:', e);
  }
}

async function removeSession(key) {
  if (!window.confirm(`确认删除会话 ${key}？`)) return;
  try {
    await store.apiFetch(`/api/log/sessions/one?key=${encodeURIComponent(key)}`, {
      method: 'DELETE',
    });
    if (currentSession.value === key) {
      currentSession.value = '';
      sessionMessages.value = [];
    }
    await loadSessions();
  } catch (e) {
    console.warn('会话删除失败:', e);
  }
}

async function search() {
  messagesError.value = '';
  try {
    const rows = (await store.searchMessages(keyword.value, PAGE_SIZE, 0)) || [];
    store.logs = rows;
    hasMore.value = rows.length === PAGE_SIZE;
  } catch (e) {
    messagesError.value = e.message || '消息记录加载失败';
    console.warn('消息搜索失败:', e);
  }
}

// 追加下一页；期间若有新消息实时插入队首，offset 会整体后移，
// 因此按 id 去重避免重复条目
async function loadMore() {
  if (loadingMore.value) return;
  loadingMore.value = true;
  try {
    const knownIds = new Set(store.logs.map((l) => l.id).filter((id) => id != null));
    const more = (await store.searchMessages(keyword.value, PAGE_SIZE, store.logs.length)) || [];
    const fresh = more.filter((m) => m.id == null || !knownIds.has(m.id));
    store.logs.push(...fresh);
    hasMore.value = more.length === PAGE_SIZE;
  } catch (e) {
    console.warn('加载更多失败:', e);
  } finally {
    loadingMore.value = false;
  }
}

function formatTime(ts) {
  if (!ts) return '-';
  const d = new Date(ts);
  return d.toLocaleTimeString('zh-CN', { hour12: false });
}

function formatDate(ts) {
  if (!ts) return '-';
  const d = new Date(ts);
  return d.toLocaleString('zh-CN', { hour12: false });
}
</script>

<template>
  <div class="page-header">
    <h1>消息日志</h1>
    <p>实时查看 Bot 接收与发送的消息</p>
  </div>

  <div class="page-body">
    <div class="tabs" role="tablist" aria-label="日志视图切换">
      <button
        type="button"
        role="tab"
        :aria-selected="activeTab === 'messages'"
        class="tab"
        :class="{ active: activeTab === 'messages' }"
        @click="switchTab('messages')"
      >
        消息流
      </button>
      <button
        type="button"
        role="tab"
        :aria-selected="activeTab === 'sessions'"
        class="tab"
        :class="{ active: activeTab === 'sessions' }"
        @click="switchTab('sessions')"
      >
        会话记录
      </button>
    </div>

    <div v-show="activeTab === 'messages'" class="card fade-in">
      <div class="card-header">
        <div class="card-title">
          消息流
          <span class="tag tag-status" :class="wsConnected ? 'tag-perm' : 'tag-danger'">
            {{ wsConnected ? '实时推送中' : '推送断开' }}
          </span>
        </div>
        <search class="input-group search-bar">
          <div class="form-group">
            <input
              v-model="keyword"
              type="search"
              placeholder="搜索关键词 / 用户 ID / 群组 ID"
              aria-label="消息搜索关键词"
              enterkeyhint="search"
              @keydown.enter="(e) => !(e.isComposing || e.keyCode === 229) && search()"
            />
          </div>
          <button type="button" class="btn btn-secondary btn-sm" @click="search">搜索</button>
        </search>
      </div>

      <div class="log-container">
        <div v-if="messagesError" class="empty-state">
          <div class="icon">⚠</div>
          <div>消息记录加载失败：{{ messagesError }}</div>
          <button class="btn btn-secondary btn-sm" style="margin-top: 12px" @click="search">
            <span>↻</span> 重试
          </button>
        </div>
        <div v-else-if="store.logs.length === 0" class="empty-state">
          <div class="icon">✉</div>
          <div>暂无消息记录</div>
        </div>
        <div
          v-for="log in store.logs"
          :key="logKey(log)"
          class="log-item"
          :class="{ user: log.role === 'user', bot: log.role === 'assistant' }"
        >
          <span class="time">{{ formatTime(log.created_at) }}</span>
          <span class="meta">
            {{ log.role === 'user' ? '用户' : 'Bot' }}
            {{ log.group_id ? `群组 ${log.group_id}` : `私聊 ${log.user_id}` }}
          </span>
          <span class="content">{{ log.content }}</span>
        </div>
        <div v-if="hasMore" style="padding: 10px; text-align: center">
          <button class="btn btn-secondary btn-sm" :disabled="loadingMore" @click="loadMore">
            {{ loadingMore ? '加载中…' : '加载更多' }}
          </button>
        </div>
      </div>
    </div>

    <div v-show="activeTab === 'sessions'" class="card fade-in">
      <div class="card-header">
        <div class="card-title">会话记录</div>
        <button class="btn btn-secondary btn-sm" @click="loadSessions"><span>↻</span> 刷新</button>
      </div>

      <!-- 会话列表 -->
      <div v-if="!currentSession">
        <div v-if="sessionsError" class="empty-state">
          <div class="icon">⚠</div>
          <div>会话列表加载失败：{{ sessionsError }}</div>
          <button class="btn btn-secondary btn-sm" style="margin-top: 12px" @click="loadSessions">
            <span>↻</span> 重试
          </button>
        </div>
        <div v-else-if="sessions.length === 0" class="empty-state">
          <div class="icon">🗨</div>
          <div>暂无会话，与 Bot 对话后自动生成</div>
        </div>
        <div v-for="s in sessions" :key="s.session_key" class="session-item">
          <button
            type="button"
            class="session-main-btn"
            :aria-label="`查看会话 ${s.session_key}`"
            @click="openSession(s.session_key)"
          >
            <div class="session-title">
              {{ s.group_id ? `群组 ${s.group_id} · 用户 ${s.user_id}` : `私聊 ${s.user_id}` }}
              <span class="tag" style="margin-left: 8px">{{ s.message_count }} 条</span>
            </div>
            <div class="session-meta">
              {{ s.session_key }} · 最后活跃 {{ formatDate(s.last_active) }}
            </div>
          </button>
          <button
            type="button"
            class="btn btn-danger btn-sm"
            :aria-label="`删除会话 ${s.session_key}`"
            @click="removeSession(s.session_key)"
          >
            删除
          </button>
        </div>
      </div>

      <!-- 会话详情 -->
      <div v-else>
        <div class="session-detail-header">
          <button class="btn btn-secondary btn-sm" @click="currentSession = ''">← 返回</button>
          <span class="session-detail-key">{{ currentSession }}</span>
        </div>
        <div class="log-container">
          <div v-if="sessionMessages.length === 0" class="empty-state">
            <div class="icon">✉</div>
            <div>该会话暂无消息</div>
          </div>
          <div
            v-for="(m, i) in sessionMessages"
            :key="i"
            class="log-item"
            :class="{ user: m.role === 'user', bot: m.role === 'assistant' }"
          >
            <span class="time">{{ formatTime(m.created_at) }}</span>
            <span class="meta">{{ m.role === 'user' ? '用户' : 'Bot' }}</span>
            <span class="content">{{ m.content }}</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tag-status {
  margin-left: 10px;
}
.search-bar {
  max-width: 320px;
}
.tabs {
  display: flex;
  gap: 0;
  margin-bottom: 22px;
  border-bottom: 1px solid var(--border-color);
}
.tab {
  padding: 10px 24px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  border-bottom: 2px solid transparent;
  transition:
    color 0.16s var(--ease-out),
    border-color 0.16s var(--ease-out);
  font-family: inherit;
}
.tab:hover {
  color: var(--text-primary);
}
.tab.active {
  color: var(--blue);
  border-bottom-color: var(--blue);
}
.session-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border-color);
  transition: background 0.2s;
}
.session-item:hover {
  background: rgba(255, 255, 255, 0.03);
}
.session-main-btn {
  flex: 1;
  min-width: 0;
  padding: 6px 4px;
  border: none;
  background: transparent;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
  border-radius: var(--radius-xs);
}
.session-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
}
.session-meta {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 2px;
}
.session-detail-header {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 0 12px;
  border-bottom: 1px solid var(--border-color);
}
.session-detail-key {
  font-size: 13px;
  color: var(--text-muted);
  word-break: break-all;
}
</style>
