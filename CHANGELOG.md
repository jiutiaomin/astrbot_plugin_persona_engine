## v1.0.0-rc

- 基于内部版 v1.6.2 发布首个候选版。统一插件元数据、面板和安装说明中的当前版本，补充仓库地址和离线说明书。
- 延续原有四套主题、记忆、人格、语音、贴纸和主动消息逻辑。未改变数据库结构或配置项。
- 以下保留历次内部版本编号，供核对功能变更。

## v1.6.2 管理面板

- 沿用布局、四套主题、磨砂与自定义配色。统一标题、正文、辅助文字、焦点和触摸反馈，调整小屏筛选及常用操作间距。
- 按控件、浮层和页面分配运动速度。位置和透明度分开计算，保留中途反向、动效设置以及旧版减弱模式。简化选中条的布局与绘制。
- 同来源的记忆和成长依据可往返。模型调用行与 Token 明细可互相定位，检测项可进入已有设置。关联页的返回入口保留当前会话的筛选、滚动位置与非敏感配置草稿。
- 合成记录展示已有状态和失败信息，不猜测未记录的模型决策。语音服务、API、业务逻辑、模型、数据格式与配置项保持 v1.6.1 原样。

## v1.6.1

- 语音中心新增独立的「音色配置」工作流程。草稿可反复试听，确认应用后生效。试听和日常记录各保留最近 100 条可见结果，分开清缓存，共用真实额度。修复面板自动解包导致旧缓存无法回放的问题。缓存已过期或被清理时显示原因。
- 语音中心和图库按当前会话直接加载，同一请求进行中会合并，旧请求迟到会被丢弃。首次打开、空列表和读取失败分别显示。
- 「人格与状态 → 性格成长」显示最近 30 次实时分析的提取、通过、拒绝和重试情况，以及每项候选的证据进度。沿用原有阈值和核心人格。没有旧批次的追溯数据。
- 「外观 → 动效设置」提供物理弹簧参数、三种预设、即时预览、恢复和旧版动效。遵从系统减少动态效果偏好。

## v1.6.0

- 新增可独立启闭的 Telegram 语音中心，默认关闭。包括服务配置与鉴权测试、预设/文字设计/声音复刻、试听与参考声音、表达策略、情绪/语速、主动语音、用量和缓存管理六个模块；延续既有自定义主题与移动端设计。
- 首版接通小米 MiMo 三种语音合成模型，使用同一次聊天回复的表达计划；真实 WAV 校验并转码 OGG/Opus 或 MP3。主备手动切换，确认授权才传参考声音，其他服务及语音识别预留。
- 语音并行合成、按序发送，可配倾向、间隔、每小时轮数、段数、字数、每日次数/字符预算、录音状态与额外等待。台词不重复显示；合成失败最多一次安全重试后文字回退，平台投递不明不重发；紧急、设置变化、话题打断、热卸载复核并取消过期发送。
- schema 6 增量补建 voice_receipts，独立 voice.sqlite3 保存语音配置、参考样本、计量与缓存；助手近期可靠投递记录仅辅助指代、不成为用户事实；普通备份不含私有语音库。原有记忆、贴纸、角色、主回复、自动导入、界面和预算默认沿用。
- 修正离线回归对并行合成调用次序的错误假设；增加故意让后一段先合成、仍按正确顺序投递的测试。完整用户说明书提供 Markdown 与离线可搜索 HTML。验证范围见 TEST_REPORT.md；未部署、未调用真实语音或 Telegram。

## v1.5.4

- AstrBot 当前私聊新增「确认并自动导入全部 N 条」。一次确认后按 50 条分组处理，保留手动试验入口。
- 复核全部合格来源，按整次作业计算请求与 token 上限。保存进度，严格按顺序重试。暂停时结算在途结果，取消后禁止迟到响应写入记忆。
- 完成后统一去重并合入，冲突与旧计划保留待确认。支持整次撤销和结果计数。沿用 schema 6、现有配置和界面主题。

## v1.5.3

