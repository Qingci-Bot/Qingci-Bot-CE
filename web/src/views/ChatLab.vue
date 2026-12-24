<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { ref, nextTick, onMounted, onUnmounted } from 'vue';
import { useWebSocket } from '../composables/useWebSocket';
import { useAppStore } from '../stores/app';
import { useToast } from '../composables/useToast';

const store = useAppStore();
const { showToast } = useToast();

// 调试会话固定 user_id（与后端 /api/ws/chat 默认值一致，避免污染真实对话）
const DEBUG_USER_ID = 900000001;
const ALLOWED_IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp', 'image/gif']);

const messages = ref([]); // { role: 'user'|'assistant'|'error', text, streaming, tools?, images? }
const input = ref('');
const streaming = ref(false);
const chatBox = ref(null);
const fileInput = ref(null);
const pendingImages = ref([]); // { id, name, dataUrl }
const showMemoryPanel = ref(false);
const memoryAvailable = ref(false);
const memoryItems = ref([]);
const memoryEmotion = ref(null);
let refreshTimer = 0;
let imgSeq = 0;

function ensureActiveAssistantMessage() {
  let last = messages.value[messages.value.length - 1];
  if (!last || last.role !== 'assistant' || !last.streaming) {
    last = { role: 'assistant', text: '', streaming: true, tools: [], attachments: [] };
    messages.value.push(last);
  }
  if (!Array.isArray(last.tools)) last.tools = [];
  if (!Array.isArray(last.attachments)) last.attachments = [];
  return last;
}

function formatArgs(args) {
  try {
    return JSON.stringify(args ?? {}, null, 2);
  } catch (e) {
    return String(args ?? '');
  }
}

const {
  connected: wsConnected,
  connect,
  disconnect,
  close: closeSocket,
  send: sendWs,
} = useWebSocket('/api/ws/chat', {
  onClose: () => {
    // 正在流式时断开视为停止
    streaming.value = false;
    const last = messages.value[messages.value.length - 1];
    if (last) last.streaming = false;
  },
  onMessage: (event) => {
    let data;
    try {
      data = JSON.parse(event.data);
    } catch (e) {
      return;
    }
    if (data.type === 'tool') {
      const target = ensureActiveAssistantMessage();
      if (data.phase === 'start') {
        target.tools.push({
          name: data.name || 'unknown',
          round: data.round || 1,
          arguments: data.arguments || {},
          result: '',
          durationMs: null,
          status: 'running',
        });
      } else if (data.phase === 'end') {
        let matched = null;
        for (let i = target.tools.length - 1; i >= 0; i -= 1) {
          const item = target.tools[i];
          if (item.name === (data.name || 'unknown') && item.status === 'running') {
            matched = item;
            break;
          }
        }
        if (matched) {
          matched.result = data.result || '';
          matched.durationMs = data.duration_ms ?? null;
          matched.status = 'done';
        } else {
          target.tools.push({
            name: data.name || 'unknown',
            round: data.round || 1,
            arguments: data.arguments || {},
            result: data.result || '',
            durationMs: data.duration_ms ?? null,
            status: 'done',
          });
        }
      }
      scrollDown();
    } else if (data.type === 'attachment' && data.src) {
      const target = ensureActiveAssistantMessage();
      target.attachments.push({
        mediaType: data.media_type === 'voice' ? 'voice' : 'image',
        src: data.src,
      });
      scrollDown();
    } else if (data.type === 'delta') {
      const last = messages.value[messages.value.length - 1];
      if (last && last.role === 'assistant' && last.streaming) {
        last.text += data.text;
      } else {
        messages.value.push({ role: 'assistant', text: data.text, streaming: true, tools: [] });
      }
      scrollDown();
    } else if (data.type === 'done') {
      const last = messages.value[messages.value.length - 1];
      if (last) last.streaming = false;
      streaming.value = false;
      // 记忆观察是后台异步任务，稍作延迟再拉取以展示最新提炼与情绪
      clearTimeout(refreshTimer);
      refreshTimer = setTimeout(() => {
        loadMemoryState();
      }, 350);
    } else if (data.type === 'error') {
      const last = messages.value[messages.value.length - 1];
      if (last && last.streaming) {
        last.text += `\n\n[错误] ${data.text}`;
        last.streaming = false;
      } else {
        messages.value.push({ role: 'error', text: data.text, streaming: false });
      }
      streaming.value = false;
    }
  },
});

