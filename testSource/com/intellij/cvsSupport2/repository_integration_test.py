"""构建后用本机 GNU CVS 验证工作区、管理文件和插件收到的更新分组。"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import sys

sys.dont_write_bytecode = True

from upload_integration_test import CP, CVS, IDE_LIB, JAVA, JBR, ROOT, STUBS, cvs


# 复用上传测试的 server 连接和消息收集器。这里使用生产的文件、Entries 写入器。
DRIVER = r"""
import java.io.*;
import java.util.*;
import com.intellij.cvsSupport2.cvsoperations.common.*;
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
    var update = new UpdateCommand();
    update.setBuildDirectories(true);
    for (int i = 2; i < args.length; i++) update.addFileObject(FileObject.createInstance("/" + args[i]));
    new RepositoryTest().run(new File(args[0]), args[1], update);
  }

  void run(File work, String repo, Command command) throws Exception {
    var files = new UpdatedFilesManager();
    var writer = new StoringLineSeparatorsLocalFileWriter(
      new ReceiveTextFilePreprocessor(ReceivedFileProcessor.DEFAULT), this, files, repo, this);
    var env = new ClientEnvironment(new CommandConnection(repo, () -> new UploadIntegration.Conn(repo)),
      work, work, new CvsRoot("", repo, ":local:" + repo), new LocalFileReader(new SendTextFilePreprocessor()),
      writer, new AdminReader("UTF-8"), new AdminWriterOnCache(files, this),
      new DefaultIgnoreFileFilter(), new com.intellij.cvsSupport2.javacvsImpl.FileReadOnlyHandler(), "UTF-8");
    var events = new EventManager("UTF-8");
    files.setCvsFileSystem(env.getCvsFileSystem());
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
  public String getLineSeparator(VirtualFile file, Object project) throws Exception {
    String text = Files.readString(file.file.toPath());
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
  public Entry getEntryFor(VirtualFile parent, String name) {
    Path entries = parent.file.toPath().resolve("CVS/Entries");
    try {
      if (Files.exists(entries)) for (String line : Files.readAllLines(entries)) {
        if (line.startsWith("/" + name + "/") || line.startsWith("D/" + name + "/"))
          return Entry.createEntryForLine(line);
      }
      return null;
    } catch (IOException ex) { throw new UncheckedIOException(ex); }
  }
  public CvsEntriesManager getCvsInfoFor(VirtualFile f) { return this; }
  public void clearStickyInformation() {}
  public void clearAll() {}
  public CvsEntriesManager getCvsConnectionSettingsFor(VirtualFile f) { return this; }
  public String getCvsRootAsString() { return ":local:" + System.getProperty("test.repo"); }
}
""",
}


def compile_driver(tmp):
    platform = IDE_LIB.parent / "plugins/platform-vcs-plugin/lib"
    cp = os.pathsep.join(map(str, (tmp, CP, platform / "*", platform / "modules/*")))
    sources = []
    services = {**STUBS, **SERVICES, "UploadIntegration.java": JAVA, "RepositoryTest.java": DRIVER}
    for name in ("com/intellij/cvsSupport2/CvsUtil.java", "com/intellij/openapi/diagnostic/Logger.java",
                 "com/intellij/openapi/application/PathManager.java"):
        del services[name]
    for name, code in services.items():
        path = tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
        sources.append(path)
    plugin = Path(os.environ.get("CVS_TEST_ROOT", ROOT)) / "cvs-plugin/src/com/intellij/cvsSupport2"
    sources.extend(plugin / path for path in (
        "updateinfo/UpdatedFilesProcessor.java",
        "cvsoperations/javacvsSpecificImpls/AdminWriterOnCache.java",
        "javacvsImpl/io/StoringLineSeparatorsLocalFileWriter.java",
        "javacvsImpl/io/ReceiveTextFilePreprocessor.java",
    ))
    subprocess.run([JBR / "bin/javac", "--release", "17", "-encoding", "UTF-8",
                    "-cp", cp, "-d", tmp, *sources], check=True)
    (tmp / "messages").mkdir()
    shutil.copyfile(ROOT / "smartcvs-src/messages/SmartCvsSrcBundle_zh.properties",
                    tmp / "messages/SmartCvsSrcBundle.properties")
    return [JBR / "bin/java", "-Dcvs.binary=" + CVS, f"-Djava.io.tmpdir={tmp}",
            f"-Didea.system.path={tmp}", "-cp", cp, "RepositoryTest"]


def edit(path, data):
    path.write_bytes(data)
    # CVS 按秒比较修改时间，确保同一秒的修改也会上传。
    stamp = time.time() - 120
    os.utime(path, (stamp, stamp))


def entry(work, name):
    lines = (work / "CVS/Entries").read_text().splitlines()
    return next(line.split("/") for line in lines if line.startswith(f"/{name}/"))


class Lab:
    def __init__(self, tmp):
        self.tmp = tmp
        self.java = compile_driver(tmp)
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

    def locked(self, work):
        # 禁止删除目录内的文件，CVS/ 和 sub/ 仍可写。
        mode = work.stat().st_mode
        try:
            work.chmod(0o555)
            return self.run(work)
        finally:
            work.chmod(mode)

    def run(self, work, *args):
        result = subprocess.run([*self.java, work, self.repo, *args], check=True, timeout=30,
                                stdout=subprocess.PIPE, text=True)
        print(result.stdout, end="")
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
    lab.run(work, "locked.txt")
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
    assert entry(work, "locked.txt")[2] == "1.2"
    assert (work / "locked.txt").read_bytes() == b"new\n"
    (work / "locked.txt").chmod(0o444)
    lab.run(work)
    assert not (work / "locked.txt").exists()
    assert "/locked.txt/" not in (work / "CVS/Entries").read_text()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cvs-repository-") as directory:
        locked_update(Lab(Path(directory)))