新增长期记忆页「一键导入 AstrBot 历史」，自动绑定当前私聊与角色，只读分页，复用已有影子审核。新增同源文件互认、合并消息重叠检查、重复点击保护与同引文去重。保留 schema 6。

## v1.5.2 基于 v1.4.6 独立副本

- A 完成 schema 6、来源清洗、日期未知、去重、分析协议、租约与有限重试。
- B 增加入站原文、批次、弱送达登记、短时工作卡、临时上下文和分槽检索。保护原生历史不被隐式重写。
- C 增加事实修订、任务状态、证据时间和主动发送前复核。适配器匹配不再作为已发送问句注入。
- D 加入影子试验、候选审核、定向撤销、计量与诊断。沿用旧界面、设置和贴纸路径。

# Persona Engine v1.4.6

- 表情偏好新增「限制发送间隔」（默认开启，90 秒，1–86400 秒）与「限制同图重复间隔」（默认开启，15 分钟，1–1440 分钟）；两个独立开关，OFF 保留设置值。
- 图库匹配、最终发送与原生预览恢复共用同一配置策略；发送锁内重核当前配置、角色权限与最新轮次。关闭冷却仍保留单轮去重、频率、匹配、主动/紧急安全边界。
- 继续记录关闭期间真实发送时间；不增加模型调用，不修改数据库结构。主动消息仍是原先的纯文字通道。

# Persona Engine v1.4.5

- Telegram 连发合并拓展至同一私聊的文字、照片、静态/动态贴纸；保留顺序、原始消息 ID、完整组件与贴纸身份。原生图片准备仍由 AstrBot 执行；先于 follower 停止处理清理归属。
- 保留已授权的 persona_expression 工具入口；频率或语境禁止时通过正常工具结果跳过，不删除工具、不检索图库、不发送贴纸，不更改滑块概率。未授权工具不补装。避免频率拒发导致 tool not found。
- 原有静默区间、批次随机、冷却、延迟、模型配置及 SQLite 均保留。引用、指令、紧急和其他媒体不进入合并。

# Persona Engine v1.4.4

- 「表情与表达 / 表达偏好」新增插件级 0–100% 滑块；每个合并轮次最多一次概率判定；默认 100% 维持旧版机会，仍需模型主动选择并满足冷却。
- 新增回应意图提示、泛词过滤、更具体的场景词，同等相关度/偏好下优先人工及视觉标签；问句或请求不能被仅图回复顶替。保留文字兜底，不新增聊天模型请求。
- 修复三个时序问题：繁忙事件循环下过期批次吞入晚到消息、合并后沿用首条片段误关流式、先图/仅图在最终回复延迟之前发出。无需更改原有静默时间或数据。
- 调整请求级工具过滤，未选中本轮的表情不会影响其他请求工具列表；受控的原生预览不因概率为 0 变成普通照片，原生普通图片通道未改变。

# Persona Engine v1.4.3

- 支持 AstrBot 4.30.4 和 4.30.5，修正安装及加载时的版本限制。
- 同时识别消息组件的本地贴纸路径与新版媒体解析器生成的单张预览。多个附件或引用消息来源不明确时不按新版路径自动转换。不额外下载图片，不修改 AstrBot 核心。
- 保留已有配置、记忆库、图库和向量索引，无需数据迁移。

# Persona Engine v1.4.2

- 修复自然短句中已有明确情绪标签却因整句匹配分数偏低而漏选的问题。增加完整标签、有限近义提示和否定词过滤，保留语义检索和原有门槛。
- 区分没有匹配、会话冷却、单张贴纸冷却。在新消息赶超旧轮次时，已授权工具返回跳过说明，不发送过期贴纸。
- 原生贴纸与普通图片分流规则不变。沿用原始图库和索引，无数据库迁移。

# Persona Engine v1.4.1

- 新增当前请求内的 Telegram 贴纸预览分流，保留原生文件身份、普通图片、消息顺序和权限检查。重复调用与冷却期间不补发。
- 主动消息分开显示生效状态与编辑草稿。增加跨午夜冲突提示、时区与免打扰联动、中文运行记录和撤销按钮。
- 自然结束绑定同一私聊与人格，改为十分钟内紧接的一轮。支持简短回应和明确不回复请求。新消息和新的主动提问不会沿用旧收尾状态。
- 长期记忆、成长历程、运行日志、主动消息记录和备份列表支持展开更多。无数据库结构变更。

