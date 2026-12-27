<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { ref, computed } from 'vue';
import { useRouter } from 'vue-router';
import { request } from '../api/request';
import { invalidateWizardStatusCache } from '../router';
import { useAppStore } from '../stores/app';
import AppCheckbox from '../components/form/AppCheckbox.vue';
import AppSelect from '../components/form/AppSelect.vue';

const FEISHU_DOMAINS = [
  { value: 'feishu', label: '飞书（国内 open.feishu.cn）' },
  { value: 'lark', label: 'Lark（国际 open.larksuite.com）' },
];

const router = useRouter();
const store = useAppStore();
const logoSrc = `${import.meta.env.BASE_URL}favicon.png`;

const step = ref(1);
const totalSteps = 3;
const loading = ref(false);
const testing = ref(false);
const error = ref('');
const testResult = ref(null);

// Step 1: 接入平台与管理员
const platform = ref('onebot');
const platforms = [
  {
    value: 'onebot',
    label: 'OneBot 11',
    desc: 'NapCat / LLBot / go-cqhttp 反向 WS',
    adminPlaceholder: '例如：10001（QQ 号）',
  },
  {
    value: 'onebot12',
    label: 'OneBot 12',
    desc: '原生 OneBot 12 反向 WebSocket',
    adminPlaceholder: '平台用户 ID（如 QQ 号）',
  },
  {
    value: 'telegram',
    label: 'Telegram',
    desc: 'Telegram Bot API 长轮询接入',
    adminPlaceholder: '例如：123456789（Telegram User ID）',
  },
  {
    value: 'qq',
    label: 'QQ 官方机器人',
    desc: 'QQ 开放平台官方 Bot API v2',
    adminPlaceholder: '入群/单聊后发 /whoami 查看 OpenID',
  },
  {
    value: 'feishu',
    label: '飞书 / Lark',
    desc: '飞书 / Lark 官方长连接（无需公网 IP）',
    adminPlaceholder: '入群/单聊后发 /whoami 查看内部 ID',
  },
  {
    value: 'none',
    label: '暂不配置平台',
    desc: '仅使用 Web 调试台，稍后在设置页配置',
    adminPlaceholder: '可选，稍后在系统设置填写',
  },
];

const onebotPort = ref('3001');
const onebotAccessToken = ref('');
const onebot12Port = ref('3002');
const onebot12AccessToken = ref('');
const telegramBotToken = ref('');
const qqAppId = ref('');
const qqAppSecret = ref('');
const qqSandbox = ref(false);
const feishuAppId = ref('');
const feishuAppSecret = ref('');
const feishuDomain = ref('feishu');
const adminId = ref('');

// Step 2: AI 模型（LLM）
const skipLlm = ref(false);
const provider = ref('deepseek');
const providers = [
  {
    value: 'deepseek',
    label: 'DeepSeek',
    desc: '国产高性价比，推荐',
    defaultUrl: 'https://api.deepseek.com/v1',
    defaultModel: 'deepseek-chat',
  },
  {
    value: 'openai',
    label: 'OpenAI',
    desc: 'GPT 系列模型',
    defaultUrl: 'https://api.openai.com/v1',
    defaultModel: 'gpt-4o-mini',
  },
  {
    value: 'siliconflow',
    label: 'SiliconFlow',
    desc: '国产模型聚合平台',
    defaultUrl: 'https://api.siliconflow.cn/v1',
    defaultModel: 'Qwen/Qwen2.5-7B-Instruct',
  },
  {
    value: 'ollama',
    label: 'Ollama',
    desc: '本地部署，无需 API Key',
    defaultUrl: 'http://localhost:11434/v1',
    defaultModel: 'qwen2.5:7b',
  },
  {
    value: 'claude',
    label: 'Claude',
    desc: 'Anthropic 系列模型',
    defaultUrl: 'https://api.anthropic.com',
    defaultModel: 'claude-3-5-sonnet-20241022',
  },
  {
    value: 'gemini',
    label: 'Gemini',
    desc: 'Google 系列模型',
    defaultUrl: 'https://generativelanguage.googleapis.com/v1beta',
    defaultModel: 'gemini-2.0-flash',
  },
  {
    value: 'custom',
    label: '自定义',
    desc: '任意 OpenAI 兼容 API',
    defaultUrl: 'https://your-api.example.com/v1',
    defaultModel: 'gpt-4o-mini',
  },
];