onMounted(() => {
  connect();
  loadMemoryState();
});
onUnmounted(() => {
  clearTimeout(refreshTimer);
  disconnect();
});

async function loadMemoryState() {
  try {
    const [listRes, emoRes] = await Promise.all([
      store.apiFetch(`/api/plugin-web/memory/list?user_id=${DEBUG_USER_ID}&limit=30`),
      store.apiFetch(`/api/plugin-web/memory/emotion?user_id=${DEBUG_USER_ID}`),
    ]);
    memoryItems.value = listRes?.items || [];
    memoryEmotion.value = emoRes || null;
    memoryAvailable.value = true;
  } catch (e) {
    memoryAvailable.value = false;
  }
}

async function deleteMemoryItem(item) {
  try {
    await store.apiFetch('/api/plugin-web/memory/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: item.id, user_id: DEBUG_USER_ID }),
    });
    await loadMemoryState();
  } catch (e) {
    console.warn('删除调试记忆失败:', e);
  }
}

async function clearDebugMemory() {
  if (!window.confirm('清空调试会话积累的所有记忆与情绪状态？')) return;
  try {
    await store.apiFetch('/api/plugin-web/memory/clear', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: DEBUG_USER_ID }),
    });
    await loadMemoryState();
  } catch (e) {
    console.warn('清空调试记忆失败:', e);
  }
}

function readFileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ''));
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.readAsDataURL(file);
  });
}

async function addImageFiles(files) {
  if (!files || !files.length) return;
  const mm = store.config.llm?.multimodal || {};
  if (!mm.enabled) {
    showToast('warning', '多模态图片输入未启用，请先在「LLM 配置」中开启');
    return;
  }
  const maxImages = Math.max(1, Number(mm.max_images || 4));
  const maxBytes = Math.max(1024, Number(mm.max_bytes || 4 * 1024 * 1024));

  for (const file of files) {
    if (pendingImages.value.length >= maxImages) {
      showToast('warning', `单次最多附加 ${maxImages} 张图片`);
      break;
    }
    if (!ALLOWED_IMAGE_TYPES.has(file.type)) {
      showToast('warning', `不支持的图片格式：${file.name || file.type}`);
      continue;
    }
    if (file.size > maxBytes) {
      showToast('warning', `图片过大：${file.name || 'image'} 超出上限`);
      continue;
    }
    try {
      const dataUrl = await readFileAsDataUrl(file);
      imgSeq += 1;
      pendingImages.value.push({
        id: `img-${imgSeq}`,
        name: file.name || `粘贴图片 ${imgSeq}`,
        dataUrl,
      });
    } catch (e) {
      showToast('error', e.message || '读取图片失败');
    }
  }
}

function openFilePicker() {
  fileInput.value?.click();
}

async function onFileSelected(e) {
  const list = Array.from(e.target?.files || []);
  await addImageFiles(list);
  if (e.target) e.target.value = '';
}

async function onInputPaste(e) {
  const items = Array.from(e.clipboardData?.items || []);
  const files = items
    .filter((item) => item.kind === 'file' && ALLOWED_IMAGE_TYPES.has(item.type))
    .map((item) => item.getAsFile())
    .filter(Boolean);
  if (files.length > 0) {
    e.preventDefault();
    await addImageFiles(files);
  }
}

function removePendingImage(id) {
  pendingImages.value = pendingImages.value.filter((img) => img.id !== id);
}

function send() {
  const text = input.value.trim();
  const images = pendingImages.value.map((img) => img.dataUrl);
  if ((!text && images.length === 0) || streaming.value) return;

  messages.value.push({
    role: 'user',
    text: text || '（已发送图片）',
    images: pendingImages.value.map((img) => ({ name: img.name, dataUrl: img.dataUrl })),
    streaming: false,
  });
  messages.value.push({ role: 'assistant', text: '', streaming: true, tools: [] });
  streaming.value = true;

  const payload = { message: text, user_id: DEBUG_USER_ID };
  if (images.length > 0) payload.images = images;
  sendWs(JSON.stringify(payload));
  input.value = '';
  pendingImages.value = [];
  scrollDown();
}

function onInputEnter(e) {
  if (e.isComposing || e.keyCode === 229) return;
  send();
}

function stop() {
  streaming.value = false;
  const last = messages.value[messages.value.length - 1];
  if (last) last.streaming = false;
  closeSocket(); // 关闭当前连接，保持重连（下次对话自动恢复）
}

