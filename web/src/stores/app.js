// Copyright (C) 2026 Zhou Zhe (aka luoqingci)
// SPDX-License-Identifier: GPL-3.0-or-later
// Additional terms under GPLv3 Section 7: see NOTICE

import { defineStore } from 'pinia';
import { ref, computed, reactive } from 'vue';
import { authHeaders, getApiKey, request, setApiKey } from '../api/request';

// 默认值逐项与后端 bot/config.py 的模型定义保持一致（漂移会导致首帧
// 渲染读到过时结构；新增配置字段时请同步此处）
const defaultConfig = {
  bot: {
    name: 'Qingci-Bot CE',
    super_admin: null,
    admin_users: [],
    trigger_mode: 'at',
    trigger_keywords: ['/bot', '/ai'],
    group_blacklist: [],
    user_blacklist: [],
    log_json: false,
  },
  llm: {
    provider: 'openai',
    api_url: 'https://api.openai.com/v1',
    api_key: '',
    model: 'gpt-4o-mini',
    max_tokens: 2048,
    temperature: 0.7,
    system_prompt: '你是一个友好、乐于助人的机器人助手。请用简洁、自然的中文回复。',
    personas: [],
    default_persona: '大肥鱼',
    max_history: 20,
    max_context_tokens: 8192,
    timeout: 60,
    num_retries: 2,
    enable_summary: false,
    enable_tools: false,
    max_tool_rounds: 5,
    mcp_servers: [],
    multimodal: {
      enabled: false,
      max_images: 4,
      max_bytes: 4 * 1024 * 1024,
      timeout: 15,
    },
    inject_capabilities: true,
  },
  onebot: {
    enabled: true,
    host: '127.0.0.1',
    port: 3001,
    access_token: '',
  },
  platforms: {
    telegram: {
      name: 'telegram',
      enabled: false,
      token: '',
      poll_interval: 1.0,
    },
    onebot12: {
      name: 'onebot12',
      enabled: false,
      host: '127.0.0.1',
      port: 3002,
      access_token: '',
    },
    qq: {
      name: 'qq',
      enabled: false,
      app_id: '',
      app_secret: '',
      sandbox: false,
    },
    feishu: {
      name: 'feishu',
      enabled: false,
      app_id: '',
      app_secret: '',
      domain: 'feishu',
      api_base: '',
    },
  },
  rate_limit: {
    enabled: false,
    daily_limit: 50,
    cooldown_seconds: 10,
  },
  filter: {
    enabled: false,
    words_file: 'data/sensitive_words.txt',
    exempt_admins: true,
  },
  scheduler: {
    enabled: true,
  },
  alert: {
    enabled: false,
    error_threshold: 5,
    cooldown_minutes: 10,
  },
  image: {
    enabled: false,
    model: 'dall-e-3',
    api_url: '',
    api_key: '',
  },
  voice: {
    enabled: false,
    reply_mode: 'reply_voice',
    max_tts_chars: 300,
    strip_markdown: true,
    send_text_fallback: true,
    transcode_onebot_silk: false,
    stt: {
      enabled: true,
      provider: 'openai',
      api_url: '',
      api_key: '',
      model: 'whisper-1',
      language: 'zh',
      timeout: 30,
      max_bytes: 10 * 1024 * 1024,
      model_dir: '',
      text_field: 'text',
    },
    tts: {
      enabled: true,
      provider: 'edge',
      voice: 'zh-CN-XiaoxiaoNeural',
      model: 'tts-1',
      api_url: '',
      api_key: '',
      speed: 1.0,
      rate: '+0%',
      pitch: '+0Hz',
      timeout: 30,
      ref_audio_path: '',
      prompt_text: '',
      prompt_lang: 'zh',
      text_lang: 'zh',
      reference_id: '',
    },
  },
  rag: {
    enabled: false,
    mode: 'keyword',
    embedding_model: '',
    embedding_api_url: '',
    embedding_api_key: '',
    top_k: 3,
    knowledge_dir: 'data/knowledge',
    chunk_size: 400,
    chunk_overlap: 50,
    max_inject_chars: 800,
    collection_name: 'qingci_knowledge',
    hybrid_alpha: 0.5,
    rrf_k: 60,
    include_global: true,
  },
  session_summary: {
    enabled: false,
    keep_recent_turns: 3,
    max_messages: 20,
    max_tokens: 4096,
    summary_max_tokens: 512,
  },
  log: {
    usage_tracking: true,
    run_log_enabled: true,
  },
  api_key: '',
};

