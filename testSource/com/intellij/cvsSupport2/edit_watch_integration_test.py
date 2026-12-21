"""本地 GNU CVS 集成测试：覆盖 EditFileTest 的 watch / edit / reserved edit / unedit / editors / watchers。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

from checkin_integration_test import CVS, JBR, PROJECT, SRC_ROOT, STUBS, build_platform_cp, cvs_cli

DRIVER = r"""
import com.intellij.cvsSupport2.CvsStandardOperationsProvider;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.cvsEdit.EditOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsEdit.EditorInfo;
import com.intellij.cvsSupport2.cvsoperations.cvsEdit.EditorsOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsEdit.UneditOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsWatch.WatchOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsWatch.WatcherInfo;
import com.intellij.cvsSupport2.cvsoperations.cvsWatch.WatchersOperation;
import com.intellij.cvsSupport2.util.CvsVfsUtil;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.*;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import org.netbeans.lib.cvsclient.command.watch.WatchMode;

public class EditWatchFixture {
  private static void check(boolean cond, String msg) {
    if (!cond) throw new AssertionError(msg);
  }

  private static void runCvs(File cwd, String... args) throws Exception {
    List<String> cmd = new ArrayList<>();
    cmd.add(System.getProperty("cvs.binary"));
    cmd.add("-f");
    cmd.addAll(Arrays.asList(args));
    Process p = new ProcessBuilder(cmd).directory(cwd).start();
    byte[] out = p.getInputStream().readAllBytes();
    byte[] err = p.getErrorStream().readAllBytes();
    int rc = p.waitFor();
    if (rc != 0) {
      throw new IOException("cvs " + Arrays.toString(args) + " failed(" + rc + "): "
        + new String(out, StandardCharsets.UTF_8) + new String(err, StandardCharsets.UTF_8));
    }
  }

  private static void edit(File f, boolean reserved) throws Exception {
    EditOperation op = new EditOperation(reserved);
    op.addFile(CvsVfsUtil.findFileByIoFile(f));
    CvsVcs2.executeOperation("edit", op, null);
  }

  private static void unedit(File f, boolean makeReadOnly) throws Exception {
    UneditOperation op = new UneditOperation(makeReadOnly);
    op.addFile(CvsVfsUtil.findFileByIoFile(f));
    CvsVcs2.executeOperation("unedit", op, null);
  }

  private static void watch(File f, WatchMode mode) throws Exception {
    WatchOperation op = new WatchOperation(mode);
    op.addFile(CvsVfsUtil.findFileByIoFile(f));
    CvsVcs2.executeOperation("watch", op, null);
  }

  private static void writeWithShift(File f, String content, long deltaMs) throws IOException {
    long base = f.exists() ? f.lastModified() : System.currentTimeMillis();
    Files.writeString(f.toPath(), content, StandardCharsets.UTF_8);
    f.setLastModified(base + deltaMs);
  }

