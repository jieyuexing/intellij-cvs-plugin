"""构建后用本机 GNU CVS 验证工作区、管理文件和插件收到的更新分组。"""
import base64
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

from upload_integration_test import CP, CVS, IDE_LIB, JAVA, JBR, ROOT, STUBS, cvs


# 复用上传测试的 server 连接和消息收集器。这里使用生产的文件、Entries 写入器。
DRIVER = r"""
import java.io.*;
import java.util.*;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.common.*;
import com.intellij.cvsSupport2.cvsoperations.cvsCheckOut.*;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorProcessor;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesTranslator;
import com.intellij.cvsSupport2.cvsoperations.javacvsSpecificImpls.AdminWriterOnCache;
import com.intellij.cvsSupport2.javacvsImpl.ProjectContentInfoProvider;
import com.intellij.cvsSupport2.javacvsImpl.io.*;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.*;
import org.netbeans.lib.cvsclient.admin.AdminReader;
import org.netbeans.lib.cvsclient.command.*;
import org.netbeans.lib.cvsclient.command.add.AddCommand;
import org.netbeans.lib.cvsclient.command.checkout.CheckoutCommand;
import org.netbeans.lib.cvsclient.command.commit.CommitCommand;
import org.netbeans.lib.cvsclient.command.remove.RemoveCommand;
import org.netbeans.lib.cvsclient.event.IEntryListener;
import org.netbeans.lib.cvsclient.command.update.UpdateCommand;
import org.netbeans.lib.cvsclient.connection.*;
import org.netbeans.lib.cvsclient.event.EventManager;
import org.netbeans.lib.cvsclient.file.*;
import org.netbeans.lib.cvsclient.util.DefaultIgnoreFileFilter;

public class RepositoryTest implements ProjectContentInfoProvider, ErrorProcessor {
  private final List<VcsException> errors = new ArrayList<>();
  public void addError(VcsException e) { errors.add(e); }
  public List<VcsException> getErrors() { return errors; }
  public boolean fileIsUnderProject(File file) { return true; }
  public boolean fileIsUnderProject(VirtualFile file) { return true; }

  public static void main(String[] args) throws Exception {
    System.setProperty("test.repo", args[1]);
    var fixture = new RepositoryTest();
    AbstractCommand command;
    int firstFile = 3;
    switch (args[2]) {
      case "checkout" -> {
        // 与 CheckoutFileOperation 和 CheckoutProjectOperation 的单文件、整模块入口一致。
        if (!args[4].equals(".")) fixture.checkoutWriter = new CheckoutAdminWriter("\n", "UTF-8");
        var checkout = new CheckoutCommand(fixture.checkoutWriter == null ? null : fixture.checkoutWriter::finish);
        checkout.setRecursive(true);
        checkout.addModule(args[3]);
        checkout.setAlternativeCheckoutDirectory(args[4]);
        if (args.length > 5) checkout.setUpdateByRevisionOrTag(args[5]);
        command = checkout;
        firstFile = args.length;
      }
      case "add", "add-binary" -> {
        var add = new AddCommand();
        if (args[2].equals("add-binary")) add.setKeywordSubst(KeywordSubstitution.BINARY);
        command = add;
      }
      case "remove" -> {
        var remove = new RemoveCommand();
        remove.setDeleteBeforeRemove(true);
        command = remove;
      }
      case "commit" -> {
        var commit = new CommitCommand();
        commit.setMessage("local");
        command = commit;
      }
      case "update", "preview", "join" -> {
        var update = new UpdateCommand();
        update.setBuildDirectories(true);
        update.getGlobalOptions().setDoNoChanges(args[2].equals("preview"));
        if (args[2].equals("join")) update.setMergeRevision1(args[firstFile++]);
        command = update;
      }
      default -> throw new IllegalArgumentException(args[2]);
    }
    for (int i = firstFile; i < args.length; i++) command.addFileObject(FileObject.createInstance("/" + args[i]));
    fixture.run(new File(args[0]), args[1], command);
  }

  // 复用生产私有监听器，保留写入 CVS/Conflicts 的实际时机和修订顺序。
  static IEntryListener mergeListener(IClientEnvironment env, UpdatedFilesManager files) throws Exception {
    var type = Class.forName("com.intellij.cvsSupport2.cvsoperations.common.CvsCommandOperation$MergeSupportingEntryListener");
    var ctor = type.getDeclaredConstructor(IClientEnvironment.class, CvsEntriesManager.class, UpdatedFilesManager.class);
    ctor.setAccessible(true);
    return (IEntryListener)ctor.newInstance(env, CvsEntriesManager.getInstance(), files);
  }

  private CheckoutAdminWriter checkoutWriter;

  void run(File work, String repo, Command command) throws Exception {
    var files = new UpdatedFilesManager();
    var writer = new StoringLineSeparatorsLocalFileWriter(
      new ReceiveTextFilePreprocessor(ReceivedFileProcessor.DEFAULT), this, files, repo, this);
    var env = new ClientEnvironment(new CommandConnection(repo, () -> new UploadIntegration.Conn(repo)),
      work, work, new CvsRoot("", repo, ":local:" + repo), new LocalFileReader(new SendTextFilePreprocessor()),
      writer, command instanceof CheckoutCommand ? new CheckoutAdminReader() : new AdminReader("UTF-8"),
      checkoutWriter == null ? new AdminWriterOnCache(files, this) : checkoutWriter,
      new DefaultIgnoreFileFilter(), new com.intellij.cvsSupport2.javacvsImpl.FileReadOnlyHandler(), "UTF-8");
    var events = new EventManager("UTF-8");
    files.setCvsFileSystem(env.getCvsFileSystem());
    CvsEntriesManager.getInstance().load(work);
    events.addEntryListener(mergeListener(env, files));
    events.addMessageListener(files);
    var results = new UploadIntegration.Results();
    var translator = new CvsMessagesTranslator(results, env.getCvsFileSystem(), files, repo);
    translator.registerTo(events);
    command.getGlobalOptions().setUseGzip(false);
    var processor = new RequestProcessor(env, command.getGlobalOptions(), events, new UploadIntegration.Log(),
      new ICvsCommandStopper() {
        public boolean isAborted() { return false; }
        public boolean isAlive() { return true; }
        public void resetAlive() {}
      }, -1);
    boolean ok = command.execute(processor, events, events, env, v -> {});
    translator.operationCompleted();
    for (File f : work.listFiles()) if (files.isMerged(f) && !command.getGlobalOptions().isDoNoChanges()) {
      var file = new VirtualFile(f);
      System.out.println("revisions=" + f.getName() + CvsUtil.getAllRevisionsForFile(file));
      System.out.println("backup=" + f.getName() + "|" + Base64.getEncoder().encodeToString(CvsUtil.getStoredContentForFile(file)));
    }
    System.out.println("ok=" + ok);
    System.out.println("groups=" + results.updated);
    System.out.println("errors=" + results.errors);
    for (var e : errors) System.out.println("writer=" + e.isWarning() + "|" + e.getMessage());
  }
}
"""

