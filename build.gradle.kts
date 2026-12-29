import java.security.MessageDigest
import org.jetbrains.intellij.platform.gradle.tasks.VerifyPluginTask

// Maintainer: jieyuexing
// Fork of: https://github.com/JetBrains/intellij-obsolete-plugins/tree/master/cvs
//
// Install range: IU-232 … IU-263.* (maintainer IDEs).
// Compile against platformType/platformVersion (default IU 2026.2.1; override via
// -PplatformVersion=2026.3 or -PlocalPlatformPath=<IDE dir>) with Java 17 bytecode
// so IU-232 can load the class files (Java 25 bytecode would be rejected).

plugins {
    id("java")
    id("org.jetbrains.intellij.platform") version "2.18.1"
}

group = providers.gradleProperty("pluginGroup").get()
version = providers.gradleProperty("pluginVersion").get()

repositories {
    mavenCentral()
    intellijPlatform {
        defaultRepositories()
    }
}

sourceSets {
    main {
        java.setSrcDirs(
            listOf(
                "cvs-core/src",
                "cvs-plugin/src",
                "javacvs-src",
                "smartcvs-src",
            )
        )
        resources.setSrcDirs(
            listOf(
                "cvs-core/resources",
                "cvs-plugin/resources",
                "javacvs-src",
                "smartcvs-src",
            )
        )
    }
    test {
        java.setSrcDirs(listOf("testSource"))
    }
}

