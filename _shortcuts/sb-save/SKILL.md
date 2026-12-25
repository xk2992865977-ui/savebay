---
name: sb-save
description: 将本轮进度、参数与避坑安全保存到当前课题进度卡
argument-hint: "[可选：补充说明本轮重点]"
disable-model-invocation: true
---

# SaveBay 存档快捷入口

严格按 [hub-sync](../../hub-sync/SKILL.md) 口令二执行并发安全存档：
- 若本会话尚未绑定课题卡，先简短询问要存到哪个已有课题（或新建课题）；
- 已绑定时先跑 `check.py --rev <card> --include-body`，再通过 `--input` + `--expect-rev` 原子提交。
