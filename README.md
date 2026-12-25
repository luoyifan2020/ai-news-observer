# AI 资讯观察室 · AI News Observer

**给自己定制一份 AI 日报。** 选好方向、信源和关键词，把模型发布、科研论文或临床试验登记整理到本地，点开每条记录都能查看来源。内置 8 组订阅模板，日常采集无需注册或填写模型 API Key。

| 想做什么 | 入口 | 打开方式 |
| --- | --- | --- |
| 先看效果 | [查看样例日报](docs/sample-report.md) | 直接查看 2026-12-24 的历史例子 |
| Windows 10 / 11 x64 | **[下载 Windows 免安装版 1.1.0](https://github.com/luoyifan2020/ai-news-observer/raw/refs/heads/windows-v1.1.0/AINewsObserver-Windows-x64.zip)** · [校验值](https://github.com/luoyifan2020/ai-news-observer/blob/windows-v1.1.0/AINewsObserver-Windows-x64.zip.sha256) | 完整解压，双击 **AINewsObserver.exe**，不用另装 Python |
| 源码运行 | [下载源码 ZIP](https://github.com/luoyifan2020/ai-news-observer/archive/refs/heads/main.zip) · [首次使用与排错](首次使用.md) | Python 3.10+，Windows 双击 Start-AINews.cmd，其他平台见下文 |

免安装版约 12.5 MB，启动程序未签名。请核对下载来源与下方校验值。若只看到代码和 .cmd 文件，你下载的是源码包。升级前先退出程序，备份整个 `data` 文件夹。

![快速订阅页面，八个方向、两种用途和一条带入选理由的历史样例](docs/subscriptions.png)

## 第一次订阅

1. 打开「信源与采集 → 快速订阅」。选「科研与制药」或自己的方向。「每日速览」启用 2–4 个通道，「专题跟踪」使用这组模板的全部通道。预览后点 **应用模板**。
2. 可选操作。展开「自定义信源与筛选词」，在「至少包含一个词」填入 `drug discovery，药物发现`，点 **保存订阅**。想先看全部结果就留空。排除词优先，筛选作用于下一次采集返回的标题和摘要。
3. 选「近 7 天 → 开始采集」。看首屏的成功数、失败数和覆盖提示，展开通道明细。失败时可选择 **只重试失败通道**。切到「资讯总览」，点文章标题查看命中词、来源与原文。
4. 进入「每日报告」，选日期并生成，点 **导出 Markdown**。事件发生日和资料收录日分开统计。例如周五采集周四的论文，周四的日报会列为当日发生，周五则列为补录。

再次使用模板时，**合并**保留已有订阅并打开新通道，**替换**暂停未选通道。确认前可查看变化。刚应用的模板可一键撤回，后续手动保存或导入订阅会关闭上一次撤回入口。已收录的内容、书签和笔记保留。

## 8 组内置模板

| 方向 | 主要覆盖 | 方向 | 主要覆盖 |
| --- | --- | --- | --- |
| 科研与制药 | AI4S、药物发现 | 新模型与产品 | 厂商博客与发布公告 |
| 智能体与开发 | Agent、编程与工具调用 | 医学影像 | 影像、病理与视觉 |
| 可穿戴与心电 | ECG、智能设备 | 单细胞与空间组学 | 论文与预印本 |
| 临床试验与验证 | 登记变更、研究论文 | 蛋白质与结构预测 | 结构与分子建模 |

模板目录共 11 个领域、51 种通道配置，包含同一数据库的不同检索条件。支持自定义 RSS、维护领域关键词、导出和导入订阅 JSON。分享前检查自己的链接和筛选词。

![资讯总览中的采集状态、来源和筛选器](docs/overview.png)

## 怎样解读采集结果

- **成功零条、全部过滤和已去重**分别表示本期无有效返回、命中筛选规则后没有保留项、保留项均已入库。连接或分页失败会另行显示，已取得的有效记录会保留。
- **可能未取全**表示结果可能截断。Europe PMC、arXiv 和 ClinicalTrials.gov 每个检索通道每轮最多读取 5 页，每页 20 条。RSS 和站点每轮每通道最多保留 30 条，且受源端更新窗口影响。可缩短采集区间或改细领域检索词。只重试最近一次任务中仍启用的失败通道，沿用原日期区间和当前订阅设置。
- 可按事件合并查看，也可按报道展开。对于明确关联的 DOI，预印本与期刊版可跨日期合并并保留来源。试验登记单独分类。检索结果往往只有标题、索引或摘要，重要信息请到原文核对。
- 定时采集需电脑保持唤醒、联网、程序运行。可关闭浏览器，按 Ctrl+C 退出程序。资料在本机 `data/`。联网时所选网站会收到请求，检索通道会收到相应领域检索词。默认问答检索本机资料，可选 Ollama。

## 离线试用与源码启动

Windows 完整解压后双击 `Demo-AINews.cmd`，在独立的历史样例库搜索 AlphaFold。免安装版保留 EXE 旁的 app 和 runtime 文件夹。在 macOS 或 Linux 上解压源码，进入项目目录运行以下命令之一。

```sh
python3 -X utf8 app.py --skip-import --open-browser
python3 -X utf8 app.py --demo --port 8766 --open-browser
```

<details><summary>Windows 下载校验和与构建步骤</summary>

在下载目录打开 PowerShell，执行 `Get-FileHash .\AINewsObserver-Windows-x64.zip -Algorithm SHA256`。1.1.0 官方仓库下载包的 SHA-256 如下。

```text
08f8d56fa36fed88a03b924482b9bdb0a9b5d1717d21f0a0bb354def38bdf991
```

开发者可在独立 Python 环境中从源码重新构建。构建脚本会校验官方 CPython 嵌入包，按白名单打包。仅构建启动器时需要 ziglang。

```sh
python -m unittest discover -s tests
python -m pip install ziglang==0.13.0
python tools/build_windows.py
python tools/smoke_windows.py dist/AINewsObserver-Windows-x64.zip
```

在 Windows x64 上加 `--require-exe` 验证 EXE 启动。其他平台的检查使用本机 Python 加载包内应用。重建结果的哈希可能因编译环境不同而不同。
</details>

[反馈问题或推荐信源](https://github.com/luoyifan2020/ai-news-observer/issues) · [MIT 许可证](LICENSE)。运行时和编译工具的许可说明随免安装包提供。历史样例仅含简述与链接，原文权利归各发布者所有。
