"""用临时 GNU CVS 仓库跑检出、内容查询、更新与分支合并。先构建插件。"""
import base64
from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

from repository_integration_test import Lab, ROOT, SERVICES, STUBS, compile_driver, cvs, edit, entry, snapshot


DRIVER = r"""
import java.io.*;
import java.util.*;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.connections.*;
import com.intellij.cvsSupport2.cvshandlers.CommandCvsHandler;
import com.intellij.cvsSupport2.cvsoperations.common.*;
import com.intellij.cvsSupport2.cvsoperations.cvsAdd.AddFilesOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsCheckOut.*;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.GetFileContentOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsTagOrBranch.GetAllBranchesOperation;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.*;
import com.intellij.cvsSupport2.cvsstatuses.CvsStatusProvider;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.CvsRoot;
import org.netbeans.lib.cvsclient.command.update.UpdateCommand;

public class CheckoutTest extends RepositoryTest {
  private File excluded;
  private boolean excludedSeen;
  public boolean fileIsUnderProject(File f) {
    if (excluded == null || !f.toPath().startsWith(excluded.toPath())) return true;
    excludedSeen = true;
    return false;
  }
  public boolean fileIsUnderProject(VirtualFile f) { return fileIsUnderProject(f.file); }

  public static void main(String[] args) throws Exception {
    if (Set.of("checkout", "commit", "preview", "update", "join").contains(args[2])) {
      RepositoryTest.main(args);
      return;
    }
    File work = new File(args[0]);
    String repo = args[1];
    System.setProperty("test.repo", repo);
    var test = new CheckoutTest();
    String action = args[2];
    if (action.equals("update-options")) {
      var update = new UpdateCommand();
      update.getGlobalOptions().setDoNoChanges(args[3].equals("preview"));
      update.setBuildDirectories(!args[3].equals("static"));
      if (args[3].equals("mapped")) test.excluded = new File(work, "outside");
      if (!args[4].equals("-")) update.setUpdateByRevisionOrTag(args[4]);
      if (args.length > 5) {
        update.setMergeRevision1(args[5]);
        update.setMergeRevision2(args[6]);
      }
      System.out.println("command=" + update.getCvsCommandLine().trim());
      test.run(work, repo, update);
      if (test.excludedSeen) System.out.println("excluded=outside");
      return;
    }

    var root = new CvsRoot("", repo, ":local:" + repo);
    var manager = CvsEntriesManager.getInstance();
    manager.load(work);
    CvsEnvironment local = new CvsEnvironment() {
      public CvsRoot getCvsRoot() { return root; }
      public String getCvsRootAsString() { return root.getCvsRoot(); }
      public String getRepository() { return repo; }
      public RevisionOrDate getRevisionOrDate() { return new SimpleRevision(null); }
      public boolean isValid() { return true; }
      public boolean isOffline() { return false; }
      public org.netbeans.lib.cvsclient.connection.IConnection createConnection(
          com.intellij.cvsSupport2.javacvsImpl.io.ReadWriteStatistics stats) {
        return new UploadIntegration.Conn(repo);
      }
      public com.intellij.cvsSupport2.connections.login.CvsLoginWorker getLoginWorker(
          com.intellij.openapi.project.Project project) { throw new AssertionError(); }
      public org.netbeans.lib.cvsclient.command.CommandException processException(
          org.netbeans.lib.cvsclient.command.CommandException e) { return e; }
    };
    CvsRootOnFileSystem.local = local;
    var results = new UploadIntegration.Results();
    var env = new CvsExecutionEnvironment(results, CvsExecutionEnvironment.DUMMY_STOPPER, test, null, null);
    var target = new VirtualFile(new File(work, args[3]));
    switch (action) {
      case "project" -> new CheckoutProjectOperation(new String[]{args[3]}, local, false, work,
          null, false, null).execute(env, false);
      case "checkout-path" -> new CheckoutFileOperation(target.getParent(), RevisionOrDateImpl.createOn(target),
          target.getName(), false).execute(env, false);
      case "restore" -> {
        var handler = CommandCvsHandler.createRestoreFileHandler(target.getParent(), target.getName(), false);
        var field = CommandCvsHandler.class.getDeclaredField("myCvsOperation");
        field.setAccessible(true);
        ((CvsOperation)field.get(handler)).execute(env, false);
      }
      case "content", "light" -> {
        var revision = new SimpleRevision(args.length > 4 ? args[4] : null);
        var op = action.equals("light")
            ? new GetFileContentOperation(CvsUtil.getCvsLightweightFileForFile(target.file), local, revision)
            : args.length > 4 ? GetFileContentOperation.createForFile(target, revision)
                              : GetFileContentOperation.createForFile(target);
        op.execute(env, false);
        System.out.println("content=" + op.getRevision() + "|" + Base64.getEncoder().encodeToString(op.getFileBytes()));
      }
      case "tags" -> {
        var op = new GetAllBranchesOperation(local, args[3]);
        op.execute(env, false);
        System.out.println("tags=" + new TreeSet<>(op.getAllBranches()));
      }
      case "tree" -> {
        var op = new AddFilesOperation();
        for (int i = 3; i < args.length; i++) op.addFile(new VirtualFile(new File(work, args[i])), null);
        op.execute(env, false);
      }
      case "status" -> {
        for (int i = 3; i < args.length; i++) {
          var file = new VirtualFile(new File(work, args[i]));
          System.out.println(args[i] + "=" + CvsStatusProvider.getStatus(
              file.file.exists() ? file : null, manager.getEntryFor(file)));
        }
      }
      default -> throw new IllegalArgumentException(action);
    }
    if (!test.getErrors().isEmpty() || !results.errors.isEmpty())
      throw new AssertionError(test.getErrors() + " " + results.errors);
    System.out.println("ok=true");
  }
}
"""


