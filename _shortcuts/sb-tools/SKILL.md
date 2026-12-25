---
name: sb-tools
description: 调用读论文、质粒克隆、测序填表、组会PPT等工具（可附文件或任务）
argument-hint: "[工具名或任务，如 泛读 / 测序 / 克隆]"
disable-model-invocation: true
---

# SaveBay 工具箱快捷入口

若本轮钩子已锁定目标工具或返回工具卡，直接复用结果；否则严格按 [hub-sync](../../hub-sync/SKILL.md) 口令五执行：
- 运行 `python -B hub-sync/discover.py --mode tools --format card`（用户带工具词或任务时追加 `--query "<词>"`），命中后仅读取目标工具 `SKILL.md` 并执行。