  public static void main(String[] args) throws Exception {
    String mode = args[0];
    File caseDir = new File(args[1]).getCanonicalFile();
    File repo = new File(args[2]).getCanonicalFile();
    String cvsRoot = ":local:" + repo.getPath();
    String module = args[3];
    CvsEntriesManager.getInstance().reset();

    File work1 = new File(caseDir, "work1");
    File work2 = new File(caseDir, "work2");
    File file1 = new File(work1, "test.txt");
    File file2 = new File(work2, "test.txt");

    switch (mode) {
      case "watch-and-edit-permissions" -> {
        // 1) watch on -> 新 checkout 文件只读
        watch(file1, WatchMode.ON);
        runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", work2.getName(), module);
        check(!file2.canWrite(), "checked out watched file must be read-only");

        // 2) edit -> 可写，且生成 CVS/Base 备份和 CVS/Baserev
        edit(file2, true);
        check(file2.canWrite(), "edited file must be writable");
        check(new File(work2, "CVS/Base/test.txt").isFile(), "CVS/Base/test.txt must exist after edit");
        check(new File(work2, "CVS/Baserev").isFile(), "CVS/Baserev must exist after edit");

        // 3) 同一文件重复 reserved edit -> 应成功不抛异常（EditFileTest.testReservedEditTheSameFile）
        // 注意：若本机主机名带 .local 后缀而 CVS server 记录短名，先输出诊断信息验证真实行为
        edit(file2, true);
        check(file2.canWrite(), "file must stay writable after repeated reserved edit");

        // 4) 另一工作区对同一文件发起 reserved edit -> 必须抛 VcsException 且消息/文件精确匹配
        boolean threw = false;
        try {
          edit(file1, true);
        } catch (VcsException ex) {
          threw = true;
          check(EditOperation.FILES_BEING_EDITED_EXCEPTION.equals(ex.getMessage()),
                "unexpected message: " + ex.getMessage());
          VirtualFile vf1 = CvsVfsUtil.findFileByIoFile(file1);
          check(vf1.equals(ex.getVirtualFile()), "expected virtualFile=" + vf1 + ", got " + ex.getVirtualFile());
        }
        check(threw, "reserved edit from another workspace must throw VcsException");

        // 5) 编辑并提交后恢复只读，且其他工作区 update 后保持只读（EditFileTest.testCommit & testUpdate）
        writeWithShift(file2, "edited-v2\n", 120_000);
        var provider = new CvsStandardOperationsProvider(null);
        provider.checkinFile(file2.getAbsolutePath(), null, null);
        provider.commit("commit edited");
        check(!file2.canWrite(), "committed watched file must become read-only again");

        runCvs(work1, "update", "test.txt");
        check(!file1.canWrite(), "updated watched file must remain read-only");
        check("edited-v2\n".equals(Files.readString(file1.toPath(), StandardCharsets.UTF_8)), "work1 content mismatch");

        // 6) watch off -> 新 checkout 文件可写（EditFileTest.testWatch）
        watch(file1, WatchMode.OFF);
        File work3 = new File(caseDir, "work3");
        runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", work3.getName(), module);
        check(new File(work3, "test.txt").canWrite(), "checked out file after watch off must be writable");
      }

      case "unedit-restores-content-and-mtime" -> {
        // 1) SRC19777: unedit 精确恢复编辑前内容、时间戳，删除 CVS/Base 备份并设回只读
        String before = "before_edit";
        Files.writeString(file1.toPath(), before, StandardCharsets.UTF_8);
        long fixedStamp = ((System.currentTimeMillis() - 60_000L) / 1000L) * 1000L;
        file1.setLastModified(fixedStamp);
        long expectedStamp = file1.lastModified();

        edit(file1, true);
        check(file1.canWrite(), "file1 must be writable during edit");
        writeWithShift(file1, "after_edit_modified_body", 120_000);
        check("after_edit_modified_body".equals(Files.readString(file1.toPath(), StandardCharsets.UTF_8)), "modified body mismatch");
        check(file1.lastModified() != expectedStamp, "mtime should have changed before unedit");

        unedit(file1, false);
        check(!file1.canWrite(), "unedit must make file read-only");
        check(before.equals(Files.readString(file1.toPath(), StandardCharsets.UTF_8)),
              "unedit must restore original content, got: " + Files.readString(file1.toPath(), StandardCharsets.UTF_8));
        check(expectedStamp == file1.lastModified(),
              "unedit must restore original mtime: expected=" + expectedStamp + ", actual=" + file1.lastModified());
        check(!new File(work1, "CVS/Base/test.txt").exists(), "CVS/Base/test.txt must be deleted after unedit");

        // 2) 未修改文件的常规 unedit 同样切回只读（EditFileTest.testUnedit）
        file1.setWritable(false);
        edit(file1, true);
        check(file1.canWrite(), "file1 writable after second edit");
        Files.writeString(file1.toPath(), "discard-me", StandardCharsets.UTF_8);
        unedit(file1, false);
        check(!file1.canWrite(), "file1 read-only after second unedit");
        check(before.equals(Files.readString(file1.toPath(), StandardCharsets.UTF_8)), "second unedit must restore original content");
      }

      case "editors-and-watchers" -> {
        watch(file1, WatchMode.ON);
        runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", work2.getName(), module);

        // 1) EditorsOperation（EditFileTest.testEditors）
        edit(file2, true);
        EditorsOperation editorsOp = new EditorsOperation(new VirtualFile[]{CvsVfsUtil.findFileByIoFile(file2)});
        CvsVcs2.executeOperation("editors", editorsOp, null);
        List<EditorInfo> editors = editorsOp.getEditors();
        check(editors.size() == 1, "expected 1 editor, got " + editors.size());
        EditorInfo editor = editors.get(0);
        String expectedUser = System.getProperty("user.name");
        check(expectedUser.equals(editor.getUserName()), "expected user " + expectedUser + ", got " + editor.getUserName());
        check(editor.getHostName() != null && !editor.getHostName().isEmpty(), "hostName should be non-empty");
        check(work2.getCanonicalPath().equalsIgnoreCase(new File(editor.getPath()).getCanonicalPath()),
              "expected path " + work2.getCanonicalPath() + ", got " + editor.getPath());
        check(editor.getEditDate() != null, "editDate must be parsed");

        // 2) EditorInfo.createOn 解析两种日期格式（含 SRC19554）
        EditorInfo src19554 = EditorInfo.createOn("1\t2\t22 Sep 2003 10:19:30 GMT\t4\t5");
        check(src19554 != null, "SRC19554 EditorInfo must not be null");
        check("1".equals(src19554.getFilePath()) && "2".equals(src19554.getUserName())
              && "4".equals(src19554.getHostName()) && "5".equals(src19554.getPath()),
              "SRC19554 fields mismatch: " + src19554);
        // 22 Sep 2003 10:19:30 GMT = 1064225970000L
        check(src19554.getEditDate().getTime() == 1064225970000L,
              "SRC19554 date mismatch: " + src19554.getEditDate().getTime());

        EditorInfo fmt0 = EditorInfo.createOn("f.txt\talice\tMon Sep 22 10:19:30 2003 GMT\thostA\t/repo/dir");
        check(fmt0 != null && fmt0.getEditDate().getTime() == 1064225970000L,
              "DATE_FORMAT parse mismatch: " + (fmt0 == null ? null : fmt0.getEditDate().getTime()));

        // 3) WatchOperation(ADD) + WatchersOperation（EditFileTest.testWatchers）
        unedit(file2, false);
        watch(file2, WatchMode.ADD);
        WatchersOperation watchersOp = new WatchersOperation(new VirtualFile[]{CvsVfsUtil.findFileByIoFile(file2)});
        CvsVcs2.executeOperation("watchers", watchersOp, null);
        List<WatcherInfo> watchers = watchersOp.getWatchers();
        check(watchers.size() == 1, "expected 1 watcher, got " + watchers.size());
        WatcherInfo watcher = watchers.get(0);
        check(expectedUser.equals(watcher.getUser()), "watcher user mismatch: " + watcher.getUser());
        check("test.txt".equals(watcher.getFile()), "watcher file mismatch: " + watcher.getFile());
        check("edit, unedit, commit".equals(watcher.getActions()),
              "watcher actions mismatch: got '" + watcher.getActions() + "'");
      }

      default -> throw new IllegalArgumentException(mode);
    }
    System.out.println("PASS " + mode);
  }
}
"""

PRODUCTION_SOURCES = (
    "cvs-plugin/src/com/intellij/cvsSupport2/CvsStandardOperationsProvider.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/CvsUtil.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CompositeOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/RepositoryModificationOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CvsOperationOnFiles.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CvsCommandOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsCommit/CommitFilesOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsEdit/EditOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsEdit/UneditOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsEdit/EditorsOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsEdit/EditorInfo.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsWatch/WatchOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsWatch/WatchersOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsWatch/WatcherInfo.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/javacvsSpecificImpls/AdminWriterOnCache.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/connections/CvsRootOnFileSystem.java",
    "javacvs-src/org/netbeans/lib/cvsclient/command/reservedcheckout/EditCommand.java",
    "javacvs-src/org/netbeans/lib/cvsclient/command/reservedcheckout/UneditCommand.java",
    "javacvs-src/org/netbeans/lib/cvsclient/command/reservedcheckout/EditEditorsMessageParser.java",
    "smartcvs-src/org/netbeans/lib/cvsclient/admin/AdminWriter.java",
)


class EditWatchIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix="cvs-edit-watch-")
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.tmp = Path(cls.scratch.name)
        cls.classes = cls.tmp / "classes"
        cls.classes.mkdir()
        sources = []
        for rel, code in {**STUBS, "EditWatchFixture.java": DRIVER}.items():
            path = cls.tmp / "src" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(code, encoding="utf-8")
            sources.append(path)
        for rel in PRODUCTION_SOURCES:
            sources.append(SRC_ROOT / rel)
        platform_cp = build_platform_cp()
        cls.cp = os.pathsep.join((str(cls.classes), platform_cp))
        subprocess.run(
            [str(JBR / "bin/javac"), "--release", "17", "-encoding", "UTF-8",
             "-cp", platform_cp, "-d", str(cls.classes), *map(str, sources)],
            check=True,
        )

    def run_case(self, mode):
        case_dir = self.tmp / f"case-{mode}"
        case_dir.mkdir()
        repo = case_dir / "repo"
        root = f":local:{repo}"
        cvs_cli("-d", root, "init")
        (repo / "mod").mkdir()
        work1 = case_dir / "work1"
        cvs_cli("-d", root, "checkout", "-d", str(work1), "mod")
        (work1 / "test.txt").write_text("initial\n", encoding="utf-8")
        cvs_cli("add", "test.txt", cwd=work1)
        cvs_cli("commit", "-m", "init", "test.txt", cwd=work1)
        res = subprocess.run(
            [str(JBR / "bin/java"), "-XX:-UsePerfData", f"-Dcvs.binary={CVS}",
             f"-Djava.io.tmpdir={case_dir}", f"-Didea.system.path={case_dir}",
             "-cp", self.cp, "EditWatchFixture", mode, str(case_dir), str(repo), "mod"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90,
        )
        if res.returncode != 0:
            self.fail(f"{mode} failed (rc={res.returncode}):\n{res.stdout}")
        self.assertIn(f"PASS {mode}", res.stdout)

    def test_watch_and_edit_permissions(self):
        self.run_case("watch-and-edit-permissions")

    def test_unedit_restores_content_and_mtime(self):
        self.run_case("unedit-restores-content-and-mtime")

    def test_editors_and_watchers(self):
        self.run_case("editors-and-watchers")


if __name__ == "__main__":
    unittest.main(verbosity=2)
