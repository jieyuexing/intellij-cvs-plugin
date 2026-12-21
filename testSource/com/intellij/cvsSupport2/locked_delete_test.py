"""构建后离线验证中文删除失败警告与阻止 Entries 更新的标记。"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

HARNESS = r'''
import com.intellij.cvsSupport2.cvsoperations.common.UpdatedFilesManager;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorProcessor;
import com.intellij.cvsSupport2.javacvsImpl.ProjectContentInfoProvider;
import com.intellij.cvsSupport2.javacvsImpl.io.*;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.file.*;
import java.io.*;
import java.nio.file.Files;
import java.util.*;

public class LockedDeleteTest implements ErrorProcessor, ProjectContentInfoProvider {
  private final List<VcsException> errors = new ArrayList<>();
  public void addError(VcsException ex) { errors.add(ex); }
  public List<VcsException> getErrors() { return errors; }
  public boolean fileIsUnderProject(File file) { return true; }
  public boolean fileIsUnderProject(VirtualFile file) { return true; }

  public static void main(String[] args) throws IOException {
    var fixture = new LockedDeleteTest();
    var manager = new UpdatedFilesManager();
    var writer = new StoringLineSeparatorsLocalFileWriter(new ReceiveTextFilePreprocessor(null),
                                                         fixture, manager, "/repo", fixture);
    var fs = new CvsFileSystem(new File(args[0]), "/repo");
    var target = FileObject.createInstance("/locked");
    File file = fs.getLocalFileSystem().getFile(target);
    // 非空目录让 File.delete() 在各平台稳定返回 false，无需操作系统文件锁。
    Files.createFile(Files.createDirectory(file.toPath()).resolve("keep"));
    var input = new ByteArrayInputStream(new byte[]{1, 2, 3});
    writer.writeBinaryFile(target, 2, input, false, (f, ro) -> {}, fs);
    if (input.read() != 3) throw new AssertionError("应恰好跳过失败文件的内容");
    if (fixture.errors.size() != 1 || !fixture.errors.get(0).isWarning())
      throw new AssertionError("应只有一条警告：" + fixture.errors);
    String message = fixture.errors.get(0).getMessage();
    if (!message.contains("无法删除文件 " + file)) throw new AssertionError(message);
    if (!manager.fileIsNotUpdated(file)) throw new AssertionError("中文警告未标记更新失败：" + message);
    // 其他 IOException 即使碰巧带有旧英文前缀，也不能当作删除失败。
    var other = FileObject.createInstance("/other");
    var broken = new InputStream() {
      public int read() throws IOException { throw new IOException("Could not delete file other"); }
      public long skip(long n) { return n; }
    };
    writer.writeBinaryFile(other, 1, broken, false, (f, ro) -> {}, fs);
    if (fixture.errors.size() != 2 || !fixture.errors.get(1).isWarning()
        || manager.fileIsNotUpdated(fs.getLocalFileSystem().getFile(other)))
      throw new AssertionError("普通读取异常被误判");
    System.out.println("中文删除失败：未更新标记、单条警告、输入流位置均正确");
  }
}
'''

with tempfile.TemporaryDirectory(prefix="cvs-locked-delete-") as name:
    tmp = Path(name)
    (tmp / "LockedDeleteTest.java").write_text(HARNESS, encoding="utf-8")
    (tmp / "CvsVfsUtil.java").write_text("""
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
public class CvsVfsUtil {
  public static VirtualFile findFileByIoFile(java.io.File file) { return null; }
}
""", encoding="utf-8")
    # 独立 JVM 没有 IDE 语言服务，将真实中文资源放在默认位置，保留生产 Bundle 的格式化。
    (tmp / "messages").mkdir()
    shutil.copyfile(ROOT / "smartcvs-src/messages/SmartCvsSrcBundle_zh.properties",
                    tmp / "messages/SmartCvsSrcBundle.properties")
    classpath = os.pathsep.join(map(str, (
        tmp, PROJECT / "build/classes/java/main", IDE_LIB / "*",
        IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
        IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
    )))
    sources = [tmp / "LockedDeleteTest.java", tmp / "CvsVfsUtil.java",
               ROOT / "smartcvs-src/org/netbeans/lib/cvsclient/file/LocalFileWriter.java",
               ROOT / "cvs-plugin/src/com/intellij/cvsSupport2/javacvsImpl/io/StoringLineSeparatorsLocalFileWriter.java"]
    subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", classpath,
                    "-d", tmp, *sources], check=True)
    subprocess.run([JAVA / "java", "-cp", classpath, "LockedDeleteTest", tmp], check=True, timeout=60)
