<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue';
import AppSelect from '../components/form/AppSelect.vue';
import AppSwitch from '../components/form/AppSwitch.vue';
import AuditLogCard from '../components/settings/AuditLogCard.vue';
import DataManagementCard from '../components/settings/DataManagementCard.vue';
import { useAppStore } from '../stores/app';
import { useToast } from '../composables/useToast';
import { buildConfigPayload } from '../utils/configPayload';

const store = useAppStore();
const { showToast } = useToast();

// 触发模式选项：抽成常量而不是散在模板里，便于后续加模式时只改一处
const TRIGGER_MODES = [
  { value: 'always', label: '所有消息都回复' },
  { value: 'at', label: '被 @ 时回复' },
  { value: 'keyword', label: '关键词触发' },
];
const form = reactive({
  bot: {},
  onebot: {},
  platforms: {
    telegram: { name: 'telegram', enabled: false, token: '', poll_interval: 1.0 },
    onebot12: { name: 'onebot12', enabled: false, host: '127.0.0.1', port: 3002, access_token: '' },
    qq: { name: 'qq', enabled: false, app_id: '', app_secret: '', sandbox: false },
    feishu: {
      name: 'feishu',
      enabled: false,
      app_id: '',
      app_secret: '',
      domain: 'feishu',
      api_base: '',
    },
  },
  api_key: '',
});
const apiKeyInput = ref('');
const saving = ref(false);
const showServerKey = ref(false);
const showLocalKey = ref(false);
const showTelegramToken = ref(false);
const showQqSecret = ref(false);
const showFeishuSecret = ref(false);
const FEISHU_DOMAINS = [
  { value: 'feishu', label: '飞书（国内 open.feishu.cn）' },
  { value: 'lark', label: 'Lark（国际 open.larksuite.com）' },
];
const runLogEnabled = ref(true);

// "有未保存更改"提示：开关/表单拨动后与已保存快照不一致即置脏标记，
// 明确告知设置项为"保存后生效"，避免拨动开关切走再回来被误以为没改上（回弹）。
const formDirty = ref(false);
let formSnapshot = '';
function snapshotForm() {
  return JSON.stringify(form) + '|' + runLogEnabled.value;
}
watch(
  () => snapshotForm(),
  (v) => {
    formDirty.value = v !== formSnapshot;
  },
);

// 当前实例主平台：onebot 实例只显示 OneBot 连接配置，telegram 实例只显示 Telegram 配置
const currentPlatform = computed(() => store.currentInstance?.platform || 'onebot');

onMounted(async () => {
  // 先等待配置加载完成再填充表单，避免用默认值覆盖服务端真实配置
  await store.fetchConfig();
  await store.fetchInstances();
  resetForm();
  apiKeyInput.value = store.getApiKey();
});

// 配置加载完成后再同步一次表单（如从保存接口刷新回来）
watch(
  () => store.configLoaded,
  (loaded) => {
    if (loaded) resetForm();
  },
);

function resetForm() {
  const bot = store.config.bot || {};
  const onebot = store.config.onebot || {};
  const telegram = (store.config.platforms || {}).telegram || {};
  const onebot12 = (store.config.platforms || {}).onebot12 || {};
  const qq = (store.config.platforms || {}).qq || {};
  const feishu = (store.config.platforms || {}).feishu || {};
  Object.assign(form, {
    bot: {
      name: bot.name || 'Qingci-Bot CE',
      trigger_mode: bot.trigger_mode || 'at',
      trigger_keywords: (bot.trigger_keywords || []).join(', '),
      super_admin: bot.super_admin ? String(bot.super_admin) : '',
      admin_users: (bot.admin_users || []).join(', '),
      group_blacklist: (bot.group_blacklist || []).join(', '),
      user_blacklist: (bot.user_blacklist || []).join(', '),
    },
    onebot: {
      enabled: onebot.enabled !== false,
      host: onebot.host || '127.0.0.1',
      port: onebot.port || 3001,
      access_token: onebot.access_token || '',
    },
    platforms: {
      telegram: {
        name: 'telegram',
        enabled: telegram.enabled || false,
        token: telegram.token || '',
        poll_interval: telegram.poll_interval || 1.0,
      },
      onebot12: {
        name: 'onebot12',
        enabled: onebot12.enabled || false,
        host: onebot12.host || '127.0.0.1',
        port: onebot12.port || 3002,
        access_token: onebot12.access_token || '',
      },
      qq: {
        name: 'qq',
        enabled: qq.enabled || false,
        app_id: qq.app_id || '',
        app_secret: qq.app_secret || '',
        sandbox: qq.sandbox || false,
      },
      feishu: {
        name: 'feishu',
        enabled: feishu.enabled || false,
        app_id: feishu.app_id || '',
        app_secret: feishu.app_secret || '',
        domain: feishu.domain || 'feishu',
        api_base: feishu.api_base || '',
      },
    },
    api_key: store.config.api_key || '',
  });
  runLogEnabled.value = (store.config.log && store.config.log.run_log_enabled) !== false;
  formSnapshot = snapshotForm();
  formDirty.value = false;
}

