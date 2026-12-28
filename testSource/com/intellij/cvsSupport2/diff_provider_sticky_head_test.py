"""用本机 GNU CVS 真实临时仓核对 CvsDiffProvider 的“最新仓库版本”（issue #9）。

工作副本全部由 cvs 命令建立，Entries 由 cvs 自己写。每个工作副本里的每个文件都走真实的插件命令、解析器和
CvsDiffProvider，结果与 cvs status、cvs -n update 和同样参数的全新检出逐项对照。
设 CVS_BINARY 可换用其他版本的 cvs。
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True

from checkin_integration_test import CVS, JBR, SRC_ROOT, STUBS as CHECKIN_STUBS, build_platform_cp

APPLICATION = "com/intellij/openapi/application/ApplicationManager.java"
ENTRIES = "com/intellij/cvsSupport2/application/CvsEntriesManager.java"


def replaced(source, old, new):
    assert source.count(old) == 1, old
    return source.replace(old, new)


STUBS = {
    **CHECKIN_STUBS,
    APPLICATION: replaced(
        CHECKIN_STUBS[APPLICATION], 'case "isDisposed" -> false;',
        'case "isDisposed" -> false;\n'
        '      case "executeOnPooledThread" -> { Thread t = new Thread((Runnable)a[0]); t.setDaemon(true); t.start(); yield null; }\n'
        '      case "invokeAndWait" -> throw new AssertionError("同步等待界面线程");'),
    # 与 CvsInfo 一致：返回相对仓库根的路径；连接套上生产代码的 ConnectionWrapper，取消才走真实路径。
    ENTRIES: replaced(replaced(replaced(
        CHECKIN_STUBS[ENTRIES], "return CvsUtil.loadRepositoryFrom(CvsVfsUtil.getFileFor(parent));",
        "return CvsUtil.getRepositoryFor(CvsVfsUtil.getFileFor(parent));"),
        "public IConnection createConnection(ReadWriteStatistics s) { return new LocalCvsConnection(repo); }",
        "public IConnection createConnection(ReadWriteStatistics s) {\n"
        "      return new com.intellij.cvsSupport2.connections.ConnectionWrapper(new LocalCvsConnection(repo), s,\n"
        "        com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsListenerWithProgress.createOnProgress());\n"
        "    }"),
        "public CvsLoginWorker getLoginWorker(Project p) { return null; }",
        "public CvsLoginWorker getLoginWorker(Project p) {\n"
        "      return new CvsLoginWorker() {\n"
        "        public boolean promptForPassword() { throw new AssertionError(\"不应弹出登录框\"); }\n"
        "        public com.intellij.util.ThreeState silentLogin(boolean force) { return com.intellij.util.ThreeState.YES; }\n"
        "        public void goOffline() {}\n"
        "      };\n"
        "    }"),
    "com/intellij/openapi/progress/ProgressManager.java": """
package com.intellij.openapi.progress;
public class ProgressManager {
  private static final ProgressManager INSTANCE = new ProgressManager();
  public static volatile ProgressIndicator indicator;
  public static ProgressManager getInstance() { return INSTANCE; }
  public ProgressIndicator getProgressIndicator() { return indicator; }
  public static void checkCanceled() {
    if (indicator != null && indicator.isCanceled()) throw new ProcessCanceledException();
  }
}
""",
    "LatestRevisionFixture.java": """
import com.intellij.cvsSupport2.CvsDiffProvider;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.util.IoVirtualFile;
import com.intellij.openapi.progress.ProgressIndicator;
import com.intellij.openapi.progress.ProgressManager;
import com.intellij.openapi.vcs.diff.ItemLatestState;
import java.io.File;
import java.lang.reflect.Proxy;
import java.nio.file.*;
import java.util.concurrent.atomic.AtomicBoolean;

public class LatestRevisionFixture {
  // 每行：cvs 程序 <tab> 取消方式 <tab> 文件
  public static void main(String[] args) throws Exception {
    for (String line : Files.readAllLines(Path.of(args[0]))) {
      String[] query = line.split("\\t");
      System.setProperty("cvs.binary", query[0]);
      AtomicBoolean canceled = new AtomicBoolean(query[1].equals("before"));
      ProgressManager.indicator = (ProgressIndicator)Proxy.newProxyInstance(
        LatestRevisionFixture.class.getClassLoader(), new Class<?>[]{ProgressIndicator.class},
        (proxy, method, arguments) -> method.getName().equals("isCanceled") ? canceled.get() : null);
      if (query[1].equals("during")) {
        new Thread(() -> {
          try { Thread.sleep(500); } catch (InterruptedException ignored) {}
          canceled.set(true);
        }).start();
      }
      CvsEntriesManager.getInstance().reset();
      String result;
      try {
        ItemLatestState state = new CvsDiffProvider(null).getLastRevision(new IoVirtualFile(new File(query[2])));
        result = state == null ? "null" : state.getNumber().asString() + "|" + state.isItemExists() + "|" + state.isDefaultHead();
      }
      catch (Throwable e) {
        result = e.getClass().getSimpleName();
        if (!result.equals("ProcessCanceledException")) e.printStackTrace();
      }
      System.out.println("RESULT\\t" + result);
    }
    System.exit(0);
  }
}
""",
}

# 只在“比较”用例里放到类路径最前面：平台的 DiffActionExecutor 用真实类，它依赖的界面服务换成最小替身。
COMPARE_STUBS = {
    "com/intellij/openapi/fileEditor/FileEditorManager.java": """
