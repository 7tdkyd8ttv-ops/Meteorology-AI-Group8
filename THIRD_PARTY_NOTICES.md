# 使用许可与来源

## 小组代码

气象大数据与人工智能作业第八组（史学嘉、舒冯偲彧、武羽茜）编写的实验流程、控制台及可视化代码按 [BSD-3-Clause](LICENSE) 授权。第三方软件、观测数据、原论文和其他第三方材料沿用各自的权利与使用条件。

## 核心算法

本项目采用 MeteoSwiss 的 [ampycloud v2.0.0](https://github.com/MeteoSwiss/ampycloud/tree/v2.0.0)。正式计算所用上游提交为 [de86aefcff894da662bdcdefae47277e140c3e81](https://github.com/MeteoSwiss/ampycloud/commit/de86aefcff894da662bdcdefae47277e140c3e81)，发布版从 [PyPI](https://pypi.org/project/ampycloud/2.0.0/) 安装固定版本。保留[原始版权声明及许可条款](licenses/MeteoSwiss-BSD-3-Clause.txt)和[上游作者名单](licenses/MeteoSwiss-AUTHORS.txt)。原作者及所在机构未为课程项目提供背书。

算法原理及诊断主图的参考文献为 Vogt 等（2024），*ampycloud: an open-source algorithm to determine cloud base heights and sky coverage fractions from ceilometer data*，Atmospheric Measurement Techniques，17，4891–4914。[DOI 10.5194/amt-17-4891-2024](https://doi.org/10.5194/amt-17-4891-2024)。

## 数据

- 云高仪原始数据的提供机构为英国 Met Office，站点 Northolt，仪器 Vaisala CL31，WMO 03672。对应目录记录见 [Met Office（2017），Northolt CL31 云底与后向散射数据，CEDA](https://catalogue.ceda.ac.uk/uuid/df2b4915b1b84d31b7032f8eeecf6b10/)。该数据集列明 [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/)。Contains public sector information licensed under the Open Government Licence v3.0.
- [METAR.csv](METAR.csv) 为小组提供的 EGWU 参考报文，时间为 2026 年 11 月。数据文件未附具体下载平台信息。公开复验所用副本保留原始字段和报文原文。二次使用时请核对原数据提供方的使用条件。
- 第八组提供的观测、报文、说明图片和实验衍生数据供学习复验。上述代码许可证不替代这些材料各自的许可。Windows 字体由使用者本机提供。
