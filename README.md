# SaveBay（存档坞）· 通用多线程 AI 存档坞与按需工具箱

> **Apache-2.0 开源 · 纯本地零后台运行（无独立云数据库） · 跨 Antigravity / Claude Code / Codex / DSH NEXT**
>
> *原名 `Agent Hub`（`agent-hub-starter`）。旧安装可保留目录名。在线升级依赖远端地址与重定向可用。也可用下方本地 ZIP 方式升级。*

**SaveBay（存档坞）** 是一套面向一人多线程干活的**科研人员、内容创作者与工程开发者**的跨会话、跨电脑、跨 AI 客户端工作流底座与按需工具箱。

> **隐私与数据边界说明**：SaveBay 核心脚本完全在本地运行，无需常驻守护进程或独立云数据库；在执行接力、检索或工具路由时，被读取的项目摘要或片段会进入你当前所使用 AI 客户端的模型上下文（如使用云端模型，数据流向遵循所选客户端的隐私政策）。请勿将包含个人项目与 `history/` 的工作仓直接推送到公开远端，建议个人工作仓独立托管于私有仓库或本地备份。

核心设计只有四句话：
1. **聊完说「存档」，新开窗口说「接力」**——无论切换对话、换电脑还是从 Claude Code 切到 Antigravity / Codex，选中项目或支线即可快速恢复上次进度、固定参数与下一步计划；
2. **总控台与支线卡**分别记录共享信息和各方向的进展。同机新版存档脚本通过文件锁与修订指纹检测并发冲突。跨电脑请先同步。
3. **单入口按需加载**。默认挂载 `hub-sync`，输入 **`工具`** 展卡，或用 **`用 测序 <任务>`** 选择工具。另有全挂载模式。
4. **档案与数据分开存放**。核心存档脚本使用 Python 3.8+ 标准库，部分工具另需依赖。原始 PDF、图片和大型工程建议放在仓库平级目录。

---

## 一、3 分钟快速启用（按顺序执行）

### 第 1 步：放到一个简洁的纯英文总目录下
先在任意盘符建一个**纯英文无空格**的工作总目录（例如 Windows `D:\SaveBayWork\` 或 macOS `~/SaveBayWork/`），再将仓库克隆到里面：
```bash
git clone https://github.com/xk2992865977-ui/savebay.git savebay
```
*(若下载 Release 离线压缩包如 `savebay-v1.3.0.zip`，解压到该总目录下即可；老用户保留原有目录名 `agent-hub` 同样兼容，无需改名。推荐目录结构如下，重型数据自动与 `savebay/` 平级隔离：)*
```text
D:\SaveBayWork\
├── savebay\          # 轻量进度卡、共享铁律与按需工具箱（即本仓库）
├── 00_inbox\         # 随手暂存的待分拣资料（由挂载脚本自动创建）
├── literature\       # 原始论文 PDF / 参考大文件
├── paper-notes\      # 文献笔记与导出产物
└── <my-project>\     # 你的各个独立工程 / 实验数据工作区
```

### 第 2 步：运行一次性环境与引擎自检（通过后尝试自动清理）
打开终端进入 `savebay`（或旧目录 `agent-hub`）目录运行：
* **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\check_env.ps1
  ```
* **macOS / Linux**：
  ```bash
  chmod +x ./check_env.sh ./link_skills.sh ./update_hub.sh
  ./check_env.sh
  ```
脚本会只读检测你本机**已有的** Python / Conda / Node.js / uv / Git / Adobe Illustrator / PowerPoint / LibreOffice / R、已装 AI 客户端以及 `hub-sync` 接力与工具引擎连通性。**自检全部通过后自动删除一次性自检程序**（异常自动保留，需手动保留加 `-Keep` / `--keep`）。

