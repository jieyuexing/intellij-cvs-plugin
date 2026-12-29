# 自定义插件仓库发版合同

入口：`python3 scripts/release.py prepare|publish --receipt <仓外任务目录/prepare.json>`；发版前先在 GitHub 跑兼容检查（见下节）。仅依赖 Python 3.9+ 标准库；构建仍使用本仓 Gradle、IDEA 2026.2 与 JBR 25，见 [平台合同](platform-2026.2-notes.md)。只有维护者或获得用户明确 push / 发版授权的协调者可以运行 `publish`；准备、fixture 或构建通过不授予发布权限。脚本不安装插件、不修改 IDEA 设置；Marketplace 更新使用单独的显式发布入口。

## 身份与版本

- 插件 ID：`io.github.jieyuexing.cvs`；名称：`OpenCVS`。
- 版本来自 `gradle.properties`，tag 与版本相同；zip 为 `build/distributions/intellij-cvs-plugin-<version>.zip`。
- 当前安装范围为 `232` 至 `263.*`；不得为了通过校验修改兼容范围。
- 版本/tag 只接受无前导零的点分数字稳定版，例如 `262.0.1`。逐段数字比较、缺段补零，与 IntelliJ `VersionComparatorUtil` 的该子集一致；`262.0.0` 与 `262.0` 等价。非数字 tag 不静默忽略，而是停止要求维护者核对。
- ZIP 内唯一的 `META-INF/plugin.xml`（在 `lib/*.jar` 内）的 ID、名称、版本和 since/until 必须匹配本仓身份及 properties。
- 更新索引固定为 `https://raw.githubusercontent.com/jieyuexing/intellij-cvs-plugin/main/updatePlugins.xml`；下载固定为 `https://github.com/jieyuexing/intellij-cvs-plugin/releases/download/<version>/intellij-cvs-plugin-<version>.zip`。

## 发版前兼容检查

源码改动都推到 main 后、写版本提交前，手动触发 `.github/workflows/verify.yml`：

```bash
gh workflow run verify.yml --repo jieyuexing/intellij-cvs-plugin --ref main
# 稍等几秒，确认列出的 run 是刚触发的那次（headSha 为 main 头提交），再按 id 跟进
gh run list --repo jieyuexing/intellij-cvs-plugin --workflow verify.yml --limit 1 --json databaseId,headSha,status
gh run watch --repo jieyuexing/intellij-cvs-plugin <databaseId>
```

- 工作流不收提交参数，只查触发分支的头提交，这个提交就是 run 的 `head_sha`，`prepare` 按它查找，不会对错提交。
- 5 个并行任务各查一个 IU 版本（2023.2.8、2024.3.6、2025.3.6.1、2026.1.5、2026.3），与 `build.gradle.kts` 默认目标一致。只测两头不够：262.0.4 的 `isVersionedDirectory` 只在 253/261 被标为内部 API。
- 兼容性问题、内部 API 用法、插件无效任一出现即失败（`pluginVerification.failureLevel`）；报告作为 artifact 上传。
- Gradle 缓存只读：能复用 Build 工作流在 main 上存的依赖，被检 IDE 包不写回仓库缓存（仓库缓存已近 10 GB 上限）。
- 失败或下载超时时还没有任何发布副作用：超时重跑工作流，真有问题就修代码、推送后重新触发。

`prepare` 用 `gh api` 查 origin/main 头提交有没有成功的检查，没有就停在构建前。版本提交相对它只许改 `gradle.properties` 的 `pluginVersion`、`build.gradle.kts` 的 `changeNotes` 以及 `README.md`、`README_ZH.md`，其他改动必须先推送并重新检查。回执的 `verifier` 字段记录检查的提交与 run 地址。

紧急时可加 `--skip-verifier` 跳过这项确认：终端会醒目警告，回执记为 `{"skipped": true}`。Marketplace 审核仍会再查一遍，但 GitHub 渠道用户会先收到这一版。

