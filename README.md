# SaveBay（存档坞）

**给科研人与多任务 AI 玩家装上「跨软件存档点」与按需科研工具箱**

> **Apache-2.0 开源 · 纯本地零后台（无独立云数据库） · 跨 Claude Code / Codex / Antigravity / DSH NEXT 通用 · 天然兼容 Obsidian**
>
> *原名 `Agent Hub`（`agent-hub-starter`），老用户无需改文件夹名，一键原地升级。*

<p align="center">
  <img src="./docs/assets/savebay-demo.gif" alt="SaveBay 4 步核心工作流演示" width="900">
</p>

---

## 为什么你会需要 SaveBay？

如果你平时用 AI 做课题、读文献、写代码或整理实验，大概率每天都在被这 3 件事折磨：

1. **换个 AI 软件就彻底失忆**：Codex 额度快用完了想切去 Claude Code 或 Antigravity？或者换了一台电脑？对不起，新窗口里一切从零重新解释一遍。
2. **多个课题混在一起疯狂串线**：一边在做分子克隆、一边在改组会 PPT、一边在写论文，开几个对话窗口，AI 聊着聊着就开始张冠李戴、互相覆盖进度。
3. **干活工具太散，装多了又费额度**：读文献、查质粒读码框、填生工测序表、做组会 PPT……每次都要反复教 AI 怎么干，还经常出错。

**SaveBay（存档坞）用最轻的纯本地文档把这三件事一次解决：**
* 干完一个阶段说两个字 **`存档`**，进度稳稳存在你自己电脑里；
* 换新窗口、换 AI 软件（Claude ↔ Codex ↔ Antigravity）、甚至换电脑，说两个字 **`接力`**，1 秒恢复上次进度与待办；
* 想干具体活时直接喊名字（如 **`工具泛读`**、**`用 测序`**），平时零负担，用到才按需调用；
* 想一眼看清全部项目进度？**双击打开本地可视化看板**，或者直接用 **Obsidian** 打开整个文件夹！

---

## 一、双击 1 步启用（不用记命令行）