### 第 3 步：一键挂载唯一总入口与双端极速钩子
* **Windows**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\link_skills.ps1
  ```
* **macOS / Linux**：
  ```bash
  ./link_skills.sh
  ```
它会自动完成 4 件事：
1. 在本仓库平级创建空的外部工作目录（`../00_inbox`、`../literature`、`../paper-notes`）；
2. 默认只挂载 `hub-sync`。显式模式优先，其次读取 `~/.config/agent-hub/mode`。没有记录时，脚本尝试从旧技能链接或 Gemini 整仓登记推断全挂载。可用 `-IncludeAll` / `--include-all` 或 `-SingleEntry` / `--single-entry` 明确选择。
3. 按已检测到的客户端配置 Antigravity 和 Claude Code。Claude 按单条命令识别独立的 Python `hub-sync/hook.py` 调用，保留同组其他命令、复合命令和带未知参数的命令。路径格式相同的第三方脚本仍可能被识别为旧入口，请核对迁移结果。识别到启用的原生插件时跳过重复注册。
4. 遇到同名有效外链冲突时，默认跳过该客户端配置。挂载成功且无冲突时更新根指针与模式。Codex 只更新标记区或识别出的完整旧模板。已有自定义旧模板会跳过，其他无标记文本可能追加规则。改写已有客户端配置时，`.savebay.orig.bak` 保留首份备份，`.savebay.bak` 保存上次改写前的内容。备份位于实际配置文件旁。

### 第 4 步（按需可选）：配置常用桌面 MCP（Illustrator / PowerPoint / R）
如需让 AI 联动 **Adobe Illustrator / PowerPoint / R**：查看 [mcp/README.md](./mcp/README.md)，Windows 可直接运行按需勾选配置脚本：
```powershell
powershell -ExecutionPolicy Bypass -File .\mcp\setup_mcp.ps1
```
*(日常不用这些软件可直接跳过！)*

### 第 5 步：打开 AI 客户端，直接输入 `接力` 或 `工具`！
* 输入 **`接力`**。首次使用时按提示建立项目（自动同步在平级创建对应的外置工作区目录）。已有多个项目时，先展示选择卡，选定后再读目标项目的详细档案；只有一个明确目标时会直接接手。完成一个阶段后说 `存档`。
* **代号只对应当前卡片。** 项目更新或新增后，下一张卡的编号可能变化。直接回复当前卡上的代号即可（支持紧凑连写如 `接力1a`）。跨会话直达可使用稳定的支线别名，例如在支线卡填入 `aliases: [report]`，之后输入 `接力 report`。
* **工作区无需单独配置接力入口。** 如果旧工作区的 `AGENTS.md` 要求每次会话先读全部项目资料，请把读档条件改为「选定目标或直接交办项目任务后」。升级脚本会保留个人工作区的规则。接力脚本的扫描耗时不包含客户端启动、网络和模型回复时间。
* 输入 **`工具`**：展示分类工具卡（含 `1a`/`1b`/`2a` 代号），回复代号即可按需启用；熟手可直接敲 **`工具 测序 <任务>`**、**`工具泛读`** 或 **`用 测序 <任务>`** 一轮直达！

---

## 二、核心口令与 `_tools/` 三层插槽工具箱

### 1. 总控快捷口令（由唯一常驻的 `hub-sync` 统一路由）

| 口令 | 作用与机制 |
| :--- | :--- |
| **`接力`** / **`接力 <代号或词>`** | 按需读取项目和支线的进度摘要，直出带 `file:///` 链接与 `1`/`2a`/`2b` 代号的卡片；唯一命中时直接锁定上下文 |
| **`存档`** / **`sync`** | 并发安全写路径（跨进程 OS 排他锁 + 原子替换 + 单文件 `--input`/零转义哨兵补丁 + CAS 冲突拦截退出码 `3` + 6 小时同支线并行会话日志保留 + 提交后内置单卡校验），冲突时重读合并 |
| **`工具`** / **`工具 <词> [任务]`** / **`用 <别名> [任务]`** | 按需打开 `_tools/{core,pro,custom}/` 工具箱（平时 0 上下文占用）；支持项目 `tools: [...]` 常用置顶、中文无空格连写（如 `工具泛读`）与自然口语严格防误触护栏 |
| **`检索 <关键词>`** / **`查避坑 <关键词>`** | 零 SQLite 纯内存全文流式检索 `_shared/`、项目进度、`references/`、`_tools/` 避坑手册、答疑本与存档历史，返回带 `#L` 行号的精准卡片 |
| **`校验仓`** / **`hub check`** | 全仓静态体检：frontmatter、索引漂移、`_tools/` 重复 id、相对路径断链、绝对路径违规与 `.sh` BOM/CRLF |
| **`接力提问`** / **`归档提问`** | 独立答疑本索引续接，不打开已封箱分册、不干扰项目进度 |

### 2. 默认内置开源工具包（`_tools/core/` · Apache-2.0）

SaveBay 底座本身**不限定领域**（写作、编程、运营、科研均可使用）；仓库开箱附带首个官方维护的**科研核心 4 件套**，同时你可以在 [`_tools/custom/`](./_tools/custom/README.md) 中自由添加任意个人效率或领域技能（零代码改动即可被 `工具` 路由自动识别）：

