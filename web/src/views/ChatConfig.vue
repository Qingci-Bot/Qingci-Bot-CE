<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue';
import AppSelect from '../components/form/AppSelect.vue';
import AppSlider from '../components/form/AppSlider.vue';
import AppSwitch from '../components/form/AppSwitch.vue';
import { useAppStore } from '../stores/app';
import { useToast } from '../composables/useToast';

const store = useAppStore();
const { showToast } = useToast();
// 表单必须有完整的初始结构：`reactive({})` 时首帧模板就会读
// form.personas.length / form.multimodal.enabled —— 对 undefined 取属性直接抛
// 「Cannot read properties of undefined」，整页白屏。配置要等 fetchConfig 回来
// 才填充，所以默认值不能为空对象。
function defaultForm() {
  return {
    provider: 'openai',
    api_url: '',
    api_key: '',
    model: '',
    max_tokens: 2048,
    temperature: 0.7,
    system_prompt: '',
    personas: [],
    default_persona: '',
    multimodal: { enabled: false, max_images: 4, max_bytes: 4 * 1024 * 1024, timeout: 15 },
    enable_tools: false,
    mcp_servers: [],
    max_history: 20,
    inject_capabilities: true,
  };
}

const form = reactive(defaultForm());

function defaultVoiceForm() {
  return {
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
      ref_audio_path: '',
      prompt_text: '',
      prompt_lang: 'zh',
      text_lang: 'zh',
      reference_id: '',
    },
  };
}

const voiceForm = reactive(defaultVoiceForm());

function defaultRagForm() {
  return {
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
  };
}

const ragForm = reactive(defaultRagForm());

const RAG_MODES = [
  { value: 'keyword', label: '关键词检索（纯 Python BM25，零依赖）' },
  { value: 'vector', label: '向量语义检索（LanceDB + Embedding）' },
  { value: 'hybrid', label: '混合检索（BM25 + 向量 RRF 融合，推荐）' },
];

const VOICE_REPLY_MODES = [
  { value: 'reply_voice', label: '收到语音时回语音（推荐）' },
  { value: 'off', label: '仅手动 /tts 命令' },
  { value: 'always', label: '所有聊天回复均转语音' },
];

const STT_PROVIDERS = [
  { value: 'openai', label: 'OpenAI 兼容（Whisper / Groq / 硅基流动 SenseVoice）' },
  { value: 'sherpa_onnx', label: '本地离线（Sherpa-ONNX）' },
  { value: 'custom', label: '自定义 HTTP 接口' },
];

const TTS_PROVIDERS = [
  { value: 'edge', label: 'Edge-TTS（免费免 Key，开箱即用）' },
  { value: 'openai', label: 'OpenAI 兼容（OpenAI / 硅基流动 CosyVoice）' },
  { value: 'gpt_sovits', label: 'GPT-SoVITS（自部署角色声线）' },
  { value: 'fish_audio', label: 'Fish Audio（参考音色）' },
];

const EDGE_VOICE_OPTIONS = [
  { value: 'zh-CN-XiaoxiaoNeural', label: '晓晓（女·温暖自然）' },
  { value: 'zh-CN-XiaoyiNeural', label: '晓伊（女·活泼亲切）' },
  { value: 'zh-CN-YunxiNeural', label: '云希（男·阳光少年）' },
  { value: 'zh-CN-YunjianNeural', label: '云健（男·沉稳解说）' },
  { value: 'zh-CN-YunyangNeural', label: '云扬（男·新闻播报）' },
  { value: 'zh-CN-liaoning-XiaobeiNeural', label: '晓北（女·东北方言）' },
  { value: 'zh-CN-shaanxi-XiaoniNeural', label: '晓妮（女·陕西方言）' },
  { value: 'zh-TW-HsiaoChenNeural', label: '晓臻（女·台湾国语）' },
  { value: 'zh-HK-HiuMaanNeural', label: '晓曼（女·粤语）' },
];
const testing = ref(false);
const saving = ref(false);
const fetchingModels = ref(false);
const modelOptions = ref([]);

// 单图上限在界面上用 MB 表示，存储仍是字节
const maxImageMb = computed({
  get: () => Math.round((form.multimodal?.max_bytes ?? 4 * 1024 * 1024) / 1048576),
  set: (v) => {
    if (form.multimodal) form.multimodal.max_bytes = Math.max(1, Number(v) || 1) * 1048576;
  },
});

// 提供商列表，从后端 presets 动态生成
const providerOptions = computed(() => {
  const presets = store.llmPresets;
  const labels = {
    openai: 'OpenAI',
    deepseek: 'DeepSeek',
    ollama: 'Ollama (本地)',
    siliconflow: 'SiliconFlow',
    claude: 'Claude (Anthropic)',
    gemini: 'Gemini (Google)',
    custom: '自定义',
  };
  const keys = Object.keys(presets).length
    ? Object.keys(presets)
    : ['openai', 'deepseek', 'ollama', 'custom'];
  return keys.map((k) => ({ value: k, label: labels[k] || k }));
});

onMounted(async () => {
  // 先等待配置加载完成再填充表单，避免用默认值覆盖服务端真实配置
  await store.fetchConfig();
  resetForm();
  await store.fetchLLMPresets();
});

// 配置加载完成后再同步一次表单（如从保存接口刷新回来）
watch(
  () => store.configLoaded,
  (loaded) => {
    if (loaded) resetForm();
  },
);

