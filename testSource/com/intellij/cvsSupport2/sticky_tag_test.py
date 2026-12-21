"""构建后验证 CvsInfo 读取真实 Tag 文件及两种失效操作。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
PACKAGE = "com.intellij.cvsSupport2.application"
SOURCE = ROOT / "cvs-plugin/src" / Path(*PACKAGE.split(".")) / "CvsInfo.java"

HARNESS = r'''
package com.intellij.cvsSupport2.application;

import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.testFramework.LightVirtualFile;
import java.io.*;
import java.nio.file.*;

public class StickyTagFixture {
  private static int tagReads;

  static String loadTag(File parent) {
    tagReads++;
    return CvsUtil.loadStickyTagFrom(parent);
  }

  private static void check(boolean condition, String label) {
    if (!condition) throw new AssertionError(label);
  }

  private static CvsInfo info(Path root) {
    return new CvsInfo(new LightVirtualFile("fixture") {
      @Override public String getPath() { return root.toString(); }
    });
  }

  public static void main(String[] args) throws IOException {
    Path root = Files.createDirectory(Path.of(args[1]));
    Path admin = Files.createDirectory(root.resolve("CVS"));
    Files.writeString(admin.resolve("Root"), ":local:/fixture\n");
    Files.writeString(admin.resolve("Repository"), "module\n");
    Files.createFile(admin.resolve("Entries"));
    Path tag = admin.resolve("Tag");
    Files.writeString(tag, "Tfirst\n");
    CvsInfo info = info(root);
    switch (args[0]) {
      case "cold" -> {
        info.cacheAll();
        check("Tfirst".equals(info.getStickyTag()), "完整加载后读取 Tag");
        System.out.println(tagReads);
      }
      case "tag-first" -> {
        check("Tfirst".equals(info.getStickyTag()), "单独读取 Tag");
        check(!info.isLoaded(), "读取 Tag 不加载全部元数据");
        info.cacheAll();
        check(info.isLoaded() && "Tfirst".equals(info.getStickyTag()), "Tag 先取后完整加载");
        System.out.println(tagReads);
      }
      case "stale" -> {
        // 单独取 Tag 时未注册管理文件监听，期间 Tag 变化不会触发失效；完整加载须重读。
        check("Tfirst".equals(info.getStickyTag()) && !info.isLoaded(), "独立取 Tag");
        Files.writeString(tag, "Tchanged\n");
        info.cacheAll();
        check("Tchanged".equals(info.getStickyTag()), "完整加载纠正先取的过期 Tag");
      }
      case "after-load" -> {
        // 完整加载后到首次取 Tag 之间文件变化（新建、改写）且尚未收到失效事件，首次取值仍以磁盘为准。
        Files.delete(tag);
        info.cacheAll();
        Files.writeString(tag, "Tcreated\n");
        check("Tcreated".equals(info.getStickyTag()), "完整加载时无 Tag，之后新建");
        info.clearAll();
        info.cacheAll();
        Files.writeString(tag, "Tchanged\n");
        check("Tchanged".equals(info.getStickyTag()), "完整加载后改写 Tag");
      }
      case "equivalence" -> {
        check("Tfirst".equals(info.getStickyTag()) && !info.isLoaded(), "独立取 Tag");
        Files.delete(tag);
        info.clearStickyInformation();
        check(info.getStickyTag() == null, "Tag 删除后读取");
        Files.writeString(tag, "Nreplacement\n");
        check(info.getStickyTag() == null, "缓存缺失 Tag");
        info.clearStickyInformation();
        check("Nreplacement".equals(info.getStickyTag()), "Tag 替换后读取");
        info.cacheAll();
        Files.writeString(tag, "Tnew\n");
        info.clearAll();
        check("module".equals(info.getRepository()) && "Tnew".equals(info.getStickyTag()), "整体失效后重读");
      }
      default -> throw new AssertionError(args[0]);
    }
  }
}
'''

MANAGER = '''
package com.intellij.cvsSupport2.application;
import com.intellij.cvsSupport2.connections.CvsConnectionSettings;
import com.intellij.openapi.vfs.VirtualFile;
public class CvsEntriesManager {
  private static final CvsEntriesManager INSTANCE = new CvsEntriesManager();
  public static CvsEntriesManager getInstance() { return INSTANCE; }
  CvsConnectionSettings createConnectionSettingsOn(String root) { return null; }
  void watchForCvsAdminFiles(VirtualFile parent) {}
  boolean fileIsIgnored(VirtualFile file) { throw new AssertionError("意外加载忽略规则"); }
}
'''

CONFIGURATION = '''
package com.intellij.cvsSupport2.config;
public class CvsApplicationLevelConfiguration {
  public static String getCharset() { return "UTF-8"; }
  public static CvsApplicationLevelConfiguration getInstance() { throw new AssertionError("意外加载应用服务"); }
  public static CvsRootConfiguration createNewConfiguration(CvsApplicationLevelConfiguration config) {
    throw new AssertionError("意外创建根配置");
  }
}
'''


class StickyTagTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-sticky-tag-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        source = SOURCE.read_text(encoding="utf-8")
        anchor = "CvsUtil.loadStickyTagFrom("
        if source.count(anchor) != 1:
            raise RuntimeError("Tag 读取插桩入口变化")
        inputs = {
            SOURCE.name: source.replace(anchor, "StickyTagFixture.loadTag("),
            "StickyTagFixture.java": HARNESS,
            "CvsEntriesManager.java": MANAGER,
            "CvsApplicationLevelConfiguration.java": CONFIGURATION,
        }
        for filename, content in inputs.items():
            (cls.scratch / filename).write_text(content, encoding="utf-8")
        platform = os.pathsep.join(str(path) for path in (
            PROJECT / "build/classes/java/main", IDE_LIB / "*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform, "-d", cls.scratch,
                        *(cls.scratch / name for name in inputs)], check=True)

    def run_fixture(self, case):
        return subprocess.check_output([JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath,
                                        f"{PACKAGE}.StickyTagFixture", case, self.scratch / case],
                                       text=True, timeout=60).strip()

    def test_equivalence(self):
        self.run_fixture("equivalence")

    def test_stale_tag(self):
        self.run_fixture("stale")

    def test_tag_changed_after_load(self):
        self.run_fixture("after-load")

    def test_tag_reads(self):
        # 完整加载不读 Tag，首次取时读一次；先单独取再完整加载时，完整加载作废旧值，再取时重读。
        for case, expected in (("cold", 1), ("tag-first", 2)):
            with self.subTest(case=case):
                reads = int(self.run_fixture(case))
                print(f"Tag {case} 读取 {reads} 次")
                self.assertEqual(reads, expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