async function clearSession() {
  if (!window.confirm('清空当前调试会话的历史记录？')) return;
  messages.value = [];
  pendingImages.value = [];
  try {
    await store.apiFetch(`/api/log/sessions/one?key=private:${DEBUG_USER_ID}`, {
      method: 'DELETE',
    });
  } catch (e) {
    console.warn('清空调试会话失败:', e);
  }
}

function scrollDown() {
  nextTick(() => {
    if (chatBox.value) chatBox.value.scrollTop = chatBox.value.scrollHeight;
  });
}
</script>

<template>
  <div class="page-header">
    <h1>对话调试</h1>
    <p>在浏览器中直接与 Bot 对话，流式查看回复、工具调用与多模态输入</p>
  </div>

  <div class="page-body chat-page">
    <div class="card chat-card">
      <div class="card-header">
        <div class="card-title">
          调试会话
          <span class="tag tag-status" :class="wsConnected ? 'tag-perm' : 'tag-danger'">
            {{ wsConnected ? '已连接' : '连接断开' }}
          </span>
        </div>
        <div class="action-bar">
          <button
            v-if="memoryAvailable"
            type="button"
            class="btn btn-secondary btn-sm"
            :aria-expanded="showMemoryPanel"
            @click="showMemoryPanel = !showMemoryPanel"
          >
            <span aria-hidden="true">✦</span> 记忆 {{ memoryItems.length }}
            <span
              v-if="memoryEmotion?.enabled && memoryEmotion?.state?.description"
              class="emo-chip"
            >
              · {{ memoryEmotion.state.description }}
            </span>
          </button>
          <button
            v-if="memoryAvailable"
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="!memoryItems.length && !memoryEmotion?.state?.turns"
            @click="clearDebugMemory"
          >
            清空调试记忆
          </button>
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="!messages.length"
            @click="clearSession"
          >
            清空会话
          </button>
        </div>
      </div>

      <div v-if="memoryAvailable && showMemoryPanel" class="memory-panel">
        <div class="memory-panel-head">
          <span>调试记忆（用户 {{ DEBUG_USER_ID }}）</span>
          <span v-if="memoryEmotion?.state" class="memory-emo-text">
            情绪：{{ memoryEmotion.state.description }} （心情
            {{ memoryEmotion.state.mood.toFixed(2) }} · 亲近
            {{ memoryEmotion.state.affinity.toFixed(2) }}）
          </span>
        </div>
        <div v-if="memoryItems.length === 0" class="memory-empty">
          暂无沉淀记忆。对话中说「记住…」或自我介绍会自动提炼到这里。
        </div>
        <ul v-else class="memory-list">
          <li v-for="m in memoryItems" :key="m.id" class="memory-item">
            <span class="tag" :class="m.tier === 'permanent' ? 'tag-perm' : 'tag-accent'">
              {{ m.tier === 'permanent' ? '永久' : '长期' }}
            </span>
            <span class="memory-text">{{ m.content }}</span>
            <span class="memory-meta">命中 {{ m.hits }}</span>
            <button
              type="button"
              class="btn btn-danger btn-xs"
              aria-label="删除此条记忆"
              @click="deleteMemoryItem(m)"
            >
              删除
            </button>
          </li>
        </ul>
      </div>

      <div ref="chatBox" class="chat-box">
        <div v-if="messages.length === 0" class="empty-state" style="padding: 40px">
          <div class="icon" aria-hidden="true">◉</div>
          <div>发送消息开始调试对话</div>
          <div class="hint-text" style="margin-top: 8px">
            调试会话独立于平台真实对话，支持展示 Function Calling 工具调用与多模态图片输入。
          </div>
        </div>
        <div v-for="(m, i) in messages" :key="i" class="chat-msg" :class="m.role">
          <span class="chat-label">{{
            m.role === 'user' ? '我' : m.role === 'error' ? '错误' : 'Bot'
          }}</span>
          <div class="chat-bubble">
            <div v-if="m.images?.length" class="msg-images">
              <img
                v-for="(img, idx) in m.images"
                :key="idx"
                :src="img.dataUrl"
                :alt="img.name || '调试图片'"
                class="msg-thumb"
              />
            </div>

            <div v-if="m.role === 'assistant' && m.tools?.length" class="tool-trace-list">
              <details v-for="(t, ti) in m.tools" :key="ti" class="tool-trace">
                <summary class="tool-trace-summary">
                  <span class="tool-name">{{ t.name }}</span>
                  <span class="tool-meta">第 {{ t.round }} 轮</span>
                  <span v-if="t.durationMs !== null" class="tool-meta">{{ t.durationMs }} ms</span>
                  <span
                    class="tag tool-badge"
                    :class="t.status === 'done' ? 'tag-perm' : 'tag-accent'"
                  >
                    {{ t.status === 'done' ? '已完成' : '执行中' }}
                  </span>
                </summary>
                <div class="tool-trace-body">
                  <div class="tool-section-label">参数</div>
                  <pre
                    tabindex="0"
                    role="region"
                    :aria-label="`${t.name} 调用参数`"
                  ><code>{{ formatArgs(t.arguments) }}</code></pre>
                  <template v-if="t.status === 'done'">
                    <div class="tool-section-label">返回摘录</div>
                    <pre
                      tabindex="0"
                      role="region"
                      :aria-label="`${t.name} 返回结果`"
                    ><code>{{ t.result || '（空返回）' }}</code></pre>
                  </template>
                </div>
              </details>
            </div>

            <div class="chat-text">
              {{ m.text }}<span v-if="m.streaming" class="cursor">▋</span>
            </div>

            <div
              v-if="m.role === 'assistant' && m.attachments?.length"
              class="assistant-attachments"
            >
              <template v-for="(att, ai) in m.attachments" :key="ai">
                <img
                  v-if="att.mediaType === 'image'"
                  :src="att.src"
                  alt="工具生成的图片"
                  class="assistant-img"
                />
                <audio
                  v-else-if="att.mediaType === 'voice'"
                  controls
                  :src="att.src"
                  class="assistant-audio"
                />
              </template>
            </div>
          </div>
        </div>
      </div>

      <div v-if="pendingImages.length" class="pending-images" aria-label="待发送图片">
        <div v-for="img in pendingImages" :key="img.id" class="pending-item">
          <img :src="img.dataUrl" :alt="img.name" class="pending-thumb" />
          <button
            type="button"
            class="pending-remove"
            :aria-label="`移除图片 ${img.name}`"
            @click="removePendingImage(img.id)"
          >
            ×
          </button>
        </div>
      </div>

      <div class="chat-input-bar">
        <input
          ref="fileInput"
          type="file"
          accept="image/png,image/jpeg,image/webp,image/gif"
          multiple
          class="visually-hidden"
          @change="onFileSelected"
        />
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          aria-label="添加调试图片"
          :disabled="streaming || !wsConnected"
          @click="openFilePicker"
        >
          图片
        </button>
        <input
          v-model="input"
          type="text"
          placeholder="输入消息，Enter 发送（支持粘贴图片与流式回复）"
          aria-label="调试消息内容"
          enterkeyhint="send"
          :disabled="!wsConnected"
          @keydown.enter="onInputEnter"
          @paste="onInputPaste"
        />
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="streaming || !wsConnected || (!input.trim() && !pendingImages.length)"
          @click="send"
        >
          发送
        </button>
        <button v-if="streaming" type="button" class="btn btn-danger btn-sm" @click="stop">
          停止
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tag-status {
  margin-left: 10px;
}
.emo-chip {
  color: var(--text-muted);
  font-weight: 400;
}
.memory-panel {
  margin-bottom: 12px;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.55);
  border: 1px solid var(--border-color);
  max-height: 180px;
  overflow-y: auto;
}
.memory-panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 8px;
}
.memory-emo-text {
  font-weight: 400;
  color: var(--blue);
}
.memory-empty {
  font-size: 12px;
  color: var(--text-muted);
}
.memory-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.memory-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.memory-text {
  flex: 1;
  min-width: 0;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}