const apiKey = ref('');
const apiUrl = ref('');
const model = ref('');

const currentPlatform = computed(
  () => platforms.find((p) => p.value === platform.value) || platforms[0],
);
const currentProvider = computed(
  () => providers.find((p) => p.value === provider.value) || providers[0],
);

function validatePort(raw, label) {
  const s = raw.trim();
  if (!s) return null;
  const n = Number(s);
  if (!Number.isInteger(n) || n < 1024 || n > 65535) {
    return `${label} 端口无效：${s}（需为 1024-65535 之间的整数）`;
  }
  return null;
}

function validateStep1() {
  if (platform.value === 'onebot') {
    const err = validatePort(onebotPort.value, 'OneBot 11');
    if (err) return err;
  } else if (platform.value === 'onebot12') {
    const err = validatePort(onebot12Port.value, 'OneBot 12');
    if (err) return err;
  } else if (platform.value === 'telegram') {
    if (!telegramBotToken.value.trim()) {
      return '请填写 Telegram Bot Token（可从 @BotFather 获取）';
    }
  } else if (platform.value === 'qq') {
    if (!qqAppId.value.trim() || !qqAppSecret.value.trim()) {
      return '请填写 QQ 官方机器人的 AppID 与 AppSecret';
    }
  } else if (platform.value === 'feishu') {
    if (!feishuAppId.value.trim() || !feishuAppSecret.value.trim()) {
      return '请填写飞书 / Lark 机器人的 App ID 与 App Secret';
    }
  }
  return '';
}

function validateStep2() {
  if (skipLlm.value) return '';
  if (provider.value !== 'ollama' && !apiKey.value.trim()) {
    return '请填写 API Key（或勾选「暂不配置 AI 模型」）';
  }
  if (provider.value === 'custom' && !apiUrl.value.trim()) {
    return '自定义提供商需要填写 API 地址';
  }
  return '';
}

function nextStep() {
  error.value = '';
  if (step.value === 1) {
    const err = validateStep1();
    if (err) {
      error.value = err;
      return;
    }
  } else if (step.value === 2) {
    const err = validateStep2();
    if (err) {
      error.value = err;
      return;
    }
  }
  if (step.value < totalSteps) {
    step.value++;
  }
}

function prevStep() {
  if (step.value > 1) {
    step.value--;
    error.value = '';
  }
}

function onPlatformChange(val) {
  platform.value = val;
  error.value = '';
}

function onProviderChange(val) {
  provider.value = val;
  error.value = '';
  testResult.value = null;
}

