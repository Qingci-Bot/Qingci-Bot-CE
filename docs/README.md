# Qingci-Bot CE 文档中心

> 本目录按读者角色划分为**用户上手（guide）**、**运维与打包（operations）**、**框架开发（development）**、**插件开发（plugin）**与**历史归档（archive）**五大分区。

## 1. 用户上手与配置（`guide/`）

| 文档 | 内容 |
| --- | --- |
| [快速开始与安装](./guide/quick-start.md) | 环境要求、源码 / Docker / Linux 发行版包安装、首次配置向导、CLI 参数与管理命令 |
| [消息平台接入配置](./guide/platforms.md) | OneBot 11 / OneBot 12 / Telegram / QQ 官方机器人接入步骤与限制说明 |
| [配置参考](./guide/configuration.md) | LLM、内置记忆插件、完整 `config.yaml` 字段、环境变量与进阶功能开关 |
| [故障排查](./guide/troubleshooting.md) | 按现象定位的常见问题与排障清单 |

## 2. 运维与打包发布（`operations/`）

| 文档 | 内容 |
| --- | --- |
| [生产部署](./operations/deployment.md) | 向量检索初始化、PostgreSQL 迁移、systemd 与协议端断连恢复 |
| [打包与发布](./operations/packaging.md) | PyInstaller 后端、Electron 桌面壳（单 Chromium 渲染桥接 / 异步解压）、Linux deb/rpm、macOS arm64 与自动发布流水线 |

## 3. 框架开发与参考（`development/`）

| 文档 | 内容 |
| --- | --- |
| [系统架构](./development/architecture.md) | 分层架构、OneBot 12 数据流、进程模型、AppScope 与核心模块 |
| [项目结构规范](./development/project-structure.md) | 目录职责、产物归属、分层依赖方向与文档分工 |
| [编码规范](./development/coding-standards.md) | 类型/命名/分层/异常处理约定、质量门禁、新增平台适配器清单与 Git 约定 |
| [HTTP & WebSocket API](./development/api.md) | REST 端点、WebSocket 推送清单、鉴权与错误约定 |
| [前端开发](./development/frontend.md) | Vue 3 + Vite + Pinia 前端开发命令、页面路由与目录结构 |

## 4. 插件开发专题（`plugin/`）

| 文档 | 内容 |
| --- | --- |
| [插件开发总览](./plugin/README.md) | `Plugins-SDK` 定位、命名与目录结构、`PluginBase`、`PluginStatus`、`plugin.json` 与加载方式 |
| [匹配器、规则与多平台](./plugin/matchers-and-rules.md) | `Matcher` / `Rule` / `Permission`、子指令、类型化消息段、会话阶梯与完整示例 |
| [生命周期、依赖注入与协作](./plugin/lifecycle-and-di.md) | DI 容器、`Depends`、数据目录、第三方依赖、钩子、`EventBus`、`require`/`export` 与中间件 |
| [进阶能力与扩展](./plugin/advanced.md) | `@llm_tool`、配置表单 Schema、热重载、i18n、`SessionState`、Web 页面/API 与常用接口 |
| [插件测试（TestBot）](./plugin/testing.md) | 基于 `bot.testing` 的轻量测试沙箱与事件工厂 |

## 5. 社区治理与历史归档

| 文档 | 内容 |
| --- | --- |
| [README](../README.md) | 项目门面、核心特性、下载形态与合规声明 |
| [CONTRIBUTING](../CONTRIBUTING.md) | 贡献流程、开发环境、版本号管理与发版流程 |
| [SECURITY](../SECURITY.md) | 安全策略、漏洞报告流程与安全实践 |
| [CODE_OF_CONDUCT](../CODE_OF_CONDUCT.md) | 社区行为准则 |
| [CHANGELOG](../CHANGELOG.md) | 近期版本变更记录（`1.22.0` 起） |
| [历史变更归档](./archive/changelog-history.md) | `1.21.0` 及更早版本的完整变更历史 |
