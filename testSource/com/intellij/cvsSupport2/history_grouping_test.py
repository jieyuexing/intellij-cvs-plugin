"""构建后验证真实历史分组、序列化及文件名查找次数。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
PACKAGE = "com.intellij.cvsSupport2.changeBrowser"
SOURCE = ROOT / "cvs-plugin/src" / Path(*PACKAGE.split("."))

HARNESS = r'''
package com.intellij.cvsSupport2.changeBrowser;

import java.io.*;
import java.util.*;
import org.netbeans.lib.cvsclient.command.log.Revision;

public class HistoryGroupingFixture {
  static int fileChecks;
  private static final long BASE = 1700000000000L;

  private static RevisionWrapper revision(String file, long offset, String branch) {
    Revision revision = new Revision("1.2");
    revision.setDate(new Date(BASE + offset));
    revision.setAuthor("fixture");
    revision.setMessage("message");
    revision.setState("Exp");
    return new RevisionWrapper("/fixture/" + file, revision, branch);
  }

  private static void check(boolean condition, String message) {
    if (!condition) throw new AssertionError(message);
  }

  private static void count() {
    var builder = new CvsChangeListsBuilder("/fixture", null, null, null);
    for (int i = 0; i < 6000; i++) {
      check(builder.addRevision(revision("file" + i, 0, null)).getNumber() == 0, "同一时间归入同组");
    }
    check(builder.getVersions().size() == 1, "同一时间组数");
    System.out.println(fileChecks);
  }

  private static void equivalence() throws IOException {
    var builder = new CvsChangeListsBuilder("/fixture", null, null, null);
    var first = revision("a", 0, null);
    var repeat = revision("Attic/a", 60000, null);
    var overlap = revision("b", 1000, null);
    var early = revision("c", -59000, null);
    var boundary = revision("d", 180000, null);
    var branch = revision("f", 0, "release");
    var input = List.of(first, repeat, overlap, early, boundary, branch);
    long[] expected = {0, 1, 1, 1, 2, 3};
    CvsChangeList selected = null;
    for (int i = 0; i < input.size(); i++) {
      var group = builder.addRevision(input.get(i));
      check(group.getNumber() == expected[i], "历史首个命中组，索引 " + i);
      if (i == 3) selected = group;
    }
    check(builder.getVersions().size() == 4, "历史组数");
    check(selected.getCommitDate().getTime() == BASE - 59000, "乱序扩展日期区间");
    check("release".equals(builder.getVersions().stream().filter(g -> g.getNumber() == 3)
                           .findFirst().orElseThrow().getBranch()), "不同分支独立分组");

    var bytes = new ByteArrayOutputStream();
    selected.writeToStream(new DataOutputStream(bytes));
    var data = new DataInputStream(new ByteArrayInputStream(bytes.toByteArray()));
    var restored = new CvsChangeList(null, null, null, data);
    check(restored.containsFile("/fixture/a") && restored.containsFile("/fixture/b") &&
          restored.containsFile("/fixture/c") && !restored.containsFile("/fixture/d"), "缓存回读重建文件名集合");

    // CvsChangeList.equals 比较有序修订列表。按原加入顺序构造预期组。
    var ordered = new CvsChangeList(null, null, null, 1, "message", BASE + 60000, "fixture", "/fixture");
    for (var wrapper : List.of(repeat, overlap, early)) ordered.addFileRevision(wrapper);
    check(ordered.equals(selected) && ordered.equals(restored), "组内修订顺序与序列化回读");
  }

  public static void main(String[] args) throws IOException {
    if (args[0].equals("count")) count();
    else equivalence();
  }
}
'''


class HistoryGroupingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-history-grouping-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        harness = cls.scratch / "HistoryGroupingFixture.java"
        harness.write_text(HARNESS, encoding="utf-8")
        actual = cls.scratch / "CvsChangeList.java"
        source = (SOURCE / actual.name).read_text(encoding="utf-8")
        for anchor in ("if (revision.getFile().equals(file)) {", "return myFiles.contains(file);"):
            if source.count(anchor) == 1:
                break
        else:
            raise RuntimeError("历史分组查找入口变化")
        actual.write_text(source.replace(anchor, "HistoryGroupingFixture.fileChecks++; " + anchor), encoding="utf-8")
        platform = os.pathsep.join(str(path) for path in (
            PROJECT / "build/classes/java/main", IDE_LIB / "*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform, "-d", cls.scratch,
                        actual, SOURCE / "CvsChangeListsBuilder.java", harness], check=True)

    def run_fixture(self, case):
        return subprocess.check_output([JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath,
                                        f"{PACKAGE}.HistoryGroupingFixture", case], text=True, timeout=60).strip()

    def test_equivalence(self):
        self.run_fixture("equivalence")

    def test_file_checks(self):
        checks = int(self.run_fixture("count"))
        print(f"历史文件名查找 {checks} 次")
        self.assertLessEqual(checks, 6000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
