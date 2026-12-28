## v1.0.0-rc

当前候选版由内部版 v1.6.2 重新编号。发布时同步 metadata.yaml、管理页版本、README 与说明书。只用模拟数据测试，不提交真实配置、密钥、缓存、私聊数据或本机路径。

## v1.6.2 管理面板

本版本仅调整 views/manage/index.html、版本元数据、测试和说明。模型与语音处理、API 和生产数据保持不变。关联只用同会话同来源或同一用量行，严禁通过短语和时间猜测触发关系。检查返回路径不跨 scope、不自动发起检测、不保留敏感凭据。保留旧版减弱路径和系统偏好。更改动效后复测 Node、Edge 沙箱四宽度和顶层键盘操作，性能采样与录屏分开，不把模拟帧率当作实机测量。

## v1.6.1 维护约定

- 语音试听通过已保存服务执行。仅模式、预设、设计与样本允许放进 draft，校验 revision、确认、样本归属及预算，不写正式配置。对外播放响应保持 audio_base64。AstrBot 面板会自动解包顶层 data。实测 tests/native_voice_contract.py 需要 Node 与本地 4.30.5 dashboard 源码，包含 tests/dashboard_voice.cjs。
- views/manage/index.html 的异步媒体请求按 scope 隔离。离开页面要释放播放器和迟到回调。过期缓存、请求失败和无数据要分开。成长诊断只留固定原因、时间和计数，与批次同事务，禁止保留模型原文。候选进度复用真实规则。历史分析不进入诊断。
- 外观配置字段 motion 对旧文件可选。物理动效共用帧回调，遵循系统减弱设置。手动减弱保留旧版路径。运行 node tests/webui_vm.cjs 和 tests/browser_smoke.py，检查四宽、四主题、速度连续性、草稿回放和角色切换。仅临时目录、模拟服务与合成数据。更新说明书 Markdown、离线 HTML 和验证报告。

## v1.6.0 语音中心维护合同

基于 v1.5.4，禁止修改运行中的 AstrBot、真实库/配置、真实模型密钥与音频。voice_provider.py 只实现服务商单次请求与真音频校验/转码，不持久化、不投递；固定 MiMo 官方端点，不允许模型控制地址/密钥/文件路径。voice_center.py 管理 scope、密钥脱敏、参考音频授权、原子次数/字符预算、最多一次安全重试、状态 revision、独立私有库及缓存。禁止自动切换备用服务、把未知请求当零成本、暴露参考文件内容或写对话原文到语音合成元数据。voice_delivery.py 只通过已验证的一对一 Telegram 事件与真实 PTB 回执执行计划，合成可并行但投递必须按段落顺序；同轮送达失败不确定不得重放，同一批次与序号幂等。合成与平台投递失败要区分，生成非最终回执。热卸载停止指示器/合成/投递并丢弃迟到结果。工作记忆关闭不保留回执原文；助手台词不能成为用户事实。保留既有合并、表情工具、历史直读、人格、UI 与 scope 隔离。schema 6 兼容补建 voice_receipts，单独 voice.sqlite3 不含于普通记忆备份；整体回退需保存完整数据。

验收：tests/test_voice_provider.py、test_voice_center.py、test_voice_delivery.py，完整 unittest、compileall、native_voice_contract.py（真实 4.30.5 对象+httpx.MockTransport/本地 PTB 替身），Star 两生命周期、原生媒体与时序合同、Edge 四宽四主题和 Node VM。并行合成测试以台词/语气配对和**最终投递顺序**为准，不依赖任务启动顺序；故意反序完成测试必须通过。详细面向用户的说明保持 USER_GUIDE.md 与离线 HTML 一致。真正 MiMo、音色质量、付费和 Telegram 真人收件均另行授权验证，不宣称离线等于上线。

## v1.5.4

自动导入只接受管理员在当前私聊直读预览上显式提交 auto_all=true 与准确条数。提交时复核完整清单，禁止文件导入开启自动合入。astrbot_auto 只标记作业模式，证据来源与摘要仍为 astrbot。保留现有 50 条试验手审。每次结算、保存进度及末次合入共用事务，不得持有写锁等待模型。回归 tests/test_host_history.py 的 1,068 条自动队列、暂停、恢复、撤销、重试与跨来源去重，另测原生只读和 Edge 入口。

## v1.5.3