2026-12-21 首次实跑（[run 50755949792](https://github.com/jieyuexing/intellij-cvs-plugin/actions/runs/50755949792)，提交 `1e1883e`，插件 262.0.16）：
- 结果：5 个任务全部通过，均为 0 兼容性问题、0 处内部 API，只有 1 条打包历史包名警告。2026.3 这一项实际查的是 IU-263.7307.200。
- 耗时：整次 4 分 36 秒，最慢一项 4 分 28 秒。其中恢复缓存约 40 秒，`verifyPlugin` 1 分 21 秒到 3 分 33 秒。
- 磁盘：每个任务结束时 `~/.gradle` 占 11–13 GB，根分区剩 73–76 GB（共 145 GB）。
- 缓存：没有写回 verify 缓存条目。
- 发版脚本：用真实 GitHub 数据调用 `verifier_check` 能查到这次 run。

本机也可跑同样的检查：`./gradlew verifyPlugin -PlocalPlatformPath=<IDE> [-PverifierIde=<版本>]`。在本机需经 `JAVA_TOOL_OPTIONS` 传代理参数（见 262.0.16 记录），5 个 IDE 包下载并解压后约占 21 GB。

## 准备与提交

先将源码、版本、脚本及双语文档作为版本提交；保留旧的 `updatePlugins.xml`。初次建立通道时，版本提交中不应含新 XML。`prepare` 要求 main、工作树完全干净，本地 origin/main 必须与实时远端 main 一致，且是 HEAD 的祖先（允许相等或本地领先，拒绝落后和分叉）；所有本地及远端 tag 均必须低于新版本，且新 tag 不存在。它只读远端，不 fetch、不推送。

```bash
# 在本仓根执行，任务目录由协调者事先创建，不能使用系统 /tmp。
export TMPDIR="/absolute/path/to/task-directory"
export TMP="$TMPDIR"
export TEMP="$TMPDIR"
export JAVA_HOME="$HOME/Applications/IntelliJ IDEA.app/Contents/jbr/Contents/Home"
python3 -B scripts/test_release.py
python3 -B scripts/release.py prepare --receipt "$TMPDIR/prepare.json"
```

`prepare` 先确认兼容检查（见上节），再顺序运行 `check_i18n_keys.py`、`check_rust_roadmap.py`、`./gradlew compileJava`、`./gradlew buildPlugin`。构建失败即停止；不改构建配置绕过缺失环境。之后核对 ZIP、再次确认本地与远端状态未变，生成根目录 XML，并在指定任务目录写入提交、远端基线、属性和 ZIP/XML 的 SHA-256 回执。回执文件不得覆盖；失败后保留现场，用新名称重新准备。

准备成功后，只把 `updatePlugins.xml` 作为版本提交的一个直属普通提交（无合并提交）：

```bash
git add -- updatePlugins.xml
git commit -m "发布在线更新索引"
```

不要在资产发布前用普通 `git push` 推送这个 XML 提交。保留 prepare 回执与原始 ZIP；后续任何源码修改或重建产物变化都必须重新准备。回执是本地校验记录，不是签名或授权凭证。

## 发布顺序

获得用户明确授权后，协调者在同一干净 main 及原 ZIP 上执行：

```bash
python3 -B scripts/release.py publish --receipt "$TMPDIR/prepare.json"
```

1. 检查回执、版本提交、唯一直属 XML 提交及文件范围、ZIP/XML 哈希；实时远端 main 必须仍为 prepare 基线，新 tag 必须仍不存在；本地 origin/main 必须与实时远端一致，且是版本提交的祖先，保证版本提交和 XML 提交均可快进推送。要求 origin 的读取与推送地址都唯一且为 `git@github.com:jieyuexing/intellij-cvs-plugin.git`。
2. 用精确 SHA 原子推送版本提交至 main 和同版本 tag；不推送 XML，不创建本地 tag，不 force push。
3. `gh release create <version> <zip> --repo jieyuexing/intellij-cvs-plugin --verify-tag` 创建 Release 并上传资产。
4. 对公开 ZIP URL 发起 HEAD，再 GET 核对完整 SHA-256。
5. 再检查本地及远端 main，推送 XML 提交。
6. 取回固定 raw URL，逐字节核对生成的 XML；不自动重试缓存延迟。若暂未一致或读取失败，明确报告此前远端操作全部成功，退出码为 0，但 raw 验证待人工完成，并输出只读复查命令。

因此 IDEA 能读到新版 XML 前，资产已可公开下载且字节一致。期间可能暂时只见旧版本，不能先暴露悬空下载地址。外部维护者仍须避免并发发版及删除/替换已发布资产。

## 失败与人工恢复

除最后 raw XML 人工复查提示外，任何失败立即非零退出，并显示已完成步骤及失败/状态不确定步骤；不自动重试，不回滚远端。命令异常或中断可能发生在服务器已成功、客户端未收到回执之后，不能只按退出码判断远端状态。保留终端输出和 prepare 回执。不要直接重复执行 `publish`：已存在的 tag 或变化的 main 会被拒绝。

1. **校验或首次推送失败：** 只读查看 `git ls-remote origin refs/heads/main refs/tags/<version>`，确认 main/tag 的实际 SHA。尚无远端副作用时修复本地原因、重新准备；若已有 tag，按下一项人工处理。
2. **tag 已有、Release 失败：** 用 `gh release view <version> --repo jieyuexing/intellij-cvs-plugin` 核对是否已创建、资产是否完整。只有确认不存在后才人工创建；缺失资产可在确认同 tag/提交后上传，禁止覆盖同名不同字节资产。发现冲突时停止，不删 tag、不覆盖资产。
3. **资产存在、HEAD/GET 或 XML 推送失败：** 先核对 tag 指向回执版本提交，下载 ZIP 校验 SHA-256；检查远端 main。若仍为版本提交，且本地 HEAD 仍为已验证 XML 提交，明确授权后仅推送该 XML 提交的精确 SHA：`git push origin <xml-commit>:refs/heads/main`。远端已变则人工协调，不 rebase、不 force push。
4. **XML 已推送、raw 检查失败：** 只读核对 main 与固定 raw URL，允许协调者等待 CDN 缓存刷新后手动再验。此时脚本返回 0 并明确提示远端操作已成功、raw 待复查，不表示 raw 验收通过。使用脚本输出的 `curl … | python3 …` 命令与本地 XML 比较，复查退出码 0 才表示一致。不要为缓存延迟重建 Release、重传资产或回滚。

离线测试只证明校验和顺序控制；真实 GitHub 发布、CDN、IDEA 2023.2/2026.2 的更新发现与安装须分别验收。

参考：[JetBrains 自定义插件仓库格式](https://plugins.jetbrains.com/docs/intellij/custom-plugin-repository.html)、[IntelliJ 版本比较实现](https://github.com/JetBrains/intellij-community/blob/master/platform/util-rt/src/com/intellij/util/text/VersionComparatorUtil.java)。

## 262.0.2：签名与 Marketplace

显示名为 **OpenCVS**，与 OpenBSD 的 OpenCVS 项目及 JetBrains 均无隶属关系。名称与 OpenBSD 项目相同，Marketplace 准则 1.2a/1.2c 审核可能要求改名；声明不能保证通过审核。插件 id 与 vendor 保持不变。

### 初始化和保管

获得初始化授权后，在本仓根、已设置 0700 `TMPDIR` 的环境运行 `python3 -B scripts/setup_signing.py`。脚本拒绝既有私钥、证书或三个历史签名条目；不覆盖、不自动轮换。生成 RSA 4096、AES-256-CBC 加密的 PKCS#8 私钥，自签 SHA-256 证书有效期 3650 天。

- 私钥：`~/Library/Application Support/intellij-cvs-plugin/signing/private-key.pem`，目录 0700、文件 0600，由本人拥有，路径不得含 symlink。
- 口令：登录钥匙串 `intellij-cvs-plugin-signing-password`，随机生成，写后回读验证；不存仓库，不进入 argv 或日志。
- 公共证书：[signing-cert.pem](signing-cert.pem)，可公开提交。证书不是秘密。

私钥文件与口令应分开加密备份，并离线验证恢复能力。不要把口令放在私钥旁边；仅备份私钥无法在丢失口令后恢复。轮换需维护者明确授权：先保留旧密钥和证书供历史版本验证，再将旧材料移至受保护备份、移除原条目，重新初始化并提交新证书；联系 Marketplace 支持确认更新签名身份的要求。密钥或口令丢失无法恢复时只能生成新身份并协调信任更新；泄露时立即停止发布并联系 Marketplace 支持。脚本中途失败清理本次文件；钥匙串拒绝/超时后不再访问，明确报告可能残留条目，交维护者处理。删除文件不宣称 APFS/SSD 物理擦除。

Gradle `signing` 使用 `privateKeyFile`、`certificateChainFile` 和环境变量 `OPENCVS_SIGNING_PASSWORD`。2.18.1 默认任务会把口令传入 Java argv，因此本仓替换 `signPlugin` 执行动作，由 `scripts/SigningBridge.java` 在子 JVM 中读取环境变量，再在内存中调用官方 ZIP Signer。不要启用 Gradle debug、build scan 或 configuration cache 记录秘密；release 入口禁用持久 daemon/configuration cache，并抑制或脱敏秘密输出。

`prepare` 先检查私钥权限、证书和钥匙串口令，然后运行既有检查/构建、`signPlugin`、`verifyPluginSignature`。任何缺失或验签失败都停止，不生成 XML/回执。最终签名 ZIP 复制为原渠道约定的 `build/distributions/intellij-cvs-plugin-<version>.zip`；`-signed.zip` 是同字节中间产物，发布入口锁定前者。schema 2 回执记录最终签名 ZIP 哈希；旧 schema 1 回执不能发布。GitHub `publish` 也重新验签。

### 首次网页上传（用户本人执行）

1. 登录 JetBrains Marketplace 账号，确认维护者资料、可用的 vendor URL 和邮箱 `jieyuexing@outlook.com`，阅读并接受 Developer Agreement。
2. 按实际情况填写 trader/non-trader 身份和要求的联系方式。
3. 新建插件页面，上传 prepare 回执锁定的 **262.0.2 签名 ZIP**，核对 id `io.github.jieyuexing.cvs`、名称 OpenCVS、版本、232–262.* 安装范围及图标。
4. 填写源码 `https://github.com/jieyuexing/intellij-cvs-plugin`、Apache-2.0 许可证/EULA（仓库 LICENSE），保留上游版权和非官方/无隶属关系声明。
5. 检查英文描述、change-notes 和联系资料。每次上传均有 Verifier 与人工审核；内部 API、兼容性问题、名称冲突可能阻断，不保证审核时长或通过。
6. 保存页面 URL 与审核结果；首次网页上传完成后才使用后续自动更新入口。本轮不执行上传或安装。

### Marketplace 现场记录

- 插件页：<https://plugins.jetbrains.com/plugin/34911-opencvs>（数字 id `34911`，xmlId `io.github.jieyuexing.cvs`）。审核状态可只读查询 `https://plugins.jetbrains.com/api/plugins/34911` 与 `/api/plugins/34911/updates`（未批准的版本不在公开列表中）。
- 2026-10-09：用户首次网页上传 `262.0.3`（update id `1190253`，`approve=false`）。同日审核回信（工单 #9241280）：Plugin Verifier 报告 Internal API 使用，要求移除后重新上传；未对名称提出异议。本地 `verifyPlugin` 对 IU-262 报告 32 处（`CharsetToolkit`、`ActionsBundle`/`IdeBundle`、`SLRUCache`、`FileChooserFactoryImpl`、`ChangesUtil`、`AbstractVcs.filterUniqueRoots`/`getCustomConvertor` 覆写），IU-232 为 0。
- 上传时插件的 Source code URL 字段为空，需在页面设置中补为 `https://github.com/jieyuexing/intellij-cvs-plugin`（准则 3.3）。
- 2026-10-09：用户上传 `262.0.4`（update `1190288`，工单 #9241812）；3 分钟后自动退回，理由仍是 Internal API（剩余 `AbstractVcs` 两处覆写）。已起草回复，请求公开接口指导或例外。
- 262.0.4（update `1190288`）的 Marketplace 验证结果（Verifier 1.410）：IU-232/233/241/242/243/251/252 共 7 个版本均为 WARNINGS（internal API 0，不阻断）；IU-253.33813.55 与 IU-261.27258.48 为 PROBLEMS，各 3 处；IU-262.10968.63 为 PROBLEMS，2 处。剩余全部是 `CvsVcs2` 对 `AbstractVcs` 的覆写：`getCustomConvertor()`、`filterUniqueRoots(List, Function)`；253/261 另加 `isVersionedDirectory(VirtualFile)`，在 262 中已不再标为 Internal。IDE 实机运行（IDE_PERFORMANCE，IU-262.10968.63）为 OK。
- 2026-10-09：`262.0.5` 先发布到 GitHub 渠道，用户在本机 IDEA 打开两个本地大型 CVS 工作副本快速试用（VCS 映射展开、Changes 列表、diff）反馈正常后，由协调者用 `release.py marketplace` 上传（update `1190327`）。本地 Plugin Verifier 在 IU-232/243/253/261/262 上 internal API 与兼容性问题均为 0；Marketplace 的检查结果见下方查询方法。
- 2026-10-10：`262.0.6`（读超时后不再永久卡住、默认超时 300 秒）由协调者依次运行 `release.py prepare`、`publish`、`marketplace`：GitHub Release 与 raw XML 均校验一致；Marketplace 上传为 update `1191080`，提交时 `approve=false`，等待审核。未先在本机 IDEA 试用。
- 2026-10-11：`262.0.6` 已审核通过并上架。`262.0.7`（内容哈希缓存、普通更新按上传量分批）发版前先把本地构建装入本机 IDEA 2026.2 冒烟：一个本地大型文档目录整体更新分 16 批跑完，时间戳漂移文件 2068→25（余下为内容确有不同的文件）；随后由协调者依次运行 `release.py prepare`、`publish`、`marketplace`：GitHub Release 与 raw XML 均校验一致；Marketplace 上传为 update `1191344`，提交时 `approve=false`，等待审核。`test_release.py` 要求任务目录权限为 0700，否则签名用例报错。
- 2026-10-12：`262.0.8`（`CvsRootChecker.isRoot` 不再把受管子目录当根；扫描时收敛父目录已归 CVS 的冗余子目录映射并记入映射历史）修复 262.0.5 起两个本地工作副本分别累积的 800 条、127 条子目录映射。按用户指示未先在本机 IDEA 冒烟，由协调者依次运行 `release.py prepare`、`publish`、`marketplace`：GitHub Release 与 raw XML 均校验一致；Marketplace 上传为 update `1191906`，提交时 `approve=false`，等待审核。污染项目的实机收敛验收待装入本机 IDEA 后完成。
- 2026-11-24：`262.0.9`（`FileReadOnlyHandler` 改回 `NioFiles.setReadOnly`，修复 2026.2 上删除或覆盖本地只读文件时更新中断，issue #1）。发版前 Windows CI（`.github/workflows/windows-tests.yml`）上 `readonly_handler_test` 通过；未在本机 IDEA 冒烟。`prepare` 首次因 `git ls-remote` 连接被断失败，换回执名重跑通过；`publish` 推送版本提交与 tag 后，`gh release create` 上传 zip 遇 HTTP 408，gh 已删掉草稿。按「失败与人工恢复」第 2、3 步：确认 Release 不存在后人工创建并上传，下载核对 SHA-256 与回执一致，再按精确 SHA 推送 XML 提交；raw XML 约 7 分钟后（CDN `max-age=300`）逐字节一致。用户授权后上传 Marketplace（update `1227693`，提交时 `approve=false`，等待审核）：`marketplace` 要求 HEAD 正是 XML 提交，而发版记录提交已推送在其后，故临时 `git reset --keep <XML 提交>` 上传后再 `git merge --ff-only origin/main` 回到远端头；入口需 `JAVA_HOME` 指向 JBR 25，JDK 8 下 `verifyPluginSignature` 报 Gradle 需 JVM 17。
- 2026-12-03：`262.0.10`（更新进度处理器不再把重复扫描到的文件算两次，交给 IDE 的进度限制在 [0, 1]，修复 2026.2 上更新时抛 `IllegalArgumentException`，issue #2）。发版前 `progress_overshoot_test` 在本机与 Windows CI 通过，CI 整体仍因 `change_scope_test`、`root_discovery_lifecycle_test`、`root_mappings_test` 三条既有失败为红；未在本机 IDEA 冒烟。`prepare`、`publish` 各一次通过，GitHub Release 的 zip SHA-256 与 raw XML 均核对一致。用户授权后同日用 `release.py marketplace` 上传 Marketplace（`publishPlugin` 成功，等待审核；公开接口不列未批准版本，update id 未取）：仍需临时 `git reset --keep <XML 提交>`，传完 `git merge --ff-only origin/main`。
- 2026-12-03：`262.0.11`（安装范围扩到 263.*，2026.3 上对 `com.intellij.platform.vcs` 为可选依赖；修复 `getMergeProvider()` 空值判断写反导致冲突文件无法打开合并对话框；描述与更新说明只用英文）。按 2026.2.1 基线编译（含 `instrumentCode`，23 个 `.form` 类已织入，Java 17 字节码）。发版前：Plugin Verifier 1.411 对 2026.2.1 与本机 2026.3.1 RC 均为 0 兼容性问题；2026.2.1 隔离沙箱里插件加载、可选依赖按规则排除、配置与合并对话框能打开；PR #3 的 Linux（2026.2.1、2026.3）与 Windows CI 全绿。`prepare` 前两次因经本机代理的 SSH `ls-remote` 间歇断开失败，第三次通过；`publish` 推送版本提交与 tag、建 Release 后，在核对公开资产时 TLS 断开退出；按「失败与人工恢复」第 3 步只读核对 main/tag 指向版本提交、下载 zip 的 SHA-256 与回执一致后，按精确 SHA 推送 XML 提交，raw XML 第二次读取逐字节一致。随后 `release.py marketplace` 上传成功（`publishPlugin` 成功；2026-12-07 查公开接口 `/api/plugins/34911/updates` 确认 `262.0.10` 与 `262.0.11` 均已 `approve=true` 上架）。
- 2026-12-07：`262.0.12`（合入 `1d7b720`、`6a3f2c8`、`a18caf8`、`f08baa4` 四项大仓同步与空目录修剪减负改动，未改 IntelliJ Platform API 调用；版本提交 `ebdaf32`，XML 提交 `33bac7b`）。发版前本机 JBR 25 通过 `check_i18n_keys.py`、`check_rust_roadmap.py`、`test_release.py`、`sync_quick_wins_test.py`（10/10）、`upload_batch_command_test.py`、`upload_batch_planner_test.py`、`plugin_dependencies_test.py`、`progress_overshoot_test.py` 与 `buildPlugin`（按 2026.2.1 基线）；未在真实大 CVS 仓实测前后耗时，也未重跑本地 Plugin Verifier（交 GitHub CI 与 Marketplace Verifier 核验）。`prepare` 一次通过（签名 ZIP SHA-256 `31fba046ef599b857ed4a077f070f13bec6a69010f514b7323b81523b1c0901d`）；`publish` 原子推送版本提交与 tag 后在 `gh release create` 遇 `api.github.com/graphql: EOF` 停止，按「失败与人工恢复」第 2–3 步只读确认 `release not found` 后人工建 Release 并上传原签名 ZIP、下载校验 SHA-256 一致、按精确 SHA 推送 XML 提交，raw XML 首次读取即逐字节一致。随后在 XML 提交上执行 `release.py marketplace --first-upload-completed` 上传成功（`publishPlugin` 成功，等待审核），并修正 GitHub 仓简介为 `2023.2–2026.3`。
- 2026-12-20：`262.0.13`（收入 issue #4 外部 fork 的两块改动并署贡献者为共同作者：各 Action 声明 `ActionUpdateThread`；`LogInformation` 标签按 revision 建索引、`CvsFileRevisionImpl` 缓存分支与版本号；版本提交 `2b84451`，XML 提交 `0be81fd`）。发版前：`b48320f` 的 Linux 与 Windows CI 全绿；本机 JBR 25 通过 `check_i18n_keys.py`、23 个 `*_test.py`（两个等价性测试传本机 2026.3.2 为对照）与 `test_release.py`；本机 IDEA 2026.3.2 隔离沙箱用 `idea ideScript` 自动冒烟，与 262.0.12 对照：右键与 VCS 菜单的 CVS 项 0 个在 EDT 计算、“requested on EDT” 报错 80 → 0、变灰菜单项 16 个恢复、Work Offline 重新显示，`Hello.txt` 8 个修订的标签与分支两版逐字一致。未重跑本地 Plugin Verifier，未测远程 pserver/ssh。`prepare`、`publish` 各一次通过（签名 ZIP SHA-256 `4905321a9e36fdb3c95a2e389c6f533058c25667c9fb7603304f20ba8a52ce60`），raw XML 校验一致；随后在 XML 提交上执行 `release.py marketplace --first-upload-completed` 上传成功（`publishPlugin` 成功）；同日约 2 小时后公开接口显示 `262.0.13` 已 `approve=true`（update `1239563`），`262.0.12` 也已 `approve=true`（update `1233299`）。
- 2026-12-21：`262.0.14`（收入 issue #5 外部 fork 提交 `347d796` 的两处核心改动并署贡献者为共同作者：仓库历史查询改静默执行、CVS 控制台输出合并写入；未收对方的浏览器筛选框/历史新标签页与构建脚本改动；修复提交 `65bdad9`，版本提交 `83cb393`，XML 提交 `ecf014b`）。发版前：`65bdad9` 的 Linux 与 Windows CI 全绿；本机 JBR 25 通过 `check_i18n_keys.py`、24 个 `*_test.py`（2026.2.1 与 2026.3.2 两套平台库）、`test_release.py` 与两版 `buildPlugin`；新增 `history_console_test.py` 在修复前失败（1000 条消息排 1000 个 EDT 任务）、修复后通过。未在实际 IDE 用大仓复现并验证 21 秒卡顿，未重跑本地 Plugin Verifier，未测远程 pserver/ssh。`prepare`、`publish` 各一次通过（签名 ZIP SHA-256 `963c230fdaebe629bb8c2707a95baa302091d3ef9891e84bcdcad0ca089c2efd`），raw XML 校验一致。用户授权后同日在 XML 提交上执行 `release.py marketplace --first-upload-completed` 上传成功（`publishPlugin` 成功，等待审核；发版记录提交在其后，仍需临时 `git reset --keep <XML 提交>`，传完 `git merge --ff-only origin/main`）。
- 2026-12-21：`262.0.15`（收入 262.0.14 之后的修复与减负：中文界面下删除失败仍保留原修订 `0f6dbd3`、截断的 Entries 行按格式错误处理 `81fe6e5`、预览更新不再覆盖合并备份 `ea7e85a`、GNU CVS 同名新增冲突与带引号路径 `15c17e9`，以及上传、根扫描、历史分组、粘性标签的读取减负；版本提交 `be28d60`，XML 提交 `66a75e2`）。发版前：`1c026ae` 的 Linux 与 Windows CI 全绿，本机全套 33 个 `*_test.py` 通过，`test_release.py` 20 项通过。未在本机 IDEA 冒烟，未重跑本地 Plugin Verifier，未测远程 pserver/ssh。`prepare`、`publish` 各一次通过（签名 ZIP SHA-256 `674c0921dea5fb54796ea69504a3402b7da5756a7f75564a697be1c3e6f4bf8a`），raw XML 校验一致。用户授权后同日在 XML 提交上执行 `release.py marketplace --first-upload-completed` 上传成功（`publishPlugin` 成功，等待审核；仍需临时 `git reset --keep <XML 提交>`，传完 `git merge --ff-only origin/main`）。
- 2026-12-21：`262.0.16`（旧测试迁移中查出的四处解析修复：本地仓库下 GNU CVS 以 `cvs update:` 开头的二进制合并与远端删除冲突消息 `dfd9924`、日志末行为等号的提交说明不再被删 `fd8a39c`、watchers 操作列不再混入文件名与用户名 `a0d0ea7`、CVS 流单字节读取按无符号值返回 `972b5ee`；版本提交 `ff8e0c9`，XML 提交 `226e417`）。发版前：`5ce9fcf` 的 Linux 与 Windows CI 全绿，本机全套 42 个 `*_test.py` 通过，四处修复各有回退即失败的测试，`test_release.py` 20 项通过。上传后本地 `verifyPlugin`（Verifier 1.411）对 IU-232.10335.12、243.26574.91、253.33813.55、261.27258.48 与本机 263.9005.22（2026.3.2）均为 0 兼容性问题、0 处内部 API，只有 1 条打包历史包名警告及 deprecated / scheduled-for-removal 用法（`-PverifyLocalIde` 指本机 IDE；Gradle 与 Verifier 进程不读 shell 代理变量，本机经 `JAVA_TOOL_OPTIONS` 传 `-Dhttps.proxyHost` 才下得到 IDE 包与依赖）。未在本机 IDEA 冒烟，未测远程 pserver/ssh。`prepare`、`publish` 各一次通过（签名 ZIP SHA-256 `a768858f0d42de86ac5e358b114fce1db29a40a23edef05f747c9f37fab72adb`），raw XML 校验一致。用户 12-21 定 Marketplace 上传不再另问，随即在 XML 提交上执行 `release.py marketplace --first-upload-completed` 上传成功（`publishPlugin` 成功，等待审核）。
- 2026-12-28：`262.0.17`（issue #6、#8、#9、#10：打开历史版本不再卡死 `e3f29e4`、CRLF 工作文件不再误报仅换行不同 `d426424`、自动合并好的文件改用只读三栏对比 `ba3e117`、最新修订改用 `cvs status` `48b3df3`；版本提交 `7b6534e`，XML 提交 `2a8856d`）。发版前：`48b3df3` 的 Linux 与 Windows CI 全绿，本机全套 47 个 `*_test.py` 通过，`test_release.py` 25 项通过；兼容检查 [run 52229956177](https://github.com/jieyuexing/intellij-cvs-plugin/actions/runs/52229956177) 5 个 IU 版本全部通过。未在本机 IDEA 界面操作，未测远程 pserver/ssh。`prepare`、`publish` 各一次通过（签名 ZIP SHA-256 `a33d63841322f58ba1fe1cfd1c6a8ae451d9c33abac98c4415918a52f91e8df1`），GitHub Release 与 raw XML 均核对一致；同日用 `release.py marketplace` 上传成功（2026-12-29 查公开接口已 `approve=true` 上架）。#7、#11 未改，原因与复现步骤见各 issue 回复。
- 2026-12-29：`262.0.18`（issue #7：已有文件在分支上的首次修改显示为修改、更新前不再从 Incoming 消失 `bb87972`；首次提交就是删除时显示为删除、更新后清除 `254e23a`；版本提交 `550bb65`，XML 提交 `1bd5369`）。发版前：`254e23a` 的 Linux 与 Windows CI 全绿，本机全套 48 个 `*_test.py` 通过，`test_release.py` 25 项通过；兼容检查 [run 52455380271](https://github.com/jieyuexing/intellij-cvs-plugin/actions/runs/52455380271) 5 个 IU 版本全部通过；用 CVS 1.11.23、1.12.13 和平台 232/263 的 `ChangesCacheFile` 对照了新旧代码。独立验收最后一轮仍指出一种少见漏提示（手动移走文件后，又把目录临时换成没有检出它的副本并刷新），用户选择接受，已写入 `254e23a` 的已知限制。未在本机 IDEA 界面操作，未测远程 pserver/ssh。`prepare`、`publish` 各一次通过（签名 ZIP SHA-256 `4cfadd83a3ccc6becb16f7f08b51ad851337704cc75a61356304511732116a8f`），GitHub Release 与 raw XML 均核对一致；同日用 `release.py marketplace` 上传成功（2026-12-29 查公开接口已 `approve=true` 上架，update `1243435`）。#11 未改，保持打开。
- 2026-12-29：`262.0.19`（#11 部分修复 `9366189`，版本提交 `a1ffb23`，XML 提交 `bfd2c59`）。Incoming 保留被其他分支同路径增删遮住的待更新修改和删除。其他分支的删除提示可能残留更多，#11 保持打开。刷新识别依赖平台的 `ChangesCacheFile.refreshIncomingChanges` 调用路径，若变化会退回原判断。发版前 [Linux 构建与测试](https://github.com/jieyuexing/intellij-cvs-plugin/actions/runs/52470109215)、[Windows 测试](https://github.com/jieyuexing/intellij-cvs-plugin/actions/runs/52470109339)及[五版本兼容检查](https://github.com/jieyuexing/intellij-cvs-plugin/actions/runs/52471417566)均通过。本机 49 个测试脚本及 25 项发布脚本测试通过。CVS 1.11.23、1.12.13 录制数据在平台 232、262、263 的缓存类上回放，未发现新增漏报，普通删除的补丁及反向补丁与基线一致。未操作真实 IDE 界面，未测远程 CVS。`prepare`、`publish` 各一次成功，签名 ZIP SHA-256 `3a18b7c51e0d14e59cd5085ae4a4e4a6057a898be550c0310d6ee0f26b11d614`，GitHub 公开下载和 raw XML 校验一致。Marketplace 上传成功，等待审核。
- 查询方法（需要钥匙串中的 `jetbrains-marketplace-token`，令牌经管道传给 curl，不进入 argv）：`GET https://plugins.jetbrains.com/api/verifications/update/<updateId>?verificationType=INTELLIJ_COMPATIBILITY&verificationType=IDE_PERFORMANCE`，请求头 `Authorization: Bearer <token>`，返回每个 IDE 的 `resultType` 和 `verificationVerdict`。完整报告 `fullVerificationResultUrl` 会 301 跳转到 `https://downloads.marketplace.jetbrains.com/files/<pluginId>/<updateId>/verification/<ideVersion>/<verifier>/verifier.json`，该地址无需认证即可下载，internal API 明细在其中。
- 262.0.3 的 Marketplace Compatibility verification（Verifier 1.410，仅 IntelliJ IDEA）：2026.2.3 的 IDE 实机运行为 Success；静态检查的 internal API 数量为 2026.2.3 32、2026.1.5 24、2025.3.6.1 24、2025.2.6.3/2025.1.7.2/2024.3.7.1 20、2024.2.6 6、2024.1.7/2023.3.8 4、2023.2.8 0（仅 Warnings）。每个版本都只有 1 条 compatibility warning（历史包名），没有 compatibility problem。状态为 Problems 仅由 internal API 引起，scheduled-for-removal 与 deprecated 只算 Warnings。
- 2026-10-09 提交 `5a7ad5e`：`ActionsBundle`/`IdeBundle` 改为插件自有中英文 key，`check_i18n_keys.py` 防回退；IU-262 内部 API 32 → 23，IU-232 仍为 0。剩余 23 处（`CharsetToolkit` 14、`SLRUCache` 4、`FileChooserFactoryImpl` 2、`AbstractVcs` 覆写 2、`ChangesUtil` 1）清零后发 `262.0.4`，再上传 Marketplace。

### 2026.3 支持的未完成事项

- 正式版 2026.3（263.7307.*）上没有实机装过；Plugin Verifier 已用本机 2026.3.2（263.9005.22）跑过，0 兼容性问题（262.0.16）。此前 2026.3 侧的沙箱验证用本机 2026.3.1 RC（263.8311.100）。CI 只按正式版 2026.3 编译并跑离线测试。
- Windows 实机装包冒烟未做，等维护者的 Windows 机器装上 IDEA 后按需做。

Marketplace 截图：维护者已在插件页上传 6 张（项目树与本地变更、文件历史、注解、与仓库版本比较、配置 CVS 根、CVS 菜单），均取自自建示例仓库，不含真实项目信息。

### 后续 Marketplace 更新（GitHub 发布后直接上传）

由用户自己写入 token，避免把 token 放在 shell 命令行或历史中；以下命令形态的 `-w` 省略值，由 macOS 提示输入（先确认默认钥匙串为登录钥匙串）：

```bash
security add-generic-password -a intellij-cvs-plugin -s jetbrains-marketplace-token -w
python3 -B scripts/release.py marketplace --first-upload-completed --receipt "$TMPDIR/prepare.json"
```

首次写入令牌可在 Keychain Access 中完成，勿使用含实际 token 的 `-w <token>` 命令。入口检查干净 main、版本/XML 提交关系、回执/ZIP/XML 哈希与签名，再从登录钥匙串读取 `jetbrains-marketplace-token`，只注入 `publishPlugin` 子进程。Gradle 上传任务不重新构建或签名，并再次核对 ZIP SHA-256；令牌缺失明确失败。上传失败不自动重试，先在网页核对服务端状态。`--first-upload-completed` 是操作者对既有网页上传的明确声明，不会替你上传第一版。

两个渠道使用同一个 id、相同版本及同一份签名 ZIP。建议先按 GitHub 资产→更新 XML 的合同发布，再提交同版本 Marketplace 审核；审核期间两个渠道可暂时不同步，不为绕过审核反复修改同版本资产。自签证书在自定义仓库不自动成为 IDE 信任根，用户可能仍需核对并信任公开证书；签名验证成功不证明安装/运行时验收。

### 本地验证入口

```bash
python3 -B scripts/test_release.py
./gradlew --no-daemon --console=plain verifyPlugin
# 用本机已装 IDE 替代下载上界 2026.3 时显式传入：
./gradlew --no-daemon --console=plain verifyPlugin -PverifyLocalIde="$HOME/Applications/IntelliJ IDEA.app"
```

Verifier 默认核对 `IU-2026.3`（传 `-PverifyLocalIde=<IDE 目录>` 时改用指定本地 IDE）、`IU-2023.2.8` 与中间版本 `IU-2024.3.6`、`IU-2025.3.6.1`（可传 `-Pverifier253Path`）、`IU-2026.1.5`（可传 `-Pverifier261Path`）；
加 `-PverifyCrossProduct=true` 同时调查 WebStorm 2026.2。也可直接用离线 `verifier-cli` 单独核对已缓存目录，避免触发未缓存目标下载。目标已缓存时可加 `--offline`，
避免远端元数据 TLS 故障；仍须区分依赖无法解析和完成扫描。不删除目标绕过错误。报告须区分 compatibility problems、internal API、deprecated/experimental 与环境错误。详细结果由本轮执行记录持有。

来源：[签名文档](https://plugins.jetbrains.com/docs/intellij/plugin-signing.html)、[发布文档](https://plugins.jetbrains.com/docs/intellij/publishing-plugin.html)、[审核准则](https://plugins.jetbrains.com/docs/marketplace/approval-guidelines.html)。


### 2026-10-09：扩大兼容性调查

原描述符在 IU-232.10335.12、IU-243.26574.91、IU-262.10968.63、
WS-262.8665.259 上的 compatibility problems 均为 0；Internal API 分别为
0、20、23、23，每个目标另有 1 条历史包名 warning。首次在线执行因远端元数据
TLS 握手失败；缓存目标后 `verifyPlugin --offline -PverifyCrossProduct=true`
完成扫描，exit 1 的原因是 Internal API。

这没有复现 Marketplace 页面所称的兼容性问题，也没有证明所有声明产品均兼容。
因此暂不增加无行为需要的 IDEA/Java 依赖，不缩窄安装产品；待取得页面的具体
IDE build 与问题条目再精确复现。原始报告由本轮任务 RECORD 持有。
