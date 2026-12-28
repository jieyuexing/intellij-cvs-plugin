"""用真实 GNU CVS 产生合并结果，再离线运行生产 MergeAction、三栏对比和取源代码。

先运行 ./gradlew buildPlugin。IDE 的窗口和服务使用替身，不验证真实界面。
"""
import base64
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

from repository_integration_test import CVS, JBR, ROOT, Lab, SERVICES, STUBS, compile_driver, cvs, edit, entry, snapshot


HARNESS = r"""
import com.intellij.cvsSupport2.actions.merge.CvsMergeProvider;
import com.intellij.cvsSupport2.actions.merge.MergeAction;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.common.*;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.GetFileContentOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorProcessor;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesAdapter;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.SimpleRevision;
import com.intellij.cvsSupport2.cvsstatuses.CvsStatusProvider;
import com.intellij.diff.BytesContent;
import com.intellij.diff.DiffManager;
import com.intellij.diff.requests.*;
import com.intellij.diff.util.DiffUserDataKeys;
import com.intellij.openapi.progress.*;
import com.intellij.openapi.util.UserDataHolderBase;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vcs.merge.MergeProvider;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
import java.util.*;
import java.util.concurrent.*;
import org.netbeans.lib.cvsclient.RequestProcessor;
import org.netbeans.lib.cvsclient.event.*;

public class MergeFixture {
  public static VirtualFile[] selection;

  public static void main(String[] args) throws Exception {
    File work = new File(args[0]);
    CvsEntriesManager.getInstance().load(work);
    LocalPathIndifferentOperation.runCommand = (command, listener) -> {
      try {
        var environment = UploadIntegration.env(work, System.getProperty("test.repo"), false, new UpdatedFilesManager());
        var events = new EventManager("UTF-8");
        events.addMessageListener(new IMessageListener() {
          public void messageSent(String message, byte[] bytes, boolean error, boolean tagged) {
            if (message.equals("3")) emit("text", new String(bytes));
            listener.messageSent(message, bytes, error, tagged);
          }
          public void binaryMessageSent(byte[] bytes) { listener.binaryMessageSent(bytes); }
        });
        command.getGlobalOptions().setUseGzip(false);
        var processor = new RequestProcessor(environment, command.getGlobalOptions(), events, new UploadIntegration.Log(),
                                             CvsExecutionEnvironment.DUMMY_STOPPER, -1);
        return command.execute(processor, events, events, environment, value -> {});
      }
      catch (Exception e) {
        throw new AssertionError(e);
      }
    };
    var names = Arrays.asList(args).subList(2, args.length);
    selection = names.stream().map(name -> new VirtualFile(new File(work, name))).toArray(VirtualFile[]::new);
    switch (args[1]) {
      case "action" -> action();
      case "provider" -> merge(List.of(selection), new CvsMergeProvider());
      case "fetch" -> { for (int i = 0; i < names.size(); i += 2) fetch(selection[i], names.get(i + 1)); }
      default -> throw new IllegalArgumentException(args[1]);
    }
  }

  private static void action() throws Exception {
    try { new MergeAction().actionPerformed(null); }
    catch (Throwable e) { emit("failure", root(e).getMessage()); }
    if (DiffManager.chain != null) {
      emit("shown", LocalPathIndifferentOperation.fetches);
      for (var producer : DiffManager.chain.getRequests()) {
        String name = new File(producer.getName()).getName();
        var indicator = new Indicator();
        CompletableFuture.runAsync(() -> {
          try { diff(name, producer.process(new UserDataHolderBase(), indicator)); }
          catch (ProcessCanceledException e) { emit("canceled", name); }
          catch (Exception e) { throw new CompletionException(e); }
        }).get();
      }
    }
    emit("fetches", LocalPathIndifferentOperation.fetches);
    for (var file : selection) emit("status", file.getName(), CvsStatusProvider.getStatus(file).getId());
  }

  private static void diff(String name, DiffRequest request) {
    if (request instanceof ErrorDiffRequest error) {
      emit("error", name, error.getMessage());
      return;
    }
    var diff = (SimpleDiffRequest)request;
    var row = new ArrayList<Object>(List.of("diff", name));
    for (var content : diff.getContents()) row.add(encode(((BytesContent)content).bytes));
    row.addAll(diff.getContentTitles());
    row.add(diff.getUserData(DiffUserDataKeys.THREESIDE_DIFF_COLORS_MODE));
    emit(row.toArray());
  }

  public static void merge(List<VirtualFile> files, MergeProvider provider) {
    for (var file : files) {
      try {
        var data = provider.loadRevisions(file);
        emit("merge", file.getName(), encode(data.CURRENT), encode(data.ORIGINAL), encode(data.LAST));
      }
      catch (VcsException e) { throw new AssertionError(e); }
    }
  }

  private static void fetch(VirtualFile file, String revision) throws Exception {
    var operation = GetFileContentOperation.createForFile(file, new SimpleRevision(revision));
    var errors = new ArrayList<VcsException>();
    operation.execute(new CvsExecutionEnvironment(new CvsMessagesAdapter(), CvsExecutionEnvironment.DUMMY_STOPPER, new ErrorProcessor() {
      public void addError(VcsException e) { errors.add(e); }
      public List<VcsException> getErrors() { return errors; }
    }, null, null), false);
    emit("fetch", file.getName(), revision, encode(operation.tryGetFileBytes()), operation.fileNotFound());
  }

  private static Throwable root(Throwable e) { return e.getCause() == null ? e : root(e.getCause()); }
  private static String encode(byte[] bytes) { return bytes == null ? "null" : "=" + Base64.getEncoder().encodeToString(bytes); }
  public static synchronized void emit(Object... row) {
    System.out.println("@" + String.join("\t", Arrays.stream(row).map(String::valueOf).toList()));
  }

  public static class Indicator implements ProgressIndicator {
    public static volatile boolean canceled;
    public void checkCanceled() { if (canceled) throw new ProcessCanceledException(); }
    public void setText2(String text) {}
  }
}
"""