dependencies {
    implementation(files("lib/trilead-ssh2-build213.jar"))

    intellijPlatform {
        val localPlatformPath = providers.gradleProperty("localPlatformPath").orNull
        val activePlatformVersion = if (localPlatformPath != null) {
            val localIdeDir = file(localPlatformPath)
            val info = localIdeDir.resolve("Contents/Resources/product-info.json").let {
                if (it.isFile) it else localIdeDir.resolve("product-info.json")
            }
            require(info.isFile) { "localPlatformPath 缺少 product-info.json: $localIdeDir" }
            val match = Regex(""""version"\s*:\s*"([^"]+)"""").find(info.readText())
                ?: error("无法从 ${info.absolutePath} 读取版本")
            local(localIdeDir)
            match.groupValues[1]
        } else {
            val type = providers.gradleProperty("platformType").orElse("IU")
            val ver = providers.gradleProperty("platformVersion").orElse("2026.2.1")
            create(type, ver)
            ver.get()
        }

        pluginVerifier()
        zipSigner()

        // 2026.3 moved VCS platform classes into the bundled com.intellij.platform.vcs plugin.
        if (activePlatformVersion.startsWith("2026.3")) {
            bundledPlugin("com.intellij.platform.vcs")
            bundledModule("intellij.platform.vcs.core")
            bundledModule("intellij.platform.vcs.shared")
        } else {
            bundledModule("intellij.platform.vcs.impl")
        }
        bundledModule("intellij.platform.vcs.impl.lang")
        bundledLibrary("lib/intellij.libraries.microba.jar")
    }
}

java {
    // JDK 25 required to *read* 2026.2 platform class files (major 69).
    // Still emit release=17 so IDEA 2023.2 (232) can *load* our plugin classes.
    toolchain {
        languageVersion.set(JavaLanguageVersion.of(25))
    }
}

intellijPlatform {
    buildSearchableOptions = false

    // 两代维护目标加中间版本；跨产品调查通过显式开关运行。
    pluginVerification {
        // Marketplace 曾因内部 API 退回，故与兼容性问题同样判失败。
        failureLevel = listOf(
            VerifyPluginTask.FailureLevel.COMPATIBILITY_PROBLEMS,
            VerifyPluginTask.FailureLevel.INTERNAL_API_USAGES,
            VerifyPluginTask.FailureLevel.INVALID_PLUGIN,
        )
        ides {
            val verifierIde = providers.gradleProperty("verifierIde").orNull
            if (verifierIde != null) {
                // CI 发版前检查：每个并行任务只查一个版本，如 -PverifierIde=2023.2.8。
                create("IU", verifierIde)
            } else {
                val verifyLocalIde = providers.gradleProperty("verifyLocalIde").orNull
                if (verifyLocalIde != null) local(file(verifyLocalIde)) else create("IU", "2026.3")
                create("IU", "2023.2.8")
                create("IU", "2024.3.6")
                // 可传已校验发行包路径离线验证；默认仍下载同一精确版本。
                val ide253 = providers.gradleProperty("verifier253Path").orNull
                if (ide253 != null) local(file(ide253)) else create("IU", "2025.3.6.1")
                val ide261 = providers.gradleProperty("verifier261Path").orNull
                if (ide261 != null) local(file(ide261)) else create("IU", "2026.1.5")
                if (providers.gradleProperty("verifyCrossProduct").orNull == "true") {
                    create("WS", "2026.2")
                }
            }
        }
    }

    pluginConfiguration {
        id = "io.github.jieyuexing.cvs"
        name = "OpenCVS"
        version = providers.gradleProperty("pluginVersion")
        changeNotes = """
            <p><b>262.0.19</b> — Incoming changes across branches (reported by @LinAcme):</p>
            <ul>
              <li>Incoming keeps pending edits visible when another branch deletes the same file. It also keeps pending deletions visible when another branch adds a file at the same path (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/11">#11</a>).</li>
              <li>You may see more lingering deletion entries from other branches in Incoming.</li>
              <li>Incoming can now refresh even if a CVS directory entry has no revision number.</li>
            </ul>
            <p><b>262.0.18</b> — Branch changes in Repository and Incoming (reported by @LinAcme):</p>
            <ul>
              <li>The first change to an existing file on a branch is shown as modified and compared with the branch base, instead of as a new file (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/7">#7</a>).</li>
              <li>If the first commit on the branch deletes the file, it is shown as deleted (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/7">#7</a>).</li>
              <li>Incoming keeps these commits until you update. Previously they could disappear on the first refresh, and a deletion could stay listed forever (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/7">#7</a>).</li>
              <li>After an update that switches branch, tag or date and removes files, Incoming is refreshed against the new working copy state.</li>
            </ul>
            <p><b>262.0.17</b> — Diff and merge fixes (reported by @LinAcme):</p>
            <ul>
              <li>Fix an IDE freeze when opening a historical revision: its content is now loaded without waiting for the UI thread (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/6">#6</a>).</li>
              <li>Stop reporting "Contents have differences only in line separators" for text files that use CRLF locally and LF in the repository (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/8">#8</a>).</li>
              <li>Compare with Latest Repository Version now asks <code>cvs status</code> for the latest revision, so branch working copies are compared with the branch instead of trunk. If the revision cannot be determined, a load failure is shown (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/9">#9</a>).</li>
              <li>Resolve / Merge opens files that CVS merged cleanly in a read-only three-pane diff (local before the merge, merged result, repository) instead of three identical panes. Files with conflicts still use the merge dialog (<a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/10">#10</a>).</li>
              <li>File history keeps commit messages that contain pasted CVS log output.</li>
            </ul>
            <p><b>262.0.16</b> — Message parsing fixes:</p>
            <ul>
              <li>Recognize update messages that GNU CVS prints with the <code>cvs update:</code> prefix for local repositories, so binary merges and conflicts with files removed in the repository are no longer reported as removals or ordinary changes.</li>
              <li>File history keeps commit messages whose last line is a row of <code>=</code> characters.</li>
              <li>The watchers list no longer repeats the file name and user in the Actions column.</li>
              <li>Bytes above 127 read one at a time from the CVS connection keep their value.</li>
            </ul>
            <p><b>262.0.15</b> — Update fixes and lighter scans:</p>
            <ul>
              <li>When a file cannot be deleted or replaced during update (for example, because it is locked), keep its old revision in <code>CVS/Entries</code> even when the IDE runs in Chinese, so the next update retries it.</li>
              <li>Report truncated <code>CVS/Entries</code> lines as a corrupted Entries file instead of failing with an index error or silently misreading the remaining fields.</li>
              <li>Update preview (<code>-n</code>) no longer overwrites existing merge backup files.</li>
              <li>Recognize GNU CVS messages for files added independently on both sides as conflicts, and match quoted paths in removal messages to the right file.</li>
              <li>Read less during text uploads, root discovery, history grouping and sticky tag loading.</li>
            </ul>
            <p><b>262.0.14</b> — Fix IDE freezes while loading repository history (contributed by @avegaweiss, <a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/5">#5</a>):</p>
            <ul>
              <li>Load repository history quietly, without opening the CVS console or streaming the full <code>cvs rlog</code> output into it.</li>
              <li>Batch CVS console output into one editor update per UI event instead of one per line, avoiding repeated editor width recalculation on the UI thread.</li>
            </ul>
            <p><b>262.0.13</b> — Action update thread and history performance (contributed by @avegaweiss, <a href="https://github.com/jieyuexing/intellij-cvs-plugin/issues/4">#4</a>):</p>
            <ul>
              <li>Declare the update thread for CVS actions, fixing "VCS_VIRTUAL_FILES is requested on EDT" errors on IntelliJ IDEA 2026.3 and re-enabling CVS menu items (Check Out, Create Branch/Tag, Edit and Watch, Work Offline) that were greyed out or hidden there.</li>
              <li>Index symbolic names by revision in <code>LogInformation</code> and cache revision branch data, avoiding repeated scans for files with many revisions and tags.</li>
            </ul>
            <p><b>262.0.12</b> — Reduce overhead during large-repository updates and empty-directory pruning:</p>
            <ul>
              <li>Reuse the initial upload-estimation scan during plain updates when the upload stays below the batching threshold, avoiding a second full-tree traversal.</li>
              <li>Store directory file names in <code>LocalFiles</code> with a <code>LinkedHashSet</code> instead of an <code>ArrayList</code> to eliminate quadratic scans in large flat directories while keeping order intact.</li>
              <li>Skip reading <code>CVS/Entries</code> in <code>IOFilesBasedDirectoryPruner</code> when a directory already has non-prunable subdirectories.</li>
              <li>Skip redundant progress text updates in <code>ReadWriteStatistics</code> when the direction and displayed KB counts have not changed.</li>
            </ul>
            <p><b>262.0.11</b></p>
            <ul>
              <li>Support IntelliJ IDEA 2026.3 (install range extended to 263.*).</li>
              <li>Fix conflicted files offering no way to merge: Resolve now opens the merge dialog.</li>
              <li>The plugin description and change notes are now English only; messages from the bundled CVS client library follow the IDE language.</li>
            </ul>
            <p><b>262.0.10</b></p>
            <ul>
              <li>Fix an IllegalArgumentException ("Fraction is expected to be null or a value in [0.0; 1.0]") during update on IntelliJ IDEA 2026.2: a file scanned twice was counted twice in the update progress, pushing it above 1.0. Duplicates are now counted once and the reported progress is kept within [0, 1].</li>
            </ul>
            <p><b>262.0.9</b></p>
            <ul>
              <li>Fix updates aborting midway when the server removes or overwrites a locally read-only file on IntelliJ IDEA 2026.2: the read-only attribute is changed on the file itself again instead of through the VFS outside a write action.</li>
            </ul>
            <p><b>262.0.8</b></p>
            <ul>
              <li>Recognize tracked CVS subdirectories as part of their parent working copy while retaining independent nested checkouts.</li>
              <li>Automatically remove redundant CVS directory mappings only when their parent remains owned by CVS; preserve child-only, other VCS and none mappings, with before/after history for rollback.</li>
            </ul>
            <p><b>262.0.7</b></p>
            <ul>
              <li>Stop re-uploading files whose timestamps drifted but whose content is unchanged (for example after copying a working copy): content hashes are cached locally, and the server's confirmation repairs the recorded timestamps.</li>
              <li>Plain updates that would upload more than 20 MB now run in batches with per-batch progress; finished batches persist even if the update is canceled. Merge, clean-copy, sticky, revision/date and keyword updates still run as a single request.</li>
            </ul>
            <p><b>262.0.6</b></p>
            <ul>
              <li>Fix update, history and other operations hanging forever once the server stayed silent longer than the read timeout; they now fail with the timeout error and remain cancellable.</li>
              <li>Raise the default timeout from 10 to 300 seconds; the connect timeout stays capped at 10 seconds.</li>
            </ul>
            <p><b>262.0.5</b></p>
            <ul>
              <li>Remove the remaining internal root API overrides. Detect CVS roots through public APIs and automatically expand container mappings after a complete, cancellable background scan.</li>
              <li>Keep nested working-copy changes visible and preserve IDEA 2023.2 dirty-scope handling. Mapping migration is idempotent and records its before/after paths for rollback.</li>
            </ul>
            <p><b>262.0.4</b></p>
            <ul>
              <li>Replace IntelliJ Platform Internal API usages (CharsetToolkit, SLRUCache, FileChooserFactoryImpl, ChangesUtil, ActionsBundle, IdeBundle) with public APIs or plugin-owned code; behavior is kept.</li>
              <li>Move remaining hard-coded UI texts to the plugin bundle; English and Chinese UI follow the IDE language.</li>
            </ul>
            <p><b>262.0.3</b></p>
            <ul>
              <li>Prevent canceled or failed CVS content requests from caching an empty or partial diff baseline.</li>
              <li>Ignore and refresh zero-byte BaseRevisions caches left by earlier versions.</li>
            </ul>
        """.trimIndent()

        ideaVersion {
            // Allow install on maintainer secondary IDE (232) through 263.*.
            sinceBuild = providers.gradleProperty("pluginSinceBuild").orElse("232")
            untilBuild = providers.gradleProperty("pluginUntilBuild").orElse("263.*")
        }
    }
}

tasks {
    withType<JavaCompile>().configureEach {
        options.encoding = "UTF-8"
        options.release.set(17)
        options.compilerArgs.add("-Xlint:none")
    }

    named<Test>("test") {
        enabled = false
    }
}

// 2.18.1 默认任务把 password 放入 Java argv；替换执行动作并保持官方文件接口。
intellijPlatform {
    signing {
        privateKeyFile = file("${System.getProperty("user.home")}/Library/Application Support/intellij-cvs-plugin/signing/private-key.pem")
        certificateChainFile = layout.projectDirectory.file("docs/signing-cert.pem")
        password = providers.environmentVariable("OPENCVS_SIGNING_PASSWORD")
    }
    publishing {
        token = providers.environmentVariable("ORG_GRADLE_PROJECT_intellijPlatformPublishingToken")
    }
}
tasks.named<org.jetbrains.intellij.platform.gradle.tasks.SignPluginTask>("signPlugin") {
    actions.clear()
    outputs.upToDateWhen { false }
    doLast {
        val signer = zipSignerExecutable.get().asFile
        providers.exec {
            commandLine(
                "${System.getProperty("java.home")}/bin/java", "-cp", signer.absolutePath,
                file("scripts/SigningBridge.java").absolutePath, signer.absolutePath,
                archiveFile.get().asFile.absolutePath, signedArchiveFile.get().asFile.absolutePath,
                privateKeyFile.get().asFile.absolutePath, certificateChainFile.get().asFile.absolutePath,
            )
        }.result.get().assertNormalExitValue()
    }
}
// 发布只接受 prepare 锁定的同一个签名 ZIP；不重新构建或重新签名。
tasks.named<org.jetbrains.intellij.platform.gradle.tasks.PublishPluginTask>("publishPlugin") {
    setDependsOn(emptyList<Any>())
    archiveFile = layout.buildDirectory.file("distributions/intellij-cvs-plugin-${project.version}.zip")
    doFirst {
        check(providers.environmentVariable("OPENCVS_MARKETPLACE_PREPARED_SHA256").isPresent) {
            "请通过 scripts/release.py marketplace 使用已核验回执"
        }
        val actual = MessageDigest.getInstance("SHA-256")
            .digest(archiveFile.get().asFile.readBytes()).joinToString("") { "%02x".format(it) }
        check(actual == providers.environmentVariable("OPENCVS_MARKETPLACE_PREPARED_SHA256").get()) {
            "签名 ZIP 已变化；拒绝上传"
        }
    }
}

// 单独核验最终同名发布资产，不触发重签。
tasks.named<org.jetbrains.intellij.platform.gradle.tasks.VerifyPluginSignatureTask>("verifyPluginSignature") {
    inputArchiveFile = layout.buildDirectory.file("distributions/intellij-cvs-plugin-${project.version}.zip")
    certificateChainFile = layout.projectDirectory.file("docs/signing-cert.pem")
}