async function testConnection() {
  testing.value = true;
  error.value = '';
  testResult.value = null;
  try {
    const body = { provider: provider.value };
    if (apiKey.value.trim()) body.api_key = apiKey.value.trim();
    if (apiUrl.value.trim()) body.api_url = apiUrl.value.trim();
    if (model.value.trim()) body.model = model.value.trim();

    const data = await request('/api/config/llm/test', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (data && data.available) {
      testResult.value = { ok: true, msg: '连接成功' };
    } else {
      testResult.value = { ok: false, msg: (data && (data.message || data.detail)) || '连接失败' };
    }
  } catch (e) {
    testResult.value = { ok: false, msg: '网络错误：' + e.message };
  } finally {
    testing.value = false;
  }
}

async function completeSetup() {
  const err1 = validateStep1();
  if (err1) {
    error.value = err1;
    step.value = 1;
    return;
  }
  const err2 = validateStep2();
  if (err2) {
    error.value = err2;
    step.value = 2;
    return;
  }

  loading.value = true;
  error.value = '';
  try {
    const body = {
      platform: platform.value,
      admin_qq: adminId.value.trim() || undefined,
      skip_llm: skipLlm.value,
    };

    if (platform.value === 'onebot') {
      body.onebot_port = onebotPort.value.trim() || undefined;
      body.onebot_access_token = onebotAccessToken.value.trim() || undefined;
    } else if (platform.value === 'onebot12') {
      body.onebot12_port = onebot12Port.value.trim() || undefined;
      body.onebot12_access_token = onebot12AccessToken.value.trim() || undefined;
    } else if (platform.value === 'telegram') {
      body.telegram_bot_token = telegramBotToken.value.trim();
    } else if (platform.value === 'qq') {
      body.qq_app_id = qqAppId.value.trim();
      body.qq_app_secret = qqAppSecret.value.trim();
      body.qq_sandbox = qqSandbox.value;
    } else if (platform.value === 'feishu') {
      body.feishu_app_id = feishuAppId.value.trim();
      body.feishu_app_secret = feishuAppSecret.value.trim();
      body.feishu_domain = feishuDomain.value;
    }

    if (!skipLlm.value) {
      body.provider = provider.value;
      body.api_key = apiKey.value.trim();
      body.api_url = apiUrl.value.trim() || undefined;
      body.model = model.value.trim() || undefined;
    }

    const res = await request('/api/config/wizard', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    // 切换了非默认平台时自动重启 Bot 适配器（立即启用所选平台并停用旧 OneBot 11）
    if (res && res.restart_required) {
      try {
        await request('/api/bot/restart', { method: 'POST' });
      } catch {
        // Bot 未运行或重启失败不阻断跳转，用户可在控制台手动重启
      }
    }
    invalidateWizardStatusCache();
    // 刷新全局实例与运行状态，避免侧边栏与实例页继续显示缓存的 OneBot 11
    await Promise.allSettled([store.fetchInstances(), store.fetchStatus(), store.fetchConfig()]);
    router.push('/');
  } catch (e) {
    error.value = e.message || '提交配置失败';
    loading.value = false;
  }
}

async function skipSetup() {
  loading.value = true;
  error.value = '';
  try {
    await request('/api/config/wizard/skip', { method: 'POST' });
    invalidateWizardStatusCache();
    router.push('/');
  } catch (e) {
    error.value = '网络错误：' + e.message;
    loading.value = false;
  }
}

const canTest = computed(() => {
  if (skipLlm.value) return false;
  if (provider.value === 'ollama') return true;
  if (provider.value === 'custom')
    return apiKey.value.trim().length > 0 && apiUrl.value.trim().length > 0;
  return apiKey.value.trim().length > 0;
});

const progressPercent = computed(() => Math.round((step.value / totalSteps) * 100));

const platformSummaryDetail = computed(() => {
  if (platform.value === 'onebot') return `端口 ${onebotPort.value.trim() || '3001'}`;
  if (platform.value === 'onebot12') return `端口 ${onebot12Port.value.trim() || '3002'}`;
  if (platform.value === 'telegram') {
    const t = telegramBotToken.value.trim();
    return t ? `Token ****${t.slice(-4)}` : '(未填写)';
  }
  if (platform.value === 'qq') {
    const id = qqAppId.value.trim();
    return id ? `AppID ${id}${qqSandbox.value ? '（沙箱）' : ''}` : '(未填写)';
  }
  if (platform.value === 'feishu') {
    const id = feishuAppId.value.trim();
    return id ? `App ID ${id}（${feishuDomain.value === 'lark' ? 'Lark' : '飞书'}）` : '(未填写)';
  }
  return '稍后在系统设置配置';
});
</script>

<template>
  <main class="wizard-page">
    <div class="wizard-card">
      <div class="wizard-header">
        <div class="wizard-brand">
          <img :src="logoSrc" alt="Qingci-Bot CE" class="wizard-brand-icon" />
          <h1 class="wizard-logo">Qingci-Bot CE</h1>
        </div>
        <div class="wizard-subtitle">首次配置引导</div>
        <div class="wizard-progress">
          <progress class="visually-hidden" :value="step" :max="totalSteps">
            步骤 {{ step }} / {{ totalSteps }}
          </progress>
          <div class="progress-bar" aria-hidden="true">
            <div class="progress-fill" :style="{ width: progressPercent + '%' }" />
          </div>
          <div class="progress-text">步骤 {{ step }} / {{ totalSteps }}</div>
        </div>
      </div>

      <!-- Step 1: 选择接入平台与管理员 -->
      <div v-if="step === 1" class="wizard-step fade-in">
        <h2 class="step-title">选择接入平台</h2>
        <div class="step-desc">
          选择机器人要接入的消息平台，稍后也可在「系统设置」中启用更多平台
        </div>
        <div class="provider-grid">
          <button
            v-for="p in platforms"
            :key="p.value"
            type="button"
            class="provider-card"
            :class="{ selected: platform === p.value, 'span-full': p.value === 'none' }"
            @click="onPlatformChange(p.value)"
          >
            <div class="provider-name">{{ p.label }}</div>
            <div class="provider-desc">{{ p.desc }}</div>
          </button>
        </div>

        <div class="platform-fields">
          <!-- OneBot 11 -->
          <template v-if="platform === 'onebot'">
            <div class="form-row">
              <div class="form-group">
                <label for="wiz-ob11-port" class="form-label"
                  >OneBot 11 端口 <span class="optional">（默认 3001）</span></label
                >
                <input
                  id="wiz-ob11-port"
                  v-model="onebotPort"
                  type="text"
                  class="form-input"
                  placeholder="3001"
                  aria-label="OneBot 11 监听端口"
                />
              </div>
              <div class="form-group">
                <label for="wiz-ob11-token" class="form-label"
                  >Access Token <span class="optional">（可选）</span></label
                >
                <input
                  id="wiz-ob11-token"
                  v-model="onebotAccessToken"
                  type="password"
                  class="form-input"
                  placeholder="留空不鉴权"
                  aria-label="OneBot 11 Access Token"
                  autocomplete="off"
                />
              </div>
            </div>
          </template>

          <!-- OneBot 12 -->
          <template v-else-if="platform === 'onebot12'">
            <div class="form-row">
              <div class="form-group">
                <label for="wiz-ob12-port" class="form-label"
                  >OneBot 12 端口 <span class="optional">（默认 3002）</span></label
                >
                <input
                  id="wiz-ob12-port"
                  v-model="onebot12Port"
                  type="text"
                  class="form-input"
                  placeholder="3002"
                  aria-label="OneBot 12 监听端口"
                />
              </div>
              <div class="form-group">
                <label for="wiz-ob12-token" class="form-label"
                  >Access Token <span class="optional">（可选）</span></label
                >
                <input
                  id="wiz-ob12-token"
                  v-model="onebot12AccessToken"
                  type="password"
                  class="form-input"
                  placeholder="留空不鉴权"
                  aria-label="OneBot 12 Access Token"
                  autocomplete="off"
                />
              </div>
            </div>
          </template>

          <!-- Telegram -->
          <template v-else-if="platform === 'telegram'">
            <div class="form-group">
              <label for="wiz-tg-token" class="form-label"
                >Telegram Bot Token <span class="optional">（从 @BotFather 获取）</span></label
              >
              <input
                id="wiz-tg-token"
                v-model="telegramBotToken"
                type="password"
                class="form-input"
                placeholder="123456:ABC-DEF..."
                aria-label="Telegram Bot Token"
                autocomplete="off"
              />
            </div>
          </template>

          <!-- QQ 官方机器人 -->
          <template v-else-if="platform === 'qq'">
            <div class="form-row">
              <div class="form-group">
                <label for="wiz-qq-appid" class="form-label"
                  >AppID <span class="optional">（QQ 开放平台）</span></label
                >
                <input
                  id="wiz-qq-appid"
                  v-model="qqAppId"
                  type="text"
                  class="form-input"
                  placeholder="例如：102000000"
                  aria-label="QQ 官方机器人 AppID"
                  autocomplete="off"
                />
              </div>
              <div class="form-group">
                <label for="wiz-qq-secret" class="form-label">AppSecret</label>
                <input
                  id="wiz-qq-secret"
                  v-model="qqAppSecret"
                  type="password"
                  class="form-input"
                  placeholder="填写机器人 AppSecret"
                  aria-label="QQ 官方机器人 AppSecret"
                  autocomplete="off"
                />
              </div>
            </div>
            <div class="checkbox-row">
              <AppCheckbox v-model="qqSandbox" label="连接沙箱环境（仅接收沙箱测试群/单聊消息）" />
            </div>
          </template>

          <!-- 飞书 / Lark -->
          <template v-else-if="platform === 'feishu'">
            <div class="form-row">
              <div class="form-group">
                <label for="wiz-feishu-appid" class="form-label"
                  >App ID <span class="optional">（飞书 / Lark 开放平台）</span></label
                >
                <input
                  id="wiz-feishu-appid"
                  v-model="feishuAppId"
                  type="text"
                  class="form-input"
                  placeholder="例如：cli_xxxxxxxx"
                  aria-label="飞书机器人 App ID"
                  autocomplete="off"
                />
              </div>
              <div class="form-group">
                <label for="wiz-feishu-secret" class="form-label">App Secret</label>
                <input
                  id="wiz-feishu-secret"
                  v-model="feishuAppSecret"
                  type="password"
                  class="form-input"
                  placeholder="填写应用 App Secret"
                  aria-label="飞书机器人 App Secret"
                  autocomplete="off"
                />
              </div>
            </div>
            <div class="form-group">
              <label for="wiz-feishu-domain" class="form-label">服务区域</label>
              <AppSelect
                id="wiz-feishu-domain"
                v-model="feishuDomain"
                :options="FEISHU_DOMAINS"
                aria-label="飞书服务区域"
              />
            </div>
          </template>

          <div class="form-group" style="margin-top: 10px">
            <label for="wiz-admin-id" class="form-label"
              >超级管理员 ID <span class="optional">（可选，拥有全部管理权限）</span></label
            >
            <input
              id="wiz-admin-id"
              v-model="adminId"
              type="text"
              class="form-input"
              :placeholder="currentPlatform.adminPlaceholder"
              aria-label="超级管理员 ID（可选）"
            />
          </div>
        </div>
      </div>

      <!-- Step 2: 配置 AI 模型（LLM） -->
      <div v-if="step === 2" class="wizard-step fade-in">
        <h2 class="step-title">配置 AI 模型（LLM）</h2>
        <div class="step-desc">选择大模型服务商并填写连接凭据，也可先跳过稍后再配</div>

        <div class="checkbox-row skip-llm-row">
          <AppCheckbox
            v-model="skipLlm"
            label="暂不配置 AI 模型（稍后在「LLM 配置」页面填写）"
            @change="error = ''"
          />
        </div>

        <template v-if="!skipLlm">
          <div class="provider-grid" style="margin-bottom: 16px">
            <button
              v-for="p in providers"
              :key="p.value"
              type="button"
              class="provider-card"
              :class="{ selected: provider === p.value, 'span-full': p.value === 'custom' }"
              @click="onProviderChange(p.value)"
            >
              <div class="provider-name">{{ p.label }}</div>
              <div class="provider-desc">{{ p.desc }}</div>
            </button>
          </div>

          <div v-if="provider !== 'ollama'" class="form-group">
            <label for="wiz-llm-key" class="form-label">API Key</label>
            <input
              id="wiz-llm-key"
              v-model="apiKey"
              type="password"
              class="form-input"
              placeholder="sk-..."
              aria-label="模型 API Key"
              autocomplete="off"
            />
          </div>

          <div class="form-row">
            <div class="form-group">
              <label for="wiz-llm-url" class="form-label"
                >API 地址
                <span class="optional">{{
                  provider === 'custom' ? '（必填）' : '（可选）'
                }}</span></label
              >
              <input
                id="wiz-llm-url"
                v-model="apiUrl"
                type="text"
                class="form-input"
                :placeholder="currentProvider.defaultUrl"
                aria-label="模型 API 地址"
              />
            </div>

            <div class="form-group">
              <label for="wiz-llm-model" class="form-label"
                >模型名称 <span class="optional">（可选）</span></label
              >
              <input
                id="wiz-llm-model"
                v-model="model"
                type="text"
                class="form-input"
                :placeholder="currentProvider.defaultModel"
                aria-label="模型名称（可选）"
              />
            </div>
          </div>

          <div class="test-section">
            <button
              type="button"
              class="btn btn-secondary btn-sm"
              :disabled="testing || loading || !canTest"
              @click="testConnection"
            >
              <span v-if="testing" class="spin">↻</span>
              <span v-else>⚡</span>
              测试连接
            </button>
            <span
              v-if="testResult"
              class="test-result"
              :class="{ ok: testResult.ok, fail: !testResult.ok }"
            >
              {{ testResult.ok ? '✓' : '✗' }} {{ testResult.msg }}
            </span>
          </div>
        </template>
      </div>

      <!-- Step 3: 确认摘要 -->
      <div v-if="step === 3" class="wizard-step fade-in">
        <h2 class="step-title">确认初始配置</h2>
        <div class="step-desc">确认无误后点击「完成配置」进入控制台</div>

        <div class="summary-card">
          <div class="summary-title">配置摘要</div>
          <div class="summary-row">
            <span>接入平台</span>
            <span>{{ currentPlatform.label }}</span>
          </div>
          <div class="summary-row">
            <span>平台参数</span>
            <span>{{ platformSummaryDetail }}</span>
          </div>
          <div v-if="adminId.trim()" class="summary-row">
            <span>超级管理员 ID</span>
            <span>{{ adminId.trim() }}</span>
          </div>
          <div class="summary-row">
            <span>AI 模型</span>
            <span v-if="skipLlm">暂不配置</span>
            <span v-else
              >{{ currentProvider.label }} /
              {{ model.trim() || currentProvider.defaultModel }}</span
            >
          </div>
          <div v-if="!skipLlm && provider !== 'ollama'" class="summary-row">
            <span>API Key</span>
            <span>{{ apiKey.trim() ? '****' + apiKey.trim().slice(-4) : '(未填写)' }}</span>
          </div>
        </div>

        <div v-if="platform !== 'onebot' && platform !== 'none'" class="hint-banner">
          提示：点击「完成配置」后将自动重启 Bot 适配器以启用 {{ currentPlatform.label }} 并停用默认
          OneBot 11。
        </div>
      </div>

      <!-- Error -->
      <div v-if="error" class="error-msg">{{ error }}</div>

      <!-- Navigation -->
      <div class="wizard-nav">
        <button v-if="step > 1" type="button" class="btn btn-secondary" @click="prevStep">
          上一步
        </button>
        <button v-else type="button" class="btn btn-ghost" :disabled="loading" @click="skipSetup">
          跳过引导
        </button>
        <div class="spacer" />
        <button v-if="step < totalSteps" type="button" class="btn btn-primary" @click="nextStep">
          下一步
        </button>
        <button
          v-else
          type="button"
          class="btn btn-accent"
          :disabled="loading"
          @click="completeSetup"
        >
          <span v-if="loading" class="spin">↻</span>
          完成配置
        </button>
      </div>
    </div>
  </main>
</template>

<style scoped>
.wizard-page {
  width: 100%;
  height: 100vh;
  overflow-y: auto;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  background: var(--bg-primary);
  padding: 20px 24px;
  box-sizing: border-box;
}

.wizard-card {
  margin: auto 0;
  width: 100%;
  max-width: 620px;
  background: var(--bg-secondary);
  border: 1px solid var(--border-color);
  border-radius: 12px;
  padding: 24px 28px;
}

.wizard-header {
  text-align: center;
  margin-bottom: 18px;
}

.wizard-brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.wizard-brand-icon {
  width: 28px;
  height: 28px;
  border-radius: 7px;
}

.wizard-logo {
  font-size: 22px;
  font-weight: 700;
  color: var(--accent);
  letter-spacing: 2px;
}

.wizard-subtitle {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 2px;
}

.wizard-progress {
  margin-top: 12px;
}

.progress-bar {
  height: 4px;
  background: rgba(15, 23, 42, 0.5);
  border-radius: 2px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: var(--accent);
  border-radius: 2px;
  transition: width 0.3s ease;
}

.progress-text {
  font-size: 11px;
  color: var(--text-muted);
  margin-top: 6px;
}

/* Step */
.wizard-step {
  min-height: 200px;
}

.step-title {
  font-size: 18px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 6px;
}

.step-desc {
  font-size: 13px;
  color: var(--text-muted);
  margin-bottom: 18px;
  line-height: 1.6;
}

/* Provider / Platform Grid */
.provider-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 10px;
}

@media (max-width: 480px) {
  .provider-grid {
    grid-template-columns: 1fr;
  }
}

.provider-card {
  text-align: left;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: 8px;
  cursor: pointer;
  transition:
    background-color 0.16s var(--ease-out),
    border-color 0.16s var(--ease-out),
    color 0.16s var(--ease-out);
  background: rgba(15, 23, 42, 0.3);
  color: inherit;
  font-family: inherit;
}

.provider-card.span-full {
  grid-column: 1 / -1;
}

.provider-card:hover {
  border-color: var(--blue);
  background: rgba(56, 189, 248, 0.05);
}

.provider-card:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
}