# Persona Engine v1.4.0

- 支持 Telegram 普通贴纸合集预览、确认、后台导入、去重、进度和停止，覆盖静态、动画、视频格式。
- 图库升级前自动快照。支持本地 Emoji 标签、视觉模型选择、手动标签保护和向量补建。
- 自主表达遵守当前人格的工具权限和情绪开关，过滤错误回复和过期发送，保留文字兜底。
- 图库面板增加分页、合集筛选、收藏筛选、试选、识图与运行诊断。

---

# Persona Engine v1.3.0

- 统一召回和整理卡片，支持折叠历史、独立暂停语义检索。
- 增加当前私聊运行日志和一键检测，按需加载表情图库，备份同时包含图库快照。
- 整合私聊表情选择、手动导入、贴纸收藏和视觉标注，三个开关默认关闭。
- 合并期间的输入提示延后由插件按事件处理，无需改动 AstrBot 源码。

---

## v1.1.4
修复切换页面期间玻璃卡片短暂失去模糊的问题。

---

## v1.1.3
统一主动消息卡片间距，扩展卡片透明度，放大立绘，调亮鲸歌主题。

---

## v1.1.2
选中层到达目标后保留，连续点击从当前画面继续。修复详情弹窗缩放中的选中层偏移。两套主题使用基于原参考图生成的透明立绘，随视口定位，居中于左侧三分之一宽、三分之二高的区域。

---

## v1.1.1
选中层到达目标后保留，连续点击从当前画面继续。修复详情弹窗缩放中的选中层偏移。侧栏增加两套主题的半透明角色立绘。

---

## v1.1.0
统一记忆页分段导航与玻璃工具区，替换图标，增加两套角色主题、选中指示滑动、方向切换和弹窗返回动画。新增管理员外观接口，支持受限 iframe，文件独立原子替换，保存时合并连续操作。

---

## v1.0.0
九个主页面，合并人格与状态。优化全宽环境光、桌面侧栏、情绪曲线和手机布局。成长证据、自动适配、审批、回滚、八维情绪及对话目标保存在 SQLite schema 5。停止后台自动改写原生人格。关系正向增量递减。退出时等待已提交的数据库任务关闭连接。

---

## v0.4.4 开发快照
移除独白页面、设置、生成、存储及管理接口，保留旧库数据。

## v0.4.3 开发候选
桌面透明侧栏、预留滚动条空间，浅色与深色新增卡片透明度、环境光。主动消息手动时区改为浏览器 IANA 列表选择。
长期记忆折叠导入历史，避免跨类别自动更正和英文单词误匹配，仅对进入主回复上下文的召回项增加本次召回计数。
关系与情绪开关控制临时语气提示。情绪达到 ±0.5 对应开心或生气，单轴不能区分所有负面情绪。角色心声由后台分析根据用户文本生成，默认关闭，不提供隐藏推理。成长算法保持原样。
兼容 schema 4，预算默认关闭。未部署。以下旧版记录仅供参考。


## v0.4.1
- Proactive message settings use the same accessible Material-style switches as the rest of the manager. Explicit send authorization is unchanged.
- DND timezone now supports manual IANA selection and explicit automatic browser detection on save. The effective zone is persisted per scope; old values migrate as manual without changing schedules. Detection failure preserves the saved configuration.

# Changelog
## v0.1.0 (2026-12-23)
- SQLite 本地作用域、批量证据记忆、混合检索、更新归档、命中巩固和后台维护。
- 关系、情绪、选配成长/虚构角色旁白、人格版本回滚、时间注入。
- 官方请求、完成与装饰钩子；有界延迟、输入状态。
- Dashboard 管理视图、手动编辑删除、备份和分析 Token 统计。
- 新增实验性 Telegram 纯文本连发合并、预提交时热重载放行；原生 runtime 的 steer / 分段由框架承担。
- 完整 AstrBot 实机 / Telegram / DeepSeek 端到端尚待验证，尤其是 merge 和其他插件兼容性。