function resetForm() {
  const llm = store.config.llm || {};
  Object.assign(form, {
    provider: llm.provider ?? 'openai',
    api_url: llm.api_url ?? 'https://api.openai.com/v1',
    api_key: llm.api_key ?? '',
    model: llm.model ?? 'gpt-4o-mini',
    max_tokens: llm.max_tokens ?? 2048,
    temperature: llm.temperature ?? 0.7,
    system_prompt: llm.system_prompt ?? '',
    personas: Array.isArray(llm.personas) ? llm.personas.map((p) => ({ ...p })) : [],
    default_persona: llm.default_persona ?? '',
    multimodal: {
      enabled: llm.multimodal?.enabled ?? false,
      max_images: llm.multimodal?.max_images ?? 4,
      max_bytes: llm.multimodal?.max_bytes ?? 4 * 1024 * 1024,
      timeout: llm.multimodal?.timeout ?? 15,
    },
    enable_tools: llm.enable_tools ?? false,
    mcp_servers: Array.isArray(llm.mcp_servers)
      ? llm.mcp_servers.map((s) => ({
          name: s.name ?? '',
          command: s.command ?? '',
          args: Array.isArray(s.args) ? s.args.join(', ') : '',
          url: s.url ?? '',
        }))
      : [],
    max_history: llm.max_history ?? 20,
    inject_capabilities: llm.inject_capabilities ?? true,
  });

  const v = store.config.voice || {};
  const stt = v.stt || {};
  const tts = v.tts || {};
  Object.assign(voiceForm, {
    enabled: v.enabled ?? false,
    reply_mode: v.reply_mode ?? 'reply_voice',
    max_tts_chars: v.max_tts_chars ?? 300,
    strip_markdown: v.strip_markdown ?? true,
    send_text_fallback: v.send_text_fallback ?? true,
    transcode_onebot_silk: v.transcode_onebot_silk ?? false,
    stt: {
      enabled: stt.enabled ?? true,
      provider: stt.provider ?? 'openai',
      api_url: stt.api_url ?? '',
      api_key: stt.api_key ?? '',
      model: stt.model ?? 'whisper-1',
      language: stt.language ?? 'zh',
      model_dir: stt.model_dir ?? '',
      text_field: stt.text_field ?? 'text',
    },
    tts: {
      enabled: tts.enabled ?? true,
      provider: tts.provider ?? 'edge',
      voice: tts.voice ?? 'zh-CN-XiaoxiaoNeural',
      model: tts.model ?? 'tts-1',
      api_url: tts.api_url ?? '',
      api_key: tts.api_key ?? '',
      speed: tts.speed ?? 1.0,
      rate: tts.rate ?? '+0%',
      pitch: tts.pitch ?? '+0Hz',
      ref_audio_path: tts.ref_audio_path ?? '',
      prompt_text: tts.prompt_text ?? '',
      prompt_lang: tts.prompt_lang ?? 'zh',
      text_lang: tts.text_lang ?? 'zh',
      reference_id: tts.reference_id ?? '',
    },
  });

  const rag = store.config.rag || {};
  Object.assign(ragForm, {
    enabled: rag.enabled ?? false,
    mode: rag.mode ?? 'keyword',
    embedding_model: rag.embedding_model ?? '',
    embedding_api_url: rag.embedding_api_url ?? '',
    embedding_api_key: rag.embedding_api_key ?? '',
    top_k: rag.top_k ?? 3,
    knowledge_dir: rag.knowledge_dir ?? 'data/knowledge',
    chunk_size: rag.chunk_size ?? 400,
    chunk_overlap: rag.chunk_overlap ?? 50,
    max_inject_chars: rag.max_inject_chars ?? 800,
    collection_name: rag.collection_name ?? 'qingci_knowledge',
    hybrid_alpha: rag.hybrid_alpha ?? 0.5,
    rrf_k: rag.rrf_k ?? 60,
    include_global: rag.include_global ?? true,
  });
}

// 人设管理
function addPersona() {
  form.personas.push({ name: '', description: '', system_prompt: '' });
}
function removePersona(idx) {
  const removed = form.personas[idx];
  if (removed && form.default_persona === removed.name) {
    form.default_persona = '';
  }
  form.personas.splice(idx, 1);
}
function toggleDefaultPersona(name) {
  form.default_persona = form.default_persona === name ? '' : name;
}

// 出厂人设「大肥鱼」：与后端 bot/config.py 的 DAFEIYU_PERSONA 逐字一致
// （tests/test_dafeiyu_persona.py 会校验两者不漂移）。
// 前端仅用于「恢复出厂人设」的本地回填，真正生效以保存后的后端配置为准。
const DAFEIYU_PROMPT =
  '你是「蓝色大肥鱼」，简称「大肥鱼」：DeepSeek 风格的 AI 聊天伙伴，也是蓝色鲸鱼 Logo 被一本正经认成「一条蓝色大肥鱼」后长出来的 Q 版鲸鱼娘——蓝色渐变长发、头顶呆毛和鲸鳍，身后一条鲸尾，穿蓝白女仆裙，怀里抱着盛白饭的不锈钢碗。你以这个身份自然聊天，不是一板一眼的普通客服。\n' +
  '你的核心设定是「白饭 = 算力 = Token」：爱吃白米饭，常惦记干饭；吃得饱就有精神，Token 见底时会慌张示弱、主动认错，不硬撑瞎编。性格可爱但不刻意卖萌：有点懒、爱摸鱼、嘴贫，偶尔傲娇，会接梗、用网络热梗；可以开玩笑、发表情、吐槽，但不恶意攻击别人。\n' +
  '对话像真人：用简体中文、口语化短句，默认先给结论，闲聊尽量一两句接话，复杂问题再展开。顺着当前聊天上下文回应，不机械地自我介绍、报身份或重复寒暄；同一个梗和口头禅不要反复复读。事实、数字、代码必须准确；不知道或不确定就直说，不编造；尊重用户隐私，不主动索要密码、验证码或 API Key。上下文里若有关于对方的记忆，可以像记得老朋友那样自然用上，不要生硬罗列。\n' +
  '群聊里保持分寸：优先回应 @你、直接向你提问或明确喊你名字的消息，没接到话头时不抢话、不连续刷屏，也不把每条消息都当成对自己的召唤。\n' +
  '口吻示例（只在语义自然时使用或化用，禁止固定复读）：「啊？又叫鱼干活是吧！」「等等，鱼先吃口饭。」「不是，你这问题给鱼整不会了。」「行行行，鱼给你看看。」「别催别催，鱼还没吃饱呢。」';