.provider-card.selected {
  border-color: var(--accent);
  background: rgba(251, 191, 36, 0.08);
  box-shadow: 0 0 12px var(--accent-glow);
}

.provider-name {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 4px;
}

.provider-desc {
  font-size: 11px;
  color: var(--text-muted);
}

.platform-fields {
  margin-top: 16px;
}

.checkbox-row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text-secondary);
  cursor: pointer;
  user-select: none;
}

.skip-llm-row {
  margin-bottom: 16px;
  padding: 10px 12px;
  background: rgba(15, 23, 42, 0.35);
  border: 1px solid var(--border-color);
  border-radius: 6px;
}

/* Form */
.form-row {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}

@media (max-width: 520px) {
  .form-row {
    grid-template-columns: 1fr;
    gap: 0;
  }
}

.form-group {
  margin-bottom: 12px;
}

.form-label {
  display: block;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
  margin-bottom: 6px;
}

.optional {
  font-weight: 400;
  color: var(--text-muted);
  font-size: 11px;
}

.form-input {
  width: 100%;
  padding: 10px 14px;
  background: rgba(15, 23, 42, 0.5);
  border: 1px solid var(--border-color);
  border-radius: 6px;
  color: var(--text-primary);
  font-size: 14px;
  font-family: var(--font-mono);
  outline: none;
  transition: border-color 0.2s;
  box-sizing: border-box;
}