function saveApiKey() {
  store.setApiKey(apiKeyInput.value.trim());
  showToast('success', 'API Key 已保存到浏览器');
}

// 端口校验：填写了非法端口时明确提示，而不是静默回退默认值
// （Telegram / QQ 官方机器人走外连，不监听本地端口，无需校验）
function validatePorts() {
  const checks = [
    { label: 'OneBot 监听端口', value: form.onebot.port },
    { label: 'OneBot 12 监听端口', value: form.platforms.onebot12.port },
  ];
  for (const { label, value } of checks) {
    if (value === '' || value == null) continue;
    const n = Number(value);
    if (isNaN(n) || n < 1024 || n > 65535) {
      return `${label}无效：${value}（需为 1024-65535 之间的整数）`;
    }
  }
  return '';
}

async function saveConfig() {
  if (!store.configLoaded) {
    showToast('error', '配置尚未加载完成，无法保存');
    return;
  }
  const portError = validatePorts();
  if (portError) {
    showToast('error', portError);
    return;
  }
  // 服务端 API Key 由非空变空意味着关闭鉴权，需要二次确认
  if (store.config.api_key && !form.api_key.trim()) {
    if (!window.confirm('清空服务端 API Key 将关闭鉴权，确认继续？')) return;
  }
  saving.value = true;
  try {
    // payload 组装在 utils/configPayload.js（纯函数，含单测）——
    // 每张平台卡片的字段都必须进 payload，漏一个就会「填了保存却不生效」
    const newConfig = buildConfigPayload({
      form,
      runLogEnabled: runLogEnabled.value,
      currentConfig: store.config,
    });
    await store.saveConfig(newConfig);
    resetForm(); // 同步回已保存配置并清除"未保存更改"标记
    showToast('success', '系统设置已保存并生效');
  } catch (e) {
    showToast('error', `保存失败：${e.message}`);
  } finally {
    saving.value = false;
  }
}

// 高级配置：JSON 编辑器（借鉴 AstrBot 可视化配置 + 代码编辑双模式）
const configJson = ref('');
const jsonSaving = ref(false);

function loadConfigJson() {
  configJson.value = JSON.stringify(store.config, null, 2);
}

async function saveConfigJson() {
  let data;
  try {
    data = JSON.parse(configJson.value);
  } catch (e) {
    showToast('error', `JSON 格式错误：${e.message}`);
    return;
  }
  jsonSaving.value = true;
  try {
    await store.saveConfig(data);
    // 与表单保存路径保持一致：同步表单卡片并清除脏标记
    // （configLoaded 已是 true，watch 不会触发，必须显式 resetForm）
    resetForm();
    showToast('success', '配置已保存');
  } catch (e) {
    showToast('error', `保存失败：${e.message}`);
  } finally {
    jsonSaving.value = false;
  }
}
</script>