def extend(source, methods):
    return source.rsplit("}", 1)[0] + methods + "}\n"


VFS = "com/intellij/openapi/vfs/VirtualFile.java"
UTIL = "com/intellij/cvsSupport2/util/CvsVfsUtil.java"
ENTRIES = "com/intellij/cvsSupport2/application/CvsEntriesManager.java"
CONFIG = "com/intellij/cvsSupport2/config/CvsApplicationLevelConfiguration.java"

EXTRA = {
    "com/intellij/application/options/CodeStyle.java": """
package com.intellij.application.options;
import com.intellij.psi.codeStyle.CodeStyleSettings;
public class CodeStyle {
  public static CodeStyleSettings getDefaultSettings() { return new CodeStyleSettings(); }
}
""",
    "com/intellij/psi/codeStyle/CodeStyleSettings.java": r"""
package com.intellij.psi.codeStyle;
public class CodeStyleSettings { public String getLineSeparator() { return "\n"; } }
""",
    "CheckoutTest.java": DRIVER,
    VFS: extend(STUBS[VFS], """
      public String getPath() { return file.getPath(); }
      public boolean isDirectory() { return file.isDirectory(); }
      public VirtualFile findChild(String name) {
        var child = new java.io.File(file, name);
        return child.exists() ? new VirtualFile(child) : null;
      }
    """),
    UTIL: extend(SERVICES[UTIL], """
      public static File getFileFor(VirtualFile f, String name) { return new File(f.file, name); }
      public static VirtualFile[] getChildrenOf(VirtualFile dir) {
        return java.util.Arrays.stream(dir.file.listFiles()).map(VirtualFile::new).toArray(VirtualFile[]::new);
      }
      public static long getTimeStamp(VirtualFile f) { return f.file.lastModified(); }
    """),
    ENTRIES: extend(SERVICES[ENTRIES], """
      public String getRepositoryFor(VirtualFile dir) {
        return com.intellij.cvsSupport2.CvsUtil.getRepositoryFor(dir.file);
      }
      public String getStickyTagFor(VirtualFile dir) {
        return com.intellij.cvsSupport2.CvsUtil.loadStickyTagFrom(dir.file);
      }
      public void clearCachedEntriesFor(VirtualFile dir) {}
      public boolean fileIsIgnored(VirtualFile file) { return false; }
    """),
    CONFIG: extend(STUBS[CONFIG], """
      public static CvsApplicationLevelConfiguration getInstance() { return new CvsApplicationLevelConfiguration(); }
      public boolean USE_GZIP, SEND_ENVIRONMENT_VARIABLES_TO_SERVER, DO_OUTPUT;
      public String CHECKOUT_KEYWORD_SUBSTITUTION; public boolean CHECKOUT_PRUNE_EMPTY_DIRECTORIES;
      public int TIMEOUT = 15;
    """),
    "com/intellij/openapi/vfs/VfsUtilCore.java": """
package com.intellij.openapi.vfs;
public class VfsUtilCore {
  public static java.io.File virtualToIoFile(VirtualFile f) { return f.file; }
}
""",
    "com/intellij/openapi/vcs/FileStatus.java": """
package com.intellij.openapi.vcs;
public enum FileStatus {
  NOT_CHANGED, ADDED, DELETED, MERGED_WITH_CONFLICTS, MERGE, MODIFIED, UNKNOWN, DELETED_FROM_FS, IGNORED
}
""",
    "com/intellij/cvsSupport2/connections/CvsRootOnFileSystem.java": """
package com.intellij.cvsSupport2.connections;
import java.io.File;
public class CvsRootOnFileSystem extends CvsRootOnEnvironment {
  public static CvsEnvironment local;
  private CvsRootOnFileSystem(File root) { super(root, local); }
  public static CvsRootOnFileSystem createMeOn(File file) {
    return new CvsRootOnFileSystem(file.getParentFile());
  }
}
""",
}