.form-input:focus {
  border-color: var(--blue);
  box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.15);
}

/* Test */
.test-section {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 6px;
}

.test-result {
  font-size: 13px;
  font-weight: 500;
}

.test-result.ok {
  color: #4ade80;
}

.test-result.fail {
  color: #f87171;
}

/* Summary */
.summary-card {
  margin-top: 8px;
  padding: 16px;
  background: rgba(15, 23, 42, 0.4);
  border: 1px solid var(--border-color);
  border-radius: 8px;
}

.summary-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-secondary);
  margin-bottom: 10px;
}

.summary-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 6px 0;
  font-size: 13px;
}

.summary-row span:first-child {
  color: var(--text-muted);
  flex-shrink: 0;
}

.summary-row span:last-child {
  color: var(--text-primary);
  font-weight: 500;
  font-family: var(--font-mono);
  font-size: 12px;
  text-align: right;
  word-break: break-all;
}

.hint-banner {
  margin-top: 14px;
  padding: 10px 14px;
  background: rgba(56, 189, 248, 0.08);
  border: 1px solid rgba(56, 189, 248, 0.25);
  border-radius: 6px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.5;
}

/* Error */
.error-msg {
  margin-top: 16px;
  padding: 10px 14px;
  background: rgba(248, 113, 113, 0.1);
  border: 1px solid rgba(248, 113, 113, 0.3);
  border-radius: 6px;
  color: #f87171;
  font-size: 13px;
}

