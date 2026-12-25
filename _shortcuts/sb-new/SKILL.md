---
name: sb-new
description: 1句话自动建好新课题档案与平级外置数据目录
argument-hint: "[课题名称与一句话目标]"
disable-model-invocation: true
---

# SaveBay 新建课题快捷入口

用大白话协助用户 1 步建好课题（严禁向用户拷问英文连字符 ID 或双目录架构）：
- 若用户尚未说明做什么课题，仅问 1 句：「这个课题叫什么名字、主要做什么？」；
- 拿到名称后自动生成合法英文 ID 并执行：`python -B hub-sync/scaffold.py new-project --title "<名称>" --goal "<目标>"`（自动建好存档目录与平级数据目录并完成体检），随后告知两个目录路径。
