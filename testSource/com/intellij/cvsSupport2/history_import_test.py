"""本地 GNU CVS 集成测试：覆盖 ImportTest 与 HistoryTest。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

from checkin_integration_test import CVS, JBR, PROJECT, SRC_ROOT, STUBS, build_platform_cp, cvs_cli

DRIVER = r"""
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.cvsoperations.cvsImport.ImportDetails;
import com.intellij.cvsSupport2.cvsoperations.cvsImport.ImportOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsLog.LocalPathIndifferentLogOperation;
import com.intellij.cvsSupport2.ui.experts.importToCvs.FileExtension;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import org.netbeans.lib.cvsclient.command.KeywordSubstitution;
import org.netbeans.lib.cvsclient.command.log.LogInformation;
import org.netbeans.lib.cvsclient.command.log.Revision;
import org.netbeans.lib.cvsclient.file.AbstractFileObject;
import org.netbeans.lib.cvsclient.file.ICvsFileSystem;
import org.netbeans.lib.cvsclient.util.IIgnoreFileFilter;

public class HistoryImportFixture {
  private static void check(boolean cond, String msg) {
    if (!cond) throw new AssertionError(msg);
  }

  private static byte[] cvsReadBytes(String cvsRoot, String repoPath) throws Exception {
    Process p = new ProcessBuilder(System.getProperty("cvs.binary"), "-f", "-Q", "-d", cvsRoot, "checkout", "-p", repoPath).start();
    byte[] out = p.getInputStream().readAllBytes();
    byte[] err = p.getErrorStream().readAllBytes();
    int rc = p.waitFor();
    if (rc != 0) throw new IOException("checkout -p failed(" + rc + "): " + new String(err, StandardCharsets.UTF_8));
    return out;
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

  private static List<String> createTree(File root, String treeName, int depth) throws IOException {
    List<String> rels = new ArrayList<>();
    File parent = root;
    StringBuilder relPrefix = new StringBuilder();
    for (int i = 0; i < depth; i++) {
      String seg = treeName + i;
      File dir = new File(parent, seg);
      dir.mkdir();
      File file = new File(dir, "file.txt");
      Files.writeString(file.toPath(), "content-" + seg + "\n", StandardCharsets.UTF_8);
      if (relPrefix.length() > 0) relPrefix.append('/');
      relPrefix.append(seg);
      rels.add(relPrefix + "/file.txt");
      parent = dir;
    }
    return rels;
  }

  private static void assertHistoryCase(File caseDir, String cvsRoot, File repo, String subName,
                                        String[] relPaths, String commitMessage) throws Exception {
    String mod = "hmod_" + subName;
    new File(repo, mod).mkdir();
    File work = new File(caseDir, "work_" + subName);
    runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", work.getName(), mod);

    List<File> files = new ArrayList<>();
    Set<File> addedDirs = new HashSet<>();
    for (String rel : relPaths) {
      File f = new File(work, rel);
      // 逐级创建并 add 子目录
      List<File> chain = new ArrayList<>();
      for (File cur = f.getParentFile(); cur != null && !cur.equals(work); cur = cur.getParentFile()) {
        chain.add(cur);
      }
      Collections.reverse(chain);
      for (File d : chain) {
        if (addedDirs.add(d)) {
          d.mkdirs();
          runCvs(d.getParentFile(), "add", d.getName());
        }
      }
      Files.writeString(f.toPath(), "v0\n", StandardCharsets.UTF_8);
      runCvs(f.getParentFile(), "add", f.getName());
      String msg = commitMessage == null ? "initial" : commitMessage;
      runCvs(f.getParentFile(), "commit", "-m", msg, f.getName());
      files.add(f);
    }

    // 与旧 HistoryTest.doTest 对齐：为每个文件建 4 条分支 (a1..a4)，每条分支上各提交 1 次 -> 共 5 个修订
    for (int j = 0; j < 4; j++) {
      String branch = "a" + (j + 1);
      runCvs(work, "update", "-A");
      runCvs(work, "tag", "-b", branch);
      runCvs(work, "update", "-r", branch);
      String msg = commitMessage == null ? "branch-" + branch : commitMessage;
      for (File f : files) {
        long stamp = f.lastModified() + 120_000L * (j + 1);
        Files.writeString(f.toPath(), "v-" + branch + "\n", StandardCharsets.UTF_8);
        f.setLastModified(stamp);
      }
      runCvs(work, "commit", "-m", msg);
    }

    CvsEntriesManager.getInstance().reset();
    LocalPathIndifferentLogOperation op = new LocalPathIndifferentLogOperation(files.toArray(new File[0]));
    CvsVcs2.executeOperation("log", op, null);
    List<LogInformation> infos = op.getLogInformationList();
    check(infos.size() == files.size(), subName + ": expected " + files.size() + " log infos, got " + infos.size());

    for (LogInformation info : infos) {
      List<Revision> revisions = info.getRevisionList();
      check(revisions.size() == 5, subName + ": expected 5 revisions, got " + revisions.size());
      boolean found11 = false;
      for (Revision rev : revisions) {
        if (commitMessage != null) {
          check(commitMessage.equals(rev.getMessage()),
                subName + " rev " + rev.getNumber() + " message mismatch:\nexpected=" + repr(commitMessage) + "\nactual  =" + repr(rev.getMessage()));
        }
        if ("1.1".equals(rev.getNumber())) {
          found11 = true;
          String branches = rev.getBranches();
          check("1.1.2;  1.1.4;  1.1.6;  1.1.8".equals(branches),
                subName + ": expected branches '1.1.2;  1.1.4;  1.1.6;  1.1.8', got " + repr(branches));
        }
      }
      check(found11, subName + ": missing revision 1.1");
    }
  }

  private static String repr(String s) {
    return s == null ? "null" : "\"" + s.replace("\n", "\\n").replace("\r", "\\r") + "\"";
  }

  public static void main(String[] args) throws Exception {
    String mode = args[0];
    File caseDir = new File(args[1]).getCanonicalFile();
    File repo = new File(args[2]).getCanonicalFile();
    String cvsRoot = ":local:" + repo.getPath();
    CvsEntriesManager.getInstance().reset();
    CvsEnvironment env = new CvsEntriesManager.LocalServerSettings(repo.getPath(), cvsRoot);

    switch (mode) {
      case "import-deep-trees" -> {
        File src = new File(caseDir, "deep_src");
        src.mkdir();
        List<String> rels = new ArrayList<>();
        rels.addAll(createTree(src, "firstTree", 10));
        rels.addAll(createTree(src, "secondTree", 10));

        ImportOperation op = ImportOperation.createTestInstance(src, env);
        check(op.getFilesToProcessCount() == 40, "expected 40 filesToProcessCount, got " + op.getFilesToProcessCount());
        CvsVcs2.executeOperation("import deep", op, null);

        for (String rel : rels) {
          String repoFile = "deep_src/" + rel;
          check(new File(repo, repoFile + ",v").isFile(), "missing imported RCS file: " + repoFile);
          byte[] bytes = cvsReadBytes(cvsRoot, repoFile);
          check(bytes.length > 0, "empty imported file: " + repoFile);
        }
      }

      case "import-binary-and-wrappers" -> {
        // 1) 导入 .exe 二进制文件（配 FileExtension BINARY wrapper）并逐字节核对 + -kb
        File src = new File(caseDir, "bin_src");
        src.mkdir();
        byte[] binary = new byte[]{0x4d, 0x5a, 0x00, (byte)0xff, (byte)0x80, '\r', '\n', '$', 'I', 'd', '$', '\n'};
        Files.write(new File(src, "test.exe").toPath(), binary);
        Files.writeString(new File(src, "ignored.tmp").toPath(), "skip\n", StandardCharsets.UTF_8);
        File excludedDir = new File(src, "excluded");
        excludedDir.mkdir();
        Files.writeString(new File(excludedDir, "skip.txt").toPath(), "skip\n", StandardCharsets.UTF_8);

        List<FileExtension> wrappers = Collections.singletonList(
          new FileExtension("exe", KeywordSubstitution.BINARY.toString()));
        IIgnoreFileFilter filter = (obj, fs) -> {
          String name = obj.getName();
          return "ignored.tmp".equals(name) || "excluded".equals(name);
        };
        ImportDetails details = new ImportDetails(src, "VENDOR", "START", "import bin", "bin_mod", env, wrappers, filter);
        CvsVcs2.executeOperation("import bin", new ImportOperation(details), null);

        check(new File(repo, "bin_mod/test.exe,v").isFile(), "test.exe must be in repository");
        check(!new File(repo, "bin_mod/ignored.tmp,v").exists(), "ignored.tmp must be filtered out");
        check(!new File(repo, "bin_mod/excluded").exists(), "excluded dir must be filtered out");

        File co = new File(caseDir, "bin_co");
        runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", co.getName(), "bin_mod");
        check(Arrays.equals(binary, Files.readAllBytes(new File(co, "test.exe").toPath())),
              "checked out test.exe bytes differ from imported binary");
        String entries = Files.readString(new File(co, "CVS/Entries").toPath(), StandardCharsets.UTF_8);
        check(entries.contains("/test.exe/1.1.1.1/") && entries.contains("/-kb/"),
              "test.exe must have -kb option in Entries: " + entries);
      }

      case "import-disable-keywords" -> {
        // 与旧 ImportTest.testDisableKeywordsSubstitution 对齐：CVSROOT/cvswrappers 配置 * -k 'o'
        File adminCo = new File(caseDir, "cvsroot_co");
        runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", adminCo.getName(), "CVSROOT");
        Path wrappersFile = new File(adminCo, "cvswrappers").toPath();
        String existing = Files.exists(wrappersFile) ? Files.readString(wrappersFile, StandardCharsets.UTF_8) : "";
        Files.writeString(wrappersFile, existing + "\n* -k 'o'\n", StandardCharsets.UTF_8);
        runCvs(adminCo, "commit", "-m", "disable keyword substitution", "cvswrappers");

        String keyword = "$Date: 2004/10/18 18:26:39 $";
        File src = new File(caseDir, "kw_src");
        src.mkdir();
        Files.writeString(new File(src, "test.txt").toPath(), keyword + "\n", StandardCharsets.UTF_8);

        CvsVcs2.executeOperation("import kw", ImportOperation.createTestInstance(src, env), null);

        File co = new File(caseDir, "kw_co");
        runCvs(caseDir, "-d", cvsRoot, "checkout", "-d", co.getName(), "kw_src");
        String got = Files.readString(new File(co, "test.txt").toPath(), StandardCharsets.UTF_8);
        check(got.contains(keyword), "keyword must remain unexpanded, got: " + repr(got));
      }

      case "history-single-multi-subdir" -> {
        ExecutorService pool = Executors.newFixedThreadPool(3);
        try {
          List<Future<Void>> futs = new ArrayList<>();
          String[][][] specs = {
            {{"single"}, {"test.txt"}, {null}},
            {{"multi"}, {"file1.txt", "file2.txt"}, {null}},
            {{"subdir"}, {"dir/dir/file.txt"}, {"message\n message2\n message3\n"}},
          };
          for (String[][] s : specs) {
            futs.add(pool.submit(() -> {
              File subDir = new File(caseDir, "sub_" + s[0][0]);
              subDir.mkdirs();
              File subRepo = new File(subDir, "repo");
              runCvs(subDir, "-d", ":local:" + subRepo.getPath(), "init");
              assertHistoryCase(subDir, ":local:" + subRepo.getPath(), subRepo, s[0][0], s[1], s[2][0]);
              return null;
            }));
          }
          for (Future<Void> f : futs) f.get(60, TimeUnit.SECONDS);
        } finally {
          pool.shutdownNow();
        }
      }

      case "history-splitters-and-special-messages" -> {
        // 覆盖旧 HistoryTest: testSrc26736, testCommitMessagesWithSplitterInMessage 1/2/3, testSRC28357, testRevision
        String[][] cases = {
          {"src26736", "dir/dir/file.txt", "=======================\n"},
          {"split1", "dir/dir/file.txt", "aaa\n----------------------------\nbbb\n"},
          {"split2", "dir/dir/file.txt", "----------------------------\n=======================\n----------------------------\n=======================\n"},
          {"split3", "dir/dir/file.txt", "=======================\n----------------------------\n=======================\n----------------------------\n"},
          {"src28357", "test.txt", "message\nmessage\nmessage\n"},
          {"revision", "test.txt", "revision 3\n"},
        };
        ExecutorService pool = Executors.newFixedThreadPool(6);
        try {
          List<Future<Void>> futs = new ArrayList<>();
          for (String[] c : cases) {
            futs.add(pool.submit(() -> {
              File subDir = new File(caseDir, "sub_" + c[0]);
              subDir.mkdirs();
              File subRepo = new File(subDir, "repo");
              runCvs(subDir, "-d", ":local:" + subRepo.getPath(), "init");
              assertHistoryCase(subDir, ":local:" + subRepo.getPath(), subRepo, c[0], new String[]{c[1]}, c[2]);
              return null;
            }));
          }
          for (Future<Void> f : futs) f.get(60, TimeUnit.SECONDS);
        } finally {
          pool.shutdownNow();
        }
      }

      default -> throw new IllegalArgumentException(mode);
    }
    System.out.println("PASS " + mode);
  }
}
"""

PRODUCTION_SOURCES = (
    "cvs-plugin/src/com/intellij/cvsSupport2/CvsUtil.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CvsCommandOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/javacvsSpecificImpls/AdminWriterOnCache.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/LocalPathIndifferentOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/LocalPathIndifferentOperationHelper.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsImport/ImportDetails.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsImport/ImportOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsLog/LocalPathIndifferentLogOperation.java",
    "javacvs-src/org/netbeans/lib/cvsclient/command/importcmd/ImportCommand.java",
    "javacvs-src/org/netbeans/lib/cvsclient/command/log/LogMessageParser.java",
)


class HistoryImportIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix="cvs-history-import-")
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.tmp = Path(cls.scratch.name)
        cls.classes = cls.tmp / "classes"
        cls.classes.mkdir()
        sources = []
        extra_stubs = {
            "com/intellij/openapi/fileTypes/FileTypeManager.java": """
package com.intellij.openapi.fileTypes;
public class FileTypeManager {
  private static final FileTypeManager INSTANCE = new FileTypeManager();
  public static FileTypeManager getInstance() { return INSTANCE; }
  public FileType getFileTypeByExtension(String ext) {
    return "exe".equalsIgnoreCase(ext) ? UnknownFileType.INSTANCE : PlainTextFileType.INSTANCE;
  }
}
""",
        }
        for rel, code in {**STUBS, **extra_stubs, "HistoryImportFixture.java": DRIVER}.items():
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
        cvs_cli("-d", f":local:{repo}", "init")
        res = subprocess.run(
            [str(JBR / "bin/java"), "-XX:-UsePerfData", f"-Dcvs.binary={CVS}",
             f"-Djava.io.tmpdir={case_dir}", f"-Didea.system.path={case_dir}",
             "-cp", self.cp, "HistoryImportFixture", mode, str(case_dir), str(repo)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90,
        )
        if res.returncode != 0:
            self.fail(f"{mode} failed (rc={res.returncode}):\n{res.stdout}")
        self.assertIn(f"PASS {mode}", res.stdout)

    def test_import_deep_trees(self):
        self.run_case("import-deep-trees")

    def test_import_binary_and_wrappers(self):
        self.run_case("import-binary-and-wrappers")

    def test_import_disable_keywords(self):
        self.run_case("import-disable-keywords")

    def test_history_single_multi_and_subdir(self):
        self.run_case("history-single-multi-subdir")

    def test_history_splitters_and_special_messages(self):
        self.run_case("history-splitters-and-special-messages")


if __name__ == "__main__":
    unittest.main(verbosity=2)