# 替换 IDE 和网络执行边界。分流、对比内容、缓存、条目、备份和协议解析使用生产代码。
EXTRA_SERVICES = {
    "MergeFixture.java": HARNESS,
    "com/intellij/CvsBundle.java": r"""
package com.intellij;
import java.nio.file.*;
import java.util.Properties;
public class CvsBundle {
  public static String message(String key, Object... args) {
    var bundle = new Properties();
    try (var in = Files.newBufferedReader(Path.of(System.getProperty("test.bundle")))) { bundle.load(in); }
    catch (java.io.IOException e) { throw new java.io.UncheckedIOException(e); }
    if (!bundle.containsKey(key)) throw new AssertionError("缺少文案：" + key);
    return java.text.MessageFormat.format(bundle.getProperty(key), args);
  }
}
""",
    "com/intellij/openapi/vfs/VirtualFile.java": STUBS["com/intellij/openapi/vfs/VirtualFile.java"].replace(
        "public String getName()", r"""
        public String getPath() { return file.getPath(); }
        public String getPresentableUrl() { return file.getPath(); }
        public boolean isDirectory() { return file.isDirectory(); }
        public long getTimeStamp() { return file.lastModified(); }
        public String getName()"""),
    "com/intellij/openapi/vfs/ReadonlyStatusHandler.java": r"""
package com.intellij.openapi.vfs;
import com.intellij.openapi.project.Project;
import java.util.Collection;
public class ReadonlyStatusHandler {
  public static class OperationStatus {
    public boolean hasReadonlyFiles() { return "readonly".equals(System.getProperty("test.merge")); }
  }
  public static ReadonlyStatusHandler getInstance(Project project) { return new ReadonlyStatusHandler(); }
  public OperationStatus ensureFilesWritable(Collection<? extends VirtualFile> files) {
    for (var file : files) MergeFixtureBridge.emit("writable", file.getName());
    return new OperationStatus();
  }
}
""",
    # 默认包中的测试入口不能被具名包直接引用。
    "com/intellij/openapi/vfs/MergeFixtureBridge.java": r"""
package com.intellij.openapi.vfs;
import com.intellij.openapi.vcs.merge.MergeProvider;
import java.util.List;
public class MergeFixtureBridge {
  private static Object call(String name, Class<?>[] types, Object... args) {
    try { return Class.forName("MergeFixture").getMethod(name, types).invoke(null, args); }
    catch (java.lang.reflect.InvocationTargetException e) { throw new AssertionError(e.getCause()); }
    catch (ReflectiveOperationException e) { throw new AssertionError(e); }
  }
  public static void emit(Object... row) { call("emit", new Class<?>[]{Object[].class}, (Object)row); }
  public static void merge(List<VirtualFile> files, MergeProvider provider) {
    call("merge", new Class<?>[]{List.class, MergeProvider.class}, files, provider);
  }
  public static VirtualFile[] selection() {
    try { return (VirtualFile[])Class.forName("MergeFixture").getField("selection").get(null); }
    catch (ReflectiveOperationException e) { throw new AssertionError(e); }
  }
  public static void cancel() {
    try { Class.forName("MergeFixture$Indicator").getField("canceled").set(null, true); }
    catch (ReflectiveOperationException e) { throw new AssertionError(e); }
  }
}
""",
    "com/intellij/openapi/vcs/AbstractVcsHelper.java": r"""
package com.intellij.openapi.vcs;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.merge.MergeProvider;
import com.intellij.openapi.vfs.*;
import java.util.List;
public class AbstractVcsHelper {
  public static AbstractVcsHelper getInstance(Project project) { return new AbstractVcsHelper(); }
  public List<VirtualFile> showMergeDialog(List<VirtualFile> files, MergeProvider provider) {
    if ("fail".equals(System.getProperty("test.merge"))) throw new IllegalStateException("merge failed");
    MergeFixtureBridge.merge(files, provider);
    return files;
  }
}
""",
    "com/intellij/cvsSupport2/actions/cvsContext/CvsContextWrapper.java": r"""
package com.intellij.cvsSupport2.actions.cvsContext;
import com.intellij.openapi.vfs.MergeFixtureBridge;
import java.lang.reflect.Proxy;
public class CvsContextWrapper {
  public static CvsContext createCachedInstance(com.intellij.openapi.actionSystem.AnActionEvent event) {
    return (CvsContext)Proxy.newProxyInstance(CvsContext.class.getClassLoader(), new Class<?>[]{CvsContext.class},
      (proxy, method, args) -> method.getName().equals("getSelectedFiles") ? MergeFixtureBridge.selection() : null);
  }
}
""",
    "com/intellij/diff/DiffManager.java": r"""
package com.intellij.diff;
import com.intellij.diff.chains.DiffRequestChain;
import com.intellij.openapi.project.Project;
public class DiffManager {
  public static DiffRequestChain chain;
  public static DiffManager getInstance() { return new DiffManager(); }
  public void showDiff(Project project, DiffRequestChain requests, DiffDialogHints hints) {
    if (Boolean.getBoolean("test.diff.fail")) throw new IllegalStateException("diff failed");
    chain = requests;
  }
}
""",
    "com/intellij/diff/BytesContent.java": r"""
package com.intellij.diff;
public class BytesContent extends com.intellij.diff.contents.DiffContentBase {
  public final byte[] bytes;
  public BytesContent(byte[] bytes) { this.bytes = bytes; }
  public com.intellij.openapi.fileTypes.FileType getContentType() { return null; }
}
""",
    "com/intellij/diff/DiffContentFactory.java": r"""
package com.intellij.diff;
import com.intellij.diff.contents.DiffContent;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class DiffContentFactory {
  public static DiffContentFactory getInstance() { return new DiffContentFactory(); }
  public DiffContent createFromBytes(Project project, byte[] content, VirtualFile file) { return new BytesContent(content); }
}
""",
    "com/intellij/openapi/progress/ProgressIndicator.java": r"""
package com.intellij.openapi.progress;
public interface ProgressIndicator {
  void checkCanceled();
  void setText2(String text);
}
""",
    "com/intellij/openapi/progress/ProgressManager.java": r"""
package com.intellij.openapi.progress;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.util.ThrowableComputable;
public class ProgressManager {
  public static void checkCanceled() {}
  public static ProgressManager getInstance() { return new ProgressManager(); }
  public ProgressIndicator getProgressIndicator() { return null; }
  public <T, E extends Exception> T runProcessWithProgressSynchronously(ThrowableComputable<T, E> process, String title,
                                                                        boolean canBeCanceled, Project project) throws E {
    return process.compute();
  }
}
""",
    "com/intellij/cvsSupport2/CvsVcs2.java": r"""
package com.intellij.cvsSupport2;
import com.intellij.cvsSupport2.cvsExecution.CvsOperationExecutor;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.GetFileContentOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorProcessor;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesAdapter;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vfs.MergeFixtureBridge;
import java.util.List;
public class CvsVcs2 {
  public static Object getKey() { return null; }
  public static CvsOperationExecutor executeQuietOperation(String name, GetFileContentOperation op, Project project) {
    CvsResultEx result = new CvsResultEx();
    var errors = new ErrorProcessor() {
      public void addError(VcsException e) { result.addError(e); }
      public List<VcsException> getErrors() { return result.getErrors(); }
    };
    String cancel = System.getProperty("test.cancel");
    if (cancel != null) result.setIsCanceled();
    if ("indicator".equals(cancel)) MergeFixtureBridge.cancel();
    try {
      op.execute(new CvsExecutionEnvironment(new CvsMessagesAdapter(), CvsExecutionEnvironment.DUMMY_STOPPER, errors, null, project), false);
    }
    catch (Exception e) {
      throw new AssertionError(e);
    }
    if (!op.isLoaded()) result.addError(new VcsException("server details"));
    return new CvsOperationExecutor(result);
  }
}
""",
    "com/intellij/cvsSupport2/cvsExecution/CvsOperationExecutor.java": r"""
package com.intellij.cvsSupport2.cvsExecution;
import com.intellij.openapi.cvsIntegration.CvsResult;
public class CvsOperationExecutor {
  private final CvsResult result;
  public CvsOperationExecutor(CvsResult result) { this.result = result; }
  public CvsResult getResult() { return result; }
}
""",
    "com/intellij/cvsSupport2/connections/CvsRootOnFileSystem.java": r"""
package com.intellij.cvsSupport2.connections;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.RevisionOrDate;
import java.io.File;
public class CvsRootOnFileSystem extends CvsRootProvider {
  private CvsRootOnFileSystem(File file) { super(file, null); }
  public static CvsRootOnFileSystem createMeOn(File file) { return new CvsRootOnFileSystem(file); }
  public String getRepository() { return "test"; }
  public RevisionOrDate getRevisionOrDate() { return RevisionOrDate.EMPTY; }
  public boolean isOffline() { return Boolean.getBoolean("test.offline"); }
}
""",
    "com/intellij/cvsSupport2/cvsoperations/common/LocalPathIndifferentOperation.java": r"""
package com.intellij.cvsSupport2.cvsoperations.common;
import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.connections.CvsRootProvider;
import com.intellij.openapi.diagnostic.Logger;
import com.intellij.openapi.vcs.VcsException;
import java.util.Collection;
import java.util.function.BiPredicate;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.Command;
import org.netbeans.lib.cvsclient.command.CommandAbortedException;
import org.netbeans.lib.cvsclient.event.IMessageListener;
import org.netbeans.lib.cvsclient.file.FileObject;
public abstract class LocalPathIndifferentOperation implements IMessageListener {
  protected static final Logger LOG = Logger.getInstance(LocalPathIndifferentOperation.class);
  public static BiPredicate<Command, IMessageListener> runCommand;
  public static int fetches;
  protected LocalPathIndifferentOperation(CvsEnvironment environment) {}
  protected abstract Collection<CvsRootProvider> getAllCvsRoots();
  protected abstract Command createCommand(CvsRootProvider root, CvsExecutionEnvironment environment);
  protected abstract String getOperationName();
  public abstract boolean runInReadThread();
  protected abstract boolean runInExclusiveLock();
  protected void commandCompleted(boolean success) {}
  public void gotEntry(FileObject file, Entry entry) {}
  public void messageSent(String message, byte[] bytes, boolean error, boolean tagged) {}
  public void binaryMessageSent(byte[] bytes) {}
  public void execute(CvsExecutionEnvironment environment, boolean readAction) throws VcsException, CommandAbortedException {
    fetches++;
    commandCompleted(runCommand.test(createCommand(getAllCvsRoots().iterator().next(), environment), this));
  }
}
""",
    "com/intellij/cvsSupport2/application/CvsEntriesManager.java": SERVICES[
        "com/intellij/cvsSupport2/application/CvsEntriesManager.java"
    ].replace("public void clearAll() {}", """
      public void clearAll() {}
      public void clearCachedEntriesFor(VirtualFile f) {}
      public String getRepositoryFor(VirtualFile f) { return System.getProperty("test.module"); }
    """),
}