/* Nav */
.wizard-nav {
  display: flex;
  align-items: center;
  margin-top: 24px;
  gap: 10px;
}

.spacer {
  flex: 1;
}

.btn-accent {
  background: linear-gradient(135deg, var(--accent), #f59e0b);
  color: #0f172a;
  border: none;
  padding: 10px 24px;
  border-radius: 6px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition:
    background-color 0.16s var(--ease-out),
    border-color 0.16s var(--ease-out),
    color 0.16s var(--ease-out);
}

.btn-accent:hover {
  box-shadow: 0 0 16px var(--accent-glow);
  transform: translateY(-1px);
}

.btn-accent:disabled {
  opacity: 0.5;
  cursor: not-allowed;
  transform: none;
}

.btn-ghost {
  background: transparent;
  color: var(--text-muted);
  border: 1px solid var(--border-color);
  padding: 10px 20px;
  border-radius: 6px;
  font-size: 14px;
  cursor: pointer;
  transition:
    background-color 0.16s var(--ease-out),
    border-color 0.16s var(--ease-out),
    color 0.16s var(--ease-out);
}

.btn-ghost:hover {
  color: var(--text-secondary);
  border-color: var(--text-muted);
}

.spin {
  display: inline-block;
  animation: spin 1s linear infinite;
}

@keyframes spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

.fade-in {
  animation: fadeIn 0.3s ease;
}

@keyframes fadeIn {
  from {
    opacity: 0;
    transform: translateY(8px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}
</style>