# 只替代 IDE 服务。VFS 查询读磁盘，读操作同步执行，默认换行是 LF。
SERVICES = {
    "com/intellij/application/options/CodeStyle.java": r"""
package com.intellij.application.options;
public class CodeStyle {
  public static CodeStyle getDefaultSettings() { return new CodeStyle(); }
  public String getLineSeparator() { return "\n"; }
}
""",
    "com/intellij/openapi/application/ApplicationManager.java": """
package com.intellij.openapi.application;
public class ApplicationManager {
  public static ApplicationManager getApplication() { return new ApplicationManager(); }
  public void runReadAction(Runnable action) { action.run(); }
}
""",
    "com/intellij/openapi/fileEditor/FileDocumentManager.java": r"""
package com.intellij.openapi.fileEditor;
import com.intellij.openapi.vfs.VirtualFile;
import java.nio.file.Files;
public class FileDocumentManager {
  public static FileDocumentManager getInstance() { return new FileDocumentManager(); }
  public Object getDocument(VirtualFile file) { return null; }
  public String getLineSeparator(VirtualFile file, Object project) {
    String text;
    try { text = Files.readString(file.file.toPath()); }
    catch (java.io.IOException e) { throw new java.io.UncheckedIOException(e); }
    return text.contains("\r\n") ? "\r\n" : text.contains("\r") ? "\r" : "\n";
  }
}
""",
    "com/intellij/cvsSupport2/util/CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import java.io.File;
import com.intellij.openapi.vfs.VirtualFile;
public class CvsVfsUtil {
  public static VirtualFile findFileByIoFile(File f) { return f.exists() ? new VirtualFile(f) : null; }
  public static VirtualFile findFileByPath(String path) { return findFileByIoFile(new File(path)); }
  public static VirtualFile getParentFor(File f) { return findFileByIoFile(f.getParentFile()); }
  public static File getFileFor(VirtualFile f) { return f.file; }
}
""",
    "com/intellij/cvsSupport2/application/CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.admin.Entry;
public class CvsEntriesManager {
  static final CvsEntriesManager INSTANCE = new CvsEntriesManager();
  public static CvsEntriesManager getInstance() { return INSTANCE; }
  public boolean isActive() { return true; }
  public Entry getEntryFor(VirtualFile file) { return getEntryFor(file.getParent(), file.getName()); }
  // 模拟刷新前的 IDE 条目缓存。实际落盘由 AdminWriterOnCache 完成。
  private final Map<File, Entry> cache = new HashMap<>();
  public void load(File work) throws IOException {
    try (var paths = Files.walk(work.toPath())) {
      for (Path p : paths.filter(path -> path.endsWith("CVS/Entries")).toList()) {
        for (String line : Files.readAllLines(p)) {
          if (line.startsWith("/") || line.startsWith("D/")) {
            var entry = Entry.createEntryForLine(line);
            cache.put(p.getParent().getParent().resolve(entry.getFileName()).toFile(), entry);
          }
        }
      }
    }
  }
  public Entry getEntryFor(VirtualFile parent, String name) { return cache.get(new File(parent.file, name)); }
  public Entry getCachedEntry(VirtualFile parent, String name) { return parent == null ? null : getEntryFor(parent, name); }
  public void setEntryForFile(VirtualFile parent, Entry e) { if (parent != null) cache.put(new File(parent.file, e.getFileName()), e); }
  public void removeEntryForFile(File parent, String name) { cache.remove(new File(parent, name)); }
  public CvsEntriesManager getCvsInfoFor(VirtualFile f) { return this; }
  public void clearStickyInformation() {}
  public void clearAll() {}
  public CvsEntriesManager getCvsConnectionSettingsFor(VirtualFile f) { return this; }
  public String getCvsRootAsString() { return ":local:" + System.getProperty("test.repo"); }
}
""",
}