BASE = b"\n\ntop\n1\n2\n-f 3\n4\n5\nbottom\n"
BOM = b"\xef\xbb\xbf"


def local(data):
    return data.replace(b"bottom", b"local")


def server(data):
    return data.replace(b"top", b"server")


class MergeProviderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-merge-provider-")
        cls.addClassCleanup(scratch.cleanup)
        temp = Path(scratch.name)
        merge = ROOT / "cvs-plugin/src/com/intellij/cvsSupport2/actions/merge"
        cls.cp = compile_driver(temp / "classes", extra_services=EXTRA_SERVICES, extra_sources=(
            *merge.glob("*.java"), "cvsoperations/cvsContent/GetFileContentOperation.java"))
        cls.lab = Lab(temp / "lab", cls.cp)

        mergeable = {name + ".txt": BASE for name in (
            "clean", "cached", "edited", "crlf", "bom", "no-backup", "no-record", "no-repository")}
        mergeable["no-newline.txt"] = BASE[:-1]
        mergeable["prose.txt"] = BASE.replace(b"3\n", b"see <<<<<<< and\n=======\n")
        mergeable["encoded.txt"] = BASE.replace(b"4", "表示".encode("cp932"))
        cls.work, other = cls.lab.seed("merge", {**mergeable, "conflict.txt": b"base\n", "leftover.txt": BASE})
        (other / "binary.dat").write_bytes(b"\0base")
        cvs("add", "-kb", "binary.dat", cwd=other)
        cvs("commit", "-m", "binary", cwd=other)
        cls.lab.command(cls.work)

        cls.expected = {}
        for name, data in mergeable.items():
            edit(cls.work / name, local(data))
            edit(other / name, server(data))
            cls.expected[name] = (local(data), server(local(data)), server(data))
        for name, mine, theirs in (("conflict.txt", b"local\n", b"server\n"), ("binary.dat", b"\0local", b"\0server"),
                                   ("leftover.txt", BASE.replace(b"3", b"local"), BASE.replace(b"3", b"server"))):
            edit(cls.work / name, mine)
            edit(other / name, theirs)
        cvs("commit", "-m", "remote", cwd=other)
        cls.lab.command(cls.work)
        # 冲突没解决就再次更新。这次能自动合并，条目变为干净合并，旧冲突块仍留在正文。
        edit(other / "leftover.txt", BASE.replace(b"3", b"server").replace(b"top", b"next"))
        cvs("commit", "-m", "next", "leftover.txt", cwd=other)
        edit(cls.work / "leftover.txt", (cls.work / "leftover.txt").read_bytes().replace(b"bottom", b"edited"))
        cls.lab.command(cls.work, "update", "leftover.txt")

        for name, (_, merged, _) in cls.expected.items():
            assert entry(cls.work, name)[2:4] == ["1.2", "Result of merge"], entry(cls.work, name)
            assert (cls.work / name).read_bytes() == merged, name
        assert entry(cls.work, "conflict.txt")[3].startswith("Result of merge+")
        assert entry(cls.work, "leftover.txt")[2:4] == ["1.3", "Result of merge"], entry(cls.work, "leftover.txt")
        assert b"<<<<<<< " in (cls.work / "leftover.txt").read_bytes()
        assert entry(cls.work, "binary.dat")[3].startswith("Result of merge"), entry(cls.work, "binary.dat")

        cls.changed = {"edited.txt": cls.expected["edited.txt"][1] + b"manual edit",
                       "crlf.txt": cls.expected["crlf.txt"][1].replace(b"\n", b"\r\n"),
                       "bom.txt": BOM + cls.expected["bom.txt"][1]}
        for name, data in cls.changed.items():
            (cls.work / name).write_bytes(data)
            cls.expected[name] = (cls.expected[name][0], data, cls.expected[name][2])
        cache = cls.work / "CVS/BaseRevisions"
        cache.mkdir(exist_ok=True)
        (cache / ".#cached.txt.1.2").write_bytes(cls.expected["cached.txt"][2])
        # 旧修订的缓存不能充当当前修订，也不能被查看操作清理。
        (cache / ".#clean.txt.1.1").write_bytes(BASE)
        (cls.work / ".#no-backup.txt.1.1").unlink()
        conflicts = cls.work / "CVS/Conflicts"
        conflicts.write_text("".join(line for line in conflicts.read_text().splitlines(True)
                                     if not line.startswith("no-record.txt;")))
        (cls.lab.repo / "merge/no-repository.txt,v").rename(cls.lab.repo / "merge/no-repository.detached")

    def run_fixture(self, mode, *args, work=None, module="merge", settings=(), unchanged=True):
        work = work or self.work
        before = snapshot(work)
        result = subprocess.run(
            [JBR / "bin/java", "-XX:-UsePerfData", f"-Dcvs.binary={CVS}", f"-Dtest.repo={self.lab.repo}",
             f"-Dtest.module={module}", f"-Dtest.bundle={ROOT / 'cvs-core/resources/messages/CvsBundle.properties'}",
             f"-Djava.io.tmpdir={self.lab.tmp}", *settings, "-cp", self.cp, "MergeFixture", work, mode, *args],
            cwd=work, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        if unchanged:
            self.assertEqual(snapshot(work), before, "查看操作改动了工作区")
        return [line[1:].split("\t") for line in result.stdout.splitlines() if line.startswith("@")]

    @staticmethod
    def named(rows, kind):
        return [row[1] for row in rows if row[0] == kind]

    @staticmethod
    def bytes(value):
        return None if value == "null" else base64.b64decode(value[1:])

    def check_diff(self, rows, name, expected):
        row = next((row for row in rows if row[:2] == ["diff", name]), None)
        self.assertIsNotNone(row, f"没有显示 {name} 的三栏对比：{rows}")
        self.assertEqual(tuple(map(self.bytes, row[2:5])), expected, name)
        self.assertEqual(row[5:], ["Local file before merge (based on 1.1)", "Merged working file on disk",
                                   "Repository revision " + entry(self.work, name)[2], "MERGE_RESULT"])

    def repository_bytes(self, path, revision):
        return subprocess.run([CVS, "-f", "-Q", "-d", self.lab.root, "checkout", "-p", "-r", revision, path],
                              cwd=self.lab.tmp, check=True, stdout=subprocess.PIPE).stdout

    def test_clean_merges_open_in_diff(self):
        names = ["clean.txt", "cached.txt", "no-newline.txt", "encoded.txt", "prose.txt", *self.changed]
        rows = self.run_fixture("action", *names)
        self.assertEqual(self.named(rows, "merge"), [])
        self.assertEqual(self.named(rows, "writable"), [])
        self.assertEqual(self.named(rows, "diff"), names)
        for name in names:
            self.check_diff(rows, name, self.expected[name])
            self.assertEqual(self.repository_bytes("merge/" + name, "1.2"), self.expected[name][2])
        # 打开窗口时不取仓库内容。加载对比页时，有缓存的文件不再请求服务器。
        self.assertIn(["shown", "0"], rows)
        self.assertIn(["fetches", str(len(names) - 1)], rows)
        self.assertEqual([row[1:] for row in rows if row[0] == "status"], [[name, "MERGED"] for name in names])
        # 展示用文本保持旧行为，去掉前缀；正文字节保留前缀。
        self.assertIn(["text", "-f 3"], rows)

    def test_mixed_selection_in_any_order(self):
        names = ["no-backup.txt", "conflict.txt", "clean.txt", "binary.dat", "leftover.txt"]
        for shift in range(len(names)):
            order = names[shift:] + names[:shift]
            with self.subTest(order=order):
                rows = self.run_fixture("action", *order)
                merged = [name for name in order if name in ("conflict.txt", "binary.dat", "leftover.txt")]
                self.assertEqual(self.named(rows, "merge"), merged)
                self.assertEqual(self.named(rows, "writable"), merged)
                self.check_diff(rows, "clean.txt", self.expected["clean.txt"])
                self.assertEqual([row[1:] for row in rows if row[0] == "error"], [
                    ["no-backup.txt", "Could not read the pre-merge backup for no-backup.txt at revision 1.1."]])
                kinds = [row[0] for row in rows]
                self.assertLess(max(i for i, kind in enumerate(kinds) if kind == "merge"), kinds.index("shown"))
                panes = {row[1]: tuple(map(self.bytes, row[2:])) for row in rows if row[0] == "merge"}
                self.assertEqual(panes["conflict.txt"], (b"local", b"", b"server"))
                self.assertEqual(panes["binary.dat"], (b"\0local", None, (self.work / "binary.dat").read_bytes()))

    def test_one_group_failure_keeps_the_other(self):
        for setting, failure, merged in (("-Dtest.merge=fail", ["merge failed"], []), ("-Dtest.merge=readonly", [], []),
                                         ("-Dtest.diff.fail=true", ["diff failed"], ["conflict.txt"])):
            with self.subTest(setting=setting):
                rows = self.run_fixture("action", "clean.txt", "conflict.txt", settings=(setting,))
                self.assertEqual(self.named(rows, "failure"), failure)
                self.assertEqual(self.named(rows, "merge"), merged)
                self.assertEqual(self.named(rows, "diff"), [] if "diff" in setting else ["clean.txt"])

    def test_missing_source_affects_only_that_file(self):
        broken = {"no-backup.txt": "Could not read the pre-merge backup for no-backup.txt at revision 1.1.",
                  "no-record.txt": "Could not determine the pre-merge revision for no-record.txt.",
                  "no-repository.txt": "Could not load repository content for no-repository.txt at revision 1.2. server details"}
        rows = self.run_fixture("action", *broken, "clean.txt")
        self.assertEqual({row[1]: row[2] for row in rows if row[0] == "error"}, broken)
        self.check_diff(rows, "clean.txt", self.expected["clean.txt"])

    def test_missing_working_file(self):
        copy = self.lab.tmp / "missing-work"
        shutil.copytree(self.work, copy)
        (copy / "clean.txt").unlink()
        rows = self.run_fixture("action", "clean.txt", "cached.txt", "conflict.txt", work=copy)
        self.assertEqual(self.named(rows, "error"), ["clean.txt"])
        self.assertEqual(self.named(rows, "merge"), ["conflict.txt"])
        self.check_diff(rows, "cached.txt", self.expected["cached.txt"])

    def test_offline_and_cancel(self):
        prefix = "repository content for clean.txt at revision 1.2"
        for setting, kind, message in (
            ("-Dtest.offline=true", "error", [f"Could not load {prefix}: CVS is offline."]),
            ("-Dtest.cancel=cvs", "error", [f"Loading {prefix} was canceled."]),
            ("-Dtest.cancel=indicator", "canceled", []),
        ):
            with self.subTest(setting=setting):
                rows = self.run_fixture("action", "clean.txt", "cached.txt", settings=(setting,))
                self.assertIn([kind, "clean.txt", *message], rows)
                self.check_diff(rows, "cached.txt", self.expected["cached.txt"])

    def test_platform_entry_keeps_baseline_behavior(self):
        rows = self.run_fixture("provider", "clean.txt", "no-backup.txt", "conflict.txt")
        self.assertEqual(self.named(rows, "merge"), ["clean.txt", "no-backup.txt", "conflict.txt"])

    def test_commit_after_viewing(self):
        copy = self.lab.tmp / "commit-work"
        shutil.copytree(self.work, copy)
        names = ["clean.txt", "edited.txt", "no-newline.txt"]
        self.assertEqual(self.named(self.run_fixture("action", *names, work=copy), "diff"), names)
        cvs("commit", "-m", "merged", *names, cwd=copy)
        for name in names:
            self.assertEqual(entry(copy, name)[2], "1.3")
            self.assertEqual(self.repository_bytes("merge/" + name, "1.3"), self.expected[name][1])

    def test_empty_repository_file(self):
        # 主干仍是 0 字节，把分支内容合并进来后，右栏应为空，不能报取源失败。
        work, other = self.lab.seed("empty", {"empty.txt": b"", "other.txt": b""})
        cvs("tag", "-b", "FEATURE", cwd=other)
        cvs("update", "-r", "FEATURE", cwd=other)
        edit(other / "empty.txt", b"feature\n")
        cvs("commit", "-m", "feature", cwd=other)
        self.lab.command(work, "join", "FEATURE", "empty.txt")
        self.assertEqual(entry(work, "empty.txt")[2:4], ["1.1", "Result of merge"])
        rows = self.run_fixture("action", "empty.txt", work=work, module="empty")
        self.assertEqual(self.named(rows, "error"), [])
        row = next(row for row in rows if row[0] == "diff")
        self.assertEqual(tuple(map(self.bytes, row[2:5])), (b"", b"feature\n", b""))

    def test_checkout_bytes_match_cvs(self):
        texts = {"empty": b"", "newline": b"\n", "newlines": b"\n\n\n", "leading": b"\n\ntext\n", "prefix": b"-f value\n-f \n",
                 "prefix-tail": b"\n-f value", "tail": b"a\nb", "crlf": b"\r\na\r\nb\r\n", "crlf-tail": b"a\r\nb", "cr": b"a\rb\r",
                 "cp932": "表示\n予約".encode("cp932"), "invalid": b"\xff\xfe\x80\n\xc3", "vers": b"VERS: 9.9\n", "long": b"x" * 20000 + b"\ny"}
        work, other = self.lab.seed("formats", {**texts, "dead": b"dead\n"})
        for name, data in (("binary-empty", b""), ("binary", b"\n\0\xff\r\n-f x")):
            (other / name).write_bytes(data)
            cvs("add", "-kb", name, cwd=other)
            texts[name] = data
        cvs("remove", "-f", "dead", cwd=other)
        cvs("commit", "-m", "binary and dead", cwd=other)
        args = [value for name in texts for value in (name, "1.1")] + ["dead", "1.1", "dead", "1.2", "empty", "1.9"]
        rows = [row[1:] for row in self.run_fixture("fetch", *args, work=work, module="formats") if row[0] == "fetch"]
        got = {(name, revision): (self.bytes(data), missing) for name, revision, data, missing in rows}
        for name, data in {**texts, "dead": b"dead\n"}.items():
            with self.subTest(name=name):
                self.assertEqual(self.repository_bytes("formats/" + name, "1.1"), data)
                self.assertEqual(got[name, "1.1"], (data, "false"))
        # 已删除的修订和不存在的修订都没有 VERS 标志。
        self.assertEqual(got["dead", "1.2"], (None, "true"))
        self.assertEqual(got["empty", "1.9"], (None, "true"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
