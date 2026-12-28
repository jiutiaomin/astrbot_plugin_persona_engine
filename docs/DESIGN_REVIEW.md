# v1.6.2 界面审查与实施顺序

对象为 v1.6.1 原包，使用相同脱敏合成数据在实际管理页面操作。桌面 1366 × 900 与移动视口 390 × 844 已截图，另录制了 8.5 秒关键操作。下列原则源自实际渲染后阅读的官方页面。数值是本插件的取舍，并非 Google 对网页强制指定的数值。

## P0　先解决断裂和重复计算

- [物理动效](https://m3.material.io/styles/motion/overview/how-it-works) 与 [Expressive 主题](https://m3.material.io/blog/m3-expressive-motion-theming) 将效果和空间分开。管理面板采用接近 Standard 的小幅回弹，详情保留更强的空间关联。旧版缩放和透明度共用一个信号，裁剪透明度仍可能二次闪动。改为快、中、慢三档，效果单调趋近，保留位移速度与可调参数。
- [转场](https://m3.material.io/styles/motion/transitions/applying-transitions) 仍含旧时长系统，本版采用其层级关系和先后顺序。顶层短淡出入，同级优先移动选中条，只有卡片详情建立容器联系。参考 [web.dev](https://web.dev/articles/animations-guide)，不在逐帧回调测量全页，不补全局 will-change。保留磨砂但避免让整屏磨砂祖先平移。首轮主线程 14 步三次运行，布局次数中位 364，4 倍 CPU 降速下 309，后者的帧间隔 P95 中位 12.2 ms。测量与录制分开执行。
- [基础规范](https://m3.material.io/foundations/) 与 [结构和焦点](https://m3.material.io/foundations/designing/structure) 要求任务可追踪，操作顺序可预测。当前记忆详情只有原文，成长日志也只有片段。只按同私聊证据 ID 和现有用量 ID 关联，返回恢复滚动、筛选及非敏感草稿，切换会话隔离。合成状态不等于模型决策，禁止按时间邻近推断。

## P1　改善扫描、操作和反馈

- [文字](https://m3.material.io/styles/typography/applying-type) 区分标题、正文、辅助和标签，不把所有内容加粗。旧版详情有重复的键与时间、缺值分隔符、移动端标题说明末字孤行。[列表](https://m3.material.io/components/lists/guidelines) 用稳定的主文字起点、辅助信息和行尾操作，Token 数字用等宽数字。
- [间距](https://m3.material.io/m3/pages/grids-spacing) 按任务分组，桌面保留双栏，移动端保留现有折行结构。截图中导入历史摘要贴住下块、筛选最后一项挤到下一行。修整 4/8 像素间距、圆角与文字行高。[导航栏](https://m3.material.io/components/navigation-rail/specs) 的整行命中区用于现有侧栏，不强行替换为图标轨。
- [交互状态](https://m3.material.io/m3/pages/interaction-states) 区分选中、悬停、键盘焦点、禁用和处理中。优先为主要触屏控件提供约 48 CSS 像素操作高度。添加明确的等待、空态、重试与保存结果，系统减少运动时取消空间动画。

## P2　复测与交付

以同样脚本比较时间步、真实无头浏览器主线程和 4 倍降速，检查四主题、滚动返回、错误重试、键盘、移动端与低动效。保留原配置和后端字节，分别记录无法确认的实机表现、主观观感与缺失字段。