def compile_driver(tmp, *, extra_services=None, extra_sources=()):
    platform = IDE_LIB.parent / "plugins/platform-vcs-plugin/lib"
    cp = os.pathsep.join(map(str, (tmp, CP, platform / "*", platform / "modules/*")))
    sources = []
    services = {**STUBS, **SERVICES, "UploadIntegration.java": JAVA, "RepositoryTest.java": DRIVER}
    services.update(extra_services or {})
    for name in ("com/intellij/cvsSupport2/CvsUtil.java", "com/intellij/openapi/diagnostic/Logger.java",
                 "com/intellij/openapi/application/PathManager.java"):
        del services[name]
    for name, code in services.items():
        path = tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
        sources.append(path)
    plugin = Path(os.environ.get("CVS_TEST_ROOT", ROOT)) / "cvs-plugin/src/com/intellij/cvsSupport2"
    sources.extend(plugin / path for path in extra_sources)
    sources.extend(plugin / path for path in (
        "updateinfo/UpdatedFilesProcessor.java",
        "util/CvsFileUtil.java",
        "cvsoperations/javacvsSpecificImpls/AdminWriterOnCache.java",
        "javacvsImpl/io/StoringLineSeparatorsLocalFileWriter.java",
        "javacvsImpl/io/ReceiveTextFilePreprocessor.java",
    ))
    subprocess.run([JBR / "bin/javac", "--release", "17", "-encoding", "UTF-8",
                    "-cp", cp, "-d", tmp, *sources], check=True)
    (tmp / "messages").mkdir()
    shutil.copyfile(ROOT / "smartcvs-src/messages/SmartCvsSrcBundle_zh.properties",
                    tmp / "messages/SmartCvsSrcBundle.properties")
    return cp


