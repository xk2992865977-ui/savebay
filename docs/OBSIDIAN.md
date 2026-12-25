# 搭配 Obsidian 可视化管理 SaveBay（3 分钟上手）

SaveBay（存档坞）的所有项目进度、支线记录、文献摘录和避坑清单，**本质上都是你电脑里的普通 `.md` 文本文件**——没有加密、没有专属数据库，所以你可以直接用 **Obsidian** 把整个 SaveBay 文件夹当成一个可视化笔记库打开。

左边用 Obsidian 像翻笔记本一样看进度、画关系图、勾待办，右边让 Claude Code / Codex / Antigravity 直接读写同一份文件，两头实时同步、零冲突。

---

## 第 1 步：把 SaveBay 文件夹作为仓库打开

1. 打开 Obsidian，点击左下角 **管理仓库（Open another vault）** → **打开本地文件夹作为仓库（Open folder as vault）**。
2. 选择你的 `savebay`（或旧版 `agent-hub`）文件夹，点击确定即可。
3. **不需要改任何文件结构**，你立刻就能在左侧目录树看到：
   * 每个课题文件夹下的 `PROGRESS.md`（总控台）和 `tracks/*.md`（各条并行支线）
   * `_shared/` 下的跨项目共享参数与避坑清单
   * `references/` 下的长篇文献笔记与答疑本

---

## 第 2 步：推荐做这 2 个小设置（体验更好）

1. **开启属性视图（Properties）**：SaveBay 每张进度卡顶部都有 `status`（状态）、`updated_at`（更新时间）、`summary`（一句话摘要），Obsidian 原生支持把它们渲染成漂亮的表单卡片。
2. **忽略系统隐藏目录**：如果你顺带装了 Obsidian Git 插件做多电脑同步，保持默认的 `.gitignore` 即可，不用把重型 PDF、实验图片放进仓库（它们放在和 `savebay` 平级的 `literature/`、`paper-notes/` 目录里）。

---

## 第 3 步：不想装 Obsidian？直接双击本地进度看板

如果你只是想「一眼看清全部课题进度、点按钮复制接力口令」，连 Obsidian 都不用装：

* **Windows**：直接双击仓库根目录的 **`open_dashboard.bat`**
* **macOS**：直接双击仓库根目录的 **`open_dashboard.command`**
* **或者在 AI 对话里直接说**：**`打开看板`**

它会在 0.1 秒内生成一份纯离线网页看板（保存在平级 `00_inbox/savebay-dashboard.html`，不会污染仓库）并自动用浏览器打开。