### v0.1.0 WebUI hotfix
- Explicit official Bridge SDK script before the page script; verified in real AstrBot 4.30.4 Dashboard.

## v0.2.0 — 记忆引擎和真实管理界面
- SQLite v2 自动保留迁移前备份，多证据、明确更正和冲突审阅、事实版本与人工编辑历史，保护核心条目。
- UTF-8 中文短词关键词兜底，FTS5 trigram 可用时加权，关键词/可选向量 RRF，严格限定会话及角色。添加正式 LLM 工具 persona_search_memory / persona_get_memory。
- 一次后台分析提出结构化操作；摘要用于检索和审阅，正式回复仅注入精确证据及标签。保留已有虚构角色状态、成长回滚、时间感知、延迟与合并。
- V3 全部十页连接实际 API，保留四种外观、浏览器本地壁纸和自定义色彩。
- 后台每日 Token 软预算，实际已报告用量及未知状态；增量整理日志及本地 SQLite 备份。

- Windows 验证修正迁移备份连接关闭；有界近义重复候选待人工合并证据；关系状态基于内容限幅调整。

## v0.3.0 — 导入、原生人格联动与自由配置
- SQLite v3 迁移前一致备份；从 v2 保留证据和原记忆。导入支持 Telegram JSON、AstrBot 对话 JSONL、Memory Companion 便携 JSONL 和通用 JSON/CSV/TSV TXT，身份/范围确认、重复跳过、可恢复后台分析、旧记录冲突不自动覆盖。
- 原生 PersonaManager 读取与修改实际角色 system_prompt，保留原生其他字段，原生版本记录与回滚、专用角色显式自动同步及白名单风格；检测外部改动阻止覆盖。
- 每会话好感度、熟悉度、信任度、默契及当前情绪数值，以及变化速度、限幅、恢复时间可编辑。
- 固定/滑动合并窗口、条数与总等待；固定/动态延迟、速度与上限；新消息在生成期间到达时跳过旧回复的额外等待。配置保存加锁，导入队列不会擅自冲刷正常私聊尾批。

## v0.3.1 — 连续消息与回复节奏修补（隔离候选）
- 修复 v0.3.0 合并本批跟进消息导致旧时间标记误判、中断固定/动态延迟；动态延迟不再抵扣用户等待输入合并的时间。
- 总等待可设 0.2～20 秒（旧上限 10），面板与验证一致，新增越界字段提示。
- 只观察已唤醒的 Telegram 私聊消息，原生 steer 无须等待钩子也能更新到达标记；不额外唤醒、取消或输出。
- 选配 per-turn 非流式（默认开、仅延迟生效的普通 Telegram 私聊文本），4.30.4 官方等待钩子后重新读取 enable_streaming；避免流式文字提前显示。全局设置不变。
- schema 3 不变；未安装生产。新增秒级合成回归及 pinned core 源码控制流契约验证。

- Windows: distinct arrivals within the same monotonic clock tick now receive strictly increasing markers, preserving interruption behavior.

## v0.3.2 (diagnostic candidate)
- Opt-in 10-minute timing trace; selected private Telegram scope, memory-only 256-event ring, anonymous sequence numbers, phase labels, timing and fixed skip reasons. No bodies, raw IDs, credentials, database writes or uploads.

## v0.4.0 candidate
- Random quiet interval (10-17 s, 1-60 adjustable), one sample per batch, reset on each fragment, optional user caps; durable legacy migration preserves existing fixed/sliding settings.
- Schema 4 with backup, AI importance proposal and provenance, manual weight/block controls.
- Per-scope opt-in proactive scheduling, DND/time segments, evidence-weighted selection, unanswered pause/resume, fail-closed target/reservation/dispatch.
- Optional conservative mutual closing; no Telegram read receipts.
- Preserve timing diagnostics, add sample timing; 11 management pages.

## v0.4.2
- Add manually switchable background token budget enforcement, default OFF for unconfigured installs and preserving the existing numeric limit. Keep accounting when disabled; expose budget exhaustion in proactive status.