def edit(path, data):
    # 相对前一次时间戳错开，避免 CVS 按秒比较时漏掉连续编辑。
    stamp = (path.stat().st_mtime if path.exists() else time.time()) - 120
    path.write_bytes(data)
    os.utime(path, (stamp, stamp))


def entry(work, name):
    lines = (work / "CVS/Entries").read_text().splitlines()
    return next(line.split("/") for line in lines if line.startswith(f"/{name}/"))


class Lab:
    def __init__(self, tmp, cp):
        tmp.mkdir()
        self.tmp = tmp
        self.java = [JBR / "bin/java", "-Dcvs.binary=" + CVS, f"-Djava.io.tmpdir={tmp}",
                     f"-Didea.system.path={tmp}", "-cp", cp, "RepositoryTest"]
        self.repo = tmp / "repo"
        self.root = f":local:{self.repo}"
        cvs("-d", self.root, "init")

    def checkout(self, module, name):
        work = self.tmp / name
        cvs("-d", self.root, "checkout", "-d", str(work), module)
        return work

    def seed(self, module, files):
        (self.repo / module).mkdir()
        other = self.checkout(module, module + "-other")
        for name, data in files.items():
            target = other / name
            if not target.parent.exists():
                target.parent.mkdir()
                cvs("add", target.parent.name, cwd=other)
            target.write_bytes(data)
        cvs("add", *files, cwd=other)
        cvs("commit", "-m", "base", cwd=other)
        return self.checkout(module, module + "-work"), other

    def command(self, work, *args):
        result = self.run(work, *args)
        assert "ok=true" in result
        assert not any(line.startswith("writer=") for line in result)
        return result

    def locked(self, work):
        # 禁止删除目录内的文件，CVS/ 和 sub/ 仍可写。
        mode = work.stat().st_mode
        try:
            work.chmod(0o555)
            return self.run(work)
        finally:
            work.chmod(mode)

    def run(self, work, command="update", *args, cwd=None):
        result = subprocess.run([*self.java, work, self.repo, command, *args], cwd=cwd, check=True, timeout=30,
                                stdout=subprocess.PIPE, text=True)
        print(work.name, command, *args, result.stdout.strip(), sep=" ")
        return result.stdout.splitlines()


def locked_update(lab):
    work, other = lab.seed("locked", {"locked.txt": b"old\n", "sub/next.txt": b"before\n"})
    edit(other / "locked.txt", b"new\n")
    edit(other / "sub/next.txt", b"after\n")
    cvs("commit", "-m", "remote", cwd=other)

    failed = lab.locked(work)
    assert [s for s in failed if s.startswith("writer=")] == [
        f"writer=true|无法删除文件 {work}/locked.txt: {work}/locked.txt"]
    assert entry(work, "locked.txt")[2] == "1.1"
    assert (work / "locked.txt").read_bytes() == b"old\n"
    assert (work / "sub/next.txt").read_bytes() == b"after\n"
    assert entry(work / "sub", "next.txt")[2] == "1.2"
    assert "groups={UPDATED=[next.txt]}" in failed
    (work / "locked.txt").chmod(0o444)
    retry = lab.run(work)
    assert "ok=true" in retry and not any(s.startswith("writer=") for s in retry)
    assert entry(work, "locked.txt")[2] == "1.2"
    assert (work / "locked.txt").read_bytes() == b"new\n"

    shutil.rmtree(work / "sub")
    (work / "locked.txt").unlink()
    lab.run(work, "update", "locked.txt")
    assert (work / "locked.txt").read_bytes() == b"new\n"
    assert not (work / "sub").exists()
    entries = work / "CVS/Entries"
    entries.write_text("".join(line for line in entries.read_text().splitlines(True) if not line.startswith("D/sub/")))
    (work / "locked.txt").unlink()
    lab.run(work)
    assert (work / "locked.txt").read_bytes() == b"new\n"
    assert (work / "sub/next.txt").read_bytes() == b"after\n"
    assert "D/sub////" in entries.read_text()

    cvs("remove", "-f", "locked.txt", cwd=other)
    cvs("commit", "-m", "remove", cwd=other)
    removed = lab.locked(work)
    assert [s for s in removed if s.startswith("writer=")] == [s for s in failed if s.startswith("writer=")]
    assert "groups={}" in removed
    assert entry(work, "locked.txt")[2] == "1.2"
    assert (work / "locked.txt").read_bytes() == b"new\n"
    (work / "locked.txt").chmod(0o444)
    retry = lab.run(work)
    assert "groups={REMOVED_FROM_REPOSITORY=[locked.txt]}" in retry
    assert not (work / "locked.txt").exists()
    assert "/locked.txt/" not in (work / "CVS/Entries").read_text()