<template>
  <div class="page-header page-header-row">
    <div>
      <h1>系统设置</h1>
      <p>配置 Bot 行为、触发条件与各平台连接参数</p>
    </div>
    <div class="page-header-actions">
      <span v-if="formDirty" class="unsaved-hint" role="status">有未保存的更改</span>
      <button type="button" class="btn btn-primary" :disabled="saving" @click="saveConfig">
        <span aria-hidden="true">✓</span> {{ saving ? '保存中' : '保存设置' }}
      </button>
    </div>
  </div>

  <div class="page-body">
    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">Bot 行为</div>
      </div>
      <div class="form-grid">
        <div class="form-group">
          <label for="cfg-bot-name">Bot 名称</label>
          <input
            id="cfg-bot-name"
            v-model="form.bot.name"
            type="text"
            placeholder="Qingci-Bot CE"
            aria-label="Bot 名称"
          />
        </div>
        <div class="form-group">
          <label>触发模式</label>
          <AppSelect
            v-model="form.bot.trigger_mode"
            :options="TRIGGER_MODES"
            aria-label="聊天触发模式"
          />
        </div>
        <div class="form-group">
          <label for="cfg-trigger-keywords">触发关键词（逗号分隔）</label>
          <input
            id="cfg-trigger-keywords"
            v-model="form.bot.trigger_keywords"
            type="text"
            placeholder="/bot, /ai"
            aria-label="触发关键词（逗号分隔）"
          />
        </div>
        <div class="form-group">
          <label for="cfg-super-admin">超级管理员 ID（唯一，拥有全部权限）</label>
          <input
            id="cfg-super-admin"
            v-model="form.bot.super_admin"
            type="text"
            placeholder="user_001"
            aria-label="超级管理员 ID"
          />
        </div>
        <div class="form-group">
          <label for="cfg-admin-users">普通管理员 ID（逗号分隔，可多个）</label>
          <input
            id="cfg-admin-users"
            v-model="form.bot.admin_users"
            type="text"
            placeholder="user_001, user_002"
            aria-label="普通管理员 ID（逗号分隔）"
          />
        </div>
        <div class="form-group">
          <label for="cfg-group-blacklist">群组黑名单（逗号分隔）</label>
          <input
            id="cfg-group-blacklist"
            v-model="form.bot.group_blacklist"
            type="text"
            placeholder="group_001, group_002"
            aria-label="群组黑名单（逗号分隔）"
          />
        </div>
        <div class="form-group">
          <label for="cfg-user-blacklist">用户黑名单（逗号分隔）</label>
          <input
            id="cfg-user-blacklist"
            v-model="form.bot.user_blacklist"
            type="text"
            placeholder="user_003"
            aria-label="用户黑名单（逗号分隔）"
          />
        </div>
      </div>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">日志</div>
      </div>
      <div class="switch-row">
        <AppSwitch v-model="runLogEnabled" aria-label="启用运行日志" />
        <span class="text-muted" style="font-size: 13px">
          {{ runLogEnabled ? '已启用' : '已停用' }}
        </span>
        <span style="font-size: 13px; color: var(--text-primary)">运行日志采集</span>
      </div>
      <div class="hint-text" style="margin-top: 8px">
        启用后由框架把运行日志实时推送到侧边栏「运行日志」页（环形缓冲，保留最近日志），
        便于排障。关闭后运行日志页无数据。保存后立即生效，无需重启。
      </div>
    </div>

    <div v-if="currentPlatform === 'onebot'" class="card fade-in">
      <div class="card-header">
        <div class="card-title">OneBot 连接</div>
      </div>
      <div class="platform-cfg">
        <div class="platform-cfg-head">
          <div class="form-group grow">
            <label>OneBot（反向 WebSocket）</label>
            <div class="switch-row">
              <AppSwitch v-model="form.onebot.enabled" aria-label="启用 OneBot 平台" />
              <span class="text-muted" style="font-size: 13px">
                {{ form.onebot.enabled ? '已启用' : '已停用' }}
              </span>
            </div>
          </div>
        </div>
      </div>
      <div class="form-grid">
        <div class="form-group">
          <label for="cfg-onebot-host">监听地址</label>
          <input
            id="cfg-onebot-host"
            v-model="form.onebot.host"
            type="text"
            placeholder="127.0.0.1"
            aria-label="OneBot 监听地址"
          />
        </div>
        <div class="form-group">
          <label for="cfg-onebot-port">监听端口</label>
          <input
            id="cfg-onebot-port"
            v-model.number="form.onebot.port"
            type="number"
            placeholder="3001"
            aria-label="OneBot 监听端口"
          />
        </div>
        <div class="form-group">
          <label for="cfg-onebot-token">Access Token（可选）</label>
          <input
            id="cfg-onebot-token"
            v-model="form.onebot.access_token"
            type="password"
            placeholder="留空表示不校验"
            aria-label="OneBot Access Token"
          />
        </div>
      </div>
      <div class="hint-text" style="margin-top: 16px">
        <strong>反向 WebSocket 地址：</strong>ws://{{ form.onebot.host || '127.0.0.1' }}:{{
          form.onebot.port || 3001
        }}<br />
        修改端口后需要重启 Bot 才能生效。
      </div>
    </div>

    <div v-else-if="currentPlatform === 'telegram'" class="card fade-in">
      <div class="card-header">
        <div class="card-title">Telegram 连接</div>
      </div>
      <div class="platform-cfg">
        <div class="platform-cfg-head">
          <div class="form-group grow">
            <label>Telegram（Bot API 长轮询）</label>
            <div class="switch-row">
              <AppSwitch
                v-model="form.platforms.telegram.enabled"
                aria-label="启用 Telegram 平台"
              />
              <span class="text-muted" style="font-size: 13px">
                {{ form.platforms.telegram.enabled ? '已启用' : '已停用' }}
              </span>
            </div>
          </div>
        </div>
        <div class="form-grid">
          <div class="form-group">
            <label for="cfg-tg-token">Bot Token</label>
            <input
              id="cfg-tg-token"
              v-model="form.platforms.telegram.token"
              :type="showTelegramToken ? 'text' : 'password'"
              placeholder="123456:ABC-DEF...（@BotFather 获取）"
              aria-label="Telegram Bot Token"
            />
          </div>
          <div class="form-group">
            <label for="cfg-tg-poll">轮询间隔（秒）</label>
            <input
              id="cfg-tg-poll"
              v-model.number="form.platforms.telegram.poll_interval"
              type="number"
              min="0.5"
              step="0.5"
              placeholder="1.0"
              aria-label="Telegram 轮询间隔（秒）"
            />
          </div>
        </div>
        <div class="form-group" style="margin-top: 8px">
          <button class="btn btn-secondary btn-sm" @click="showTelegramToken = !showTelegramToken">
            {{ showTelegramToken ? '隐藏' : '显示' }} Token
          </button>
        </div>
      </div>
      <div class="hint-text" style="margin-top: 16px">
        启用后以 Telegram Bot API 长轮询接入，现有插件/命令零改动可用；回复自动路由到对应平台。
        <strong>修改后需要重启 Bot 才能生效。</strong>Token 已配置时显示为
        <code>***</code>，留空保存不会清空原值。
      </div>
    </div>

    <div v-else-if="currentPlatform === 'qq'" class="card fade-in">
      <div class="card-header">
        <div class="card-title">QQ 官方机器人连接</div>
      </div>
      <div class="platform-cfg">
        <div class="platform-cfg-head">
          <div class="form-group grow">
            <label>QQ 官方机器人（开放平台 Bot API v2）</label>
            <div class="switch-row">
              <AppSwitch v-model="form.platforms.qq.enabled" aria-label="启用 QQ 官方机器人" />
              <span class="text-muted" style="font-size: 13px">
                {{ form.platforms.qq.enabled ? '已启用' : '已停用' }}
              </span>
            </div>
          </div>
        </div>
        <div class="form-grid">
          <div class="form-group">
            <label for="cfg-qq-appid">AppID</label>
            <input
              id="cfg-qq-appid"
              v-model="form.platforms.qq.app_id"
              type="text"
              placeholder="开放平台「开发管理」页获取"
              aria-label="QQ 机器人 AppID"
            />
          </div>
          <div class="form-group">
            <label for="cfg-qq-secret">AppSecret</label>
            <input
              id="cfg-qq-secret"
              v-model="form.platforms.qq.app_secret"
              :type="showQqSecret ? 'text' : 'password'"
              placeholder="仅显示一次，请妥善保存"
              aria-label="QQ 机器人 AppSecret"
            />
          </div>
          <div class="form-group">
            <label>沙箱环境</label>
            <AppSwitch v-model="form.platforms.qq.sandbox" aria-label="QQ 沙箱环境" />
          </div>
        </div>
        <div class="form-group" style="margin-top: 8px">
          <button class="btn btn-secondary btn-sm" @click="showQqSecret = !showQqSecret">
            {{ showQqSecret ? '隐藏' : '显示' }} AppSecret
          </button>
        </div>
      </div>
      <div class="hint-text" style="margin-top: 16px">
        在
        <a href="https://q.qq.com" target="_blank" rel="noopener">QQ 开放平台</a>
        创建机器人后获取 AppID / AppSecret；群聊需把机器人拉进群，单聊需用户先发起会话。
        官方机器人<strong>没有好友 / 群列表接口</strong>，且被动回复有时效与条数限制（群聊 5 分钟 /
        5 条，单聊 60 分钟 / 4 条），超出后需用户再次发消息。
        <strong>修改后需要重启 Bot 才能生效。</strong>AppSecret 已配置时显示为
        <code>***</code>，留空保存不会清空原值。
      </div>
    </div>

    <div v-else-if="currentPlatform === 'feishu'" class="card fade-in">
      <div class="card-header">
        <div class="card-title">飞书 / Lark 机器人连接</div>
      </div>
      <div class="platform-cfg">
        <div class="platform-cfg-head">
          <div class="form-group grow">
            <label>飞书 / Lark 官方机器人（WebSocket 长连接）</label>
            <div class="switch-row">
              <AppSwitch
                v-model="form.platforms.feishu.enabled"
                aria-label="启用飞书 / Lark 机器人"
              />
              <span class="text-muted" style="font-size: 13px">
                {{ form.platforms.feishu.enabled ? '已启用' : '已停用' }}
              </span>
            </div>
          </div>
        </div>
        <div class="form-grid">
          <div class="form-group">
            <label for="cfg-feishu-appid">App ID</label>
            <input
              id="cfg-feishu-appid"
              v-model="form.platforms.feishu.app_id"
              type="text"
              placeholder="例如：cli_xxxxxxxx"
              aria-label="飞书机器人 App ID"
            />
          </div>
          <div class="form-group">
            <label for="cfg-feishu-secret">App Secret</label>
            <input
              id="cfg-feishu-secret"
              v-model="form.platforms.feishu.app_secret"
              :type="showFeishuSecret ? 'text' : 'password'"
              placeholder="填写应用 App Secret"
              aria-label="飞书机器人 App Secret"
            />
          </div>
          <div class="form-group">
            <label for="cfg-feishu-domain">服务区域</label>
            <AppSelect
              id="cfg-feishu-domain"
              v-model="form.platforms.feishu.domain"
              :options="FEISHU_DOMAINS"
              aria-label="飞书服务区域"
            />
          </div>
          <div class="form-group">
            <label for="cfg-feishu-apibase">自定义 API 地址（可选）</label>
            <input
              id="cfg-feishu-apibase"
              v-model="form.platforms.feishu.api_base"
              type="text"
              placeholder="留空按服务区域自动选择"
              aria-label="飞书自定义 API 地址"
            />
          </div>
        </div>
        <div class="form-group" style="margin-top: 8px">
          <button class="btn btn-secondary btn-sm" @click="showFeishuSecret = !showFeishuSecret">
            {{ showFeishuSecret ? '隐藏' : '显示' }} App Secret
          </button>
        </div>
      </div>
      <div class="hint-text" style="margin-top: 16px">
        在
        <a href="https://open.feishu.cn/app" target="_blank" rel="noopener">飞书开放平台</a>
        （或 <a href="https://open.larksuite.com/app" target="_blank" rel="noopener">Lark</a>）
        启用「机器人」能力、在「事件与回调」中选择<strong>使用长连接接收事件</strong>并订阅
        <code>im.message.receive_v1</code>。无需公网 IP 或 Webhook。
        <strong>修改后需要重启 Bot 才能生效。</strong>App Secret 已配置时显示为
        <code>***</code>，留空保存不会清空原值。
      </div>
    </div>

    <div v-else class="card fade-in">
      <div class="card-header">
        <div class="card-title">OneBot 12 连接</div>
      </div>
      <div class="platform-cfg">
        <div class="platform-cfg-head">
          <div class="form-group grow">
            <label>OneBot 12（原生反向 WebSocket）</label>
            <div class="switch-row">
              <AppSwitch
                v-model="form.platforms.onebot12.enabled"
                aria-label="启用 OneBot 12 平台"
              />
              <span class="text-muted" style="font-size: 13px">
                {{ form.platforms.onebot12.enabled ? '已启用' : '已停用' }}
              </span>
            </div>
          </div>
        </div>
      </div>
      <div class="form-grid">
        <div class="form-group">
          <label for="cfg-ob12-host">监听地址</label>
          <input
            id="cfg-ob12-host"
            v-model="form.platforms.onebot12.host"
            type="text"
            placeholder="127.0.0.1"
            aria-label="OneBot 12 监听地址"
          />
        </div>
        <div class="form-group">
          <label for="cfg-ob12-port">监听端口</label>
          <input
            id="cfg-ob12-port"
            v-model.number="form.platforms.onebot12.port"
            type="number"
            placeholder="3002"
            aria-label="OneBot 12 监听端口"
          />
        </div>
        <div class="form-group">
          <label for="cfg-ob12-token">Access Token（可选）</label>
          <input
            id="cfg-ob12-token"
            v-model="form.platforms.onebot12.access_token"
            type="password"
            placeholder="留空表示不校验"
            aria-label="OneBot 12 Access Token"
          />
        </div>
      </div>
      <div class="hint-text" style="margin-top: 16px">
        <strong>反向 WebSocket 地址：</strong>ws://{{
          form.platforms.onebot12.host || '127.0.0.1'
        }}:{{ form.platforms.onebot12.port || 3002 }}<br />
        事件以 OneBot 12 原生格式直通，无需 v11 翻译；请在支持 OneBot 12 的协议端（如 NapCat /
        Lagrange.OneBot）中添加该反向连接。修改端口后需要重启 Bot 才能生效。
      </div>
    </div>

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">API 鉴权</div>
      </div>
      <div class="form-grid">
        <div class="form-group">
          <label for="cfg-server-api-key">服务端 API Key（写入 config.yaml）</label>
          <div class="input-group">
            <input
              id="cfg-server-api-key"
              v-model="form.api_key"
              :type="showServerKey ? 'text' : 'password'"
              placeholder="留空则不启用鉴权"
              aria-label="服务端 API Key"
            />
            <button class="btn btn-secondary btn-sm" @click="showServerKey = !showServerKey">
              {{ showServerKey ? '隐藏' : '显示' }}
            </button>
          </div>
        </div>
      </div>
      <div class="hint-text" style="margin-top: 8px">
        配置后，所有写操作（启停 Bot、修改配置、插件管理）都需要携带此 Key。<br />
        留空表示不启用鉴权（仅本地开发推荐）。
      </div>
      <div class="form-grid" style="margin-top: 16px">
        <div class="form-group">
          <label for="cfg-local-api-key">浏览器 API Key（本地存储）</label>
          <div class="input-group">
            <input
              id="cfg-local-api-key"
              v-model="apiKeyInput"
              :type="showLocalKey ? 'text' : 'password'"
              placeholder="填写服务端配置的 API Key"
              aria-label="浏览器 API Key"
            />
            <button class="btn btn-secondary btn-sm" @click="showLocalKey = !showLocalKey">
              {{ showLocalKey ? '隐藏' : '显示' }}
            </button>
            <button class="btn btn-secondary btn-sm" @click="saveApiKey">保存</button>
          </div>
        </div>
      </div>
    </div>

    <DataManagementCard />
    <AuditLogCard />

    <div class="card fade-in">
      <div class="card-header">
        <div class="card-title">高级配置（JSON）</div>
        <div class="action-bar">
          <button class="btn btn-secondary btn-sm" @click="loadConfigJson">加载当前配置</button>
          <button class="btn btn-primary btn-sm" :disabled="jsonSaving" @click="saveConfigJson">
            {{ jsonSaving ? '保存中' : '保存 JSON' }}
          </button>
        </div>
      </div>
      <div class="hint-text" style="margin-bottom: 12px">
        直接编辑完整配置（JSON 格式）。敏感字段（api_key / access_token）显示为
        <code>***</code>，保存时后端自动过滤占位符、保留原值。修改需符合配置模型约束。
      </div>
      <textarea
        v-model="configJson"
        class="json-editor"
        spellcheck="false"
        placeholder="点击「加载当前配置」填充"
        aria-label="完整配置 JSON 编辑器"
      />
    </div>
  </div>
