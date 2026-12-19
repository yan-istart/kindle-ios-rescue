# kindle-ios-rescue

用 USB 把 iPhone / iPad 上 Kindle App 里的**书单、全部高亮笔记、个人批注和电子书正文**导出到电脑。适合这些情况：

- 亚马逊中国 Kindle 停服后，要把读书数据迁出来
- Kindle App 自带「导出笔记本」被出版商 **10% 上限**截断
- 个人文档（邮件推送的书）在笔记本里看不到高亮原文

需要 macOS，以及用 USB 连接的 iPhone / iPad。Windows 和 Linux 目前不能跑这套 USB 导出。

零 OCR · 无需越狱 · 全程本机离线 · 不修改手机里的 Kindle 数据

[English Documentation (README_EN.md)](./README_EN.md)

## 先选你要的结果

| 你想得到什么 | 最少要跑的命令 | 需要开发者模式 | 需要 Xcode |
| --- | --- | :---: | :---: |
| 完整书单、收藏夹、高亮位置 | `backup` → `export-db` | 否 | 否 |
| 某一本书的完整高亮原文 | 上面两步后，在手机打开该书笔记本，再跑 `dump-notebook` | 是 | 否 |
| 全部已下载书籍的完整高亮 | `backup` → `export-db` → `auto` | 是 | 是 |
| 个人文档高亮，或整本书纯文本 | 打开该书后跑 `dump-pages` | 是 | 是 |

第一次成功的标志：`./kindle_export/books_catalog.md` 里出现你的书单。完整高亮原文在 `notes_full_markdown/`。

## 你会得到哪些文件

导出目录默认是 `./kindle_export/`：

- `books_catalog.csv` / `books_catalog.md`：书名、作者、收藏夹、购买时间和高亮统计
- `notes_all.csv` / `notes_all.json`：全部高亮、笔记、书签明细
- `notes/*.md`：数据库里已经带原文的笔记
- `notes_full_markdown/*.md`：补全后的完整高亮
- `books_text/*.md`：整本书纯文本（仅 `dump-pages`）

---

## 环境要求