function deepMerge(target, source) {
  for (const key of Object.keys(source)) {
    if (source[key] && typeof source[key] === 'object' && !Array.isArray(source[key])) {
      if (!target[key] || typeof target[key] !== 'object') {
        target[key] = {};
      }
      deepMerge(target[key], source[key]);
    } else {
      target[key] = source[key];
    }
  }
  return target;
}

export const useAppStore = defineStore('app', () => {
  const botRunning = ref(false);
  const botConnected = ref(false);
  const platforms = ref([]);
  const plugins = ref([]);
  const memoryStatus = ref(null);
  const capabilities = ref(null);
  const config = reactive(structuredClone(defaultConfig));
  const llmPresets = ref({});
  const logs = ref([]);
  const loading = ref(false);
  const error = ref('');
  const configLoaded = ref(false);
  const instances = ref([]);
  // 实例根目录的绝对路径（后端 /api/instances/root 返回），用于在页面上直接告诉用户数据在哪
  const instancesRoot = ref('');
  const appVersion = ref('');

  // 当前运行中的实例（用于仪表盘等页面按平台展示提示）
  const currentInstance = computed(() => instances.value.find((i) => i.running) || null);

  // 主平台是否 OneBot 系（v11 / v12）：这类实例走反向 WebSocket，对端的
  // 习惯叫法是「协议端」（NapCat / LLBot 等）；QQ 官方机器人 / Telegram
  // 是框架主动外连的适配器，叫「协议端」会让人找错地方。文案随实例切换。
  const isOnebotMain = computed(() => {
    const p = currentInstance.value?.platform || 'onebot';
    return p === 'onebot' || p === 'onebot12';
  });

  const statusText = computed(() => {
    if (!botRunning.value) return '未启动';
    if (!botConnected.value) return isOnebotMain.value ? '等待协议端连接' : '等待平台连接';
    return '运行中';
  });

  const statusColor = computed(() => {
    if (!botRunning.value) return '#6b7280';
    if (!botConnected.value) return '#f59e0b';
    return '#10b981';
  });

  // 仪表盘 Bot 状态卡片副文案：与 statusText 用同一套平台区分逻辑
  const connectedLabel = computed(() => (isOnebotMain.value ? '协议端已连接' : '平台已连接'));
  const waitingLabel = computed(() => (isOnebotMain.value ? '等待协议端连接' : '等待平台连接'));

  async function apiFetch(url, options = {}) {
    // 统一由独立 API 层处理（鉴权头注入 / JSON 解析 / 401 跳转）；
    // 不在此处写入 store.error，避免与调用方自身的错误 Toast 重复弹出
    return await request(url, options);
  }

  async function fetchStatus() {
    try {
      const data = await apiFetch('/api/bot/status');
      botRunning.value = data.running;
      botConnected.value = data.connected;
      appVersion.value = data.version || '';
      platforms.value = data.platforms || [];
      plugins.value = data.plugins || [];
      memoryStatus.value = data.memory || null;
      capabilities.value = data.capabilities || null;
      error.value = '';
      return true;
    } catch (e) {
      // 拉取失败时保留上次 botRunning/botConnected 状态，避免轮询抖动误报"未启动"
      if (!error.value) error.value = e.message;
      return false;
    }
  }

  async function fetchConfig() {
    try {
      const data = await apiFetch('/api/config');
      deepMerge(config, data);
      configLoaded.value = true;
      error.value = '';
    } catch (e) {
      console.warn('fetchConfig failed:', e.message);
    }
  }

  async function fetchLLMPresets() {
    try {
      const data = await apiFetch('/api/config/llm/presets');
      llmPresets.value = data.presets || {};
    } catch (e) {
      console.warn('fetchLLMPresets failed:', e.message);
    }
  }

  async function startBot() {
    loading.value = true;
    error.value = '';
    try {
      await apiFetch('/api/bot/start', { method: 'POST' });
      await fetchStatus();
    } catch (e) {
      error.value = e.message;
    } finally {
      loading.value = false;
    }
  }

  async function stopBot() {
    loading.value = true;
    error.value = '';
    try {
      await apiFetch('/api/bot/stop', { method: 'POST' });
      await fetchStatus();
    } catch (e) {
      error.value = e.message;
    } finally {
      loading.value = false;
    }
  }

  async function restartBot() {
    loading.value = true;
    error.value = '';
    try {
      await apiFetch('/api/bot/restart', { method: 'POST' });
      await fetchStatus();
    } catch (e) {
      error.value = e.message;
    } finally {
      loading.value = false;
    }
  }

  async function saveConfig(newConfig) {
    await apiFetch('/api/config', {
      method: 'PUT',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(newConfig),
    });
    await fetchConfig();
  }

  async function testLLM(cfg) {
    return await apiFetch('/api/config/llm/test', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(cfg),
    });
  }

  async function fetchLLMModels(cfg) {
    return await apiFetch('/api/config/llm/models', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(cfg),
    });
  }

  async function fetchLogs(keyword = '', limit = 50, offset = 0) {
    const params = new URLSearchParams({
      keyword,
      limit: String(limit),
      offset: String(offset),
    });
    logs.value = await apiFetch(`/api/log/messages?${params}`);
  }

  // 分页追加查询（消息日志「加载更多」）：不替换 logs，由调用方决定如何合并
  async function searchMessages(keyword = '', limit = 50, offset = 0) {
    const params = new URLSearchParams({
      keyword,
      limit: String(limit),
      offset: String(offset),
    });
    return apiFetch(`/api/log/messages?${params}`);
  }

  async function fetchMessageCount() {
    return await apiFetch('/api/log/messages/count');
  }

  function addLog(log) {
    logs.value.unshift(log);
    if (logs.value.length > 200) logs.value.pop();
  }

  // ---- 实例管理 ----

  async function fetchInstances() {
    try {
      instances.value = (await apiFetch('/api/instances')) || [];
      error.value = '';
    } catch (e) {
      console.warn('fetchInstances failed:', e.message);
    }
  }

  async function fetchInstancesRoot() {
    try {
      const data = await apiFetch('/api/instances/root');
      instancesRoot.value = data?.path || '';
    } catch (e) {
      console.warn('fetchInstancesRoot failed:', e.message);
    }
  }

  async function createInstance(payload) {
    const inst = await apiFetch('/api/instances', {
      method: 'POST',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    });
    await fetchInstances();
    return inst;
  }

  async function deleteInstance(name) {
    await apiFetch(`/api/instances/${encodeURIComponent(name)}`, { method: 'DELETE' });
    await fetchInstances();
  }

  async function renameInstance(name, newName) {
    const inst = await apiFetch(`/api/instances/${encodeURIComponent(name)}`, {
      method: 'PUT',
      headers: authHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ new_name: newName }),
    });
    await fetchInstances();
    return inst;
  }

  function switchInstance(name) {
    // 触发后端重启进程到目标实例；当前连接将断开，页面随之刷新。
    // 返回 Promise 供调用方在发起时提示、失败时报错（页面随进程重启销毁，成功无需处理）。
    return apiFetch(`/api/instances/${encodeURIComponent(name)}/start`, { method: 'POST' });
  }

  return {
    botRunning,
    botConnected,
    platforms,
    plugins,
    memoryStatus,
    capabilities,
    config,
    llmPresets,
    logs,
    loading,
    error,
    configLoaded,
    instances,
    instancesRoot,
    fetchInstancesRoot,
    appVersion,
    statusText,
    statusColor,
    connectedLabel,
    waitingLabel,
    currentInstance,
    fetchStatus,
    fetchConfig,
    fetchLLMPresets,
    startBot,
    stopBot,
    restartBot,
    saveConfig,
    testLLM,
    fetchLLMModels,
    fetchLogs,
    searchMessages,
    fetchMessageCount,
    addLog,
    fetchInstances,
    createInstance,
    deleteInstance,
    renameInstance,
    switchInstance,
    apiFetch,
    getApiKey,
    setApiKey,
  };
});
