<!--
  Copyright (C) 2026 Zhou Zhe (aka luoqingci)
  SPDX-License-Identifier: GPL-3.0-or-later
  Additional terms under GPLv3 Section 7: see NOTICE
-->

<script setup>
import { ref, onMounted, useId } from 'vue';
import { useRouter } from 'vue-router';
import { request } from '../api/request';
import { useAppStore } from '../stores/app';

const router = useRouter();
const store = useAppStore();
const apiKey = ref('');
const showKey = ref(false);
const apiKeyId = `login-api-key-${useId()}`;
const loading = ref(false);
const errorMsg = ref('');
const authRequired = ref(true);

onMounted(async () => {
  try {
    const res = await fetch('/api/auth/status');
    if (res.ok) {
      const data = await res.json();
      authRequired.value = !!data.auth_required;
    }
  } catch {
    // 网络异常时按需要登录处理
  }
});

async function doLogin() {
  if (!apiKey.value.trim()) {
    errorMsg.value = '请输入 API Key';
    return;
  }
  loading.value = true;
  errorMsg.value = '';
  try {
    // 登录接口本身免鉴权；401 由本页呈现错误，不走统一跳转（已在登录页）
    await request('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: apiKey.value.trim() }),
      skipAuthRedirect: true,
    });
    store.setApiKey(apiKey.value.trim());
    router.push('/');
  } catch (e) {
    errorMsg.value = `登录失败：${e.message}`;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <main class="login-wrap fade-in">
    <div class="card login-card">
      <div class="login-logo">
        <h1 class="title">Qingci-Bot CE</h1>
        <span class="subtitle">Multi-Platform Bot Framework</span>
      </div>
      <form @submit.prevent="doLogin">
        <div class="form-group">
          <label :for="apiKeyId">API Key</label>
          <div class="password-field">
            <input
              :id="apiKeyId"
              v-model="apiKey"
              name="api_key"
              :type="showKey ? 'text' : 'password'"
              placeholder="请输入服务端配置的 API Key"
              autocomplete="current-password"
              autocorrect="off"
              autocapitalize="none"
              spellcheck="false"
              required
              autofocus
            />
            <button
              type="button"
              class="btn btn-secondary btn-sm password-toggle"
              :aria-pressed="showKey"
              :aria-label="showKey ? '隐藏 API Key' : '显示 API Key'"
              @click="showKey = !showKey"
            >
              {{ showKey ? '隐藏' : '显示' }}
            </button>
          </div>
        </div>
        <button
          class="btn btn-primary btn-lg"
          type="submit"
          style="width: 100%; margin-top: 16px"
          :disabled="loading"
        >
          <span v-if="loading" class="spin" style="display: inline-block" aria-hidden="true"
            >↻</span
          >
          {{ loading ? '登录中' : '登 录' }}
        </button>
      </form>
      <div v-if="errorMsg" class="status-bar error" role="alert">
        {{ errorMsg }}
      </div>
      <div v-if="authRequired" class="hint-text" style="margin-top: 14px">
        服务端已启用 API 鉴权，请输入 config.yaml 中配置的 api_key 登录。
      </div>
      <div v-else class="hint-text login-no-auth" style="margin-top: 14px">
        <div>当前服务端未启用 API 鉴权，无需登录即可使用控制台。</div>
        <button
          class="btn btn-secondary btn-sm"
          type="button"
          style="margin-top: 10px; width: 100%"
          @click="router.push('/')"
        >
          <span aria-hidden="true">◈</span> 返回首页
        </button>
      </div>
    </div>
  </main>
</template>

<style scoped>
.login-wrap {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.login-card {
  width: 380px;
  max-width: calc(100vw - 40px);
  padding: 32px 28px;
}

.login-logo {
  text-align: center;
  margin-bottom: 26px;
}

.login-logo .title {
  font-size: 26px;
  font-weight: 800;
  background: linear-gradient(135deg, var(--accent-light), var(--blue));
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
  background-clip: text;
  letter-spacing: 1px;
}

.login-logo .subtitle {
  display: block;
  font-size: 10px;
  font-weight: 600;
  color: var(--text-muted);
  letter-spacing: 2px;
  text-transform: uppercase;
  margin-top: 4px;
}

.password-field {
  display: flex;
  align-items: stretch;
  gap: 8px;
}

.password-field input {
  flex: 1;
  min-width: 0;
}

.password-toggle {
  flex-shrink: 0;
}
</style>