.memory-meta {
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}
.btn-xs {
  padding: 2px 8px;
  font-size: 11px;
}
.chat-page {
  flex: 1;
  display: flex;
}
.chat-card {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.chat-box {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 18px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  background: rgba(15, 23, 42, 0.35);
  border: 1px solid var(--border-color);
  border-radius: 10px;
  margin-bottom: 14px;
}

.chat-msg {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  max-width: 85%;
}
.chat-msg.user {
  align-self: flex-end;
  flex-direction: row-reverse;
}
.chat-msg.error {
  align-self: center;
}

.chat-label {
  font-size: 12px;
  color: var(--text-muted);
  flex: none;
  padding-top: 6px;
  min-width: 28px;
  text-align: center;
}

.chat-bubble {
  padding: 10px 14px;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.6;
  background: rgba(30, 41, 59, 0.8);
  border: 1px solid var(--border-color);
  color: var(--text-primary);
  min-width: 0;
}
.chat-text {
  white-space: pre-wrap;
  word-break: break-word;
}
.chat-msg.user .chat-bubble {
  background: rgba(56, 189, 248, 0.18);
  border-color: rgba(56, 189, 248, 0.35);
}
.chat-msg.error .chat-bubble {
  background: rgba(239, 68, 68, 0.12);
  border-color: rgba(239, 68, 68, 0.3);
  color: var(--danger);
  font-size: 13px;
}

.tool-trace-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-bottom: 8px;
}
.tool-trace {
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: rgba(15, 23, 42, 0.55);
  overflow: hidden;
}
.tool-trace-summary {
  list-style: none;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 6px 10px;
  cursor: pointer;
  font-size: 12px;
  color: var(--text-secondary);
}
.tool-trace-summary::-webkit-details-marker {
  display: none;
}
.tool-trace-summary::before {
  content: '▾';
  display: inline-block;
  font-size: 11px;
  color: var(--text-muted);
  rotate: -90deg;
}
.tool-trace[open] > .tool-trace-summary::before {
  rotate: 0deg;
}
.tool-name {
  font-family: var(--font-mono);
  font-weight: 600;
  color: var(--blue);
}
.tool-meta {
  font-size: 11px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}
