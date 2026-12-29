# intellij-cvs-plugin — Agent 入口

> 本文件是 **本 fork 仓库** 的工作合同，供人类与 Agent 共用。  
> 本目录是总仓登记 `intellij-cvs-plugin` 的独立 Git 根；进入本仓后以本文件为准。

## 0. 一句话

**尽量保持原有代码与行为；在此基础上做解耦增强；面向用户的 label / 文案资源做全球化，当前只做 en + zh。**

## 1. 项目身份

身份以 `cvs-plugin/resources/META-INF/plugin.xml`（id、显示名、vendor）为准，plugin id 是自有的 `io.github.jieyuexing.cvs`（**≠ 官方 `CVS`**）；上游出处、官方冻结的 Marketplace 版本与许可证见 `SOURCE.txt`、`LICENSE`。

非 JetBrains 官方；不冒充官方插件或官方更新通道。事实与时间线见 `README.md`。

## 2. 工作原则

### P-01 尽量保持原有代码

- **默认最小 diff**：能不动的 Java 包、类名、方法语义、CVS 协议行为、VCS 集成点，不要改。
- 包名 `com.intellij.cvsSupport2.*`、action id、`administrativeAreaName="CVS"`、磁盘 `CVS/` 元数据语义，**默认保留**（协议与兼容成本高于「去品牌」）。
- 禁止「为了好看」的大规模重命名、包搬迁、风格化重写。
- 上游逻辑有 bug 时：优先 **最小补丁**；大改须先说明动机与回滚面。
- 新增文件优先落在清晰边界（见 P-02），而不是把无关职责塞进巨型历史类。

### P-02 在原有基础上解耦增强

允许且鼓励的增强方向（均须可回滚、可验证）：

| 方向 | 说明 |
| --- | --- |
| 构建独立化 | 从 obsolete-plugins monorepo 片段补齐独立 Gradle / wrapper / 平台依赖 |
| 平台适配 | 按维护者实际使用的 IDEA 版本抬升 API / `sinceBuild` / `untilBuild` |
| 边界解耦 | 抽出连接、配置、UI、VCS 扩展之间的接口或模块边界；**先加后迁**，不一次拆爆 |
| 可测试性 | 为关键路径加测试；测试不依赖真实 CVS 服务器时用 fixture / 假连接 |
| 可观测与诊断 | 日志、错误提示可读；不引入密钥入库 |
| 身份与分发 | plugin id、vendor、版本号、Marketplace 元数据属于 fork 层，可改 |

禁止：

- 无验收的「架构重写」
- 引入与 CVS 无关的重型框架或第二套 VCS 实现
- 把总仓 Host、Task Store、GTD 等外部控制面耦进插件运行时

### P-03 Label / 文案全球化（en + zh）

**范围：「label 相关资源语言」**——用户可见字符串：菜单、按钮、对话框标题/正文、配置页、通知、错误消息、工具窗口标签等。

| 规则 | 要求 |
| --- | --- |
| 权威形态 | IntelliJ 标准 ResourceBundle：`messages/*Bundle.properties` + 语言后缀 |
| **en** | 默认 / 基线：现有 `*.properties`（无后缀）视为 **English** 基线，保持 key 稳定 |
| **zh** | 同步提供 `*_zh.properties`（全仓统一用 `_zh`） |
| key 稳定 | 新增/修改文案只改 value；**不随意改 key**（改 key = 破坏调用方与其它语言） |
| 禁止硬编码 | 新 UI 文案不得新增长期硬编码中英文；应走 Bundle。历史硬编码逐步迁，不要求一次清完 |
| 键集合对齐 | zh 键集合必须与 en 一致（`scripts/check_i18n_keys.py` 在 CI 里拦缺键和多余键）；缺译时 zh 先填 en 原文占位，并在提交说明里标 `i18n-gap` |
| 占位符 | `{0}`、`{1}` 等参数顺序与 en 一致；HTML 片段（若有）保持结构等价 |
| 非目标 | 日志/debug、协议常量、CVS 命令字、测试 fixture 专名不强制翻译 |
| 语言扩展 | 第三种语言（ja、…）需维护者明确批准后再加；当前合同只有 **en、zh** |

现有 bundle 入口（修改文案时优先改这里）：`scripts/check_i18n_keys.py` 的 `PAIRS` 列出全部 en/zh 对。
校验：`python3 scripts/check_i18n_keys.py`  
任务机制：`docs/task-mechanism.md`（本仓 `README.md` Status / `README_ZH.md`「状态」）

`plugin.xml` 的 `<description>` 与更新说明（`build.gradle.kts` 的 `changeNotes`）只写英文，中文说明放 `README_ZH.md`，描述末尾链过去（用户 12-03：Marketplace 评论反馈“Help is in chinese”后按推荐定）；**IDE 内 label 以 Bundle 为准**，三个 Bundle 都继承 `DynamicBundle`、跟随 IDE 界面语言。

### P-04 版本与目标 IDE