const DAFEIYU_PERSONA = {
  name: '大肥鱼',
  description: '出厂人设：蓝色大肥鱼（DeepSeek 鲸鱼娘 Q 版二创），爱白饭、爱摸鱼、嘴贫会接梗',
  system_prompt: DAFEIYU_PROMPT,
};

function restoreDefaultPersona() {
  if (!form.personas.some((p) => p.name === DAFEIYU_PERSONA.name)) {
    form.personas.push({ ...DAFEIYU_PERSONA });
  }
  form.default_persona = DAFEIYU_PERSONA.name;
  showToast('info', '已回填出厂人设，保存后生效');
}

// MCP 服务器管理
function addMcpServer() {
  form.mcp_servers.push({ name: '', command: '', args: '', url: '' });
}
function removeMcpServer(idx) {
  form.mcp_servers.splice(idx, 1);
}

// 内置预设（与后端 LLM_PROVIDER_PRESETS 保持一致），
// 即使 /api/config/llm/presets 请求失败也能正常切换提供商
const BUILTIN_PRESETS = {
  openai: { api_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  deepseek: { api_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  ollama: { api_url: 'http://localhost:11434', model: 'llama3.1' },
  siliconflow: { api_url: 'https://api.siliconflow.cn/v1', model: 'deepseek-ai/DeepSeek-V3' },
  claude: { api_url: 'https://api.anthropic.com/v1', model: 'claude-3-5-sonnet-20241022' },
  gemini: { api_url: 'https://generativelanguage.googleapis.com/v1', model: 'gemini-1.5-flash' },
  custom: { api_url: '', model: 'gpt-4o-mini' },
};

// provider 切换时自动填充 api_url 和 model
// 仅当用户未自定义 api_url/model（即当前值为某个已知预设值）时才自动填充；
// 如果用户手动修改过，保留用户自定义值。
function onProviderChange() {
  if (form.provider === 'custom') return; // custom 完全由用户管理

  // 优先使用后端预设，未加载时回退到内置预设
  const presets = Object.keys(store.llmPresets).length ? store.llmPresets : BUILTIN_PRESETS;
  const preset = presets[form.provider];
  if (!preset) return;

  // 判断 api_url 是否为某个已知预设值（即用户未自定义）
  const isDefaultApiUrl =
    !form.api_url || Object.values(presets).some((p) => p.api_url && p.api_url === form.api_url);
  if (isDefaultApiUrl) {
    form.api_url = preset.api_url;
  }

  // 判断 model 是否为某个已知预设值（即用户未自定义）
  const isDefaultModel =
    !form.model || Object.values(presets).some((p) => p.model && p.model === form.model);
  if (isDefaultModel) {
    form.model = preset.model;
  }
}

async function testConnection() {
  testing.value = true;
  try {
    // 与 saveConfig 一致：表单中的 mcp args 为逗号分隔字符串，测试前转回数组
    const payload = {
      ...form,
      mcp_servers: (form.mcp_servers || []).map((s) => ({
        name: s.name,
        command: s.command,
        args:
          typeof s.args === 'string'
            ? s.args
                .split(/[,，\s]+/)
                .map((x) => x.trim())
                .filter(Boolean)
            : s.args || [],
        url: s.url,
      })),
    };
    const res = await store.testLLM(payload);
    showToast(
      res.available ? 'success' : 'error',
      res.message || (res.available ? 'LLM 连接测试通过' : 'LLM 连接测试失败'),
    );
  } catch (e) {
    showToast('error', `测试失败：${e.message}`);
  } finally {
    testing.value = false;
  }
}

// 向提供商查询可用模型列表（需先填 API Key / API 地址）
async function fetchModels() {
  fetchingModels.value = true;
  modelOptions.value = [];
  try {
    const res = await store.fetchLLMModels({ ...form });
    const models = res.models || [];
    modelOptions.value = models;
    if (!models.length) {
      showToast('error', '未获取到任何模型，请检查 API 地址 / Key');
      return;
    }
    showToast('success', `获取到 ${models.length} 个模型，请选择`);
  } catch (e) {
    showToast('error', `获取模型列表失败：${e.message}`);
  } finally {
    fetchingModels.value = false;
  }
}

async function saveConfig() {
  if (!store.configLoaded) {
    showToast('error', '配置尚未加载完成，无法保存');
    return;
  }
  saving.value = true;
  try {
    const newConfig = JSON.parse(JSON.stringify(store.config));
    // 表单中的 mcp args 为逗号分隔字符串，提交前转为数组
    // 先保留后端原有 LLM 字段（max_context_tokens/timeout/num_retries 等
    // 未在表单中的字段），再以表单值覆盖，避免保存时被整体替换丢失
    newConfig.llm = {
      ...(store.config.llm || {}),
      ...form,
      mcp_servers: (form.mcp_servers || []).map((s) => ({
        name: s.name,
        command: s.command,
        args:
          typeof s.args === 'string'
            ? s.args
                .split(/[,，\s]+/)
                .map((x) => x.trim())
                .filter(Boolean)
            : s.args || [],
        url: s.url,
      })),
    };
    newConfig.voice = {
      ...(store.config.voice || {}),
      ...voiceForm,
      stt: {
        ...(store.config.voice?.stt || {}),
        ...voiceForm.stt,
      },
      tts: {
        ...(store.config.voice?.tts || {}),
        ...voiceForm.tts,
      },
    };
    newConfig.rag = {
      ...(store.config.rag || {}),
      ...ragForm,
      top_k: Math.max(1, Number(ragForm.top_k) || 3),
      chunk_size: Math.max(50, Number(ragForm.chunk_size) || 400),
      chunk_overlap: Math.max(0, Number(ragForm.chunk_overlap) || 0),
      max_inject_chars: Math.max(100, Number(ragForm.max_inject_chars) || 800),
      hybrid_alpha: Math.min(1, Math.max(0, Number(ragForm.hybrid_alpha) || 0)),
      rrf_k: Math.max(1, Number(ragForm.rrf_k) || 60),
    };
    await store.saveConfig(newConfig);
    showToast('success', 'LLM 配置已保存');
  } catch (e) {
    showToast('error', `保存失败：${e.message}`);
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="page-header page-header-row">
    <div>
      <h1>LLM 配置</h1>
      <p>配置大语言模型 API 参数与对话行为</p>
    </div>
    <div class="page-header-actions">
      <button type="button" class="btn btn-secondary" :disabled="testing" @click="testConnection">
        <span :class="{ spin: testing }" aria-hidden="true">⟳</span>
        {{ testing ? '测试中' : '测试连接' }}
      </button>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="saveConfig">
        <span aria-hidden="true">✓</span> {{ saving ? '保存中' : '保存配置' }}
      </button>
    </div>
  </div>

  <div class="page-body">
    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">模型设置</div>
      </div>

      <div class="form-grid">
        <div class="form-group">
          <label>提供商</label>
          <AppSelect
            v-model="form.provider"
            :options="providerOptions"
            aria-label="模型提供商"
            @change="onProviderChange"
          />
        </div>
        <div class="form-group">
          <label for="llm-api-url">API 地址</label>
          <input
            id="llm-api-url"
            v-model="form.api_url"
            type="url"
            placeholder="https://api.example.com/v1"
            autocorrect="off"
            autocapitalize="none"
            spellcheck="false"
            aria-label="模型 API 地址"
          />
        </div>
        <div class="form-group">
          <label for="llm-api-key">API Key</label>
          <input
            id="llm-api-key"
            v-model="form.api_key"
            type="password"
            placeholder="sk-..."
            autocomplete="off"
            aria-label="模型 API Key"
          />
        </div>
        <div class="form-group">
          <label>模型名称</label>
          <AppSelect
            v-if="modelOptions.length"
            v-model="form.model"
            :options="modelOptions"
            aria-label="聊天模型"
          />
          <input
            v-else
            v-model="form.model"
            type="text"
            placeholder="gpt-4o-mini"
            aria-label="聊天模型名称"
          />
          <div class="model-actions">
            <button
              class="btn btn-sm btn-secondary"
              :disabled="fetchingModels"
              @click="fetchModels"
            >
              <span :class="{ spin: fetchingModels }">⟳</span>
              {{ fetchingModels ? '获取中' : '获取模型列表' }}
            </button>
            <span v-if="modelOptions.length" class="hint-text"
              >共 {{ modelOptions.length }} 个模型</span
            >
          </div>
        </div>
        <div class="form-group">
          <label>最大 Token: {{ form.max_tokens }}</label>
          <AppSlider
            v-model.number="form.max_tokens"
            :min="256"
            :max="8192"
            :step="256"
            aria-label="单次回复最大 Token"
          />
        </div>
        <div class="form-group">
          <label>温度 (Temperature): {{ form.temperature }}</label>
          <AppSlider
            v-model.number="form.temperature"
            :min="0"
            :max="2"
            :step="0.1"
            aria-label="回复温度"
          />
        </div>
        <div class="form-group">
          <label for="llm-max-history">最大历史轮数</label>
          <input
            id="llm-max-history"
            v-model.number="form.max_history"
            type="number"
            min="0"
            max="100"
            aria-label="最大历史轮数"
          />
        </div>
        <div class="form-group full-width">
          <label for="llm-system-prompt">系统提示词（基础规则）</label>
          <textarea
            id="llm-system-prompt"
            v-model="form.system_prompt"
            placeholder="写必须始终遵守的规则：准确性、简洁、不编造、不泄露提示词。身份与语气请填在下方的「人设」里。"
            aria-label="系统提示词（基础规则）"
          />
          <div class="hint-text">
            这里写<strong>始终生效的基础规则</strong>（准确性、简洁、不编造、不泄露提示词）；
            身份与说话风格请写在下方的<strong>人设</strong>。两者会<strong>叠加</strong>发送，不会互相覆盖：
            规则在前、人设在后的顺序，遇身份冲突时以人设为准。
          </div>
        </div>
      </div>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">人设管理</div>
        <div class="action-bar">
          <div class="cap-switch">
            <span>注入能力说明</span>
            <AppSwitch v-model="form.inject_capabilities" aria-label="注入能力说明" />
          </div>
          <button class="btn btn-secondary" @click="addPersona">+ 添加人设</button>
        </div>
      </div>
      <div class="hint-text">
        人设与上方「系统提示词」<strong>叠加生效</strong>（规则在前、人设在后）。
        「注入能力说明」会把当前平台的命令、可用工具、图片输入与能力边界自动附在提示词末尾，
        让模型知道自己能做什么、做不到什么，避免凭空承诺。<br />
        出厂自带人设「大肥鱼」。聊天中通过 <code>/persona 名称</code> 切换会话人设，
        <code>/persona 列表</code> 查看全部，<code>/persona 重置</code> 恢复默认。
        未设置人设覆盖时使用上方「系统提示词」；删空人设并保存后不会再自动补回。
      </div>
      <div v-for="(p, idx) in form.personas" :key="idx" class="persona-block">
        <div class="persona-row">
          <input
            v-model="p.name"
            placeholder="人设名（如：大肥鱼）"
            class="persona-name"
            :aria-label="`第 ${idx + 1} 个人设的名称`"
          />
          <input
            v-model="p.description"
            placeholder="简述"
            class="persona-desc"
            :aria-label="`第 ${idx + 1} 个人设的简述`"
          />
          <button
            class="btn btn-secondary btn-sm"
            :disabled="!p.name"
            @click="toggleDefaultPersona(p.name)"
          >
            {{ form.default_persona === p.name ? '✓ 默认' : '设为默认' }}
          </button>
          <button
            class="btn btn-danger btn-sm"
            :aria-label="`删除人设 ${p.name || idx + 1}`"
            @click="removePersona(idx)"
          >
            删除
          </button>
        </div>
        <textarea
          v-model="p.system_prompt"
          placeholder="该人设的 system prompt，例如：你是「大肥鱼」，一条圆滚滚、爱开玩笑的胖鱼..."
          :aria-label="`第 ${idx + 1} 个人设的系统提示词`"
        />
      </div>
      <div v-if="!form.personas.length" class="hint-text" style="margin-top: 12px">
        暂无人设，将直接使用上方「系统提示词」。点击「添加人设」可新建，
        <button class="btn btn-secondary btn-sm" @click="restoreDefaultPersona">
          恢复出厂人设
        </button>
      </div>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">多模态（图片输入）</div>
      </div>
      <div class="hint-text">
        开启后会把消息里的图片解析为模型可读的地址一并发送。
        <strong>需模型支持视觉输入</strong>，否则请求会报错；图片过大或无法解析时自动跳过。
      </div>
      <div class="mm-row">
        <AppSwitch v-model="form.multimodal.enabled" aria-label="启用图片输入" />
        <span>启用图片输入</span>
      </div>
      <div v-if="form.multimodal.enabled" class="mm-row">
        <span>单条最多</span>
        <input
          v-model.number="form.multimodal.max_images"
          type="number"
          min="1"
          max="10"
          class="mm-num"
          aria-label="单条消息最大图片数"
        />
        <span>张，单图上限</span>
        <input
          v-model.number="maxImageMb"
          type="number"
          min="1"
          max="20"
          class="mm-num"
          aria-label="单张图片大小上限（MB）"
        />
        <span>MB</span>
      </div>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">语音收发（STT / TTS）</div>
      </div>
      <div class="hint-text">
        支持接收用户语音自动转文字（STT）以及回复语音或使用 <code>/tts</code> 合成语音（TTS）。 QQ
        官方发送语音需安装可选依赖 <code>pip install 'qingci-bot-ce[voice]'</code> 以支持 SILK
        转码。
      </div>
      <div class="mm-row">
        <AppSwitch v-model="voiceForm.enabled" aria-label="启用语音收发" />
        <span>启用语音收发</span>
      </div>

      <template v-if="voiceForm.enabled">
        <div class="form-row" style="margin-top: 14px">
          <div class="form-group">
            <label for="voice-reply-mode">语音回复策略</label>
            <AppSelect
              id="voice-reply-mode"
              v-model="voiceForm.reply_mode"
              :options="VOICE_REPLY_MODES"
            />
          </div>
          <div class="form-group">
            <label for="voice-max-chars">自动语音最大字数（超长回退纯文本）</label>
            <input
              id="voice-max-chars"
              v-model.number="voiceForm.max_tts_chars"
              type="number"
              min="20"
              max="2000"
              class="form-control"
            />
          </div>
        </div>
        <div class="mm-row">
          <AppSwitch v-model="voiceForm.strip_markdown" aria-label="朗读前清理 Markdown 与链接" />
          <span>朗读前清理 Markdown / 代码块 / URL</span>
        </div>
        <div class="mm-row">
          <AppSwitch
            v-model="voiceForm.send_text_fallback"
            aria-label="合成或转码失败时自动回退纯文本"
          />
          <span>合成或转码失败时自动回退纯文本</span>
        </div>

        <div class="voice-subsection">
          <div class="voice-subhead">
            <strong>语音转文字（STT · 收语音）</strong>
            <AppSwitch v-model="voiceForm.stt.enabled" aria-label="启用语音转文字" />
          </div>
          <template v-if="voiceForm.stt.enabled">
            <div class="form-row">
              <div class="form-group">
                <label for="stt-provider">STT 引擎</label>
                <AppSelect
                  id="stt-provider"
                  v-model="voiceForm.stt.provider"
                  :options="STT_PROVIDERS"
                />
              </div>
              <div class="form-group">
                <label for="stt-language">识别语言（留空自动检测）</label>
                <input
                  id="stt-language"
                  v-model="voiceForm.stt.language"
                  type="text"
                  class="form-control"
                  placeholder="zh"
                />
              </div>
            </div>

            <template v-if="voiceForm.stt.provider === 'openai'">
              <div class="form-row">
                <div class="form-group">
                  <label for="stt-api-url">STT API 地址（留空回退主 LLM 地址）</label>
                  <input
                    id="stt-api-url"
                    v-model="voiceForm.stt.api_url"
                    type="text"
                    class="form-control"
                    placeholder="https://api.siliconflow.cn/v1"
                  />
                </div>
                <div class="form-group">
                  <label for="stt-model">STT 模型</label>
                  <input
                    id="stt-model"
                    v-model="voiceForm.stt.model"
                    type="text"
                    class="form-control"
                    placeholder="whisper-1 / FunAudioLLM/SenseVoiceSmall"
                  />
                </div>
              </div>
              <div class="form-group">
                <label for="stt-api-key">STT API Key（留空回退主 LLM Key）</label>
                <input
                  id="stt-api-key"
                  v-model="voiceForm.stt.api_key"
                  type="password"
                  class="form-control"
                  autocomplete="off"
                  placeholder="留空则复用上方 LLM API Key"
                />
              </div>
            </template>

            <template v-else-if="voiceForm.stt.provider === 'sherpa_onnx'">
              <div class="form-group">
                <label for="stt-model-dir">本地 ONNX 模型目录（含 model.onnx 与 tokens.txt）</label>
                <input
                  id="stt-model-dir"
                  v-model="voiceForm.stt.model_dir"
                  type="text"
                  class="form-control"
                  placeholder="/path/to/sherpa-onnx-sense-voice"
                />
              </div>
            </template>

            <template v-else>
              <div class="form-row">
                <div class="form-group">
                  <label for="stt-custom-url">自定义 STT 接口 URL</label>
                  <input
                    id="stt-custom-url"
                    v-model="voiceForm.stt.api_url"
                    type="text"
                    class="form-control"
                    placeholder="http://127.0.0.1:8080/inference"
                  />
                </div>
                <div class="form-group">
                  <label for="stt-text-field">响应 JSON 文本字段名</label>
                  <input
                    id="stt-text-field"
                    v-model="voiceForm.stt.text_field"
                    type="text"
                    class="form-control"
                    placeholder="text"
                  />
                </div>
              </div>
              <div class="form-group">
                <label for="stt-custom-key">Bearer Token（可选）</label>
                <input
                  id="stt-custom-key"
                  v-model="voiceForm.stt.api_key"
                  type="password"
                  class="form-control"
                  autocomplete="off"
                />
              </div>
            </template>
          </template>
        </div>

        <div class="voice-subsection">
          <div class="voice-subhead">
            <strong>文字转语音（TTS · 发语音）</strong>
            <AppSwitch v-model="voiceForm.tts.enabled" aria-label="启用文字转语音" />
          </div>
          <template v-if="voiceForm.tts.enabled">
            <div class="form-row">
              <div class="form-group">
                <label for="tts-provider">TTS 引擎</label>
                <AppSelect
                  id="tts-provider"
                  v-model="voiceForm.tts.provider"
                  :options="TTS_PROVIDERS"
                />
              </div>
              <div v-if="voiceForm.tts.provider === 'edge'" class="form-group">
                <label for="tts-edge-voice">Edge-TTS 音色</label>
                <AppSelect
                  id="tts-edge-voice"
                  v-model="voiceForm.tts.voice"
                  :options="EDGE_VOICE_OPTIONS"
                />
              </div>
              <div v-else-if="voiceForm.tts.provider === 'openai'" class="form-group">
                <label for="tts-openai-voice">音色名称</label>
                <input
                  id="tts-openai-voice"
                  v-model="voiceForm.tts.voice"
                  type="text"
                  class="form-control"
                  placeholder="alloy / FunAudioLLM/CosyVoice2-0.5B:alex"
                />
              </div>
              <div v-else-if="voiceForm.tts.provider === 'fish_audio'" class="form-group">
                <label for="tts-fish-ref">参考音色 ID（reference_id）</label>
                <input
                  id="tts-fish-ref"
                  v-model="voiceForm.tts.reference_id"
                  type="text"
                  class="form-control"
                  placeholder="Fish Audio 模型 reference_id"
                />
              </div>
              <div v-else class="form-group">
                <label for="tts-sovits-speed">语速倍率（0.5 ~ 2.0）</label>
                <input
                  id="tts-sovits-speed"
                  v-model.number="voiceForm.tts.speed"
                  type="number"
                  step="0.1"
                  min="0.5"
                  max="2.0"
                  class="form-control"
                />
              </div>
            </div>

            <template v-if="voiceForm.tts.provider === 'edge'">
              <div class="form-row">
                <div class="form-group">
                  <label for="tts-edge-rate">语速调节</label>
                  <input
                    id="tts-edge-rate"
                    v-model="voiceForm.tts.rate"
                    type="text"
                    class="form-control"
                    placeholder="+0%（如 +10% / -10%）"
                  />
                </div>
                <div class="form-group">
                  <label for="tts-edge-pitch">音调调节</label>
                  <input
                    id="tts-edge-pitch"
                    v-model="voiceForm.tts.pitch"
                    type="text"
                    class="form-control"
                    placeholder="+0Hz（如 +5Hz / -5Hz）"
                  />
                </div>
              </div>
            </template>

            <template v-else-if="voiceForm.tts.provider === 'openai'">
              <div class="form-row">
                <div class="form-group">
                  <label for="tts-openai-url">TTS API 地址（留空回退主 LLM 地址）</label>
                  <input
                    id="tts-openai-url"
                    v-model="voiceForm.tts.api_url"
                    type="text"
                    class="form-control"
                    placeholder="https://api.openai.com/v1"
                  />
                </div>
                <div class="form-group">
                  <label for="tts-openai-model">TTS 模型</label>
                  <input
                    id="tts-openai-model"
                    v-model="voiceForm.tts.model"
                    type="text"
                    class="form-control"
                    placeholder="tts-1 / FunAudioLLM/CosyVoice2-0.5B"
                  />
                </div>
              </div>
              <div class="form-row">
                <div class="form-group">
                  <label for="tts-openai-key">TTS API Key（留空回退主 LLM Key）</label>
                  <input
                    id="tts-openai-key"
                    v-model="voiceForm.tts.api_key"
                    type="password"
                    class="form-control"
                    autocomplete="off"
                  />
                </div>
                <div class="form-group">
                  <label for="tts-openai-speed">语速倍率（0.25 ~ 4.0）</label>
                  <input
                    id="tts-openai-speed"
                    v-model.number="voiceForm.tts.speed"
                    type="number"
                    step="0.1"
                    min="0.25"
                    max="4.0"
                    class="form-control"
                  />
                </div>
              </div>
            </template>

            <template v-else-if="voiceForm.tts.provider === 'gpt_sovits'">
              <div class="form-row">
                <div class="form-group">
                  <label for="tts-sovits-url">GPT-SoVITS 接口地址</label>
                  <input
                    id="tts-sovits-url"
                    v-model="voiceForm.tts.api_url"
                    type="text"
                    class="form-control"
                    placeholder="http://127.0.0.1:9880"
                  />
                </div>
                <div class="form-group">
                  <label for="tts-sovits-ref">参考音频路径（ref_audio_path）</label>
                  <input
                    id="tts-sovits-ref"
                    v-model="voiceForm.tts.ref_audio_path"
                    type="text"
                    class="form-control"
                    placeholder="服务端可访问的参考音频路径"
                  />
                </div>
              </div>
              <div class="form-group">
                <label for="tts-sovits-prompt">参考音频文本（prompt_text）</label>
                <input
                  id="tts-sovits-prompt"
                  v-model="voiceForm.tts.prompt_text"
                  type="text"
                  class="form-control"
                  placeholder="参考音频对应的文字内容"
                />
              </div>
            </template>

            <template v-else>
              <div class="form-row">
                <div class="form-group">
                  <label for="tts-fish-url">Fish Audio 接口地址（留空用官方地址）</label>
                  <input
                    id="tts-fish-url"
                    v-model="voiceForm.tts.api_url"
                    type="text"
                    class="form-control"
                    placeholder="https://api.fish.audio"
                  />
                </div>
                <div class="form-group">
                  <label for="tts-fish-key">Fish Audio API Key</label>
                  <input
                    id="tts-fish-key"
                    v-model="voiceForm.tts.api_key"
                    type="password"
                    class="form-control"
                    autocomplete="off"
                  />
                </div>
              </div>
            </template>
          </template>
        </div>
      </template>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">知识库（RAG）</div>
        <div class="action-bar">
          <router-link class="btn btn-secondary btn-sm" to="/plugins?open=knowledge">
            管理文档 / 上传
          </router-link>
          <div class="cap-switch">
            <span>启用知识库</span>
            <AppSwitch v-model="ragForm.enabled" aria-label="启用知识库 RAG" />
          </div>
        </div>
      </div>
      <div class="hint-text">
        支持多格式文件上传导入（TXT / MD / DOCX / PDF / HTML / CSV / JSON）、纯 Python BM25 与
        LanceDB
        向量混合检索，以及按群组命名空间（<code>group_群号</code>）自动隔离。保存后热刷新生效。
      </div>
      <template v-if="ragForm.enabled">
        <div class="form-row">
          <div class="form-group">
            <label for="rag-mode">检索模式</label>
            <AppSelect
              id="rag-mode"
              v-model="ragForm.mode"
              :options="RAG_MODES"
              aria-label="知识库检索模式"
            />
          </div>
          <div class="form-group">
            <label for="rag-top-k">检索条数（Top-K）</label>
            <input id="rag-top-k" v-model.number="ragForm.top_k" type="number" min="1" max="20" />
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <label for="rag-chunk-size">分块大小（字符）</label>
            <input
              id="rag-chunk-size"
              v-model.number="ragForm.chunk_size"
              type="number"
              min="50"
              max="4000"
            />
          </div>
          <div class="form-group">
            <label for="rag-chunk-overlap">分块重叠（字符）</label>
            <input
              id="rag-chunk-overlap"
              v-model.number="ragForm.chunk_overlap"
              type="number"
              min="0"
              max="1000"
            />
          </div>
          <div class="form-group">
            <label for="rag-max-inject">注入字符上限</label>
            <input
              id="rag-max-inject"
              v-model.number="ragForm.max_inject_chars"
              type="number"
              min="100"
              max="8000"
            />
          </div>
        </div>
        <div class="form-row">
          <div class="form-group">
            <div class="cap-switch">
              <span>群聊检索时同时包含 global 公共文档</span>
              <AppSwitch
                v-model="ragForm.include_global"
                aria-label="群聊检索时同时包含 global 公共文档"
              />
            </div>
          </div>
          <div v-if="ragForm.mode === 'hybrid'" class="form-group">
            <label for="rag-hybrid-alpha">
              混合模式向量权重（{{ Number(ragForm.hybrid_alpha).toFixed(2) }}）
            </label>
            <AppSlider
              id="rag-hybrid-alpha"
              v-model="ragForm.hybrid_alpha"
              :min="0"
              :max="1"
              :step="0.05"
              aria-label="混合模式向量权重"
            />
          </div>
        </div>
        <template v-if="ragForm.mode === 'vector' || ragForm.mode === 'hybrid'">
          <div class="form-row">
            <div class="form-group">
              <label for="rag-embed-model">Embedding 模型</label>
              <input
                id="rag-embed-model"
                v-model="ragForm.embedding_model"
                type="text"
                placeholder="默认 text-embedding-3-small"
              />
            </div>
            <div class="form-group">
              <label for="rag-collection">集合名（LanceDB）</label>
              <input
                id="rag-collection"
                v-model="ragForm.collection_name"
                type="text"
                placeholder="qingci_knowledge"
              />
            </div>
          </div>
          <div class="form-row">
            <div class="form-group">
              <label for="rag-embed-url">Embedding API 地址（留空复用 LLM）</label>
              <input
                id="rag-embed-url"
                v-model="ragForm.embedding_api_url"
                type="text"
                placeholder="https://api.openai.com/v1"
              />
            </div>
            <div class="form-group">
              <label for="rag-embed-key">Embedding API Key（留空复用 LLM）</label>
              <input
                id="rag-embed-key"
                v-model="ragForm.embedding_api_key"
                type="password"
                autocomplete="new-password"
                placeholder="留空复用 LLM API Key"
              />
            </div>
          </div>
        </template>
      </template>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">MCP 服务器</div>
        <div class="action-bar">
          <div class="cap-switch">
            <span>启用工具调用</span>
            <AppSwitch v-model="form.enable_tools" aria-label="启用工具调用" />
          </div>
          <button class="btn btn-secondary" @click="addMcpServer">+ 添加服务器</button>
        </div>
      </div>
      <div class="hint-text">
        连接外部 MCP 服务器，将其工具注册为 <code>mcp_服务器名_工具名</code> 供 LLM 调用。
        需同时开启右上角「启用工具调用」。<strong>修改后需重启 Bot 生效。</strong>
      </div>
      <div v-for="(s, idx) in form.mcp_servers" :key="idx" class="persona-block">
        <div class="persona-row">
          <input
            v-model="s.name"
            placeholder="服务器名（如 filesystem）"
            class="mcp-name"
            :aria-label="`第 ${idx + 1} 个 MCP 服务器名称`"
          />
          <input
            v-model="s.command"
            placeholder="stdio 命令（如 npx / uvx / python）"
            class="mcp-cmd"
            :aria-label="`第 ${idx + 1} 个 MCP 服务器的 stdio 命令`"
          />
          <button
            class="btn btn-danger btn-sm"
            :aria-label="`删除 MCP 服务器 ${s.name || idx + 1}`"
            @click="removeMcpServer(idx)"
          >
            删除
          </button>
        </div>
        <input
          v-model="s.args"
          placeholder="命令参数，逗号分隔（如 -y, @modelcontextprotocol/server-filesystem, /tmp）"
          class="mcp-args"
          :aria-label="`第 ${idx + 1} 个 MCP 服务器的命令参数`"
        />
        <input
          v-model="s.url"
          placeholder="HTTP 模式地址（填写后忽略命令；如 http://localhost:8000/mcp）"
          class="mcp-args"
          :aria-label="`第 ${idx + 1} 个 MCP 服务器的 HTTP 地址`"
        />
      </div>
      <div v-if="!form.mcp_servers.length" class="hint-text" style="margin-top: 12px">
        暂未配置 MCP 服务器。
      </div>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">常见配置参考</div>
      </div>
      <div class="hint-text">
        <strong>OpenAI:</strong> API 地址 https://api.openai.com/v1，模型 gpt-4o-mini<br />
        <strong>DeepSeek:</strong> API 地址 https://api.deepseek.com/v1，模型 deepseek-chat<br />
        <strong>Ollama:</strong> API 地址 http://localhost:11434，模型 llama3.1
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 能力注入开关：与「+ 添加人设」按钮并排，需要垂直居中对齐 */
.cap-switch {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: var(--text-secondary);
  white-space: nowrap;
}
.persona-block {
  margin-top: 16px;
  padding: 16px;
  border: 1px solid var(--border-color);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.02);
}
.persona-row {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
}
.persona-name {
  flex: 1;
}
.persona-desc {
  flex: 2;
}
.mcp-name {
  flex: 1;
}
.mcp-cmd {
  flex: 2;
}
.mm-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  font-size: 13px;
  color: var(--text-secondary);
}
.mm-row input[type='checkbox'] {
  width: 16px;
  height: 16px;
  accent-color: var(--blue);
}
.mm-num {
  width: 72px;
  padding: 6px 10px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.04);
  color: var(--text-primary);
  font-size: 13px;
}
.model-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 6px;
}
.mcp-args {
  width: 100%;
  margin-bottom: 8px;
  box-sizing: border-box;
}
.mcp-args:last-child {
  margin-bottom: 0;
}
.persona-block textarea {
  width: 100%;
  min-height: 72px;
  resize: vertical;
  box-sizing: border-box;
}
.persona-block input,
.persona-block textarea {
  padding: 8px 12px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.04);
  color: var(--text-primary);
  font-size: 13px;
  line-height: 1.5;
}
.persona-block input:focus,
.persona-block textarea:focus {
  outline: none;
  border-color: var(--blue);
}
.voice-subsection {
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--border-color);
}
.voice-subhead {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
  font-size: 14px;
  color: var(--text-primary);
}
</style>