.tool-badge {
  margin-left: auto;
  font-size: 11px;
  padding: 1px 6px;
}
.tool-trace-body {
  padding: 6px 10px 10px;
  border-top: 1px solid var(--border-color);
  font-size: 12px;
}
.tool-section-label {
  font-size: 11px;
  color: var(--text-muted);
  margin: 4px 0 3px;
}
.tool-trace-body pre {
  margin: 0;
  padding: 6px 8px;
  border-radius: 6px;
  background: rgba(9, 13, 20, 0.7);
  border: 1px solid var(--border-color);
  overflow-x: auto;
  max-height: 160px;
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.45;
  color: var(--text-primary);
}

.msg-images {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 8px;
}
.msg-thumb {
  max-width: 140px;
  max-height: 120px;
  border-radius: 6px;
  border: 1px solid var(--border-color);
  object-fit: cover;
}
.assistant-attachments {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 8px;
}
.assistant-img {
  max-width: 320px;
  max-height: 280px;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  object-fit: contain;
}
.assistant-audio {
  max-width: 300px;
  height: 36px;
}
.pending-images {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}
.pending-item {
  position: relative;
  display: inline-flex;
}
.pending-thumb {
  width: 56px;
  height: 56px;
  border-radius: 8px;
  border: 1px solid var(--border-color);
  object-fit: cover;
}
.pending-remove {
  position: absolute;
  top: -6px;
  right: -6px;
  width: 20px;
  height: 20px;
  border-radius: 999px;
  border: 1px solid var(--border-color);
  background: rgba(15, 23, 42, 0.92);
  color: var(--text-primary);
  font-size: 13px;
  line-height: 1;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
}
.pending-remove:hover {
  border-color: var(--danger);
  color: var(--danger);
}

.cursor {
  display: inline-block;
  animation: blink 1s step-end infinite;
  color: var(--accent);
}
@keyframes blink {
  50% {
    opacity: 0;
  }
}

.chat-input-bar {
  display: flex;
  gap: 10px;
  align-items: center;
}
.chat-input-bar input[type='text'] {
  flex: 1;
  min-width: 0;
  padding: 10px 14px;
  background: rgba(15, 23, 42, 0.6);
  border: 1px solid var(--border-control);
  border-radius: var(--radius-sm);
  color: var(--text-primary);
  font-size: 14px;
  font-family: inherit;
  transition:
    border-color 0.2s ease,
    box-shadow 0.2s ease;
}
.chat-input-bar input[type='text']:hover:not(:disabled) {
  border-color: var(--border-active);
}
.chat-input-bar input[type='text']:focus {
  border-color: var(--blue);
  outline: 2px solid transparent;
  box-shadow: 0 0 0 3px var(--blue-bg);
}
.chat-input-bar input[type='text']:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 1px;
}
.chat-input-bar input[type='text']:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

@media (prefers-reduced-motion: no-preference) {
  .tool-trace-summary::before {
    transition: rotate 0.2s ease;
  }
}

@media (prefers-reduced-motion: reduce) {
  .cursor {
    animation: none;
  }
}
</style>