</template>

<style scoped>
/* 平台适配器卡片 */
.platform-cfg {
  padding: 16px;
  border: 1px solid var(--border-color);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.02);
}
.platform-cfg-head {
  display: flex;
  align-items: center;
  margin-bottom: 14px;
}
.switch-row {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
  /* 说明文案较长时换行，不把开关压成一条缝 */
  flex-wrap: wrap;
}

.json-editor {
  width: 100%;
  min-height: 360px;
  resize: vertical;
  padding: 14px;
  border: 1px solid var(--border-color);
  border-radius: 10px;
  background: rgba(15, 23, 42, 0.6);
  color: var(--text-primary);
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.6;
  box-sizing: border-box;
}
.json-editor:focus {
  outline: none;
  border-color: var(--blue);
}

/* API Key 输入行：输入框撑满剩余宽度 */
.input-group input {
  flex: 1;
  min-width: 0;
}

/* "有未保存更改"提示条 */
.unsaved-banner {
  margin-top: 12px;
  padding: 10px 14px;
  border: 1px solid var(--blue, #38bdf8);
  border-radius: 8px;
  background: rgba(56, 189, 248, 0.08);
  color: var(--blue, #38bdf8);
  font-size: 13px;
}
.unsaved-hint {
  font-size: var(--text-sm);
  font-weight: 500;
  color: var(--accent-light);
}
</style>
