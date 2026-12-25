# SaveBay（存档坞）技术架构、安全保护与高级用法说明

> 本文件面向进阶用户与开发者；日常上手只需阅读首页 [README.md](../README.md)。

---

## 1. 仓库与数据分层架构

SaveBay 将「轻量文字进度档案」与「重型实验/工程数据」物理隔离：

```text
SaveBayWork/
├── savebay/                  # 轻量档案与工具路由（纯 Markdown + 标准库 Python）
│   ├── hub-sync/             # 核心底座：discover / check / search / hook / upgrade / scaffold / console / mcp_app / demo
│   ├── _shortcuts/           # 跨端 5 个可见快捷斜杠菜单（sb-relay / sb-tools / sb-save / sb-new / sb-search，含 Codex openai.yaml）
│   ├── _shared/              # 跨项目共享参数与避坑标准库（升级时永久保护）
│   ├── _template/            # 新建项目模板与 1 分钟体验示例包（不参与正常扫描）
│   ├── _tools/
│   │   ├── core/             # 官方开源基础包（science-core 4 件套，随升级增量更新）
│   │   ├── pro/              # 进阶商业工具插槽（升级时永久保护）
│   │   └── custom/           # 个人/第三方 SKILL.md 插槽（升级时永久保护）
│   └── <my-project>/         # 你的项目档案（PROGRESS.md + tracks/*.md + history/）
├── 00_inbox/                 # 临时暂存与本地看板输出（savebay-dashboard.html）
├── literature/               # 原始论文 PDF（不入存档仓）
├── paper-notes/              # 泛读网页笔记等衍生输出
└── <my-workspace>/           # 各项目独立代码、实验与大文件工作区
```

* 核心引擎仅依赖 Python 3.8+ 标准库，无常驻后台进程、无外部数据库。
* 详细并发协议、修订指纹与回归规范见 [hub-sync/REFERENCE.md](../hub-sync/REFERENCE.md)。

---

## 2. 客户端挂载模式与外部配置保护

运行 `link_skills.ps1` / `link_skills.sh`（一键安装器会自动调用）时的保护策略：

* **挂载模式记忆**：默认单入口精简挂载（仅在各客户端常驻 `hub-sync`），自动记忆于 `~/.config/agent-hub/mode`，并尝试识别旧版 v1.2.4 已有全挂载状态；如需显式切换可使用 `-IncludeAll` / `--include-all` 或 `-SingleEntry` / `--single-entry`。
* **Claude Code 钩子安全合并**：按单条命令词法识别独立的 Python `hub-sync/hook.py` 调用，保留第三方同组钩子、复合命令（`&&`/`||`/管道/重定向）及带额外参数的命令；若 `settings.json` 已启用原生插件则跳过重复注册。
* **Codex 全局规则安全同步**：仅替换 `<!-- agent-hub:start -->` / `<!-- agent-hub:end -->` 围栏区域，或完整匹配旧版无围栏模板；若含任意自定义修改则跳过不覆写。
* **两代备份与权限保留**：修改任何已有客户端配置前，排他永久保留首次改写前的原件 `*.savebay.orig.bak`，并保留最近一次修改前备份 `*.savebay.bak`；保留配置符号链接与 POSIX 文件权限。
* **同名外链冲突隔离**：若某客户端技能目录已存在指向其他有效仓库的同名链接，跳过改写该客户端配置并保留原全局根指针。

---

## 3. 并发存档、校验与退出码语义

`hub-sync/check.py` 负责并发安全写入与全仓体检：

* **写前读档与原子提交**：推荐通过 `--rev CARD --include-body` 获取修订指纹，使用 `--touch CARD --expect-rev <rev> --input <file>`（支持零转义哨兵正文补丁 `<<<HUB_OLD>>>` / `<<<HUB_NEW>>>` / `<<<HUB_END>>>`）提交，同机进程通过系统临时目录文件锁序列化并原子替换。
* **退出码约定**：
  * `0`：提交成功（`committed: true`），并附带提交前单卡自检诊断（`check_ok` / `check_error` / `check_issues`，诊断告警不撤销已提交写入）；
  * `2`：输入无效、正文补丁匹配失败、引入未闭合代码围栏或破坏 `## 最近一次会话记录` 边界（阻止写入）；
  * `3`：并发修订指纹冲突（CAS 拦截，返回最新 `current_rev`、`current_summary` 与紧凑冲突诊断，重读合并后再提交；纯日志追加可选 `--on-conflict merge`）。
