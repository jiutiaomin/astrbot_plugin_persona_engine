# 调研
- 官方源码：https://github.com/AstrBotDevs/AstrBot/tree/v4.30.4，已克隆核对 commit a5fc0afea9277c586f21d366b618a239c438451d。AGPL-3.0。
- 版本中的 `astrbot/core/star/context.py`: llm_generate(chat_provider_id, prompt, system_prompt)、get_current_chat_provider_id(umo)、get_provider_by_id、register_web_api；`astrbot/core/provider/provider.py`: EmbeddingProvider.get_embedding；`astrbot/core/provider/entities.py`: ProviderRequest.extra_user_content_parts、LLMResponse.completion_text、usage.input/output；`astrbot/core/persona_mgr.py`: resolve_selected_persona(umo,platform_name)；`astrbot/core/platform/astr_message_event.py`: 私聊判断、平台实例 ID、自身/发件人 ID、send_typing；`astrbot/core/star/register/star_handler.py`: on_llm_request、on_agent_done、on_waiting_llm_request、on_decorating_result；版本 docs/en/dev/star/guides/plugin-views/ 指定 views 和 Web API，astrbot.api.web.py 提供身份与 JSON。核心为 AGPL-3.0，本项目独立实现，采用 AGPL-3.0-or-later。
- https://github.com/jameswangchen/astrbot_plugin_memory : README 描述 SQLite、本地 embedding、关键词降级、去重衰减。借鉴设计思路，不复制源码，无新增 100MB 模型。
- https://github.com/yizyin2/astrbot_plugin_PersonaFlow : 按用户印象、全文总结/压缩和并发事务。改为 persona+平台实例严格隔离与证据原文的按需注入。
- https://github.com/SIiOC/astrbot-plugin-humanizer : README 描述去抖/延迟观察指标。避免篡改历史和故意无视用户，暂不覆盖 AstrBot pipeline。
- https://github.com/piexian/astrbot_plugin_simple_long_memory : 利用内置知识库，需 embedding 配置；本插件改为无外部数据库和可选 embedding。以上均为各仓库公开 README/提交描述，未复制任何实现或声称许可允许复制。
- https://docs.astrbot.app/dev/star/guides/listen-message-event.html 官方现行文档与 tag 源码交叉核对：动态字段临时 TextPart，可避免每轮修改系统提示破坏模型缓存。项目没有复制上游代码。

- 精确版本 `astrbot/core/agent_input.py:418` 显示 waiting hook 位于 wake-prefix 检查、输入构建及 admission 前；hook stop 会返回 None。严格限制 merge 为 Telegram、纯文本、无额外 provider 请求/命令/唤醒前缀、原生 runtime、同 scope/UMO，且默认禁用。触发合并后原生入场仍可能拒绝请求（并发配置变化），需要端到端验证。
- `astrbot/core/pipeline/process_stage/method/agent_sub_stages/internal.py` 与 `follow_up.py` 在 waiting hook 前调用 active turn 的 steer，只有 receipt 确认消费才不会另建 turn；官方 tag `docs/en/dev/star/guides/ai/agent.md` 说明原生 steer 中断生成、工具运行中则等待其结束。插件不私自取消 provider 调用。原生流程分段由 result_decorate 和 respond stage 执行，平台支持时启用 `platform_settings.segmented_reply`。这不是本插件自实现/实机验证。
