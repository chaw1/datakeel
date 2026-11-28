# 前端路由加载与构建体积

默认工作台随入口渲染。首次打开其他页面时，浏览器才下载该页代码及其共享模块。应用壳层保留侧栏、顶栏和 Copilot。直接访问深链接时，主内容区用已翻译的 `role="status"` 提示加载。站内切换保留当前页直到目标模块就绪。模块下载失败时可以从侧栏离开，也可以点重试，重新加载原地址并保留筛选条件。

## 生产构建实测

基线取分包前的 `febfe04a`，两次构建使用相同的锁定依赖、Node 20.20.2 和 Vite 7.3.7。表中 1 kB 等于 1,000 字节。首屏统计本地 Chrome 冷启动工作台实际请求的全部 JS，gzip 使用 Node 的 `gzipSync` 逐文件压缩后求和。CSS、字体和 API 响应另计。

| JS 范围 | 原始 kB | gzip kB |
| --- | ---: | ---: |
| 基线已提交的单文件产物 | 1,522.37 | 454.56 |
| 基线同机重建，入口即全部首屏 JS | 1,537.92 | 459.79 |
| 分包后，入口文件 | 418.01 | 138.01 |
| 分包后，工作台首屏合计（入口和 React） | 639.89 | 207.06 |
| 分包后，直接打开标注页合计（含画布） | 1,117.05 | 351.80 |
| 分包后，全部 35 个 JS 文件合计 | 1,547.21 | 479.71 |

工作台首屏 gzip 减少 55.0%，全部 JS 逐文件 gzip 的合计增加 19.92 kB。最大单文件是入口，原始体积 418.01 kB，Vite 默认的 500 kB 告警已消除。

<details>
<summary>全部 JS 分块体积，按原始大小排列</summary>

| 分块 | 原始 kB | gzip kB |
| --- | ---: | ---: |
| `index` | 418.01 | 138.01 |
| `vendor-canvas` | 336.79 | 103.40 |
| `vendor-react` | 221.88 | 69.05 |
| `LabelingPage` | 138.77 | 40.49 |
| `ObjectPage` | 132.84 | 35.54 |
| `EvidenceExplorer` | 48.67 | 14.85 |
| `AskPage` | 39.53 | 11.43 |
| `KnowledgeGraphPage` | 35.42 | 9.41 |
| `StandardsPage` | 20.26 | 5.15 |
| `DataAssetsPage` | 19.04 | 5.32 |
| `MetricDetails` | 17.17 | 5.07 |
| `QualityRulesPage` | 15.22 | 4.63 |
| `CatalogPage` | 14.09 | 4.37 |
| `WorkflowsPage` | 14.08 | 4.85 |
| `TracesPage` | 12.17 | 3.16 |
| `LibraryPage` | 9.90 | 3.73 |
| `CustomOperatorsPage` | 9.36 | 2.83 |
| `AgentPage` | 6.82 | 2.63 |
| `MemoryPage` | 5.85 | 1.96 |
| `KGRelationDrawer` | 5.59 | 2.26 |
| `OntologyPage` | 3.86 | 1.31 |
| `RunsPage` | 3.60 | 1.48 |
| `QualityWorkspacePage` | 2.82 | 1.08 |
| `ApprovalsPage` | 2.75 | 1.31 |
| `ReportView` | 2.34 | 1.00 |
| `ruleLabels` | 1.92 | 0.91 |
| `ActionRunsPage` | 1.46 | 0.77 |
| `FootnoteReference` | 1.37 | 0.70 |
| `EvidencePage` | 1.31 | 0.68 |
| `Anchor` | 1.20 | 0.67 |
| `values` | 1.07 | 0.53 |
| `findingLabels` | 0.75 | 0.29 |
| `Input` | 0.48 | 0.29 |
| `SegmentedTabs` | 0.44 | 0.31 |
| `EmptyState` | 0.38 | 0.28 |

</details>

## 分包与兼容性

- `vendor-react` 包含 React、React DOM、scheduler 及两个渲染器共用的 CommonJS 辅助代码。`vendor-canvas` 包含 react-konva、Konva 和画布使用的 reconciler。Chrome 在进入标注页时才请求画布分块。
- CSS 保持一份样式表（203.41 kB，gzip 31.27 kB），先收集组件规则，再应用全局覆盖。按路由追加样式曾改变证据页标题和对象页标签栏间距。最终在 1280 px 和 390 px 两种视口下，分别对照 22 个路由及别名入口，所查主内容元素的布局和文字样式与基线一致。
- 构建后的 `/lineage/`、`/report/`、`/tasks/`、`/action-runs/` 继续使用与根入口相同的 HTML。已在 Chrome 验证带数据集的旧链接和两种运行筛选。许可证文件与基线逐字节相同，运行时清单涵盖相同的 10 个包。

复测时，在独立临时副本的 `web/` 使用锁定依赖运行 `npm run build` 和 `npm run check:source`。前者输出分块体积并生成别名、许可证和源码哈希，后者核对产物哈希与依赖清单。主干集成时重新生成 `datakeel/web_dist`。