- 官方线冻结于 **223.0 / 2020.3–2022.1.4**；本 fork **插件版本号与 IDEA 平台线对齐**。发版编译基线与安装范围以 `gradle.properties`（`platformVersion`、`pluginSinceBuild`/`pluginUntilBuild`）为准；维护者在用、保证支持的版本只看 `README.md`「Target IDE versions」的 Active 行，其余不保证；本地改用其他 IDE 编译的参数见 `docs/platform-2026.2-notes.md`。
- `plugin.xml` 对 `com.intellij.platform.vcs` 的依赖必须保持可选：这个插件 2026.3 才有，写成必需会让 2026.2 及更早装不上；运行时靠别名 `com.intellij.modules.vcs` 已够，加它只为让 Plugin Verifier 在 2026.3 上认出 VCS 类（`plugin_dependencies_test.py` 守护）。
- 验证分工：GitHub 托管 CI（Linux 与 Windows）负责编译与离线测试；维护者 Mac 负责签名、发版和 macOS 实机冒烟；Windows 实机冒烟在维护者的 Windows 机器上按需做。不设自托管 runner，不另建构建机。
- 注意：源码按 262/263 双端兼容编译；232 上个别新 API 路径可能运行期才暴露问题，优先修双端兼容。
- 核心回归路径：checkout / update / commit / diff / history。

## 3. 目录地图（只读导航）

| 路径 | 角色 |
| --- | --- |
| `cvs-plugin/` | 插件入口、`META-INF/plugin.xml`、IDE 集成 |
| `cvs-core/` | 核心 UI / 配置 / 连接支撑 + **主文案 Bundle** |
| `javacvs-src/` | JavaCVS 库源码 + 其 Bundle |
| `smartcvs-src/` | SmartCVS 相关源码 + 其 Bundle |
| `lib/trilead-ssh2-build213.jar`、`trilead-ssh2-build213/` | 构建使用含 JetBrains `SelfConnectionProxyData` 补丁的 JAR，目录保留许可证和上游 README。源码、示例、javadoc、FAQ 和 HISTORY 已移除，可用 `git restore --source=0f6dbd3 -- trilead-ssh2-build213` 恢复。 |
| `testSource/` | 测试 |
| `README.md` | 人类可读（英文）：功能、安装、兼容（Active 表）、常见问题、版本记录、背景与维护策略、状态 |
| `README_ZH.md` | 人类可读（中文），与 README 同步维护 |
| `SOURCE.txt` | 出处与身份摘要 |

## 4. Agent 默认工作流

1. **先读** `README.md` / `README_ZH.md` + 本文件；改文案时打开对应 `*Bundle*.properties`。改 README 时 **en/zh 同提交同步**（或标 `i18n-gap`）。
2. **再改**：优先最小补丁；身份字段（id/vendor）与用户可见文案按 P-03。
3. **双语同步**：改 en value 时**同提交**更新 zh（或标明 `i18n-gap` 与原因）；新增 key 必须同提交在 zh 加上同名键（缺译先填 en 原文）。
4. **验证**：能构建则 `buildPlugin` / 安装到目标 IDE；至少冒烟文案切换（英文 UI / 中文 UI）。
5. **提交**：说明写清动机与是否触及 i18n；提交推送按总仓根 `AGENTS.md`，发版须用户明确授权；GitHub 发布完成后直接在 XML 提交上传 Marketplace，不再另问（用户 12-21）。
6. **GitHub 回复**：issue、评论和 PR 正文只用英文，不附中文版（用户 12-29）。

## 5. 硬停止

- 批量重写或重命名历史包，且无「解耦增强」的明确收益与回滚方案。
- 只改 en 不改 zh（又无 `i18n-gap` 说明）的用户可见文案变更。
- 把密钥、token、本机绝对路径、生产环境凭据写入仓库。
- 声称「支持全部最新 IDEA」但未在 README 目标表与 `since`/`until` 中落实。
- 与官方 plugin id `CVS` 冲突的分发身份（本 fork 必须保持自有 id）。

## 6. Definition of Done（单次改动）

- [ ] 行为符合需求；未无关扩大 diff
- [ ] 原有代码路径仍可理解；解耦点有边界说明（若有）
- [ ] 用户可见文案：en 基线 + zh 同步（或已标 `i18n-gap`）
- [ ] 不破坏 CVS 协议 / 工作区 `CVS/` 语义
- [ ] 在当前维护者目标 IDE 上有最小验证说明（构建失败则写明阻塞）
- [ ] `README` / 本文件仅在策略变化时更新，不每次机械改

## 7. 与总仓 Host 的关系

- 本插件源码只由当前 workspace 和本仓 remote 拥有；不得从退役树、Host 根或其它 workspace 运行、回退读取或发布。
- Task/GTD/治理不自动成为本插件的发布门；Host 只负责登记与会话装配，插件构建、测试和发布继续由本仓合同拥有。

## 8. 发版路由

- 发版前兼容检查 → `gh workflow run verify.yml --repo jieyuexing/intellij-cvs-plugin --ref main`，通过后再 `prepare`（紧急时 `--skip-verifier`） → [docs/release.md](docs/release.md)「发版前兼容检查」。
- 发版 / 在线更新 → `python3 scripts/release.py prepare|publish --receipt <仓外任务目录/prepare.json>` → [docs/release.md](docs/release.md)。版本提交与更新 XML 提交分开；先确认 Release ZIP 可下载，再公开新 XML。提交与推送按总仓根 `AGENTS.md`；发版仍须用户明确授权。

- 签名初始化 / 轮换 → `python3 -B scripts/setup_signing.py`（初始化须授权，已有材料拒绝覆盖）；Marketplace 后续发布 → `python3 -B scripts/release.py marketplace --first-upload-completed --receipt <仓外回执>` → [docs/release.md](docs/release.md)「262.0.2：签名与 Marketplace」。首次网页上传由用户执行；之后每次 GitHub 发布完成即上传，不另问。
