"""真实磁盘扫描的读取计数、根集合、取消和缓存失效夹具。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
PACKAGE = "com.intellij.cvsSupport2.cvsoperations.common"
SOURCE = ROOT / "cvs-plugin/src" / Path(*PACKAGE.split(".")) / "FindAllRootsHelper.java"

HARNESS = r'''
package com.intellij.cvsSupport2.cvsoperations.common;

import java.io.IOException;
import java.nio.charset.Charset;
import java.nio.file.*;
import java.util.List;

public class RootScanFixture implements FindAllRootsHelper.ScanProgress {
  private static int reads;
  private static boolean failEntries;
  private int cancellations;
  private int directories;
  private int cancelAt = Integer.MAX_VALUE;

  static List<String> readAllLines(Path path, Charset charset) throws IOException {
    reads++;
    if (failEntries && path.endsWith("CVS/Entries")) throw new IOException("夹具模拟 Entries 无读取权限");
    return Files.readAllLines(path, charset);
  }

  static String readString(Path path, Charset charset) throws IOException {
    reads++;
    return Files.readString(path, charset);
  }

  @Override public void checkCanceled() {
    if (++cancellations == cancelAt) throw new Cancelled();
  }

  @Override public void onDirectory(Path dir, int count, int roots) {
    check(++directories == count && cancellations >= count, "逐目录进度及取消检查");
  }

  private static class Cancelled extends RuntimeException {}

  private static void check(boolean ok, String label) {
    if (!ok) throw new AssertionError(label);
  }

  private static String entry(String name) { return "D/" + name + "////\n"; }

  private static void cvsDir(Path path, String repository, String entries) throws IOException {
    Path admin = Files.createDirectories(path.resolve("CVS"));
    Files.writeString(admin.resolve("Entries"), entries);
    Files.writeString(admin.resolve("Root"), ":local:/fixture\n");
    Files.writeString(admin.resolve("Repository"), repository + "\n");
  }

  private static void count(Path root) throws IOException {
    StringBuilder top = new StringBuilder();
    for (int g = 0; g < 60; g++) {
      String group = "g" + g;
      Path parent = root.resolve(group);
      top.append(entry(group));
      StringBuilder children = new StringBuilder();
      for (int c = 0; c < 24; c++) {
        String name = "c" + c;
        children.append(entry(name));
        cvsDir(parent.resolve(name), "module/" + group + "/" + name, "");
      }
      cvsDir(parent, "module/" + group, children.toString());
      Files.writeString(parent.resolve("CVS/Entries.Log"), "R " + entry("c0") + "A " + entry("c0"));
    }
    cvsDir(root, "module", top.toString());
    Path nested = root.resolve("g0/independent");
    cvsDir(nested, "independent", "");
    Path generated = Files.createDirectory(root.resolve("build"));
    for (int i = 0; i < 1500; i++) Files.createDirectory(generated.resolve("gen" + i));

    var progress = new RootScanFixture();
    var result = FindAllRootsHelper.findVersionedPathsUnder(List.of(root), progress);
    check(result.getRoots().equals(List.of(root, nested)), "根集合与顺序");
    check(result.getScannedDirectories() == 3003 && progress.directories == 3003, "扫描及进度次数");
    check(result.getErrors() == 0, "扫描错误计数");
    System.out.println(reads);
  }

  private static void equivalence(Path root) throws IOException {
    Path log = root.resolve("CVS/Entries.Log");
    Path tracked = root.resolve("中");
    Path nested = root.resolve("nested");
    Path standalone = root.resolveSibling("standalone");
    cvsDir(root, "module/", entry("中") + entry("nested"));
    cvsDir(tracked, "module/中", "");
    cvsDir(nested, "module/nested", "");
    cvsDir(standalone, "separate", "");
    try { Files.createSymbolicLink(root.resolve("link"), standalone); }
    catch (UnsupportedOperationException | IOException e) {
      // Windows 无建链权限时跳过链接样本；扫描本就不跟随链接，目录计数不变。
      if (!System.getProperty("os.name", "").toLowerCase(java.util.Locale.ROOT).contains("win")) throw e;
    }
    Files.writeString(log, "R " + entry("中") + "A " + entry("中") + "R " + entry("nested"));
    var first = FindAllRootsHelper.findVersionedPathsUnder(List.of(standalone, root), new RootScanFixture());
    check(first.getRoots().equals(List.of(root, nested, standalone)), "根集合、排序、日志加入及删除");
    check(first.getScannedDirectories() == 4 && first.getErrors() == 0, "不跟随符号链接");

    Files.writeString(log, "A " + entry("nested") + "R " + entry("中"));
    var second = FindAllRootsHelper.findVersionedPathsUnder(List.of(root), new RootScanFixture());
    check(second.getRoots().equals(List.of(root, tracked)), "下一次扫描应重读 Entries.Log");

    failEntries = true;
    var failed = FindAllRootsHelper.findVersionedPathsUnder(List.of(root), new RootScanFixture());
    check(failed.getErrors() == 2 && failed.getRoots().equals(List.of(root)), "逐目录报告读失败");
    failEntries = false;
    check(!FindAllRootsHelper.isTrackedChild(tracked), "单独调用重读日志");
    check(FindAllRootsHelper.isTrackedChild(nested), "单独调用识别普通子目录");

    var cancelled = new RootScanFixture();
    cancelled.cancelAt = 2;
    try {
      FindAllRootsHelper.findVersionedPathsUnder(List.of(root), cancelled);
      throw new AssertionError("取消未传播");
    }
    catch (Cancelled expected) {
      check(cancelled.directories == 1, "取消后停止扫描");
    }
  }

  public static void main(String[] args) throws IOException {
    Path root = Files.createDirectory(Path.of(args[1]));
    if (args[0].equals("count")) count(root);
    else equivalence(root);
  }
}
'''

CVS_UTIL = '''
package com.intellij.cvsSupport2;
import com.intellij.openapi.vfs.VirtualFile;
public class CvsUtil {
  public static final String CVS = "CVS", ENTRIES = "Entries", CVS_ROOT_FILE = "Root";
  public static boolean fileIsUnderCvsMaybeWithVfs(VirtualFile file) { throw new AssertionError("意外进入 VFS"); }
}
'''


class RootScanCacheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-root-scan-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        actual = cls.scratch / SOURCE.name
        source = SOURCE.read_text(encoding="utf-8")
        for method in ("readAllLines", "readString"):
            anchor = f"Files.{method}("
            if anchor not in source:
                raise RuntimeError(f"根发现计数入口变化 {anchor}")
            source = source.replace(anchor, f"RootScanFixture.{method}(")
        actual.write_text(source, encoding="utf-8")
        harness = cls.scratch / "RootScanFixture.java"
        harness.write_text(HARNESS, encoding="utf-8")
        stub = cls.scratch / "CvsUtil.java"
        stub.write_text(CVS_UTIL, encoding="utf-8")
        platform = os.pathsep.join(str(path) for path in (
            IDE_LIB / "*", IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform,
                        "-d", cls.scratch, actual, harness, stub], check=True)

    def run_fixture(self, case):
        return subprocess.check_output([JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath,
                                        f"{PACKAGE}.RootScanFixture", case, self.scratch / case],
                                       text=True, timeout=60).strip()

    def test_equivalence(self):
        self.run_fixture("equivalence")

    def test_reads(self):
        reads = int(self.run_fixture("count"))
        print(f"根发现元数据读取 {reads} 次")
        self.assertLessEqual(reads, 3243)


if __name__ == "__main__":
    unittest.main(verbosity=2)