- **电脑**：macOS（推荐 macOS 13+，Apple Silicon / Intel 均可）
- **Python**：3.10 及以上（推荐使用 [`uv`](https://docs.astral.sh/uv/)）
- **手机**：已通过 USB 数据线连接的 iPhone / iPad（已点击「信任此电脑」）
- **iPhone 开启开发者模式**（仅补全高亮原文、自动翻页时需要）：
  `设置` → `隐私与安全性` → `开发者模式` → 开启并重启手机
- **Xcode**（仅 `auto` 全自动批量 / `dump-pages` 自动翻页需要；手动开笔记本用 `dump-notebook` 时**不需要 Xcode**）：
  在 App Store 安装 Xcode，并在 `Xcode → Settings → Accounts` 登录任意**免费 Apple ID** 即可自动生成个人开发签名证书（无需付费开发者账号）。

---

## 安装

推荐使用 `uv`（或标准 `pip`）。如果终端提示找不到 `uv`，先安装：

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

安装后重新打开终端，再确认 `uv --version` 能输出版本号。

```bash
git clone https://github.com/yan-istart/kindle-ios-rescue.git
cd kindle-ios-rescue

# 方式一：使用 uv（推荐）
uv sync
uv run kindle-ios-rescue --help

# 方式二：使用 pip 安装为全局/虚拟环境命令
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
kindle-ios-rescue --help
```

下文命令默认已经能直接运行 `kindle-ios-rescue`。如果使用 `uv`，把命令写成 `uv run kindle-ios-rescue ...`。

---

## 快速上手（分步指南）

### 第 0 步：检查连接与环境

插上 iPhone USB 数据线，解锁手机并点「信任此电脑」，运行：

```bash
kindle-ios-rescue doctor
```

它会帮你自动确认：
- USB 连接的 iPhone 型号、iOS 版本和 `UDID`
- iPhone 开发者模式是否已开启
- 本机是否安装了 Xcode 以及可用的 Apple Development `Team ID`

---

### 第 1 步：仅备份 Kindle 数据（不占硬盘，跳过照片）

```bash
kindle-ios-rescue backup --out ./kindle_export
```

- 通过 `mobilebackup2` 过滤回调，**只备份 Kindle 沙盒（通常仅几 MB–几十 MB）**，不会把你手机上几百 GB 的照片和微信聊天记录拷到电脑上。
- 如果 iPhone 屏幕提示输入锁屏密码，按提示输入即可。
- 备份完成后会自动把 `Manifest.db` 解包到 `./kindle_export/extracted_sandbox/`。
- *(注意：如果你的 iPhone 在 Finder 中开启了「加密本地备份」，建议先临时取消勾选加密备份再执行本步骤。)*

---

### 第 2 步：导出完整书单、收藏夹与数据库自带笔记

```bash
kindle-ios-rescue export-db --out ./kindle_export
```

立即在 `./kindle_export/` 生成：
- `books_catalog.csv` / `books_catalog.md`：全部书目、作者、出版社、购买/添加日期、收藏夹分类、本地下载状态、高亮统计（UTF-8 BOM，Excel / Numbers 直接双击打开不乱码）
- `notes_all.csv` / `notes_all.json`：全库所有高亮、笔记、书签明细
- `notes/<书名>__<ASIN>.md`：按书分文件的 Markdown（部分旧版书在数据库里已经自带 100% 完整正文，这一步直接就导完了！）

---

### 第 3 步：无损补全其余书籍的高亮正文（三种方式任选）

#### 方式 A：全自动无人值守批量采集（推荐，需安装 Xcode）

```bash
kindle-ios-rescue auto --out ./kindle_export
```

如果本机有多个签名证书，用 `--team-id` 指定（可用 `doctor` 查看）：

```bash
kindle-ios-rescue auto --out ./kindle_export --team-id YOUR_TEAM_ID --bundle-id com.yourname.kindlegrab
```

它会自动读取 `notes_all.json`，找出所有**本地已下载但缺少正文**的书，然后无人值守循环执行：
1. 自动清空搜索栏 → 搜索书名 → 按精确 `A:<ASIN>` 打开目标书（绝不点错书）
2. 自动打开右上角「笔记本」
3. 用 iOS 原生无障碍树直采 100% 完整高亮（含章节标题、颜色、位置、个人笔记）
4. 遇到少量高亮的个人文档（占位提示），自动点进书页直采原文并按字节偏移还原
5. 随时可按 `Ctrl+C` 暂停，再次运行 `auto` 会**自动跳过已完成的书**（天然支持断点续跑）

#### 方式 B：无需 Xcode 的单本无损直采（手动在手机上点开笔记本）

如果你不想装 Xcode，只需在 iPhone 上手动打开目标书 → 点击右上角「笔记本」，然后运行：

```bash
kindle-ios-rescue dump-notebook \
  --book "你的书名" \
  --asin "B0XXXXXXXX" \
  --out ./kindle_export
```

工具会自动控制列表从头滚到尾，几十秒内生成 `./kindle_export/notes_full_markdown/<书名>__<ASIN>.md`。

- **小技巧（断点合并 / 反向扫描）**：极少数书的 Kindle 列表在无障碍焦点滚动中途可能提前回卷到顶部，可以手动把手机屏幕滑到未采集的位置，加 `--merge --reverse` 补采并自动去重排序：
  ```bash
  kindle-ios-rescue dump-notebook --book "书名" --asin "ASIN" --out ./kindle_export --reverse --merge
  ```

#### 方式 C：个人文档（PDOC / MOBI7）全书自动翻页 + 整书正文导出

当某本个人文档有几十上百条高亮，且笔记本里全显示「点按以查看电子书中的标注」时（或者你希望**顺便把整本书导出为无损纯文本 Markdown**）：

1. 在 iPhone 的 Kindle App 中打开该书，翻到正文开头（或第一条高亮前）。
2. 运行：

```bash
kindle-ios-rescue dump-pages \
  --book "书名" \
  --asin "你的32位PDOC_ASIN" \
  --out ./kindle_export
```

- 工具会自动从数据库读取最后一条高亮的字节偏移，自动快速左滑翻页并在到达末尾后停止。
- 完成后同时输出两份无损文件：
  - `./kindle_export/notes_full_markdown/<书名>__<ASIN>.md`：按 UTF-8 字节偏移精确切片还原的 **100% 全部高亮**
  - `./kindle_export/books_text/<书名>__<ASIN>.md`：**整书无损纯文本**

---

## 命令速查表

| 命令 | 用途 | 是否需要 Xcode |
| :--- | :--- | :---: |
| `kindle-ios-rescue doctor` | 检查 USB 设备、开发者模式、Xcode 与签名 Team ID | 否 |
| `kindle-ios-rescue backup --out DIR` | 仅过滤备份 Kindle 沙盒并自动解包 | 否 |
| `kindle-ios-rescue export-db --out DIR` | 解析 SQLite 导出完整书单、收藏夹和数据库已有笔记 | 否 |
| `kindle-ios-rescue dump-notebook --book TITLE --out DIR` | 无障碍树无损直采当前打开的 Kindle 笔记本 | 否 |
| `kindle-ios-rescue auto --out DIR` | 全自动无人值守批量跑完所有待补全的本地书籍 | 是 |
| `kindle-ios-rescue dump-pages --book TITLE --asin ASIN --out DIR` | XCUITest 自动翻页导出个人文档高亮与整书纯文本 | 是 |
| `kindle-ios-rescue slice --book TITLE --asin ASIN --logs LOGS... --out DIR` | 离线从已采集翻页日志重新切片生成 Markdown | 否 |
| `kindle-ios-rescue import-html --html-dir DIR --out DIR` | 将 Kindle App 手动导出的 `.html` 批量转为 Markdown | 否 |

---

## 为什么需要这个工具？

当亚马逊中国 Kindle 云端服务关闭（或账号无法再同步、换机前想完整迁移读书笔记）时，**仅靠 iPhone 上自带的 Kindle App 导出功能会踩到三个死胡同**：

1. **10% 出版商导出上限（Clipping Limit）**：Kindle App 内置的「导出笔记本」一旦达到某本书 10% 的字数上限就会截断后续所有高亮，几百条笔记只能导出一半。
2. **个人文档（PDOC / MOBI7）笔记本不显示原文**：很多通过邮箱推送的个人电子书，在 Kindle App 笔记本里只显示「点按以查看电子书中的标注」，连内置导出 HTML 里都没有高亮文字。
3. **SQLite 备份里很多高亮没有原文**：iOS 本地备份能拿到 Kindle 的 `BookData.sqlite` 和 `AnnotationStorage`，但新版 Kindle 对大多数已购书籍只存了字符位置偏移（`ZRAWSTART` / `ZRAWEND`），并不存摘录原文；且电子书本体被标记了“排除备份”。

**`kindle-ios-rescue`** 通过三条互补的纯原生技术路径彻底解决以上所有问题：

| 对比维度 | Kindle App 内置导出 | 截图 + OCR | **kindle-ios-rescue（本工具）** |
| :--- | :---: | :---: | :---: |
| 突破 10% 出版商导出限制 | ❌ 被截断 | ✅ | ✅ **100% 完整无截断** |
| 文字准确度 | 100% | ~95%（易错别字/漏标点） | ✅ **100% 原始 Unicode（零 OCR）** |
| 支持亚马逊中国停服后纯离线 | 部分（依赖邮件） | ✅ | ✅ **全程 USB 本地离线** |
| 支持个人文档（PDOC）占位符高亮 | ❌ 导出为空 | 需手动逐条点开 | ✅ **自动翻页 + 字节偏移精准还原** |
| 导出完整书单/作者/收藏夹/购买时间 | ❌ | ❌ | ✅ **CSV + Markdown 一键全量导出** |
| 导出整书无损纯文本 | ❌ | 极慢 | ✅ **XCUITest `pageDetails` 逐页直采** |
| 是否需要越狱 | 不需要 | 不需要 | **不需要** |

---

## 工作原理

```text
iPhone (Kindle iOS App, USB)
  │
  ├─ 1. backup ──────► pymobiledevice3 过滤备份（仅抓 com.amazon.Lassen 沙盒，跳过照片/其他 App）
  │                       └─► 自动解包 Manifest.db -> extracted_sandbox/
  │
  ├─ 2. export-db ───► 解析 BookData.sqlite (NSKeyedArchiver) + AnnotationStorage + KSDK DB
  │                       └─► books_catalog.csv/md + notes_all.csv/json + 数据库自带原文的 notes/*.md
  │
  ├─ 3. dump-notebook ► iOS 原生 AccessibilityAudit (axAuditDaemon) 直采前台 Kindle 笔记本
  │                       └─► 100% 无损原文 + 章节标题 + 颜色 + 页码/位置 + 个人笔记（突破 10% 限制）
  │
  ├─ 4. dump-pages ──► Xcode XCUITest 自动左滑翻页，读取阅读页 `pageDetails` 无障碍节点
  │                       ├─► 还原无损整书纯文本 -> books_text/<书名>__<ASIN>.md
  │                       └─► 按 AnnotationStorage 的 UTF-8 字节偏移精准切片 -> notes_full_markdown/*.md
  │
  └─ 5. auto ────────► 全自动混合调度：XCUITest 自动搜书/按精确 ASIN 开书开笔记本 + 无障碍树直采
```

---

## 常见问题（FAQ）

<details>
<summary><b>1. 为什么备份里找不到 .azw / .kfx 电子书原文件？</b></summary>

Kindle iOS App 对 `Library/eBooks/` 目录下的书体文件设置了 `NSURLIsExcludedFromBackupKey`，因此 iOS 系统级备份不会包含加密电子书原文件（仅包含 `BookData.sqlite`、`AnnotationStorage`、`BookManifest.kfx` 等数据库）。本工具通过阅读页 `pageDetails` 无障碍接口实现无损文本导出，彻底绕过了这个限制。
</details>

<details>
<summary><b>2. 提示 "No signing certificate" 或 Bundle ID 已被占用怎么办？</b></summary>

1. 打开 Xcode → `Settings` → `Accounts` → 添加任意免费 Apple ID。
2. 运行 `kindle-ios-rescue doctor` 查看你的 10 位 `Team ID`。
3. 运行 `auto` 或 `dump-pages` 时传入你独有的 `--bundle-id`（例如 `--bundle-id com.yourname.kindlegrab --team-id XXXXXXXXXX`）。
4. 首次运行 XCUITest 时，如果 iPhone 提示「不受信任的开发者」，前往 iPhone `设置 → 通用 → VPN与设备管理` 中信任你的 Apple ID 即可。
</details>

<details>
<summary><b>3. 哪些书无法离线导出正文？</b></summary>

- **仅在云端、未下载到手机本地的书**：如果账号所在区域服务已停服且手机里没下载书体，只能从 `export-db` 保留书名、作者、高亮位置和颜色记录，无法离线打开书页。
- **纯图片扫描版 PDF / 漫画**：图像页没有文字层（`words: []`），无法提取纯文本。
</details>

<details>
<summary><b>4. 这个工具会修改或删除我手机上的 Kindle 数据吗？</b></summary>

不会。`backup` 为只读备份，`dump-notebook` 为只读无障碍遍历，`dump-pages` / `auto` 仅执行搜索、打开笔记本和翻页手势，不写入、不删除、不修改任何 Kindle 书籍与笔记数据。
</details>

<details>
<summary><b>5. doctor 提示没有检测到 iPhone？</b></summary>

确认数据线已连接、手机已解锁，并在手机上点过「信任此电脑」。仍失败时换一根线或换一个 USB 口后再跑 `kindle-ios-rescue doctor`。
</details>

<details>
<summary><b>6. Finder 里开启了加密本地备份怎么办？</b></summary>

先在 Finder 中临时取消「加密本地备份」，再执行 `backup`。备份完成后再按你原来的习惯恢复该选项。
</details>

<details>
<summary><b>7. dump-notebook 没有采到高亮？</b></summary>

确认 iPhone 已打开开发者模式，并且 Kindle 停在目标书的「笔记本」页面，然后再运行命令。`--asin` 可选，主要用于输出文件名；ASIN 可以在 `books_catalog.md` 里查。
</details>

---

## 支持与交流

如果这个工具帮到了你，欢迎自愿请我喝杯咖啡。打赏完全自愿，不影响功能使用和问题反馈。

<table>
  <tr>
    <th align="center">微信</th>
    <th align="center">支付宝</th>
  </tr>
  <tr>
    <td align="center"><img src="./docs/sponsor/wechat.png" alt="微信" width="180" /></td>
    <td align="center"><img src="./docs/sponsor/alipay.png" alt="支付宝" width="180" /></td>
  </tr>
</table>

- QQ：410561938
- 邮箱：410561938@qq.com
- 使用问题请优先提交 [Issues](https://github.com/yan-istart/kindle-ios-rescue/issues)
- 更多说明见 [SUPPORT.md](./SUPPORT.md)

---

## 声明与许可

- 本项目仅用于帮助用户**离线备份和迁移自己合法拥有的个人读书笔记、书目清单与个人文档**，请尊重版权，勿将导出的受版权保护内容用于商业或公开传播。
- 本项目与 Amazon / Kindle 无任何隶属关系。
- 开源协议：[MIT License](./LICENSE)
