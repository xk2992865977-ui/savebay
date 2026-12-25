---
name: sb-relay
description: 查看所有课题进度并一键续接（可填代号或关键词）
argument-hint: "[代号或关键词，如 1a]"
disable-model-invocation: true
---

# SaveBay 接力快捷入口

若本轮钩子已返回卡片或锁定路径，直接复用结果；否则严格按 [hub-sync](../../hub-sync/SKILL.md) 口令一执行：
- 运行 `python -B hub-sync/discover.py --format card`（用户带参数时加 `--query "<参数>"`），未自动锁定时原样输出卡片。