package com.intellij.openapi.fileEditor;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class FileEditorManager {
  public static FileEditorManager getInstance(Project project) { return new FileEditorManager(); }
  public FileEditor getSelectedEditor(VirtualFile file) { return null; }
}
""",
    "com/intellij/openapi/application/ModalityState.java": """
package com.intellij.openapi.application;
public class ModalityState {
  public static final ModalityState NON_MODAL = new ModalityState();
  public static ModalityState defaultModalityState() { return NON_MODAL; }
}
""",
    "com/intellij/openapi/wm/StatusBar.java": """
package com.intellij.openapi.wm;
import com.intellij.openapi.project.Project;
public interface StatusBar {
  final class Info { public static void set(String text, Project project) {} }
}
""",
    "com/intellij/diff/DiffManager.java": """
package com.intellij.diff;
import com.intellij.diff.chains.DiffRequestChain;
import com.intellij.openapi.project.Project;
public class DiffManager {
  public static DiffRequestChain shown;
  public static DiffManager getInstance() { return new DiffManager(); }
  public void showDiff(Project project, DiffRequestChain chain, DiffDialogHints hints) { shown = chain; }
}
""",
    "com/intellij/diff/DiffRequestFactory.java": """
package com.intellij.diff;
import com.intellij.openapi.vfs.VirtualFile;
public class DiffRequestFactory {
  public static DiffRequestFactory getInstance() { return new DiffRequestFactory(); }
  public String getTitle(VirtualFile file) { return file.getName(); }
}
""",
    "com/intellij/diff/DiffContentFactory.java": """
package com.intellij.diff;
import com.intellij.diff.contents.*;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import java.lang.reflect.Proxy;
public class DiffContentFactory {
  public static String remote;
  public static DiffContentFactory getInstance() { return new DiffContentFactory(); }
  public EmptyContent createEmpty() { remote = "<empty>"; return new EmptyContent(); }
  public DiffContent create(Project project, VirtualFile file) { return content(DiffContent.class); }
  static <T> T content(Class<T> type) {
    return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type}, (p, m, a) -> null));
  }
}
""",
    "com/intellij/diff/DiffContentFactoryEx.java": """
package com.intellij.diff;
import com.intellij.diff.contents.*;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FilePath;
import java.nio.charset.StandardCharsets;
public class DiffContentFactoryEx extends DiffContentFactory {
  public static DiffContentFactoryEx getInstanceEx() { return new DiffContentFactoryEx(); }
  public DiffContent createFromBytes(Project project, byte[] content, FilePath path) {
    remote = new String(content, StandardCharsets.UTF_8).lines().findFirst().orElse("");
    return content(DiffContent.class);
  }
}
""",
    "com/intellij/openapi/vcs/changes/ChangeListManager.java": """
package com.intellij.openapi.vcs.changes;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FileStatus;
import com.intellij.openapi.vfs.VirtualFile;
public class ChangeListManager {
  public static ChangeListManager getInstance(Project project) { return new ChangeListManager(); }
  public FileStatus getStatus(VirtualFile file) { return FileStatus.MODIFIED; }
}
""",
    "com/intellij/openapi/vcs/actions/VcsContextFactory.java": """
package com.intellij.openapi.vcs.actions;
import com.intellij.cvsSupport2.util.IoVirtualFile;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
public interface VcsContextFactory {
  final class SERVICE { public static VcsContextFactory getInstance() { return VcsContextFactory.getInstance(); } }
  static VcsContextFactory getInstance() { return new VcsContextFactory() {}; }
  default FilePath createFilePathOn(VirtualFile file) { return createFilePathOn(new File(file.getPath())); }
  default FilePath createFilePathOn(File file) {
    return (FilePath)Proxy.newProxyInstance(VcsContextFactory.class.getClassLoader(), new Class<?>[]{FilePath.class}, (p, m, a) ->
      switch (m.getName()) {
        case "getIOFile" -> file;
        case "getName" -> file.getName();
        case "getPath" -> file.getPath();
        case "getCharset" -> StandardCharsets.UTF_8;
        case "getVirtualFile" -> new IoVirtualFile(file);
        default -> null;
      });
  }
}
""",
    "com/intellij/vcsUtil/VcsUtil.java": """
package com.intellij.vcsUtil;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vcs.actions.VcsContextFactory;
import com.intellij.openapi.vfs.VirtualFile;
public class VcsUtil {
  public static FilePath getFilePath(VirtualFile file) { return VcsContextFactory.getInstance().createFilePathOn(file); }
}
""",
    "CompareFixture.java": """