| 分类 | 工具目录 | 快捷别名 | 核心能力 |
| :--- | :--- | :--- | :--- |
| 🔬 分子与湿实验 | [`plasmid-cloning`](./_tools/core/plasmid-cloning/SKILL.md) | `载体` / `克隆` / `读码框` / `dna` | **纯 Python 零依赖**：原生读写 SnapGene `.dna` / GenBank `.gb` / 出版级矢量 `.svg`；70+ 限制酶与甲基化预警；同源重组（Gibson/ClonExpress/LIC）/ 酶切连接 / 反向 PCR 域缺失 / 菌落 PCR 条带预测；多片段精确模拟克隆与融合读码框 / 启动子 / CRISPR scaffold 暗坑体检 |
| 🔬 分子与湿实验 | [`sequencing-order`](./_tools/core/sequencing-order/SKILL.md) | `测序` / `送测` / `生工` / `sanger` / `擎科` / `金唯智` | **纯 Python 零依赖**：内置**生工一代 Sanger（含 200+ 免费通用引物表）+ 三代 KBSeq 双官方空白模板**，并支持**符合字段要求的第三方空白 `.xlsx` 模板**（自动识别表头/列映射/跨表下拉枚举）；支持自选测序方式（三代全质粒全长免引物 / 三代插入片段 / 一代 Sanger 单向·双向·长片段自动 Primer Walking 步移），填表并回读校验 |
| 📄 文献与汇报 | [`paper-reading`](./_tools/core/paper-reading/SKILL.md) | `论文` / `泛读` / `精读` | 科研文献三档阅读流：对话速览（默认）/ 学术型单文件泛读 HTML + 自动 PDF 原图裁切嵌入 / 逐句对照精读 Markdown |
| 📄 文献与汇报 | [`group-meeting-ppt`](./_tools/core/group-meeting-ppt/SKILL.md) | `ppt` / `组会` / `汇报` | Assertion-Evidence 学术叙事框架 + `python-pptx` 无变形嵌图库 + Windows PowerPoint / LibreOffice 逐页渲染视觉质检闭环 |

---

## 三、开源版（Core）与进阶生态（Pro 预告 / 团队定制）

SaveBay（存档坞）坚持 **Open-Core 透明路线**：**跨会话存档底座、统一工具路由与基础核心技能按开源协议提供**，确保任何个人用户都能零门槛用起来；同时在 `_tools/pro/` 与 `_tools/custom/` 预留物理隔离插槽，面向追求深度自动化与团队沉淀的用户提供可选的进阶生态：

| 能力模块 | 开源免费版 (`SaveBay` · Apache-2.0) | 进阶商业生态 (`SaveBay Pro` / `Lab Edition` · 筹备中) |
| :--- | :---: | :---: |
| **多线程跨会话「存档坞」底座**（按需接力 / 并发锁存档 / 检索 / 体检 / 提供 5 类客户端挂载入口） | ✅ 免费开源 | ✅ 完全共享同一底座 |
| **`_tools/` 单入口按需路由与自定义工具槽** | ✅ 免费开源 | ✅ 直接放入 `_tools/pro/` 无缝混排 |
| **内置科研核心 4 件套**（文献三档流 / 分子克隆 `.dna` / 通用测序填表 / PPT 基础框架） | ✅ 免费开源 | ✅ 持续受益 |
| **湿实验出图一条龙**（WB 自动定标定量 & 共聚焦 `.lif`/`.czi` 无拉伸拆通道 → Adobe Illustrator 三图层可编辑 `.ai`） | — | 🔒 进阶 Pro 技能包（内测筹备中） |
| **组会汇报完整实战流 & CNS 风格统计自动出图**（`.ai`/`.svg` 矢量直出、显著性自动标注、进阶模板） | 基础框架 | 🔒 进阶 Pro 技能包（内测筹备中） |
| **`.ab1` 测序峰图批量比对、杂峰/移码自动纠错与突变位点可视化报告** | 测序送样填表（匹配字段的模板） | 🔒 进阶 Pro 技能包（内测筹备中） |
| **1v1 环境与 MCP 远程部署 / 团队或课题组私有知识库与 SOP 定制** | 自助文档 | 🤝 可选付费技术服务 / 年度授权 |

### 💬 交流社群、Pro 内测候补与团队定制