class CheckoutLab(Lab):
    def __init__(self, tmp, cp):
        super().__init__(tmp, cp)
        self.java[-1] = "CheckoutTest"

    def run(self, work, *args):
        # 取内容实际使用 "."，让目录副作用也落在检查范围内。
        return super().run(work, *args, cwd=work)

    def update(self, work, mode="normal", target="-", *branches):
        result = self.run(work, "update-options", mode, target, *branches)
        assert not any(line.startswith("writer=") for line in result)
        return result

    def check_status(self, work, **expected):
        result = self.command(work, "status", *expected)
        for name, status in expected.items():
            assert name + "=" + status in result


def project(lab):
    (lab.repo / "empty").mkdir()
    fresh = lab.tmp / "fresh"
    fresh.mkdir()
    lab.command(fresh, "project", "empty")
    assert [p.name for p in (fresh / "empty").iterdir()] == ["CVS"]
    lab.command(fresh, "checkout-path", "empty")

    binary = b"\x00\xff\r\n$Author: lesya $\n"
    originals = {"text": b"rev1\n", "binary": binary}
    _, other = lab.seed("history", {"text": originals["text"]})
    edit(other / "binary", binary)
    cvs("add", "-kb", "binary", cwd=other)
    cvs("commit", "-m", "binary", cwd=other)
    lab.command(fresh, "project", "history")
    work = fresh / "history"
    for name, data in originals.items():
        assert (work / name).read_bytes() == data
        edit(other / name, b"rev2\n" + data)
    cvs("commit", "-m", "new", cwd=other)
    for name, data in originals.items():
        for remove in (False, True):
            if remove:
                cvs("remove", "-f", name, cwd=work)
                assert entry(work, name)[2] == "-1.1"
            edit(work / name, b"modified")
            lab.command(work, "restore", name)
            assert (work / name).read_bytes() == data
            assert entry(work, name)[2] == "1.1"
            lab.check_status(work, **{name: "NOT_CHANGED"})
        lab.command(work, "checkout-path", name)
        assert (work / name).read_bytes() == b"rev2\n" + data
        assert entry(work, name)[2] == "1.2"
        assert entry(work, name)[4] == ("-kb" if name == "binary" else "")
        lab.check_status(work, **{name: "NOT_CHANGED"})