import com.intellij.cvsSupport2.CvsDiffProvider;
import com.intellij.cvsSupport2.util.IoVirtualFile;
import com.intellij.diff.*;
import com.intellij.diff.chains.*;
import com.intellij.openapi.fileTypes.FileType;
import com.intellij.openapi.fileTypes.PlainTextFileType;
import com.intellij.openapi.progress.ProgressIndicator;
import com.intellij.openapi.progress.ProgressManager;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.util.UserDataHolderBase;
import com.intellij.openapi.vcs.actions.DiffActionExecutor;
import java.io.File;
import java.lang.reflect.Proxy;
import java.nio.file.*;

public class CompareFixture {
  static <T> T proxy(Class<T> type) {
    return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type},
      (p, m, a) -> m.getReturnType() == boolean.class ? (Object)false : m.getReturnType() == String.class ? "" : null));
  }
  static class LocalFile extends IoVirtualFile {
    LocalFile(File file) { super(file); }
    @Override public boolean isInLocalFileSystem() { return true; }
    @Override public FileType getFileType() { return PlainTextFileType.INSTANCE; }
  }
  // 与“与最新仓库版本比较”动作相同的入口，一直执行到平台取完仓库侧内容。
  public static void main(String[] args) throws Exception {
    Project project = proxy(Project.class);
    ProgressIndicator indicator = proxy(ProgressIndicator.class);
    ProgressManager.indicator = indicator;
    for (String line : Files.readAllLines(Path.of(args[0]))) {
      String[] query = line.split("\t");
      System.setProperty("cvs.binary", query[0]);
      DiffContentFactory.remote = null;
      String result;
      new DiffActionExecutor.DeletionAwareExecutor(
        new CvsDiffProvider(project), new LocalFile(new File(query[2])), project, null).showDiff();
      try {
        ((DiffRequestProducer)DiffManager.shown.getRequests().get(0)).process(new UserDataHolderBase(), indicator);
        result = DiffContentFactory.remote;
      }
      catch (DiffRequestProducerException e) {
        result = "LOAD FAILED: " + e.getMessage();
        if (e.getCause() != null) e.printStackTrace();
      }
      System.out.println("RESULT\t" + result);
    }
    System.exit(0);
  }
}
""",
}

ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("CVS")}, "LC_ALL": "C", "TZ": "UTC"}
UNKNOWN = "null"
MARKER = "local-edit-must-not-be-sent"
# 服务器在 Directory 之后单独一行给出仓库路径，其余请求都是一行。
REQUESTS = {"Root", "Valid-responses", "valid-requests", "UseUnchanged", "Directory", "Sticky", "Entry", "Unchanged",
            "Argument", "status", "log", "rlog"}


def run(*args, cwd, check=True):
    result = subprocess.run([CVS, "-f", *map(str, args)], cwd=cwd, env=ENV, capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError(f"cvs {args}: {result.stdout}{result.stderr}")
    return result.stdout + result.stderr


class Lab:
    """一个真实仓库和一组检出方式不同、随后变旧的工作副本。"""

    def __init__(self, tmp):
        self.tmp = tmp
        self.repo = tmp / "repo"
        self.copies = {}
        self.stamp = time.time() - 100000
        self.build()

    def put(self, path, text):
        self.stamp -= 10
        path.write_text(text + "\n" + "unchanged\n" * 8, encoding="utf-8")
        os.utime(path, (self.stamp, self.stamp))

    def checkout(self, name, *selector):
        run("-d", self.repo, "checkout", "-d", name, *selector, "mod", cwd=self.tmp)
        self.copies[name] = selector
        return self.tmp / name

    def clone(self, source, *names):
        """状态完全相同的工作副本直接复制，省去 cvs 检出后等待下一秒的时间。"""
        for name in names:
            shutil.copytree(self.tmp / source, self.tmp / name)
            self.copies[name] = self.copies[source]

    def commit(self, work, text, *names, revision=()):
        for name in names:
            self.put(work / name, f"{name} {text}")
        run("commit", "-m", text, *revision, *names, cwd=work)

    def vendor(self, text, tag):
        source = self.tmp / "vendor"
        source.mkdir(exist_ok=True)
        for name in ("imported.txt", "imported-then-trunk.txt"):
            self.put(source / name, f"{name} {text}")
        run("-d", self.repo, "import", "-m", text, "mod", "VENDOR", tag, cwd=source)

    def build(self):
        run("-d", self.repo, "init", cwd=self.tmp)
        self.vendor("v1", "V1")
        main = self.checkout("main")
        (main / "dir one").mkdir()
        run("add", "dir one", cwd=main)
        old = ["trunk.txt", "major.txt", "same.txt", "with space.txt", "deleted.txt", "dir one/nested file.txt"]
        for name in old:
            self.put(main / name, f"{name} base")
            run("add", (main / name).name, cwd=(main / name).parent)
        run("commit", "-m", "base", cwd=main)
        for i in range(2, 21, 2):  # trunk.txt 上依次为 1.1.0.2 … 1.1.0.20
            run("tag", "-b", f"B{i}", cwd=main)
        run("tag", "-b", "DEAD", cwd=main)
        run("tag", "REL", cwd=main)
        run("tag", "MOVED", cwd=main)
        date = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
        time.sleep(1.1)

        for name, *selector in (("old",), ("head", "-r", "HEAD"), ("major-1", "-r", "1"), ("fixed", "-r", "1.1"),
                                ("tag", "-r", "REL"), ("missing-tag", "-r", "MOVED"), ("date", "-D", date),
                                ("branch", "-r", "B2"), ("empty-branch", "-r", "B4"), ("branch-20", "-r", "B20"),
                                ("dead-branch", "-r", "DEAD")):
            self.checkout(name, *selector)
        self.clone("old", "edited", "touched", "lost", "removed", "merged", "added")
        self.clone("branch", "branch-removed", "branch-added")
        self.clone("dead-branch", "branch-edited")

        writer = self.checkout("branch-writer", "-r", "B2")
        names = ["trunk.txt", "with space.txt", "imported.txt", "dir one/nested file.txt"]
        self.commit(writer, "branch 1", *names)
        self.checkout("numeric-branch", "-r", "1.1.2")
        self.commit(writer, "branch 2", *names)
        self.commit(writer, "branch 3", "trunk.txt")
        self.commit(self.checkout("branch-20-writer", "-r", "B20"), "branch 20", "trunk.txt")
        dead = self.checkout("dead-writer", "-r", "DEAD")
        self.commit(dead, "before delete", "trunk.txt", "with space.txt", "imported.txt")
        self.checkout("numeric-dead-branch", "-r", "1.1.22")
        run("remove", "-f", "trunk.txt", "with space.txt", "imported.txt", cwd=dead)
        run("commit", "-m", "delete", cwd=dead)

        # 主干上的本地状态要在仓库变化之前做好。
        for name in ("edited", "merged", "branch-edited"):
            for path in self.files(self.tmp / name):
                self.put(path, MARKER)
        for path in self.files(self.tmp / "touched"):
            os.utime(path, (self.stamp, self.stamp))
        for path in self.files(self.tmp / "lost"):
            path.unlink()
        run("remove", "-f", cwd=self.tmp / "removed")
        run("remove", "-f", cwd=self.tmp / "branch-removed")

        for name in ("added", "branch-added"):
            work = self.tmp / name
            for path in ("new.txt", "new gone.txt", "late.txt", "late gone.txt"):
                self.put(work / path, MARKER)
                run("add", path, cwd=work)
            (work / "new gone.txt").unlink()
            (work / "late gone.txt").unlink()

        self.commit(main, "trunk 2", "trunk.txt", "with space.txt", "imported-then-trunk.txt", "dir one/nested file.txt")
        self.commit(main, "major", "major.txt", revision=("-r", "2.1"))
        run("remove", "-f", "deleted.txt", cwd=main)
        for name in ("late.txt", "late gone.txt"):
            self.put(main / name, name)
            run("add", name, cwd=main)
        run("commit", "-m", "delete and add", cwd=main)
        self.vendor("v2", "V2")
        run("tag", "-d", "MOVED", cwd=main)

        merged = self.tmp / "merged"
        # 改动在另一处时干净合并，其余文件留下冲突标记；冲突后又保存过的文件状态不同。
        with (merged / "with space.txt").open("w") as file:
            file.write("with space.txt base\n" + "unchanged\n" * 8 + MARKER + "\n")
        run("update", cwd=merged, check=False)
        os.utime(merged / "trunk.txt", (self.stamp, self.stamp))
        revived = self.checkout("revived")
        self.put(revived / "deleted.txt", MARKER)
        run("add", "deleted.txt", cwd=revived)
        dead_revived = self.checkout("dead-branch-revived", "-r", "DEAD")
        self.put(dead_revived / "trunk.txt", MARKER)
        run("add", "trunk.txt", cwd=dead_revived)
        # 重新新增后，工作文件又丢失。
        self.clone("revived", "revived-lost")
        self.clone("dead-branch-revived", "dead-branch-revived-lost")
        (self.tmp / "revived-lost/deleted.txt").unlink()
        (self.tmp / "dead-branch-revived-lost/trunk.txt").unlink()

    @staticmethod
    def files(work):
        return [p for p in work.rglob("*") if p.is_file() and "CVS" not in p.relative_to(work).parts]

    def controlled(self, name):
        """cvs 自己写进 Entries 的文件，路径相对工作副本。"""
        work = self.tmp / name
        result = {}
        for entries in sorted(work.rglob("CVS/Entries")):
            for line in entries.read_text().splitlines():
                if line.startswith("/"):
                    fields = line.split("/")
                    result[(entries.parent.parent / fields[1]).relative_to(work).as_posix()] = fields[2]
        return result

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for name in self.copies
                for p in (self.tmp / name).rglob("*") if p.is_file()}


def cvs_status(work):
    """文件名 -> (状态, 仓库修订)；工作副本里没有同名文件。"""
    blocks = re.findall(r"^File: (?:no file )?(.*?)\s*\tStatus: (.*)\n[\s\S]*?Repository revision:\s+(\d[\d.]*|No revision control file)",
                        run("status", cwd=work, check=False), re.M)
    return {name: (status, "" if revision.startswith("No") else revision) for name, status, revision in blocks}


def cvs_update(name, output):
    """cvs -n update 里提到这个文件的行，去掉合并过程信息。"""
    mention = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w,])")
    return " / ".join(line for line in output if mention.search(line) and not line.startswith(("RCS file", "Merging")))


class LatestRevisionTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-latest-revision-")
        cls.addClassCleanup(scratch.cleanup)
        cls.tmp = Path(scratch.name).resolve()
        cls.classes = cls.tmp / "classes"
        sources = cls.write_sources("src", STUBS) + [SRC_ROOT / "cvs-plugin/src/com/intellij/cvsSupport2" / name for name in (
            "CvsDiffProvider.java", "CvsUtil.java", "cvsstatuses/CvsStatusProvider.java",
            "cvsoperations/common/CvsCommandOperation.java", "cvsoperations/javacvsSpecificImpls/AdminWriterOnCache.java",
            "cvsoperations/common/LocalPathIndifferentOperation.java", "cvsoperations/cvsLog/LocalPathIndifferentLogOperation.java")]
        cls.cp = cls.compile(cls.classes, build_platform_cp(), sources)
        lab = cls.tmp / "lab"
        lab.mkdir()
        cls.lab = Lab(lab)

    @classmethod
    def write_sources(cls, directory, stubs):
        paths = []
        for rel, code in stubs.items():
            path = cls.tmp / directory / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(code, encoding="utf-8")
            paths.append(path)
        return paths

    @staticmethod
    def compile(target, cp, sources):
        subprocess.run([str(JBR / "bin/javac"), "--release", "17", "-encoding", "UTF-8", "-nowarn",
                        "-cp", cp, "-d", str(target), *map(str, sources)], check=True)
        return os.pathsep.join((str(target), cp))

    def query(self, *queries, fixture="LatestRevisionFixture", cp=None):
        """每项是 (cvs 程序, 取消方式, 文件)，在同一个 JVM 里依次执行。"""
        script = self.tmp / "queries.txt"
        script.write_text("".join(f"{binary}\t{cancel}\t{path}\n" for binary, cancel, path in queries), encoding="utf-8")
        result = subprocess.run(
            [str(JBR / "bin/java"), "-XX:-UsePerfData", "-Dfile.encoding=UTF-8", f"-Djava.io.tmpdir={self.tmp}",
             f"-Didea.system.path={self.tmp}", f"-Didea.home.path={self.tmp}", "-cp", cp or self.cp, fixture, str(script)],
            cwd=self.tmp, env=ENV, capture_output=True, text=True, timeout=110)
        answers = [line.split("\t")[1] for line in result.stdout.splitlines() if line.startswith("RESULT\t")]
        self.assertEqual(len(queries), len(answers), result.stdout + result.stderr)
        self.errors = result.stderr
        return answers

    def script(self, name, body):
        path = self.tmp / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return path

    def fake_server(self, name, status, log="error  \n"):
        """正常握手，然后按给定内容应答，只用来造真实 cvs 给不出的异常应答。"""
        for command, answer in (("status", status), ("log", log)):
            (self.tmp / f"{name}-{command}").write_text(answer, encoding="utf-8")
        return self.script(name, f"""