### 第 1 步：把 SaveBay 放到一个简洁的英文文件夹里
例如 `D:\SaveBayWork\`（Windows）或 `~/SaveBayWork/`（macOS）：
* **小白方式**：去右侧 [Releases](https://github.com/xk2992865977-ui/savebay/releases/latest) 下载 `savebay-v1.4.0.zip`，解压到 `D:\SaveBayWork\savebay`；
* **Git 方式**：
  ```bash
  git clone https://github.com/xk2992865977-ui/savebay.git savebay
  ```

### 第 2 步：双击一键启用向导（自动检查环境 + 联接全部 AI 软件 + 生成看板）
* **Windows 用户**：直接双击文件夹里的 **`install_savebay.bat`**
* **macOS 用户**：直接双击文件夹里的 **`install_savebay.command`**（Linux 可在终端执行 `./install_savebay.command`）

向导会自动帮你完成 4 件事（绝不乱删你的个人文件和第三方插件）：
1. 检查本机 Python 与常用环境（缺 Python 时会给出 1 步安装指引）；
2. 自动联接你电脑里已安装的 Claude Code / Antigravity / Codex / DSH NEXT；
3. 询问是否加载 **「1 分钟体验示例课题」**（含演示质粒与双支线，试完可一键删净）；
4. 自动生成并打开你的 **本地可视化进度看板**！

*(进阶用户也可继续使用分步脚本 `./check_env.sh` / `./link_skills.sh`；如需 AI 联动 Illustrator / PowerPoint / R，参见 [mcp/README.md](./mcp/README.md)。)*

---

## 二、1 分钟上手：只需要记住这 6 句人话

打开你常用的任意 AI 软件，直接像聊天一样发给它：

| 你说的话 | SaveBay 帮你做什么 |
| :--- | :--- |
| **`体验示例`** | 加载内置的 1 分钟体验课题（含合成载体与双支线），新手立刻试玩全流程 |
| **`接力`** / **`接力 1a`** | 秒出全部项目与支线进度卡，回复代号（如 `1a`）1 秒恢复上下文，多个课题绝不串线 |
| **`存档`** | 把本轮做了什么、关键结论、下一步待办安全写进本地进度卡（多窗口同时干活自动防覆盖） |
| **`工具`** / **`工具泛读`** / **`用 测序`** | 打开按需工具箱，或喊一声工具名直接开始干活（附带 PDF 说「工具泛读」直出带原图的网页笔记） |
| **`打开看板`** | 在浏览器里打开本地离线可视化进度看板（也可直接双击 `open_dashboard.bat` / `.command`） |
| **`检索 <词>`** / **`清理演示`** | 一秒搜遍所有历史进度、文献笔记与避坑清单；体验完示例后说 `清理演示` 一键删净 |

---

## 三、可视化本地进度看板 & Obsidian 无缝联动

不再只能对着黑框聊天窗口翻进度——双击 **`open_dashboard.bat`**（Windows）或 **`open_dashboard.command`**（macOS），0.1 秒生成纯离线网页看板：

<p align="center">
  <img src="./docs/assets/dashboard-preview.png" alt="SaveBay 本地可视化进度看板预览" width="900">
</p>

* **一眼掌握全局**：进行中项目、并行支线、未完成待办、最近更新、按需工具箱与共享标准库全在一页；
* **点一下就能接力**：每条支线和每个工具都带「一键复制口令」按钮，粘进任意 AI 软件立刻开工；
* **纯离线零隐私风险**：无后台服务、无云数据库，默认输出到仓库外平级 `00_inbox/savebay-dashboard.html`，不弄脏仓库；
* **天然兼容 Obsidian**：所有档案都是标准 `.md` 文件，直接用 Obsidian 打开文件夹即可双向可视化编辑，详见 [搭配 Obsidian 使用指南](./docs/OBSIDIAN.md)。

---

## 四、可插拔工具箱：底座通用 + 默认附带「科研基础包」

SaveBay **底座本身不限行业**（科研、编程、写作、自媒体都能用），所有工具采用可插拔设计放在 `_tools/` 目录下（详见 [工具包与第三方技能接入指南](./docs/TOOL_PACKS.md)）：

### 1. 默认内置开源「科研基础包」（`_tools/core/` · Apache-2.0 免费）

| 工具 | 怎么喊它 | 实打实帮你省什么事 |
| :--- | :--- | :--- |
| **分子克隆与读码框体检** ([`plasmid-cloning`](./_tools/core/plasmid-cloning/SKILL.md)) | `工具 克隆` / `用 载体` | 纯 Python 零依赖读写 SnapGene `.dna` / `.gb` / 矢量 `.svg`，查 70+ 酶切位点与甲基化、设计引物、多片段模拟克隆并自动查融合蛋白移码与暗坑 |
| **通用测序送样自动填表** ([`sequencing-order`](./_tools/core/sequencing-order/SKILL.md)) | `工具 测序` / `用 生工` | 内置生工一代 Sanger（含 200+ 免费通用引物表）+ 三代 KBSeq 双官方空白模板，**同时支持任意测序公司 `.xlsx` 模板即插即用**，无损填表不破坏下拉菜单 |
| **科研文献三档阅读流** ([`paper-reading`](./_tools/core/paper-reading/SKILL.md)) | `工具泛读` / `用 精读` | 对话速览 / 学术单文件泛读网页（自动把 PDF 原图高清切出嵌入，可离线打开） / 逐句对照精读笔记 |
| **学术组会 PPT 助手** ([`group-meeting-ppt`](./_tools/core/group-meeting-ppt/SKILL.md)) | `工具 ppt` / `用 组会` | 按「结论—证据」逻辑搭好组会故事线，图片无变形自动排版并支持逐页渲染检查 |

### 2. 10 秒接入你自己的工具或网上的第三方技能（`_tools/custom/`）
把任何符合通用 `SKILL.md` 标准的技能文件夹直接放进 `_tools/custom/`，**不用改代码、不用重装**，立刻就能被 `工具` 和可视化看板识别——并且以后一键升级框架时，`_tools/custom/` 和 `_tools/pro/` 里的内容会被永久物理保护。

### 3. 开源免费版 vs 进阶商业生态（Pro 预告 / 团队定制）

| 能力模块 | 开源免费版 (`SaveBay` · Apache-2.0) | 进阶商业生态 (`SaveBay Pro` / `Lab Edition` · 筹备中) |
| :--- | :---: | :---: |
| **跨 AI 多线程存档底座 + 本地可视化看板 + Obsidian 兼容** | ✅ 永久免费开源 | ✅ 共享同一底座 |
| **`_tools/` 可插拔工具箱（兼容第三方 `SKILL.md`）** | ✅ 永久免费开源 | ✅ 放入 `_tools/pro/` 无缝混排 |
| **科研核心 4 件套**（分子克隆 / 通用测序填表 / 文献三档流 / 组会 PPT 基础） | ✅ 永久免费开源 | ✅ 持续免费更新 |
| **湿实验出图一条龙**（WB 定标定量 & 共聚焦 `.lif`/`.czi` 无拉伸拆通道 → Adobe Illustrator 三图层可编辑 `.ai`） | — | 🔒 进阶 Pro 技能包（内测筹备中） |
| **CNS 风格统计自动出图 & 组会实战进阶流** | 基础框架 | 🔒 进阶 Pro 技能包（内测筹备中） |
| **`.ab1` 测序峰图批量比对与突变位点可视化报告** | 测序送样填表 | 🔒 进阶 Pro 技能包（内测筹备中） |
| **1v1 远程环境配置 / 课题组私有知识库与 SOP 定制** | 自助文档 | 🤝 可选付费服务 / 年度授权 |

* **反馈问题 / 许愿新工具 / Pro 候补与课题组定制**：欢迎在 [GitHub Issues](https://github.com/xk2992865977-ui/savebay/issues) 或 Discussions 留言。

---

## 五、一键无痛更新（永久保护你的个人项目与自定义工具）

上游发布新功能、提速优化或新开源工具时，在 SaveBay 目录里运行一行命令即可原地更新（**绝不覆盖你的个人项目、`_shared/` 与 `_tools/pro|custom`，出错支持一键回滚**）：

* **Windows**：`powershell -ExecutionPolicy Bypass -File .\update_hub.ps1`
* **macOS / Linux**：`./update_hub.sh`

---

## 六、延伸文档与开源协议

* 📘 [搭配 Obsidian 使用指南](./docs/OBSIDIAN.md)
* 🧩 [工具包架构与第三方技能接入指南](./docs/TOOL_PACKS.md)
* ⚙️ [技术架构、安全保护、离线/代理升级与隐私说明](./docs/ARCHITECTURE.md)（写给进阶用户与开发者）
* 📜 本仓库全部公开代码与文档采用 **[Apache License 2.0](./LICENSE)** 开源（详见 [NOTICE](./NOTICE)），个人、高校课题组与企业均可放心免费使用与二次开发。
