"""构建后用平台自带的 ChangesCacheFile 验证：其他分支上的删除和新增不隐藏当前分支待更新的提交（issue #11）。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
PACKAGE = Path("com/intellij/cvsSupport2/changeBrowser")

# 只替代项目服务和 CVS 条目读取。缓存读写、Incoming 判断和文件查找都用平台原来的类。
STUBS = {
    # 2026.2 及更早的 LocalFilePath 从这里找文件
    "com/intellij/openapi/vfs/LocalFileSystem.java": """
package com.intellij.openapi.vfs;
import com.intellij.openapi.vfs.local.CoreLocalFileSystem;
public class LocalFileSystem extends CoreLocalFileSystem {
  public static LocalFileSystem getInstance() { return new LocalFileSystem(); }
}
""",
    "com/intellij/openapi/vcs/ProjectLevelVcsManager.java": """
package com.intellij.openapi.vcs;
import com.intellij.openapi.project.Project;
public class ProjectLevelVcsManager {
  public static AbstractVcs vcs;
  public static ProjectLevelVcsManager getInstance(Project project) { return new ProjectLevelVcsManager(); }
  public AbstractVcs findVcsByName(String name) { return vcs; }
}
""",
    "com/intellij/openapi/vcs/changes/ChangeListManager.java": """
package com.intellij.openapi.vcs.changes;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FilePath;
import java.util.List;
public class ChangeListManager {
  public static ChangeListManager getInstance(Project project) { return new ChangeListManager(); }
  public List<LocalChangeList> getChangeLists() { return List.of(); }
  public Change getChange(FilePath path) { return null; }
}
""",
    "com/intellij/openapi/vcs/changes/ChangeListManagerImpl.java": """
package com.intellij.openapi.vcs.changes;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FilePath;
public class ChangeListManagerImpl extends ChangeListManager {
  public static ChangeListManagerImpl getInstanceImpl(Project project) { return new ChangeListManagerImpl(); }
  public boolean isContainedInLocallyDeleted(FilePath path) { return false; }
}
""",
    "com/intellij/cvsSupport2/application/CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.admin.Entry;
public class CvsEntriesManager {
  public static Entry entry;
  public static String directoryTag;
  public static CvsEntriesManager getInstance() { return new CvsEntriesManager(); }
  public Entry getEntryFor(VirtualFile file) { return getEntryFor(file.getParent(), file.getName()); }
  public Entry getEntryFor(VirtualFile parent, String name) { return entry; }
  public CvsInfo getCvsInfoFor(VirtualFile directory) { return new CvsInfo(); }
}
""",
    "com/intellij/cvsSupport2/application/CvsInfo.java": """
package com.intellij.cvsSupport2.application;
public class CvsInfo {
  public String getStickyTag() { return CvsEntriesManager.directoryTag; }
}
""",
    "com/intellij/cvsSupport2/util/CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.*;