def scope(lab):
    work, other = lab.seed("scope", {"dir/one": b"one", "dir/two": b"two", "other/next": b"next"})
    directory = work / "dir"
    (directory / "nested").mkdir()
    cvs("add", "nested", cwd=directory)
    edit(directory / "nested/leaf", b"nested")
    cvs("add", "leaf", cwd=directory / "nested")
    cvs("commit", "-m", "nested", cwd=directory)
    for name in ("one", "two", "nested/leaf", "untracked"):
        edit(directory / name, b"edited")
    lab.command(directory, "checkout-path", "one")
    assert (directory / "one").read_bytes() == b"one"
    assert (directory / "two").read_bytes() == b"edited"
    assert (directory / "nested/leaf").read_bytes() == b"edited"
    assert (directory / "untracked").read_bytes() == b"edited"
    edit(directory / "one", b"again")
    lab.command(work, "checkout-path", "dir")
    assert (directory / "one").read_bytes() == b"one"
    assert (directory / "two").read_bytes() == b"two"
    assert (directory / "nested/leaf").read_bytes() == b"nested"
    assert (directory / "untracked").read_bytes() == b"edited"

    admin = lab.checkout("CVSROOT", "admin")
    with (admin / "modules").open("a") as f:
        f.write("\nalias scope/dir\n")
    cvs("commit", "-m", "alias", "modules", cwd=admin)
    fresh = lab.tmp / "fresh"
    fresh.mkdir()
    lab.command(fresh, "project", "alias")
    alias = fresh / "alias"
    edit(alias / "one", b"overwritten")
    lab.command(alias, "checkout-path", "one")
    assert (alias / "one").read_bytes() == b"one"
    assert (alias / "CVS/Repository").read_text().strip() == "scope/dir"

    lab.command(fresh, "project", "scope/dir")
    partial = fresh / "scope"
    assert (partial / "dir/one").read_bytes() == b"one"
    assert not (partial / "other").exists()
    assert (partial / "CVS/Entries.Static").is_file()
    edit(other / "dir/one", b"new")
    cvs("commit", "-m", "changed", cwd=other)
    update = lab.update(partial, "static")
    assert "command=update" in update
    assert "ok=true" in update
    assert (partial / "dir/one").read_bytes() == b"new"
    assert not (partial / "other").exists()
    assert entry(partial / "dir", "one")[2] == "1.2"
    assert "D/other/" not in (partial / "CVS/Entries").read_text()


def branches(lab):
    work, other = lab.seed("branch", {"file": b"trunk"})
    for branch in ("B1", "B2"):
        cvs("tag", "-b", branch, cwd=other)
    cvs("tag", "TAG", cwd=other)
    tags = lab.command(work, "tags", "branch")
    assert "tags=[B1, B2, TAG]" in tags
    cvs("update", "-r", "B1", cwd=other)
    edit(other / "file", b"branch")
    paths = ["/".join(["dir"] * n) for n in range(1, 11)]
    leaf = paths[-1] + "/leaf"
    (other / paths[-1]).mkdir(parents=True)
    edit(other / leaf, b"deep")
    lab.command(other, "tree", *paths, leaf)
    lab.command(other, "commit", leaf, "file")
    fresh = lab.tmp / "fresh"
    fresh.mkdir()
    lab.command(fresh, "checkout", "branch", "main")
    lab.command(fresh, "checkout", "branch", "feature", "B1")
    assert not (fresh / "main" / leaf).exists()
    assert (fresh / "feature" / leaf).read_bytes() == b"deep"
    parent = (fresh / "feature" / leaf).parent
    edit(parent / "leaf", b"local")
    lab.command(parent, "checkout-path", "leaf")
    assert (parent / "leaf").read_bytes() == b"deep"
    assert entry(parent, "leaf")[5] == "TB1"
    for copy, rev, data in (("main", "1.1", b"trunk"), ("feature", "1.1.2.1", b"branch")):
        edit(fresh / copy / "file", b"local")
        result = lab.command(fresh / copy, "content", "file")
        assert "content=" + rev + "|" + base64.b64encode(data).decode() in result

    result = lab.command(work, "join", "B1", "file")
    assert "revisions=file[1.1, 1.1, 1.1.2.1]" in result
    assert (work / "file").read_bytes() == b"branch"
    lab.check_status(work, file="MERGE")


def content(lab):
    work, other = lab.seed("read", {"dir/file": b"original"})
    for data in (b"one line", b"111\n222\n333\n"):
        edit(other / "dir/file", data)
        cvs("commit", "-m", "edit", cwd=other)
    before = snapshot(work)
    for mode in ("content", "light"):
        for revision, data in (("1.2", b"one line"), ("1.3", b"111\n222\n333\n"), (None, b"111\n222\n333\n")):
            result = lab.command(work, mode, "dir/file", *([revision] if revision else []))
            assert "content=" + (revision or "1.3") + "|" + base64.b64encode(data).decode() in result
    assert snapshot(work) == before
    assert not (work / work.name).exists()
    assert not (work / "read").exists()

    edit(other / "dir/file", b"111\r\n222\r\n333")
    for _ in range(3):
        lab.command(other, "commit", "dir/file")
        revision = entry(other / "dir", "file")[2]
        result = lab.command(other, "content", "dir/file")
        assert "content=" + revision + "|" + base64.b64encode(b"111\n222\n333").decode() in result


