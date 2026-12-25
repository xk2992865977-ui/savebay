---
name: sb-search
description: 跨课题搜索以前踩过的坑、共享参数、已完结支线与历史存档
argument-hint: "<搜索关键词，如 抗体 / 甲基化 / 报错>"
disable-model-invocation: true
---

# SaveBay 全库搜坑快捷入口

若本轮钩子已返回检索卡片，直接原样展示；否则运行：
- `python -B hub-sync/search.py "<关键词>" --format card`（支持 `--scope history|refs|shared|done|qa`），展示带行号链接的命中片段并按需展开细节。