public class CvsVfsUtil {
  public static VirtualFile findFileByPath(String path) { return StandardFileSystems.local().findFileByPath(path); }
}
""",
    str(PACKAGE / "IncomingOtherLineFixture.java"): r'''
package com.intellij.cvsSupport2.changeBrowser;

import com.intellij.core.CoreApplicationEnvironment;
import com.intellij.core.CoreProjectEnvironment;
import com.intellij.cvsSupport2.CvsDiffProvider;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.util.Disposer;
import com.intellij.openapi.vcs.LocalFilePath;
import com.intellij.openapi.vcs.ProjectLevelVcsManager;
import com.intellij.openapi.vcs.actions.VcsContextFactory;
import com.intellij.openapi.vcs.changes.Change;
import com.intellij.openapi.vcs.changes.ContentRevision;
import com.intellij.openapi.vcs.changes.committed.ChangesCacheFile;
import com.intellij.openapi.vcs.update.FileGroup;
import com.intellij.openapi.vcs.update.UpdatedFiles;
import com.intellij.openapi.vcs.versionBrowser.CommittedChangeList;
import com.intellij.openapi.vfs.StandardFileSystems;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.peer.impl.VcsContextFactoryImpl;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.log.*;

public class IncomingOtherLineFixture {
  private static Project project;
  private static CvsVcs2 vcs;
  private static CvsCommittedChangesProvider provider;
  private final Path directory = Files.createTempDirectory("incoming").toRealPath();
  private final Path cache = Files.createTempDirectory("cache").resolve("cache");
  private final String name;
  private CvsRepositoryLocation location;
  private CountDownLatch refreshing = new CountDownLatch(0);

  private IncomingOtherLineFixture(String name) throws IOException {
    this.name = name;
    Files.createDirectory(directory.resolve("CVS"));
  }

  private static void set(Object target, String name, Object value) throws Exception {
    var unsafe = unsafe();
    unsafe.putObject(target, unsafe.objectFieldOffset(CvsVcs2.class.getDeclaredField(name)), value);
  }

  private static sun.misc.Unsafe unsafe() throws Exception {
    var field = sun.misc.Unsafe.class.getDeclaredField("theUnsafe");
    field.setAccessible(true);
    return (sun.misc.Unsafe)field.get(null);
  }

  // 按时间先后传入，每条相隔 10 分钟
  private List<CvsChangeList> lists(String file, String... revisions) {
    var log = new ArrayList<Revision>();
    for (String text : revisions) {
      String[] parts = text.split(" ", 3);
      var revision = new Revision(parts[0]);
      revision.setDate(new Date(1700000000000L + 600000L * log.size()));
      revision.setAuthor("fixture");
      revision.setMessage("message");
      revision.setState(parts[1]);
      revision.setLines(parts[2]);
      log.add(revision);
    }
    Collections.reverse(log);
    var symbols = new ArrayList<SymbolicName>();
    for (var branch : Map.of("BR", "1.1.0.2", "BR2", "1.1.0.4").entrySet()) {
      var symbol = new SymbolicName();
      symbol.setName(branch.getKey());
      symbol.setRevision(branch.getValue());
      symbols.add(symbol);
    }
    var builder = new CvsChangeListsBuilder("mod", null, project, root());
    builder.add(new LogInformationWrapper(file, log, symbols));
    var result = builder.getVersions();
    result.sort(Comparator.comparing(CvsChangeList::getCommitDate));
    return result;
  }

  private VirtualFile root() {
    return StandardFileSystems.local().findFileByPath(directory.toString().replace('\\', '/'));
  }

  // IDE 里同一个目录一直用同一个位置对象
  private CvsRepositoryLocation location() {
    if (location == null) {
      location = new CvsRepositoryLocation(root(), null, "mod") {
        @Override
        public String toString() { return "mod"; }

        // 平台开始刷新后、读入提交前会调用
        @Override
        public String toPresentableString() {
          refreshing.countDown();
          try {
            if (!refreshing.await(20, TimeUnit.SECONDS)) throw new IllegalStateException("另一个刷新没有开始");
          }
          catch (InterruptedException e) {
            throw new IllegalStateException(e);
          }
          return "mod";
        }
      };
    }
    return location;
  }

  // 每一步都重新打开缓存文件，已核销的结果只能来自磁盘
  private ChangesCacheFile open() throws Exception {
    return open(cache);
  }

  private ChangesCacheFile open(Path cache) throws Exception {
    var constructor = ChangesCacheFile.class.getConstructors()[0];
    Object file = constructor.getParameterTypes()[1] == File.class ? cache.toFile() : cache;
    return (ChangesCacheFile)constructor.newInstance(project, file, vcs, root(), location());
  }

  private IncomingOtherLineFixture commits(String file, String... revisions) throws Exception {
    open().writeChanges(lists(file, revisions), null);
    return this;
  }

  // revision 为 null 表示本地没有这个文件
  private IncomingOtherLineFixture local(String revision, String tag) throws IOException {
    CvsEntriesManager.directoryTag = tag;
    CvsEntriesManager.entry = revision == null ? null : Entry.createEntryForLine("/f/" + revision + "///" + (tag == null ? "" : "T" + tag));
    Files.writeString(directory.resolve("CVS/Entries"), (revision == null ? "" : CvsEntriesManager.entry + "\n") + "D\n");
    if (revision == null) Files.deleteIfExists(directory.resolve("f"));
    else Files.writeString(directory.resolve("f"), revision);
    return this;
  }

  private IncomingOtherLineFixture localDirectory(Entry entry) throws IOException {
    local(null, null);
    Files.createDirectories(directory.resolve("f"));
    CvsEntriesManager.entry = entry;
    return this;
  }

  private IncomingOtherLineFixture refresh(String step) throws Exception {
    open().refreshIncomingChanges();
    return show(step);
  }

  private IncomingOtherLineFixture show(String step) throws Exception {
    return show(step, cache);
  }

  private IncomingOtherLineFixture show(String step, Path cache) throws Exception {
    var shown = new TreeSet<String>();
    for (var list : open(cache).loadIncomingChanges()) shown.addAll(shapes(list));
    System.out.println(name + "，" + step + "\t" + String.join(", ", shown));
    return this;
  }

  // 索引被占用时，平台在开始刷新后、进入 try 之前就失败，不会通知刷新结束
  private IncomingOtherLineFixture failRefresh() throws Exception {
    var index = Path.of(cache + ".index");
    var saved = Files.readAllBytes(index);
    Files.delete(index);
    Files.createDirectory(index);
    try {
      open().refreshIncomingChanges();
      throw new AssertionError("刷新应当失败");
    }
    catch (IOException expected) {
      Files.delete(index);
      Files.write(index, saved);
    }
    return this;
  }

  private void removed(String step, String revision) throws Exception {
    var files = UpdatedFiles.create();
    files.getGroupById(FileGroup.REMOVED_FROM_REPOSITORY_ID)
      .add(directory.resolve("f").toString(), CvsVcs2.getKey(), new CvsRevisionNumber(revision));
    var received = new ArrayList<CommittedChangeList>();
    boolean unaccounted = open().processUpdatedFiles(files, received);
    System.out.println(name + "，" + step + "\t" + (unaccounted ? "有未核销的文件" : "已核销") + "，收到 " + received.size() + " 个提交");
  }

  // 两个缓存共用一个位置，同时刷新
  private void refreshTogether(String file, String... revisions) throws Exception {
    var caches = List.of(cache, Path.of(cache + "2"));
    for (var cache : caches) open(cache).writeChanges(lists(file, revisions), null);
    refreshing = new CountDownLatch(caches.size());
    var refreshes = new ArrayList<CompletableFuture<Void>>();
    for (var cache : caches) {
      refreshes.add(CompletableFuture.runAsync(() -> {
        try {
          open(cache).refreshIncomingChanges();
        }
        catch (Exception e) {
          throw new IllegalStateException(e);
        }
      }, task -> new Thread(task).start()));
    }
    for (var refresh : refreshes) refresh.get();
    for (var cache : caches) show("缓存 " + (caches.indexOf(cache) + 1), cache);
  }

  private static List<String> shapes(CommittedChangeList list) {
    var result = new ArrayList<String>();
    for (Change change : list.getChanges()) {
      var revision = change.getAfterRevision() == null ? change.getBeforeRevision() : change.getAfterRevision();
      result.add(number(change.getBeforeRevision()) + " -> " + number(change.getAfterRevision()) +
                 (revision.getFile().getClass() == LocalFilePath.class ? "" : "（刷新专用）"));
    }
    return result;
  }

  private static String number(ContentRevision revision) {
    return revision == null ? null : revision.getRevisionNumber().asString();
  }

  public static void main(String[] args) throws Exception {
    var root = Disposer.newDisposable();
    var application = new CoreApplicationEnvironment(root, false);
    application.registerApplicationService(VcsContextFactory.class, new VcsContextFactoryImpl());
    project = new CoreProjectEnvironment(root, application).getProject();
    provider = new CvsCommittedChangesProvider(project);
    vcs = (CvsVcs2)unsafe().allocateInstance(CvsVcs2.class);
    set(vcs, "myCommittedChangesProvider", provider);
    set(vcs, "myDiffProvider", new CvsDiffProvider(project));
    ProjectLevelVcsManager.vcs = vcs;

    new IncomingOtherLineFixture("分支后来删除")
      .commits("mod/f", "1.1.2.1 Exp +1 -1", "1.2 Exp +1 -1", "1.1.2.2 dead +0 -0")
      .local("1.1", null).refresh("主干副本")
      .local("1.2", null).refresh("主干更新后");

    new IncomingOtherLineFixture("分支后来删除，在主干刷新过")
      .commits("mod/f", "1.1.2.1 Exp +1 -1", "1.2 Exp +1 -1", "1.1.2.2 dead +0 -0")
      .local("1.1", null).refresh("主干副本")
      .local("1.1.2.1", "BR").refresh("换成还没更新的分支副本")
      .local(null, "BR").refresh("分支更新后");

    new IncomingOtherLineFixture("主干后来删除")
      .commits("mod/Attic/f", "1.1.2.1 Exp +1 -1", "1.1.2.2 Exp +1 -1", "1.2 dead +0 -0")
      .local("1.1.2.1", "BR").refresh("分支副本")
      .local("1.1.2.2", "BR").refresh("分支更新后");

    new IncomingOtherLineFixture("分支后来新增")
      .commits("mod/Attic/f", "1.2 dead +0 -0", "1.1.2.1 Exp +3 -0")
      .local("1.1", null).refresh("主干副本")
      .local(null, null).refresh("主干更新后");

    new IncomingOtherLineFixture("本线后来删除")
      .commits("mod/Attic/f", "1.2 Exp +1 -1", "1.3 dead +0 -0")
      .local("1.1", null).refresh("主干副本")
      .local(null, null).refresh("主干更新后");

    // 看不到基点时，Attic 里的 1.1.4.1 按新增处理
    new IncomingOtherLineFixture("两个分支先后删除和新增")
      .commits("mod/Attic/f", "1.1.2.1 Exp +1 -1", "1.1.2.2 dead +0 -0", "1.2 dead +0 -0", "1.1.4.1 Exp +1 -1")
      .local("1.1", null).refresh("主干副本")
      .local("1.1.2.1", "BR").refresh("换成还没更新的分支副本");

    new IncomingOtherLineFixture("刷新中途失败")
      .commits("mod/f", "1.1.2.1 Exp +1 -1", "1.2 Exp +1 -1", "1.1.2.2 dead +0 -0")
      .local("1.1", null).failRefresh().show("随后加载")
      .removed("随后处理已更新的文件", "1.1.2.2");

    new IncomingOtherLineFixture("同时刷新").local("1.1", null)
      .refreshTogether("mod/f", "1.1.2.1 Exp +1 -1", "1.2 Exp +1 -1", "1.1.2.2 dead +0 -0");

    // CVS/Entries 里的 D/f////，读入后版本号是空串；更新刚建出目录时，内存里的条目版本号是 null
    new IncomingOtherLineFixture("文件换成同名目录")
      .commits("mod/Attic/f", "1.2 Exp +1 -1", "1.1.2.1 Exp +1 -1", "1.1.2.2 dead +0 -0", "1.3 dead +0 -0")
      .localDirectory(Entry.createEntryForLine("D/f////")).refresh("条目来自磁盘");
    new IncomingOtherLineFixture("文件换成同名目录")
      .commits("mod/Attic/f", "1.2 Exp +1 -1", "1.1.2.1 Exp +1 -1", "1.1.2.2 dead +0 -0", "1.3 dead +0 -0")
      .localDirectory(Entry.createDirectoryEntry("f")).refresh("条目在内存");
  }
}
''',
}

EXPECTED = {
    "分支后来删除，主干副本": "1.1 -> 1.2, 1.1.2.1 -> null",
    "分支后来删除，主干更新后": "",
    "分支后来删除，在主干刷新过，主干副本": "1.1 -> 1.2, 1.1.2.1 -> null",
    # 核销后的提交不会再出现，所以在主干上不能清掉分支的删除。
    "分支后来删除，在主干刷新过，换成还没更新的分支副本": "1.1.2.1 -> null",
    "分支后来删除，在主干刷新过，分支更新后": "",
    # 主干的删除本身不列出：平台比较版本号，1.1.2.1 大于 1.1 就当作删除后又加回。
    "主干后来删除，分支副本": "1.1.2.1 -> 1.1.2.2",
    "主干后来删除，分支更新后": "",
    "分支后来新增，主干副本": "1.1 -> null",
    "分支后来新增，主干更新后": "",
    # 同一条线上，删除仍然盖过之前的修改。
    "本线后来删除，主干副本": "1.2 -> null",
    "本线后来删除，主干更新后": "",
    "两个分支先后删除和新增，主干副本": "1.1 -> null, 1.1.2.1 -> null",
    "两个分支先后删除和新增，换成还没更新的分支副本": "1.1.2.1 -> null",
    "刷新中途失败，随后加载": "1.1 -> 1.1.2.1, 1.1 -> 1.2, 1.1.2.1 -> null",
    "刷新中途失败，随后处理已更新的文件": "已核销，收到 3 个提交",
    "同时刷新，缓存 1": "1.1 -> 1.2, 1.1.2.1 -> null",
    "同时刷新，缓存 2": "1.1 -> 1.2, 1.1.2.1 -> null",
    "文件换成同名目录，条目来自磁盘": "1.1.2.1 -> null, 1.2 -> null",
    "文件换成同名目录，条目在内存": "1.1 -> 1.2, 1.1.2.1 -> null, 1.2 -> null, null -> 1.1.2.1",
}


class IncomingOtherLineTest(unittest.TestCase):
    maxDiff = None

    def test_other_line_does_not_hide_incoming(self):
        with tempfile.TemporaryDirectory(prefix="cvs-incoming-other-line-") as name:
            scratch = Path(name)
            sources = []
            for rel, code in STUBS.items():
                path = scratch / "src" / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(code, encoding="utf-8")
                sources.append(path)
            platform = os.pathsep.join(str(path) for path in (
                ROOT / "build/classes/java/main", ROOT / "build/resources/main", IDE_LIB / "*", IDE_LIB / "modules/*",
                IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
                IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*"))
            classes = scratch / "classes"
            classes.mkdir()
            subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-proc:none", "-nowarn",
                            "-cp", platform, "-d", classes, *sources], check=True)
            result = subprocess.run([JAVA / "java", "-XX:-UsePerfData", f"-Djava.io.tmpdir={scratch}", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
                                     "-cp", os.pathsep.join((str(classes), platform)),
                                     ".".join(PACKAGE.parts) + ".IncomingOtherLineFixture"],
                                    capture_output=True, timeout=60)
        output = result.stdout.decode("utf-8")
        self.assertEqual(0, result.returncode, output + result.stderr.decode("utf-8", "replace"))
        self.assertEqual(EXPECTED, dict(line.split("\t") for line in output.splitlines()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