while IFS= read -r line; do
  case "$line" in
    valid-requests) printf 'Valid-requests Root Valid-responses valid-requests UseUnchanged Directory Entry Unchanged Argument status log rlog\\nok\\n';;
    status) cat '{self.tmp / name}-status'; exit;;
    log|rlog) cat '{self.tmp / name}-log'; exit;;
  esac
done
""")

    def test_matches_cvs(self):
        """所有检出方式 × 所有文件。"""
        lab = self.lab
        fresh = {}
        for selector in set(lab.copies.values()):
            target = f"fresh{len(fresh)}"
            run("-d", lab.repo, "checkout", "-d", target, *selector, "mod", cwd=lab.tmp, check=False)
            fresh[selector] = lab.controlled(target)
        cases = [(name, path, working) for name in sorted(lab.copies) for path, working in lab.controlled(name).items()]
        before = lab.snapshot()
        wire = self.tmp / "wire"
        recorder = self.script("recorder", f"tee -a '{wire}' | '{CVS}' \"$@\"\n")
        answers = self.query(*((recorder, "", lab.tmp / name / path) for name, path, _ in cases))
        self.assertTrue(lab.snapshot() == before, "工作副本、Entries 或时间戳被改动")

        differences = []
        seen = set()
        print("\n检出 | 文件 | Entries 修订 | cvs status | cvs -n update | 全新检出 | 插件（修订|存在|未知）")
        statuses = {name: cvs_status(lab.tmp / name) for name in lab.copies}
        updates = {name: run("-n", "update", cwd=lab.tmp / name, check=False).splitlines() for name in lab.copies}
        for (name, path, working), answer in zip(cases, answers):
            file = Path(path).name
            status, revision = statuses[name][file]
            seen.add(status)
            update = cvs_update(file, updates[name])
            checked_out = fresh[lab.copies[name]].get(path)
            # 仓库里没有对应修订时没有可用的修订号，沿用本地条目的。
            expected = f"{revision or working}|{str(checked_out is not None).lower()}|false"
            print(name, path, working, f"{status} {revision or '-'}", update or "-", checked_out or "-", answer, sep=" | ")
            if checked_out is not None:
                self.assertEqual(revision, checked_out, f"{name}/{path}: cvs status 与全新检出不一致")
            if re.search(r"no longer in the repository|not \(any longer\) pertinent", update):
                self.assertIsNone(checked_out, f"{name}/{path}: cvs -n update 与全新检出不一致")
            if answer != expected:
                differences.append(f"{name}/{path}: {status}, 应为 {expected}，实际 {answer}")
        print(f"共 {len(cases)} 项，出现的状态：{sorted(seen)}")
        self.assertEqual([], differences)
        # 场景没造出来时不能算通过。
        self.assertLessEqual({"Up-to-date", "Needs Patch", "Needs Merge", "Needs Checkout", "Locally Modified", "Locally Added",
                              "Locally Removed", "Entry Invalid", "Unresolved Conflict", "File had conflicts on merge"}, seen)
        self.check_requests(wire.read_text(encoding="utf-8"))

    def check_requests(self, wire):
        names = set()
        lines = iter(wire.splitlines())
        for line in lines:
            verb = line.split(" ")[0]
            self.assertIn(verb, REQUESTS, line)
            names.add(verb)
            if verb == "Directory":
                next(lines)
        self.assertLessEqual({"Unchanged", "Sticky", "status", "log"}, names)
        self.assertNotIn(MARKER, wire)

    def test_directory_is_not_queried(self):
        self.assertEqual([UNKNOWN], self.query(("/nonexistent/cvs", "", self.lab.tmp / "old/dir one")))

    def test_failures_are_not_reported_as_deleted(self):
        old = self.lab.tmp / "old"
        head = "M File: trunk.txt        \tStatus: "
        revision = "M    Repository revision:\t1.2\t/repo/mod/trunk.txt,v\n"
        servers = {
            "offline": "/nonexistent/cvs",
            "closed": self.script("closed", "exit 1\n"),
            "error": self.fake_server("error", "E cvs [status aborted]: failed\nerror  \n"),
            "error after output": self.fake_server("late-error", f"{head}Needs Patch\n{revision}error  \n"),
            "cut off": self.fake_server("cut-off", f"{head}Needs Patch\n{revision}"),
            "unparsable": self.fake_server("unparsable", "M nothing useful\nok\n"),
            "no revision line": self.fake_server("no-revision", f"{head}Needs Patch\nok\n"),
            "unknown revision": self.fake_server("odd-revision", f"{head}Needs Patch\nM    Repository revision:\tnone\nok\n"),
            "state unavailable": self.fake_server("no-state", f"{head}Entry Invalid\n{revision}ok\n"),
            "state missing": self.fake_server("empty-log", f"{head}Entry Invalid\n{revision}ok\n", "ok\n"),
        }
        answers = self.query(*((binary, "", old / "trunk.txt") for binary in servers.values()))
        self.assertEqual(dict.fromkeys(servers, UNKNOWN), dict(zip(servers, answers)), self.errors)

    def test_missing_repository_file(self):
        """修订文件被直接删掉时按 cvs status 报不存在；整个目录读不了属于命令失败。"""
        lab = Path(tempfile.mkdtemp(dir=self.tmp))
        repo, seed = lab / "repo", lab / "seed"
        seed.mkdir()
        (seed / "vanished.txt").write_text("vanished")
        run("-d", repo, "init", cwd=lab)
        for module in ("mod", "gone"):
            run("-d", repo, "import", "-m", "v1", module, "V", "R", cwd=seed)
            run("-d", repo, "checkout", module, cwd=lab)
        (repo / "mod/vanished.txt,v").unlink()
        shutil.rmtree(repo / "gone")
        paths = [lab / "mod/vanished.txt", lab / "gone/vanished.txt"]
        self.assertEqual(["1.1.1.1|false|false", UNKNOWN], self.query(*((CVS, "", path) for path in paths)))

    def test_repository_root_checkout(self):
        """直接检出仓库根目录时 CVS/Repository 是“.”。"""
        lab = Path(tempfile.mkdtemp(dir=self.tmp))
        repo = lab / "repo"
        run("-d", repo, "init", cwd=lab)
        for name in ("old", "work"):
            run("-d", repo, "checkout", "-d", name, ".", cwd=lab)
        work = lab / "work"
        for name in ("changed.txt", "deleted.txt"):
            (work / name).write_text("base")
            run("add", name, cwd=work)
        run("commit", "-m", "base", cwd=work)
        run("update", cwd=lab / "old")
        run("remove", "-f", "deleted.txt", cwd=work)
        run("commit", "-m", "delete", cwd=work)
        run("commit", "-f", "-m", "change", "changed.txt", cwd=work)
        self.assertEqual({"changed.txt": ("Needs Patch", "1.2"), "deleted.txt": ("Entry Invalid", "1.2")},
                         {name: cvs_status(lab / "old")[name] for name in ("changed.txt", "deleted.txt")})
        run("tag", "T", "changed.txt", cwd=work)
        run("-d", repo, "checkout", "-d", "tagged", "-r", "T", ".", cwd=lab)
        run("tag", "-d", "T", "changed.txt", cwd=work)
        self.assertEqual(["1.2|true|false", "1.2|false|false", "1.2|false|false"], self.query(
            *((CVS, "", lab / name) for name in ("old/changed.txt", "old/deleted.txt", "tagged/changed.txt"))))

    def broken_server(self, name, after, line, replacement="error  "):
        """真实服务器，只在出现 after 之后把等于或包含 line 的那一行换掉；请求记在 <name>.wire。"""
        relay = self.tmp / f"{name}.py"
        relay.write_text(f"""import sys