def mapped(lab):
    work, other = lab.seed("module", {"inside/a": b"a", "outside/b": b"b"})
    for root, names in (("outside", ("c", "d")), ("inside", ("e", "f"))):
        directory = other / root
        for name in names:
            (directory / "sub").mkdir()
            cvs("add", "sub", cwd=directory)
            directory /= "sub"
            edit(directory / name, name.encode())
            cvs("add", name, cwd=directory)
    cvs("commit", "-m", "nested", cwd=other)
    cvs("update", "-d", cwd=work)
    outside = work / "outside"
    for name in ("inside/a", "inside/sub/e", "inside/sub/sub/f", "outside/b", "outside/sub/c", "outside/sub/sub/d"):
        (work / name).unlink()
    for directory in (outside, outside / "sub", outside / "sub/sub"):
        shutil.rmtree(directory / "CVS")
    edit(outside / "mine", b"untracked")
    for delete in (False, True):
        if delete:
            shutil.rmtree(outside / "sub")
            (work / "inside/a").unlink()
        before = snapshot(outside)
        result = lab.update(work, "mapped")
        assert "ok=true" in result
        assert "excluded=outside" in result
        for name in ("inside/a", "inside/sub/e", "inside/sub/sub/f"):
            assert (work / name).read_bytes() == (other / name).read_bytes()
        assert snapshot(outside) == before
        assert not list(outside.rglob("CVS"))
        if delete:
            assert not (outside / "sub").exists()


def statuses(lab):
    base = b"first\n1\n2\n3\n4\nlast\n"
    work, other = lab.seed("states", {"clean": base, "missing": base, "touched": base, "removed": base})
    edit(work / "touched", base)
    edit(work / "clean", base.replace(b"last", b"local"))
    edit(other / "clean", base.replace(b"first", b"remote"))
    for name in ("added", "collision", "unknown"):
        edit(work / name, b"local")
    cvs("add", "added", "collision", cwd=work)
    edit(other / "collision", b"server")
    cvs("add", "collision", cwd=other)
    cvs("commit", "-m", "incoming", cwd=other)
    cvs("remove", "-f", "removed", cwd=work)
    (work / "missing").unlink()
    before = snapshot(work)
    preview = lab.run(work, "preview")
    assert ("groups={CREATED_BY_SECOND_PARTY=[collision], LOCALLY_ADDED=[added], LOCALLY_REMOVED=[removed], "
            "MERGED=[clean], RESTORED=[missing], UNKNOWN=[unknown]}") in preview
    assert snapshot(work) == before
    lab.check_status(work, clean="MODIFIED", touched="MODIFIED", collision="ADDED", missing="DELETED_FROM_FS")
    result = lab.run(work, "update")
    assert ("groups={CREATED_BY_SECOND_PARTY=[collision], LOCALLY_ADDED=[added], LOCALLY_REMOVED=[removed], "
            "MERGED=[clean], UNKNOWN=[unknown], UPDATED=[missing]}") in result
    lab.check_status(work, clean="MERGE", missing="NOT_CHANGED", collision="ADDED", added="ADDED",
                 removed="DELETED", unknown="UNKNOWN")


def four(lab):
    work, other = lab.seed("four", {"file": b"base\n"})
    for branch in ("B1", "B2", "B3", "B4"):
        cvs("tag", "-b", branch, cwd=other)
    for branch in ("B1", "B2", "B3", "B4"):
        cvs("update", "-r", branch, cwd=other)
        edit(other / "file", b"content from\n " + branch.encode() + b"\n")
        cvs("commit", "-m", branch, cwd=other)
    cvs("update", "-r", "B3", cwd=work)
    data = b"content from\n B3\n(changed content)"
    edit(work / "file", data)
    result = lab.update(work, "normal", "B4", "B1", "B2")
    assert "ok=true" in result
    assert "groups={MERGED_WITH_CONFLICT=[file]}" in result
    assert "revisions=file[1.1.6.1, 1.1.6.1, 1.1.8.1, 1.1.2.1, 1.1.4.1]" in result
    assert "backup=file|" + base64.b64encode(data).decode() in result
    assert (work / ".#file.1.1.6.1").read_bytes() == data
    assert entry(work, "file")[2] == "1.1.8.1"
    assert entry(work, "file")[5] == "TB4"