* **问题反馈 / 新工具许愿 / 开源共建**：欢迎直接提交 [GitHub Issues](https://github.com/xk2992865977-ui/savebay/issues) 或参与仓库 Discussions（高频呼声优先排期）。
* **部署排错交流群 / `SaveBay Pro` 内测候补 / 课题组与团队定制合作**：
  * 欢迎在 [GitHub Issues](https://github.com/xk2992865977-ui/savebay/issues) 留言标注 `[Pro 候补]` 或 `[团队定制]`，或通过演示视频置顶评论 / 主页简介中的交流方式联系作者。

---

## 四、升级与回滚范围

请先备份工作目录与客户端配置，再在仓库目录运行以下命令。旧仓库地址能否继续使用取决于托管方重定向和本机网络。

* **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\update_hub.ps1
  ```
* **macOS / Linux**：
  ```bash
  ./update_hub.sh
  ```
*(先预览变更可加 `-DryRun` / `--dry-run`。)*

* **网络代理与自动降级**：脚本默认自动识别 Windows / macOS 系统代理及代理环境变量（`HTTPS_PROXY` / `ALL_PROXY` / `HTTP_PROXY`），若 `git clone` 失败或超时会自动降级为 HTTPS 压缩包下载；也可显式指定代理与超时：
  * Windows：`powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -Proxy http://127.0.0.1:7890 -TimeoutSec 45`
  * macOS / Linux：`./update_hub.sh --proxy http://127.0.0.1:7890 --timeout 45`
* **离线压缩包升级**：可直接传入下载好的 Release `.zip` 压缩包（如 `savebay-v1.3.0.zip`）或解压目录：
  * Windows：`powershell -ExecutionPolicy Bypass -File .\update_hub.ps1 -LocalSource "C:\path\to\savebay-v1.3.0.zip"`
  * macOS / Linux：`./update_hub.sh --local-source /path/to/savebay-v1.3.0.zip`
  *(提示：Windows 用户请使用 `update_hub.ps1`，避免在 Git Bash 下运行 `update_hub.sh` 触发 Windows 文件锁；macOS 未安装 `timeout`/`gtimeout` 时 Git 克隆依靠低速断流检测，超时后会自动降级为 HTTPS ZIP 下载。)*

**升级范围**
1. 升级器按发布清单更新受管框架文件与 `_tools/core/`。默认在事务提交后刷新挂载。使用 `-NoLink` / `--no-link` 可跳过挂载。
2. 常规项目目录不在更新范围内。受管子目录的顶层存在 `PROGRESS.md` 时跳过，`_template/` 除外。请不要把个人文件放在受管路径下。
3. `_shared/`、`_tools/pro/`、`_tools/custom/` 仅在对应说明文件缺失时补入初始 README。升级不更新或补回一次性 `check_env.*`。

---

## 五、开源协议与声明（License）

* 本仓库（`SaveBay` / 曾用名 `agent-hub-starter`）所有公开源码、脚本与模板文档均基于 **[Apache License 2.0](./LICENSE)** 开源（详见 [NOTICE](./NOTICE)），个人、高校课题组与企业团队均可放心免费使用与二次开发。
* 依据 Apache-2.0 第 6 条及 [NOTICE](./NOTICE) 说明：本协议不授予将“SaveBay”、“SaveBay Pro”、“存档坞”或曾用名“Agent Hub”/“Agent Hub Pro”用于冒充官方发布或包装第三方商业课程/闭源分发包的商标权限；未纳入本公开仓的闭源进阶工作流（`SaveBay Pro` / `Lab Edition`）受其独立商业授权协议约束。

## 存档和升级恢复

运行 `check.py --rev CARD --include-body` 同时读卡和取指纹。命令行存档必须提供 `--expect-rev`，推荐将元数据与可选零转义哨兵正文补丁（`<<<HUB_OLD>>>` / `<<<HUB_NEW>>>` / `<<<HUB_END>>>`）写入单份 UTF-8 临时文件并通过 `--input FILE` 一次提交（兼容 `--patch`），详见 [写入协议](./hub-sync/REFERENCE.md)。每份历史以 JSON 保存在项目的 `history/`。输入 `检索` 可搜索历史，命令行可用 `--scope history` 限定范围。同机锁只覆盖使用新版脚本的写入者，跨电脑操作前请完成同步。

升级前暂停写入。请使用可信来源，`hub-release.json` 的哈希只校验文件完整性。升级器运行测试后将变更文件备份到 `.hub-backups/`，应用失败时尝试恢复。备份损坏或检测到后续编辑时可能中止，需人工核对。Windows 用 `./update_hub.ps1 -Rollback`，macOS/Linux 用 `./update_hub.sh --rollback` 撤回最近一次框架升级。

v1.3.0 包装器在显式回滚或恢复中断事务后跳过重挂载。看到恢复提示后，如需升级请重新运行升级命令。若中断时仍在运行旧版本包装器，请优先使用 `-NoLink` / `--no-link`。外部客户端配置和链接不随框架回滚，按需核对配置旁的备份再手动恢复。首次从旧版迁移请先自行备份。
