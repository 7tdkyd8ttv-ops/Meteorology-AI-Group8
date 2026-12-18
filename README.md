# 气象大数据与人工智能作业第八组（史学嘉、舒冯偲彧、武羽茜）

**单台激光云高仪的云层识别与云组生成**

本项目复现 [Vogt 等（2024）](https://doi.org/10.5194/amt-17-4891-2024) 的云层识别方法。核心算法使用 MeteoSwiss 的 [ampycloud v2.0.0](https://github.com/MeteoSwiss/ampycloud/tree/v2.0.0)，保留默认科学参数。第八组完成了 CL31 数据适配、观测窗口构建、后向散射辅助诊断、中文四阶段可视化、报文生成展示及浏览器控制台。

## 快速查看

下载并完整解压仓库后，双击 [三窗离线演示](delivery/云层识别离线演示.html) 可查看原始回波、垂直廓线、聚类阶段和算法云组。无需安装 Python。GitHub 文件预览仅展示源码，下载 HTML 后请用浏览器打开。

[运行报告](results/第四阶段运行报告.md)　[逐窗核验表](results/phase4_checks/逐窗核验.csv)　[算法云组](results/standard/metar_generated.csv)　[云层明细](results/standard/cloud_layers.csv)　[参数快照](results/run_manifest.json)

## 从源码启动

建议 Windows 10/11 x64、Python 3.11 和 Edge 或 Chrome。仓库提供源码和数据，首次安装依赖需要联网。请在仓库根目录打开 PowerShell。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\启动云层识别.cmd
```

如果系统没有 `py` 命令，可用已安装的 Python 3.11 解释器执行第一行。也可直接运行 `.\.venv\Scripts\python.exe -m experiments.launch_console`。启动后在浏览器打开启动窗口显示的本机地址。服务仅监听 127.0.0.1。退出时点击右上角电源键或在命令行按 Ctrl+C。

- **指定时段** 支持多选不同时间的 .nc 文件，可在确认框进一步限定报文结束时刻。选取文件夹时需填写至少一个时段。起止时刻相同表示只选该窗口。
- **全部匹配窗口** 处理目录中有原始观测的时次。跨小时窗口需要相邻小时文件。浏览器选择文件后只将内容传给本机服务，临时副本在任务结束或取消后移除。
- **结果** 依次切换“回波与云层”“四阶段诊断”“报文生成”“窗口清单”。完成的实验各自保存到 `results/stage3d_console/<运行编号>/`。目录不可写时，控制台会提示并尝试使用本机用户目录。每次最多 12 窗的实验自动保存完整离线页面，更大批次支持逐窗导出。

## 从原始数据复验

运行下列命令会读取随仓库提供的小时文件和时刻表，重新预处理、构建窗口、运行算法及回波诊断。复验输出写入独立的 `reproduction/` 子目录，保留 `processed_data/` 和 `results/` 中的归档。

```powershell
.\.venv\Scripts\python.exe -m experiments.reproduce
```

| 代表时刻（UTC） | 预期云组 | 观察重点 |
|---|---|---|
| 2026-11-02 04:50 | OVC058 | 27 个点与 30 个点合为一组 |
| 2026-11-02 05:50 | NCD | 60 次有效观测均未检出云底 |
| 2026-11-11 13:50 | BKN016 SCT049 | 第二组的 53 个点拆为 31 和 22 个点，三层中两层入报 |

全月复验和自动化测试分别执行以下命令。

```powershell
.\.venv\Scripts\python.exe -m experiments.reproduce --all
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider experiments
```

复验程序按归档的 CSV 文本精度核对窗口、云组、切片、分组、分层和逐点归属六张标准表。程序耗时等日志信息单独保存。不同平台或依赖差异可能带来浮点数、聚类标签差异，发生差异时可用新输出逐项排查。原始脚本 `prepare_data.py --build` 和 `run_experiment.py --all` 会更新固定目录，请优先使用上面的复验入口。

## 实验设置与结果解释

研究对象为英国 Northolt 机场（EGWU，WMO 03672）2026 年 11 月的一台 Vaisala CL31。每小时第 20 分和第 50 分的实际报文时刻 T 作为窗口终点，使用 (T − 30 min, T] 内至少 54 次有效观测。云底高度近似为机场地面以上高度。报文用于确定时刻和保留 AUTO 标记，参考云量和云高未进入聚类。后向散射在算法完成后关联。

| 项目 | 归档数量 |
|---|---:|
| 原始小时文件 / 原始观测时刻 | 719 / 86,115 |
| 常规报文时刻 / 成功计算 / 规则跳过 | 1,438 / 1,362 / 76 |
| 有入报层的窗口 / NCD 窗口 | 1,017 / 345 |
| 候选层 / 实际入报层 | 2,148 / 1,323 |
| 至少执行一次 GMM 的窗口 / 发生拆层的窗口 | 820 / 33 |

算法只生成 METAR 的云组部分。分析时先保留 `status == "OK"`，用 `station` 和 UTC 的 `valid` 对齐参考报文。345 个 NCD 为有效算法输出，未运行窗口不生成云组。统计实际入报层需要筛选 `reported == True`。连续高度与报文编码高度分别保存在云层表和云组表。计算成功率不能代替与参考报文的准确率评价。

## 重新生成图件

仓库不附带整月批量图件。按需安装 [制图依赖](requirements-figures.txt)，本机应具备宋体和 Times New Roman。下列命令依次绘制两组重点案例、整月逐窗图、每日和整月图册、离线索引，最后进行核查。批量任务需预留数 GB 空间，内存有限时可降低 `--jobs`。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-figures.txt
.\.venv\Scripts\python.exe -m experiments.plot_diagnostics --examples
.\.venv\Scripts\python.exe -m experiments.plot_month stages --jobs 4
.\.venv\Scripts\python.exe -m experiments.plot_month echo --jobs 4
.\.venv\Scripts\python.exe -m experiments.month_png stages --jobs 4
.\.venv\Scripts\python.exe -m experiments.month_png echo --jobs 4
.\.venv\Scripts\python.exe -m experiments.month_atlas pdf
.\.venv\Scripts\python.exe -m experiments.month_atlas index
.\.venv\Scripts\python.exe -m experiments.check_month_figures
```

整月绘图读取随项目发布的正式结果及其校验清单。历史核验文件记录正式运行当时的源码与依赖，界面和部署文件后来有更新。完整生成后可打开 `figures/10_monthly_diagnostics/浏览全部诊断图.html`。如只需单窗回波，可执行 `.\.venv\Scripts\python.exe -m experiments.backscatter --end "2026-11-11 13:50"`。

## 文件导航和许可

- [experiments](experiments/) 提供计算、前后端、导出与测试代码。[config.py](experiments/config.py) 包含路径和实验参数。
- [输入数据](输入数据/) 和 [参考报文](METAR.csv) 为实验输入。[预处理报告](processed_data/预处理报告.md) 记录筛选口径。
- [正式结果](results/standard/) 和 [中文表](results/中文结果/) 来自同次运算。[结果压缩包](results/EGWU_202611_整月正式结果.zip) 便于整批下载。
- [课堂操作说明](delivery/课堂演示说明.txt) 介绍本地演示方法。特殊用途的 `pack_console.py` 仅供具备额外独立 Windows 运行时的维护者构建便携包，普通访问者无需运行。
- 第八组原创代码采用 [BSD-3-Clause](LICENSE)。核心算法、数据及其他材料请查看[来源和许可说明](THIRD_PARTY_NOTICES.md)。