* 每次提交自动在项目 `history/` 记录独立 JSON 快照，可用 `search.py <词> --scope history` 检索。

---

## 4. 升级、代理、离线包与事务回滚

* **升级校验机制**：`hub-sync/upgrade.py` 要求上游提供 `hub-release.json`，逐文件校验 SHA-256 哈希，安装前后执行框架自检（`hub-sync/` 变更跑核心快测，纯文档/工具变更跑亚秒级快速校验），备份存于 `.hub-backups/`。
* **网络代理与自动降级**：`update_hub.ps1` / `update_hub.sh` 自动识别系统代理及 `HTTPS_PROXY` / `ALL_PROXY` / `HTTP_PROXY`，`git clone` 失败或超时自动降级为 HTTPS ZIP 下载；也可手动指定：
  * Windows：`powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -Proxy http://127.0.0.1:7890 -TimeoutSec 45`
  * macOS / Linux：`./update_hub.sh --proxy http://127.0.0.1:7890 --timeout 45`
* **离线压缩包升级**：
  * Windows：`powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -LocalSource "C:\path\to\savebay-v1.5.0.zip"`
  * macOS / Linux：`./update_hub.sh --local-source /path/to/savebay-v1.5.0.zip`
  * 预览变更不落盘可加 `-DryRun` / `--dry-run`。
* **回滚与中断恢复**：
  * 回滚最近一次升级：`powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -Rollback`（Windows）或 `./update_hub.sh --rollback`（macOS / Linux）；
  * 异常中断后再次运行升级会自动恢复未完成事务（退出码 `10` 被包装器识别后跳过重挂载并提示重新执行升级）；
  * 外部客户端配置不在框架回滚范围内，显式回滚与中断恢复均跳过自动重跑旧版 `link_skills.*`；如需恢复客户端配置，可直接使用同目录自动保留的 `*.savebay.orig.bak` / `*.savebay.bak`。
* **兼容性**：旧版 `Agent Hub`（`agent-hub-starter`）用户无需改本地目录名，直接运行升级脚本即可平滑升级（支持 GitHub 重定向或离线包升级）。Windows 用户请使用 `update_hub.ps1`（避免在 Git Bash 中运行 `update_hub.sh` 触发 Windows 文件锁）。

---

## 5. 本地动作工作台安全防护与隐私边界说明

* **本地动作工作台（`hub-sync/console.py`）6 道安全防线**：仅监听本机回环随机端口 `127.0.0.1:0`（绝不对局域网暴露）；严格校验 `Host` / `Origin` / `Sec-Fetch-Site` 防 DNS Rebinding 与跨站攻击；一次性启动票据换取 `HttpOnly; SameSite=Strict` Cookie 并 302 清理地址栏；所有写接口强验 `X-SaveBay-Token` CSRF 头；禁止打开 `.exe/.bat/.ps1/.sh/.command` 可执行文件并拦截路径穿越与 Zip Slip；多标签页心跳 + 关闭信标 + 35 秒看门狗保障关闭网页后自动退出（0 僵尸进程）。
* **Antigravity 原生 MCP App（`hub-sync/mcp_app.py`）**：纯 Python 标准库 stdio 服务（无需 Node.js / pip），除唯一入口工具 `open_savebay` 外，所有后台查询/建库/质粒工具均标记 `_meta.ui.visibility = ["app"]`，对模型完全隐藏（0 上下文膨胀）。
* SaveBay 核心脚本完全在本地执行，不向任何自建服务器发送数据。
* 在执行接力、检索或工具调用时，被读取的项目摘要或片段会进入你当前所使用 AI 客户端的模型上下文（如使用云端模型，数据流向遵循所选客户端的隐私政策）。
* 请勿将包含个人项目与 `history/` 的工作仓直接推送到公开远端，建议个人工作仓独立托管于私有仓库或本地备份。