def matrix(lab):
    _, other = lab.seed("matrix", {name: b"base\n" for name in ("text", "conflict", "gone", "edited", "deleted")})
    edit(other / "binary", b"\x00base\xff")
    cvs("add", "-kb", "binary", cwd=other)
    cvs("commit", "-m", "binary", cwd=other)
    for branch in ("B1", "B2", "B3"):
        cvs("tag", "-b", branch, cwd=other)
    cvs("update", "-r", "B2", cwd=other)
    for name in ("text", "conflict", "deleted", "created"):
        edit(other / name, b"server\n")
    edit(other / "binary", b"\x00server\xff")
    cvs("add", "created", cwd=other)
    cvs("remove", "-f", "gone", "edited", cwd=other)
    cvs("commit", "-m", "incoming", cwd=other)
    switch = ("groups={BINARY_MERGED=[binary], CREATED=[created], LOCALLY_REMOVED_MODIFIED_ON_SERVER=[deleted], "
              "MERGED_WITH_CONFLICT=[conflict], MOD_REMOVED_FROM_SERVER=[edited], REMOVED_FROM_REPOSITORY=[gone], "
              "UPDATED=[text]}")
    join = ("groups={BINARY_MERGED=[binary], CREATED=[created], LOCALLY_REMOVED=[deleted], MERGED=[text], "
            "MERGED_WITH_CONFLICT=[conflict], MOD_REMOVED_FROM_SERVER=[edited], REMOVED_FROM_REPOSITORY=[gone]}")
    for action, target, sources in (("switch", "B2", ()), ("join", "-", ("B1", "B2")), ("third", "B3", ("B1", "B2"))):
        copy = lab.checkout("matrix", action)
        for name in ("conflict", "edited"):
            edit(copy / name, b"local\n")
        edit(copy / "binary", b"\x00local\xff")
        cvs("remove", "-f", "deleted", cwd=copy)
        if not sources:
            before = snapshot(copy)
            preview = lab.update(copy, "preview", target)
            assert snapshot(copy) == before
            assert switch in preview
            lab.check_status(copy, conflict="MODIFIED", binary="MODIFIED", gone="NOT_CHANGED", deleted="DELETED")
        result = lab.update(copy, "normal", target, *sources)
        assert ("ok=true" if sources else "ok=false") in result
        assert (join if sources else switch) in result
        assert "revisions=conflict[1.1, 1.1, 1.1.4.1]" in result
        assert (copy / "conflict").read_bytes() == b"<<<<<<< conflict\nlocal\n=======\nserver\n>>>>>>> 1.1.4.1\n"
        assert (copy / "edited").read_bytes() == b"local\n"
        assert not (copy / "deleted").exists()
        assert not (copy / "gone").exists()
        assert (copy / "created").read_bytes() == b"server\n"
        assert (copy / "text").read_bytes() == b"server\n"
        assert (copy / "binary").read_bytes() == b"\x00server\xff"
        assert (copy / ".#binary.1.1").read_bytes() == b"\x00local\xff"
        assert entry(copy, "binary")[4] == "-kb"
        assert entry(copy, "text")[5] == ("" if target == "-" else "T" + target)
        lab.check_status(copy, conflict="MERGED_WITH_CONFLICTS", edited="MODIFIED", deleted="DELETED",
                     binary="MERGE" if sources else "MERGED_WITH_CONFLICTS",
                     gone="DELETED" if sources else "UNKNOWN", text="MERGE" if sources else "NOT_CHANGED",
                     created="ADDED" if sources else "NOT_CHANGED")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cvs-checkout-") as directory:
        tmp = Path(directory)
        source = Path(os.environ.get("CVS_TEST_ROOT", ROOT))
        cp = compile_driver(tmp, extra_services=EXTRA, extra_sources=(
            "cvsoperations/cvsContent/GetFileContentOperation.java",
            "cvsoperations/dateOrRevision/RevisionOrDateImpl.java",
            "cvsoperations/cvsCheckOut/CheckoutProjectOperation.java",
            "cvsoperations/cvsCheckOut/CheckoutFileOperation.java",
            "cvsoperations/cvsTagOrBranch/GetAllBranchesOperation.java",
            "cvsoperations/common/UpdatedFilesManager.java",
            source / "javacvs-src/org/netbeans/lib/cvsclient/command/update/UpdateMessageParser.java",
        ))
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(case, CheckoutLab(tmp / case.__name__, cp))
                    for case in (content, branches, scope, project, mapped, statuses, four, matrix)]
            for job in jobs:
                job.result()