seen = False
for line in iter(sys.stdin.buffer.readline, b""):
    seen = seen or line.startswith({after.encode()!r})
    hit = seen and (line == b"ok\\n" if {line!r} == "ok" else {line.encode()!r} in line)
    sys.stdout.buffer.write({replacement.encode()!r} + b"\\n" if hit else line)
    sys.stdout.buffer.flush()
""", encoding="utf-8")
        return self.script(name, f"tee -a '{self.tmp / name}.wire' | '{CVS}' \"$@\" | '{sys.executable}' '{relay}'\n")

    def test_platform_compare(self):
        """走平台“与最新仓库版本比较”的真实入口，直到取完仓库侧内容。"""
        cp = self.compile(self.tmp / "compare-classes", self.cp, self.write_sources("compare-src", COMPARE_STUBS))
        lab = self.lab.tmp
        branch, dead = lab / "branch/trunk.txt", lab / "dead-branch/trunk.txt"
        servers = {
            "status-fails": (self.broken_server("status-fails", "M File: ", "ok"), branch),
            "status-garbled": (self.broken_server("status-garbled", "M File: ", "Repository revision:", "M garbled"), branch),
            "log-fails": (self.broken_server("log-fails", "M total revisions: ", "ok"), dead),
        }
        recorder = self.script("compare-recorder", f"tee -a '{self.tmp}/normal.wire' | '{CVS}' \"$@\"\n")
        answers = self.query((recorder, "", branch), (CVS, "", dead), ("/nonexistent/cvs", "", branch),
                             *((server, "", path) for server, path in servers.values()), fixture="CompareFixture", cp=cp)
        print("\n平台比较：", *answers, sep="\n  ")
        self.assertEqual(["trunk.txt branch 3", "<empty>"], answers[:2], self.errors)
        for answer in answers[2:]:
            self.assertRegex(answer, "^LOAD FAILED: ", self.errors)
        fetch = r"(?m)^(co|export|update)$"
        self.assertRegex((self.tmp / "normal.wire").read_text(encoding="utf-8"), fetch)
        for name in servers:
            wire = (self.tmp / f"{name}.wire").read_text(encoding="utf-8")
            self.assertIn("status", wire.splitlines())
            self.assertNotRegex(wire, fetch, "查询失败后仍去取内容")

    def test_pasted_log_in_message(self):
        """提交说明里粘贴的旧日志不能改变修订是否已删除的判断。"""
        lab = Path(tempfile.mkdtemp(dir=self.tmp))
        repo = lab / "repo"
        run("-d", repo, "init", cwd=lab)
        seed = lab / "seed"
        seed.mkdir()
        (seed / "dead.txt").write_text("base")
        run("-d", repo, "import", "-m", "v1", "mod", "V", "R", cwd=seed)
        for name in ("old", "writer"):
            run("-d", repo, "checkout", "-d", name, "mod", cwd=lab)
        pasted = "Earlier history:\ndate: 2003/01/11 17:56:27;  author: tom;  state: {};  lines: +1 -1\nend"
        for name in ("old", "writer"):  # 双方各自新增同名文件，status 报冲突，需要补查 state
            (lab / name / "live.txt").write_text(f"{name}\n")
            run("add", "live.txt", cwd=lab / name)
        run("commit", "-m", pasted.format("dead"), "live.txt", cwd=lab / "writer")
        run("remove", "-f", "dead.txt", cwd=lab / "writer")
        run("commit", "-m", pasted.format("Exp"), "dead.txt", cwd=lab / "writer")
        statuses = cvs_status(lab / "old")
        self.assertEqual("live", "live" if "writer" in run("-d", repo, "checkout", "-p", "mod/live.txt", cwd=lab) else "dead")
        self.assertNotIn(statuses["live.txt"][0], ("Up-to-date", "Needs Patch", "Needs Checkout"))
        self.assertEqual([f"{statuses['live.txt'][1]}|true|false", f"{statuses['dead.txt'][1]}|false|false"],
                         self.query((CVS, "", lab / "old/live.txt"), (CVS, "", lab / "old/dead.txt")))

    def test_log_must_complete(self):
        """补查 state 时已经输出了修订，但命令最后报错，不能采信。"""
        broken = self.broken_server("log-fails-late", "M total revisions: ", "ok")
        path = self.lab.tmp / "dead-branch/trunk.txt"
        self.assertEqual(["1.1.22.2|false|false", UNKNOWN], self.query((CVS, "", path), (broken, "", path)), self.errors)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "当前用户不受文件权限限制")
    def test_unreadable_repository_file(self):
        """服务器读不了修订文件时 status 与文件不存在完全一样，不能当成已删除；标签被移除仍是不存在。"""
        lab = Path(tempfile.mkdtemp(dir=self.tmp))
        repo, seed = lab / "repo", lab / "seed"
        (seed / "dir one").mkdir(parents=True)
        for name in ("unreadable.txt", "untagged.txt", "dir one/unreadable file.txt"):
            (seed / name).write_text(name)
        run("-d", repo, "init", cwd=lab)
        run("-d", repo, "import", "-m", "v1", "mod", "V", "R", cwd=seed)
        run("-d", repo, "checkout", "-r", "R", "mod", cwd=lab)
        run("-d", repo, "rtag", "-d", "R", "mod/untagged.txt", cwd=lab)
        # 两边各自新增同名文件，另一边已经提交；local.txt 只在本地新增。
        run("-d", repo, "checkout", "-d", "mine", "mod", cwd=lab)
        run("-d", repo, "checkout", "-d", "other", "mod", cwd=lab)
        for name in ("mine/both.txt", "mine/local.txt", "other/both.txt"):
            (lab / name).write_text(name)
            run("add", Path(name).name, cwd=(lab / name).parent)
        run("commit", "-m", "other", "both.txt", cwd=lab / "other")
        paths = [lab / "mod" / name for name in ("unreadable.txt", "dir one/unreadable file.txt", "untagged.txt")]
        added = [lab / "mine" / name for name in ("both.txt", "local.txt")]
        rejected = self.fake_server("rlog-rejected", "M File: x\tStatus: Entry Invalid\nM    Repository revision:\tNo revision control file\nok\n")
        files = [repo / "mod" / name for name in ("unreadable.txt,v", "dir one/unreadable file.txt,v", "both.txt,v")]
        for file in files:
            file.chmod(0)
        try:
            self.assertEqual({("Entry Invalid", "")}, set(cvs_status(lab / "mod").values()))
            answers = self.query(*((CVS, "", path) for path in paths), (rejected, "", paths[2]),
                                 *((CVS, "", path) for path in added))
        finally:
            for file in files:
                file.chmod(0o444)
        self.assertEqual([UNKNOWN, UNKNOWN, "1.1.1.1|false|false", UNKNOWN, UNKNOWN, "0|false|false"], answers, self.errors)
        self.assertEqual(["1.1.1.1|true|false"] * 2 + ["1.1|true|false"],
                         self.query(*((CVS, "", path) for path in (*paths[:2], added[0]))))

    def test_cancel(self):
        path = self.lab.tmp / "old/trunk.txt"
        hanging = self.script("hanging", "exec sleep 20\n")
        started = time.monotonic()
        self.assertEqual(["ProcessCanceledException"] * 2, self.query((CVS, "before", path), (hanging, "during", path)))
        self.assertLess(time.monotonic() - started, 15)

    def test_output_spacing(self):
        """分隔用的空格和制表符不同，解析结果相同；文件名里的 Status: 不干扰。"""
        path = self.lab.tmp / "old/trunk.txt"
        outputs = (
            "M File: trunk.txt        \tStatus: Needs Patch\nM \nM    Repository revision:\t1.2\t/repo/x,v\nok\n",
            "M File: no file trunk.txt\t\tStatus: Needs Checkout\nM \nM    Repository revision:\t1.2\t/repo/x,v\nok\n",
            "M File: trunk.txt   Status:  Up-to-date  \nM   Repository revision:  1.2   /repo/x y,v\nok\n",
            "M File: a Status: b\tStatus: Needs Patch\nM \tRepository revision: 1.2\nok\n",
        )
        servers = [self.fake_server(f"spacing{i}", output) for i, output in enumerate(outputs)]
        self.assertEqual(["1.2|true|false"] * len(outputs), self.query(*((server, "", path) for server in servers)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
