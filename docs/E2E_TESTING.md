# 离线浏览器端到端测试

在已准备好依赖的 macOS 或 Linux 工作树根目录运行以下命令。

```sh
uv run python scripts/run_e2e.py
```

命令启动本次运行专属的 Datakeel API，直接提供仓库跟踪的 `datakeel/web_dist`。Chromium 在桌面 1366×900 和触屏手机视口 390×844 各跑十条旅程。退出码 0 表示全部 20 项通过。手机视口使用 Chromium 移动设备模拟。

## 本机依赖与复现

使用仓库已有的 Python 环境、Playwright（仓库版本 1.56.1）和本地 Chromium 或 Chrome。需要让外层 uv 也强制离线并使用现有锁文件时，运行以下命令。

```sh
uv run --offline --frozen python scripts/run_e2e.py
```

驱动按顺序从 `web/node_modules`、全局 npm 模块、当前 Python 环境已安装的 Playwright 包中解析。Python 包自带的 Node 可执行文件也可用于没有系统 Node 的环境。浏览器优先使用匹配的本地 Playwright Chromium 或 headless shell，然后查找系统 Chrome 或 Chromium。设置 `PLAYWRIGHT_BROWSERS_PATH` 可以选择已有的浏览器缓存。可执行文件也可以直接指定。

```sh
DATAKEEL_E2E_CHROMIUM="$(command -v chromium)" uv run python scripts/run_e2e.py
uv run python scripts/run_e2e.py --chromium "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
```

每次运行都会创建临时 HOME、SQLite 数据库和本地对象目录。编排器先执行完整的 `datakeel demo --once`，再用仓库的服务生成两版交付样本、已完成和等待审批的工作流、一个真实执行的 fake-provider 评测。API 仅监听随机分配的 IPv4 回环端口，编排器核对健康响应、本轮数据集 ID，以及服务返回的首页与当前工作树构建产物的字节是否一致。

每条旅程都有独立的浏览器上下文，初始为英文浅色。旅程串行使用同一份临时数据，因此能检查真实持久化、审批记录和签署回执。两个视口使用不同的发布标签和记忆文本。Python 服务进程使用独立配置，并通过 socket 审计钩子拒绝外部 DNS 和连接。浏览器只允许本次 API 的源，禁用 Service Worker，拦截外部 HTTP 和 WebSocket。测试期间的 API 请求、页面和静态资源均由真实服务处理。

## 业务覆盖

| 旅程 | 浏览器验证 |
| --- | --- |
| J1 工作台 | 用审批、任务、数据集接口核对待办总数和三类队列的数量与筛选链接，确认空队列不占位。检查三组导航，双向切换 Focused 与 All 后分别刷新，再按 ⌘K 跳转到知识图谱。 |
| J2 证据 | 手机端先展开筛选工具。用验证分区（val）筛选实际样本，保存、刷新、加载并核对恢复后的结果。导出 JSON 后篡改 `datasetId`，再核验非法 `dataset_id` 的输入。两次均须显示拒绝提示，本地切片内容保持一致，后端写请求数为零。 |
| J3 质量 | 从指定数据集的详情链接进入质量页签，逐项检查五维 SVG 与分值一致，筛选重复问题，核对测量证据并打开文件与证据视图。 |
| J4 版本 | 比较修正前后的分区数量和移除文件，用实际清单重算两个快照的 SHA-256，通过 UI 签署交付并打开成功回执核对发布 ID。 |
| J5 工作流 | 目录徽章、运行历史筛选、已完成步骤的真实输出、等待人工审批的步骤及对应审批单。 |
| J6 追踪 | 检查跳转焦点、调用链折叠与展开，用接口记录数核对调用列表和治理统计，验证 Agent Ops 指标、P50/P95 和已执行的评测记录。 |
| J7 Agent 与 Copilot | 在数据集上下文中发送消息，核对回复、编辑并保存为记忆，在完整会话核对消息，再到 Memory 按来源会话找回记录。 |
| J8 问数与图谱 | 问数示例填入输入框，选择示例图谱，核对图形中实际渲染的节点、边与 API 结果。 |
| J9 分包与别名 | 冷启动监视真实网络请求，工作台不下载 LabelingPage，点击标注页后才成功下载。直接打开 `/tasks`、`/action-runs`、`/lineage`、`/report`，核对 HTML、最终路由和内容。 |
| J10 全局守卫 | 各旅程全程监听控制台错误、未捕获异常、HTTP 5xx 和外部请求。切换中文深色，刷新验证文案和背景颜色，访问其余侧栏模块，再切回英文浅色。 |

手机端的 J1、J8、J9 和 J10 通过主导航抽屉访问模块。J1 检查手动关闭，J10 检查每次跳转后抽屉自动关闭。

J9 的标注页使用产品导航生成的 `/#/labeling`。四个静态别名使用完整的 HTTP 文档导航，其中血缘和报告携带生成的数据集 ID。

## 报告、截图和故障定位

启动时会打印本轮独有的 `/tmp/datakeel-e2e-report-…` 路径。可用 `--artifacts-root /tmp/my-e2e` 更换报告父目录。工作树内的目标路径会被拒绝。

- `report.json` 记录浏览器版本、可执行文件、构建产物的源码指纹、两个视口，以及每次旅程的状态、耗时（毫秒）、访问路径、截图路径、错误和网络诊断。切页取消的请求保存在 `failedRequests` 中。结束时编排器还会检查 API 访问日志里的所有 HTTP 5xx。每完成一条就原子更新，部分结果也可查看。
- `desktop-J1.png` 至 `desktop-J10.png` 和对应的 `mobile-*.png` 记录每条旅程结束或发生断言错误时的视口。另有 `desktop-J10-zh-dark.png` 和 `mobile-J10-zh-dark.png` 记录切换并刷新后的中文深色页面。
- `demo.log`、两个补充 fixture 日志、`api.log`、`browser.log` 对应各启动阶段。启动失败也生成 JSON 报告。定位失败先看对应旅程的 `error`、`findings` 和截图，再查 API 日志。
- 正常退出、超时、中断和测试失败都会回收子进程及本次临时工作目录。报告和截图保留在仓库外供复核。

## 无浏览器单元测试

```sh
uv run pytest tests/scripts/test_run_e2e.py -q
```

该测试覆盖回环端口分配、独立工作目录、环境变量隔离、子进程组回收、超时、命令行解析和失败报告。单元测试只需本机回环套接字。