历史直读只允许当前管理员选定的真实 Telegram 私聊，禁止接受客户端提供的会话 ID 或数据库路径。预览与提交复核使用同一个 host_history.preview，保持事件 digest 与文件路径一致。必须在隔离环境复测 tests/native_history_contract.py 和 tests/test_host_history.py。

## v1.5.2 入口和回归约束

在独立副本运行测试。禁止生产数据、外发测试、改写宿主历史或调用付费模型。复测命令与矩阵见 TEST_REPORT.md。schema6.py 只做增量迁移。source_events 以 scope 和 source_id 关联 turns 原文。jobs.py 只在短事务领取、结算，禁止跨网络持有写事务。shadow.py 不得直接替换真实库。analysis_protocol.py 验证 schema 1，lifecycle.py 管理当前事实与任务，旧手工修订不可由模型覆盖。工作卡、自动召回、工具和主动联系都必须复核有效性。保留既有贴纸与合并约束。

## v1.4.6
冷却统一通过 Cooldown.from_settings、Gallery.selection、PersonaEngine.art_ready、StickerBridge.blocked 读取。不要在任何真实贴纸发送路径硬编码 90/900 秒或绕过 send_lock。保留已授权工具、每轮去重、角色检查及频率/严肃场景。默认开关兼容旧配置，关闭不清空 last/uses，未知发送结果不能当轮重试。

## v1.4.5 维护说明
不要为了媒体合并修改 AstrBot core。使用实际 PreProcess、collect_initial_request 与 prepare_request_images 验证本地视觉文件及 owner。批次中原始消息/贴纸元数据分开，第一条 raw_message 不是整个批次的 raw；禁止伪造 album 额外成员 ID。频率拒发送正常工具结果，不能擅自追加未授权工具。

## v1.4.4 维护说明
不要修改生产数据、绕开插件权限或向 Telegram 发送测试。先读 README、TEST_REPORT 和 CHANGELOG。合并每批只抽一个静默时长，机会频率每批只抽一次，不把已过截止线的消息并回上一批。人工延迟应在最终贴纸与文本前完成。注意普通图片通道、请求本地工具、问句文字兜底和原生流式边界。

## v1.0.0
自动适配不要求用户确认，不自动写入原生核心人格。成长仅使用当前私聊真实互动证据，重大变化经审批。保留旧版快照。修改后复测数据库卸载、schema 4 → 5、情绪开关隔离、主动消息保护和九页四主题。

---

## v0.4.3
保持情绪与关系独立开关，紧急求助跳过语气提示。

# Handoff
目标：AstrBot v4.30.4，优先保持私聊主体聊天不受后台错误影响。先读 RESEARCH.md/ROADMAP.md。不要修改 AstrBot core。禁止跨作用域查询，删除/迁移须可追溯，禁止使用真实私人聊天测试。主回复只注入有限临时数据，不修改稳定 system prompt，不泄露推理。每次修改运行 unittest 与 compileall，保留已验证和待验证区别。后续重点为真实安装/WebUI/Telegram 端到端、去抖合并、安全分段与落地回归；不引入未经核验 API。

v0.2 数据库迁移先备份。保持 V3 UI CSS/外观代码，不再使用虚构示例值。任何新写入需当前 scope 且原文核验；摘要不是真实证据；人工记忆明确标注。在真实部署前需先备份现有目录并验证用户授权、避免影响正在运行的私聊。主动工具、模型用量、分段及 Provider 真实体验的实机限制参见 TEST_REPORT.md。

v0.3 的导入必须先预览、明确选择源身份和目标 scope、确认后才写入；历史事实不自动更正实时事实，旧归档明确标注来源。原生人格只通过核验的 PersonaManager 方法修改 system_prompt，保护其它字段；自动同步仅明确专用角色及中性风格白名单，哈希变化时停止。严禁在测试中使用真实私人聊天或修改生产人格。

## v0.4 rules
- Do not enable or send real proactive messages during development. Synthetic provider, adapter, data only. The per-scope target must originate from a genuine private Telegram event; never accept destination from a dashboard field. Keep opt-in and DND, caps, restart idempotence and final inbound checks. Unknown send result is not a receipt and must not be retried automatically.
- Keep legacy migration flag durable until config save, preserve weights and evidence, make simulated closure fail open for unknown context.

旧库未使用的数据表不主动删除。