def snapshot(work):
    return {p.relative_to(work): p.read_bytes() for p in work.rglob("*") if p.is_file()}


def merge_update(lab):
    base = b"top\n1\n2\n3\n4\n5\nbottom\n"
    names = ["conflict", "modified", "updated", "removed", "outgoing", "missing"]
    work, other = lab.seed("merge", {"clean": base, **{name: b"base\n" for name in names}})
    edit(work / "collision", b"local\n")
    cvs("add", "collision", cwd=work)
    edit(other / "clean", base.replace(b"top", b"server"))
    for name in ("conflict", "updated", "created", "collision"):
        edit(other / name, b"server\n")
    cvs("add", "created", "collision", cwd=other)
    cvs("remove", "-f", "removed", cwd=other)
    cvs("commit", "-m", "remote", cwd=other)

    edit(work / "conflict", b"local\n")
    failed = lab.run(work, "commit", "conflict")
    assert "ok=false" in failed
    assert any(line.startswith("errors=[false|") and "Up-to-date check failed" in line and "conflict" in line
               for line in failed)
    assert (work / "conflict").read_bytes() == b"local\n"
    edit(work / "clean", base.replace(b"bottom", b"local"))
    for name in ("modified", "added", "unknown"):
        edit(work / name, b"local\n")
    cvs("add", "added", cwd=work)
    cvs("remove", "-f", "outgoing", cwd=work)
    (work / "missing").unlink()
    (work / ".#clean.1.1").write_bytes(b"existing backup")
    before = snapshot(work)
    preview = lab.run(work, "preview")
    assert snapshot(work) == before
    updated = lab.run(work)
    # 磁盘替身立即看见恢复的文件，预览时它仍然缺失。
    groups = ("groups={CREATED=[created], CREATED_BY_SECOND_PARTY=[collision], LOCALLY_ADDED=[added], "
              "LOCALLY_REMOVED=[outgoing], MERGED=[clean], MERGED_WITH_CONFLICT=[conflict], "
              "MODIFIED=[modified], REMOVED_FROM_REPOSITORY=[removed], ")
    assert groups + "RESTORED=[missing], UNKNOWN=[unknown], UPDATED=[updated]}" in preview
    assert groups + "UNKNOWN=[unknown], UPDATED=[missing, updated]}" in updated
    assert (work / "collision").read_bytes() == b"local\n"
    assert entry(work, "collision")[2] == "0"
    assert (work / "clean").read_bytes() == base.replace(b"top", b"server").replace(b"bottom", b"local")
    assert (work / ".#clean.1.1").read_bytes() == base.replace(b"bottom", b"local")
    assert (work / "conflict").read_bytes() == b"<<<<<<< conflict\nlocal\n=======\nserver\n>>>>>>> 1.2\n"
    assert (work / ".#conflict.1.1").read_bytes() == b"local\n"
    assert entry(work, "conflict")[2] == "1.2"
    assert entry(work, "conflict")[3].startswith("Result of merge+")
    assert "revisions=conflict[1.1, 1.1, 1.2]" in updated
    assert "revisions=clean[1.1, 1.1, 1.2]" in updated
    assert "backup=conflict|" + base64.b64encode(b"local\n").decode() in updated


