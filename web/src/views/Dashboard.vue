<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { computed, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';
import { useAppStore } from '../stores/app';

const store = useAppStore();
const router = useRouter();
const messageCount = ref(0);
const messageCountError = ref(false);
const usage = ref(null);
const usageLoading = ref(false);

onMounted(async () => {
  try {
    const data = await store.fetchMessageCount();
    messageCount.value = data?.count || 0;
    messageCountError.value = false;
  } catch (e) {
    messageCountError.value = true;
  }
  loadUsage();
});

async function loadUsage() {
  usageLoading.value = true;
  try {
    usage.value = await store.apiFetch('/api/log/usage?days=30');
  } catch (e) {
    usage.value = null;
  } finally {
    usageLoading.value = false;
  }
}

const usageDaily = computed(() => usage.value?.daily || []);
const usageSummary = computed(
  () =>
    usage.value?.summary || { calls: 0, total_tokens: 0, prompt_tokens: 0, completion_tokens: 0 },
);
const maxTokens = computed(() => Math.max(1, ...usageDaily.value.map((d) => d.total_tokens || 0)));

function formatNum(n) {
  return (n || 0).toLocaleString('zh-CN');
}

function barHeight(d) {
  return `${Math.max(2, Math.round(((d.total_tokens || 0) / maxTokens.value) * 120))}px`;
}

function barTitle(d) {
  return `${d.date}\n总 token：${formatNum(d.total_tokens)}（prompt ${formatNum(d.prompt_tokens)} / completion ${formatNum(d.completion_tokens)}）\n调用次数：${formatNum(d.calls)}`;
}

function showLabel(index) {
  return index % 5 === 0 || index === usageDaily.value.length - 1;
}

const triggerDesc = {
  always: '所有消息都回复',
  at: '被 @ 时回复',
  keyword: '关键词触发',
};

// LLM 供应商标签（与 ChatConfig 的下拉框保持同一叫法）
const providerDesc = {
  openai: 'OpenAI',
  deepseek: 'DeepSeek',
  ollama: 'Ollama (本地)',
  siliconflow: 'SiliconFlow',
  claude: 'Claude (Anthropic)',
  gemini: 'Gemini (Google)',
  custom: '自定义',
};

const capabilityItems = computed(() => {
  const caps = store.capabilities;
  const mem = store.memoryStatus;
  const hasPluginPage = (name) =>
    store.plugins.some((p) => p.name === name && p.pages && p.pages.length > 0);

  const memActive = mem ? Boolean(mem.active) : false;
  const kb = caps?.knowledge;
  const kbActive = Boolean(kb?.active);
  const voice = caps?.voice;
  const voiceActive = Boolean(voice?.active);
  const voiceParts = [];
  if (voice?.stt_enabled) voiceParts.push('STT');
  if (voice?.tts_enabled) voiceParts.push(`TTS/${voice.tts_provider || 'edge'}`);
  const img = caps?.imagegen;
  const imgActive = Boolean(img?.active);
  const rem = caps?.reminder;
  const remActive = Boolean(rem?.active);
  const rlActive = Boolean(caps?.rate_limit?.enabled ?? store.config.rate_limit?.enabled);
  const filter = caps?.filter;
  const filterActive = Boolean(filter?.enabled ?? store.config.filter?.enabled);

  return [
    {
      key: 'memory',
      name: '长期记忆',
      active: memActive,
      detail: memActive
        ? `提供方：${mem?.provider || 'memory'}`
        : store.botRunning
          ? '兜底模式（仅窗口裁剪）'
          : 'Bot 启动后显示运行态',
      actionLabel: hasPluginPage('memory') ? '记忆星图' : '',
      action: () => router.push({ path: '/plugins', query: { open: 'memory' } }),
    },
    {
      key: 'knowledge',
      name: '知识库 RAG',
      active: kbActive,
      detail: kbActive
        ? `${kb?.mode || 'keyword'} · ${kb?.documents || 0} 篇 / ${kb?.chunks || 0} 块`
        : store.config.rag?.enabled
          ? '已开启配置（等待 Bot 启动）'
          : '未启用',
      actionLabel: hasPluginPage('knowledge') ? '知识库管理' : '',
      action: () => router.push({ path: '/plugins', query: { open: 'knowledge' } }),
    },
    {
      key: 'voice',
      name: '语音收发',
      active: voiceActive,
      detail: voiceActive
        ? voiceParts.join(' + ') || '已开启'
        : store.config.voice?.enabled
          ? '已开启配置（等待 Bot 启动）'
          : '未启用',
      actionLabel: '配置',
      action: () => router.push('/config'),
    },
    {
      key: 'imagegen',
      name: 'AI 绘图',
      active: imgActive,
      detail: imgActive
        ? img?.model || store.config.image?.model || 'dall-e-3'
        : store.config.image?.enabled
          ? '已开启配置（等待 Bot 启动）'
          : '未启用',
      actionLabel: '配置',
      action: () => router.push('/config'),
    },
    {
      key: 'reminder',
      name: '定时提醒',
      active: remActive,
      detail: remActive ? `待触发 ${rem?.pending ?? 0} 条` : '未启用',
      actionLabel: hasPluginPage('reminder') ? '定时提醒' : '',
      action: () => router.push({ path: '/plugins', query: { open: 'reminder' } }),
    },
    {
      key: 'rate_limit',
      name: '请求限流',
      active: rlActive,
      detail: rlActive
        ? `${store.config.rate_limit?.daily_limit ?? '-'} 次/日 · 冷却 ${store.config.rate_limit?.cooldown_seconds ?? '-'}s`
        : '未启用',
      actionLabel: '设置',
      action: () => router.push('/settings'),
    },
    {
      key: 'filter',
      name: '敏感词过滤',
      active: filterActive,
      detail: filterActive ? `词库 ${filter?.words ?? 0} 个词` : '未启用',
      actionLabel: '设置',
      action: () => router.push('/settings'),
    },
  ];
});
</script>

<template>
  <div class="page-header">
    <h1>仪表盘</h1>
    <p>Bot 运行状态概览与快捷控制</p>
  </div>

  <div class="page-body">
    <div class="grid grid-4 fade-in">
      <div class="card stat-card">
        <div class="stat-label">Bot 状态</div>
        <div class="stat-value" :style="{ color: store.statusColor }">{{ store.statusText }}</div>
        <div class="stat-desc">
          {{
            !store.botRunning
              ? '未启动'
              : store.botConnected
                ? store.connectedLabel
                : store.waitingLabel
          }}
        </div>
      </div>
      <div class="card stat-card">
        <div class="stat-label">已加载插件</div>
        <div class="stat-value" style="color: var(--blue)">{{ store.plugins.length }}</div>
        <div class="stat-desc">内置与外部插件总数</div>
      </div>
      <div class="card stat-card">
        <div class="stat-label">消息记录</div>
        <div class="stat-value" style="color: var(--text-primary)">
          {{ messageCountError ? '—' : formatNum(messageCount) }}
        </div>
        <div class="stat-desc">
          {{ messageCountError ? '消息数加载失败' : '数据库中保存的消息数' }}
        </div>
      </div>
      <div class="card stat-card">
        <div class="stat-label">LLM 模型</div>
        <div class="stat-value stat-value-model" style="color: var(--accent-light)">
          {{ store.config.llm?.model || '-' }}
        </div>
        <div class="stat-desc">
          {{ providerDesc[store.config.llm?.provider] || store.config.llm?.provider || '未配置' }}
        </div>
      </div>
    </div>

    <section class="card fade-in" aria-labelledby="cap-heading">
      <div class="card-header">
        <h2 id="cap-heading" class="card-title">核心能力状态</h2>
      </div>
      <ul class="cap-grid">
        <li v-for="item in capabilityItems" :key="item.key" class="cap-item">
          <div class="cap-item-head">
            <span class="cap-name">{{ item.name }}</span>
            <span class="tag" :class="item.active ? 'tag-perm' : 'tag-muted'">
              {{ item.active ? '已启用' : '未启用' }}
            </span>
          </div>
          <div class="cap-detail">{{ item.detail }}</div>
          <button
            v-if="item.actionLabel"
            type="button"
            class="btn btn-secondary btn-xs cap-action"
            @click="item.action"
          >
            {{ item.actionLabel }}
          </button>
        </li>
      </ul>
    </section>

    <div class="card fade-in">
      <div class="card-header">
        <h2 class="card-title">近 30 天 LLM 用量</h2>
        <button
          type="button"
          class="btn btn-secondary btn-sm"
          :disabled="usageLoading"
          @click="loadUsage"
        >
          <span style="display: inline-block" :class="{ spin: usageLoading }" aria-hidden="true"
            >↻</span
          >
          刷新
        </button>
      </div>
      <div v-if="usage" class="usage-summary">
        <div class="stat-card usage-metric">
          <div class="stat-label">总调用次数</div>
          <div class="stat-value" style="color: var(--blue)">
            {{ formatNum(usageSummary.calls) }}
          </div>
          <div class="stat-desc">近 {{ usage.days || 30 }} 天 LLM 调用总数</div>
        </div>
        <div class="stat-card usage-metric">
          <div class="stat-label">总 Token 用量</div>
          <div class="stat-value" style="color: var(--accent-light)">
            {{ formatNum(usageSummary.total_tokens) }}
          </div>
          <div class="stat-desc">
            prompt {{ formatNum(usageSummary.prompt_tokens) }} · completion
            {{ formatNum(usageSummary.completion_tokens) }}
          </div>
        </div>
      </div>
      <div v-if="usage && usageDaily.length === 0" class="empty-state">
        <div class="icon">▤</div>
        <div>近 30 天暂无用量数据</div>
      </div>
      <div v-else-if="usage" class="usage-chart">
        <div v-for="(d, i) in usageDaily" :key="d.date" class="usage-bar-wrap" :title="barTitle(d)">
          <div class="usage-bar" :style="{ height: barHeight(d) }" />
          <div class="usage-date">{{ showLabel(i) ? d.date.slice(5) : '' }}</div>
        </div>
      </div>
      <div v-else class="empty-state">
        <div class="icon">▤</div>
        <div>用量数据加载失败</div>
      </div>
    </div>

    <div class="grid grid-2 dashboard-split">
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">快捷操作</h2>
        </div>
        <div class="action-bar quick-actions">
          <button
            v-if="!store.botRunning"
            type="button"
            class="btn btn-success btn-sm"
            :disabled="store.loading"
            @click="store.startBot"
          >
            <span aria-hidden="true">▶</span> 启动 Bot
          </button>
          <button
            v-else
            type="button"
            class="btn btn-danger btn-sm"
            :disabled="store.loading"
            @click="store.stopBot"
          >
            <span aria-hidden="true">■</span> 停止 Bot
          </button>
          <button
            type="button"
            class="btn btn-secondary btn-sm"
            :disabled="store.loading || !store.botRunning"
            @click="store.restartBot"
          >
            <span style="display: inline-block" :class="{ spin: store.loading }" aria-hidden="true"
              >↻</span
            >
            重启 Bot
          </button>
        </div>
        <div class="hint-text">
          <template v-if="(store.currentInstance?.platform || 'onebot') === 'onebot'">
            <strong>OneBot 反向 WS 地址：</strong>ws://{{
              store.config.onebot?.host || '127.0.0.1'
            }}:{{ store.config.onebot?.port || 3001 }}<br />
            当前实例平台为 <strong>OneBot 11</strong>；请在协议端（如 LLBot / NapCat）中添加该反向
            WebSocket 连接。
          </template>
          <template v-else-if="(store.currentInstance?.platform || 'onebot') === 'onebot12'">
            <strong>OneBot 12 反向 WS 地址：</strong>ws://{{
              store.config.platforms?.onebot12?.host || '127.0.0.1'
            }}:{{ store.config.platforms?.onebot12?.port || 3002 }}<br />
            当前实例平台为 <strong>OneBot 12</strong>；请在支持 OneBot 12 的协议端（如 NapCat /
            Lagrange.OneBot）中添加该反向 WebSocket 连接。
          </template>
          <template v-else>
            <strong>当前实例平台：</strong>{{ store.currentInstance?.platform }}<br />
            当前实例未启用 OneBot 反向 WS，请前往「系统设置」配置对应平台适配器。
          </template>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h2 class="card-title">插件列表</h2>
        </div>
        <div v-if="store.plugins.length === 0" class="empty-state">
          <div class="icon" aria-hidden="true">◇</div>
          <div>暂无插件</div>
        </div>
        <ul v-else class="plugin-list">
          <li v-for="plugin in store.plugins" :key="plugin.name" class="plugin-row">
            <div class="plugin-row-head">
              <span class="plugin-row-name">{{ plugin.name }}</span>
              <span class="plugin-row-ver">v{{ plugin.version }}</span>
            </div>
            <div class="plugin-row-desc">{{ plugin.description || '无描述' }}</div>
          </li>
        </ul>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <h2 class="card-title">当前配置快照</h2>
      </div>
      <div class="grid grid-3 snapshot-grid">
        <div>
          <div class="snapshot-label">触发模式</div>
          <div class="snapshot-val">
            {{
              triggerDesc[store.config.bot?.trigger_mode] || store.config.bot?.trigger_mode || '-'
            }}
          </div>
        </div>
        <div>
          <div class="snapshot-label">API 地址</div>
          <div class="snapshot-val snapshot-mono">
            {{ store.config.llm?.api_url || '-' }}
          </div>
        </div>
        <div>
          <div class="snapshot-label">系统提示词</div>
          <div class="snapshot-val snapshot-muted">
            {{ store.config.llm?.system_prompt?.slice(0, 40) || '-'
            }}{{ (store.config.llm?.system_prompt?.length || 0) > 40 ? '...' : '' }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.stat-value-model {
  font-size: 20px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.usage-summary {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
  padding-bottom: 18px;
  margin-bottom: 18px;
  border-bottom: 1px solid var(--border-color);
}

@container (max-width: 520px) {
  .usage-summary {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
}

.usage-metric {
  min-width: 0;
}

.dashboard-split {
  align-items: start;
}

.quick-actions {
  justify-content: flex-start;
  margin-left: 0;
  margin-bottom: 16px;
}

.plugin-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.plugin-row {
  padding: 11px 0;
  border-bottom: 1px solid var(--border-color);
}

.plugin-row:first-child {
  padding-top: 0;
}

.plugin-row:last-child {
  padding-bottom: 0;
  border-bottom: none;
}

.plugin-row-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 3px;
}

.plugin-row-name {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.plugin-row-ver {
  font-size: var(--text-sm);
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}

.plugin-row-desc {
  font-size: var(--text-sm);
  color: var(--text-secondary);
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.snapshot-label {
  font-size: var(--text-sm);
  color: var(--text-muted);
  margin-bottom: 6px;
}

.snapshot-val {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
  overflow-wrap: anywhere;
}

.snapshot-mono {
  font-family: var(--font-mono);
  font-size: var(--text-sm);
}

.snapshot-muted {
  color: var(--text-secondary);
  font-weight: 500;
}

.usage-chart {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  min-height: 158px;
  padding: 18px 16px 12px;
  background:
    repeating-linear-gradient(
      to bottom,
      transparent 0,
      transparent 35px,
      rgba(186, 204, 224, 0.06) 35px,
      rgba(186, 204, 224, 0.06) 36px
    ),
    var(--bg-primary);
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  overflow-x: auto;
}

.usage-bar-wrap {
  flex: 1 1 16px;
  min-width: 12px;
  max-width: 44px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}

.usage-bar {
  width: 100%;
  max-width: 18px;
  border-radius: 3px 3px 0 0;
  background: linear-gradient(180deg, var(--blue), rgba(88, 196, 220, 0.32));
  transition: background-color 0.16s var(--ease-out);
}

.usage-bar-wrap:hover .usage-bar {
  background: var(--accent);
}

.usage-date {
  font-size: 11px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  height: 14px;
}

.cap-grid {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

@container (max-width: 780px) {
  .cap-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@container (max-width: 500px) {
  .cap-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

.cap-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 14px;
  border-radius: var(--radius-sm);
  background: var(--bg-primary);
  border: 1px solid var(--border-color);
  min-width: 0;
}

.cap-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.cap-name {
  font-size: var(--text-body);
  font-weight: 600;
  color: var(--text-primary);
}

.cap-detail {
  font-size: var(--text-sm);
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
  flex: 1;
}

.cap-action {
  align-self: flex-start;
}

.tag-muted {
  background: rgba(148, 163, 184, 0.12);
  color: var(--text-muted);
  border-color: rgba(148, 163, 184, 0.24);
}

.btn-xs {
  padding: 3px 9px;
  font-size: 12px;
}
</style>