def branches(lab):
    base = b"top\n1\n2\n3\n4\nbottom\n"
    work, other = lab.seed("branches", {"kept": base, "clean": base, "committed": base, "deleted": b"trunk\n"})
    cvs("tag", "-b", "FEATURE", cwd=other)
    cvs("update", "-r", "FEATURE", cwd=other)
    (other / "added").write_bytes(b"feature\n")
    for name in ("clean", "committed", "kept"):
        edit(other / name, base.replace(b"top", b"feature"))
    lab.command(other, "add", "added")
    lab.command(other, "remove", "deleted")
    lab.command(other, "commit", "added", "deleted", "kept", "clean", "committed")

    fresh = lab.tmp / "copies"
    fresh.mkdir()
    lab.command(fresh, "checkout", "branches", "trunk")
    lab.command(fresh, "checkout", "branches", "feature", "FEATURE")
    trunk, branch = fresh / "trunk", fresh / "feature"
    assert (trunk / "kept").read_bytes() == base
    assert (trunk / "deleted").read_bytes() == b"trunk\n"
    assert not (trunk / "added").exists()
    assert (branch / "kept").read_bytes() == base.replace(b"top", b"feature")
    assert not (branch / "deleted").exists()
    assert (branch / "added").read_bytes() == b"feature\n"
    edit(branch / "added", b"discard\n")
    edit(branch / "kept", b"local\n")
    lab.command(branch, "checkout", "branches/added", ".", "FEATURE")
    assert (branch / "added").read_bytes() == b"feature\n"
    assert entry(branch, "added")[5] == "TFEATURE"
    assert (branch / "kept").read_bytes() == b"local\n"

    edit(work / "committed", base.replace(b"bottom", b"local"))
    lab.command(work, "commit", "committed")
    edit(work / "kept", base.replace(b"bottom", b"local"))
    result = lab.command(work, "join", "FEATURE", "kept", "clean", "committed")
    assert "groups={MERGED=[clean, committed, kept]}" in result
    assert "revisions=kept[1.1, 1.1, 1.1.2.1]" in result
    assert (work / "clean").read_bytes() == base.replace(b"top", b"feature")
    assert (work / "committed").read_bytes() == base.replace(b"top", b"feature").replace(b"bottom", b"local")
    assert (work / "kept").read_bytes() == base.replace(b"top", b"feature").replace(b"bottom", b"local")
    assert (work / ".#kept.1.1").read_bytes() == base.replace(b"bottom", b"local")


def round_trip(lab):
    work, _ = lab.seed("formats", {"text": b"base\n", "cr": b"base\n"})
    binary = b"\ncontent\n\r\n\x00\xff\x80\r$Id$\n$Revision$"
    (work / "Class.class").write_bytes(binary)
    lab.command(work, "add-binary", "Class.class")
    assert entry(work, "Class.class")[4] == "-kb"
    edit(work / "cr", b"1\r2\r3")
    edit(work / "text", b"111\r\n222\r\n333")
    lab.command(work, "commit", "Class.class", "cr", "text")

    # 每次从提交的修订直接读取原始字节，避免检出时的换行转换掩盖错误。
    def repository_bytes(name):
        revision = entry(work, name)[2]
        return subprocess.check_output([CVS, "-f", "-Q", "-d", lab.root, "checkout", "-p",
                                        "-r", revision, "formats/" + name], timeout=15)

    assert repository_bytes("Class.class") == binary
    assert repository_bytes("cr") == b"1\n2\n3"
    assert repository_bytes("text") == b"111\n222\n333"
    for _ in range(2):
        lab.command(work, "commit", "text")
        assert repository_bytes("text") == b"111\n222\n333"
    edit(work / "text", b"111\r\n222\r\n333\r\n")
    lab.command(work, "commit", "text")
    assert entry(work, "text")[2] == "1.3", entry(work, "text")
    assert repository_bytes("text") == b"111\n222\n333\n"

    fresh = lab.tmp / "readback"
    fresh.mkdir()
    lab.command(fresh, "checkout", "formats", "copy")
    copy = fresh / "copy"
    assert entry(copy, "Class.class")[4] == "-kb"
    assert (copy / "Class.class").read_bytes() == binary
    assert (copy / "text").read_bytes() == b"111\n222\n333\n"
    assert (copy / "cr").read_bytes() == b"1\n2\n3"
    edit(copy / "cr", b"3\r4\r5")
    lab.command(copy, "commit", "cr")
    lab.command(work, "update", "cr")
    assert entry(work, "cr")[2] == "1.3"
    assert (work / "cr").read_bytes() == b"3\r4\r5"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cvs-repository-") as directory:
        tmp = Path(directory)
        cp = compile_driver(tmp)
        # 只共享编译结果，每个场景独占仓库、工作区和 IDE 缓存。
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(case, Lab(tmp / case.__name__, cp))
                    for case in (round_trip, branches, locked_update, merge_update)]
            for job in jobs:
                job.result()
