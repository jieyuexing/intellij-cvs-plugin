"""离线运行真实 FileInfoAndDirectoryResponseProgressHandler：更新目标重叠使同一文件被扫描两次时，上报进度不得超过 1.0（issue #2）；可用 CVS_TEST_ROOT 跑修复前的红样本。"""
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

with tempfile.TemporaryDirectory(prefix="cvs-progress-") as tmp_name:
    tmp = Path(tmp_name)
    harness = tmp / "ProgressOvershootTest.java"
    harness.write_text(r'''
import java.util.*;
import org.netbeans.lib.cvsclient.command.ICvsFiles;
import org.netbeans.lib.cvsclient.file.*;
import org.netbeans.lib.cvsclient.progress.receiving.FileInfoAndDirectoryResponseProgressHandler;
public class ProgressOvershootTest {
 public static void main(String[] args) {
  DirectoryObject a = DirectoryObject.createInstance("/a"), b = DirectoryObject.createInstance("/b");
  // 目标同时含 /a 与其下的 f1 时，扫描器会把 f1 送两次
  List<FileObject> scanned = List.of(FileObject.createInstance(a, "f1"), FileObject.createInstance(a, "f2"),
                                     FileObject.createInstance(a, "f1"), FileObject.createInstance(b, "f3"));
  ICvsFiles cvsFiles = visitor -> { for (FileObject f : scanned) visitor.handleFile(f, null, true); };
  List<Double> reported = new ArrayList<>();
  FileInfoAndDirectoryResponseProgressHandler handler = new FileInfoAndDirectoryResponseProgressHandler(reported::add, cvsFiles);
  for (String dir : new String[]{"/a", "/b", "/c"}) handler.processingDirectory(DirectoryObject.createInstance(dir));
  for (double value : reported) if (value < 0.0 || value > 1.0) throw new AssertionError("进度应落在 [0, 1]，实际 " + reported);
  if (reported.isEmpty() || reported.get(reported.size() - 1) != 1.0) throw new AssertionError("全部目录处理完应报 1.0，实际 " + reported);
  System.out.println("FileInfoAndDirectoryResponseProgressHandler: OK " + reported);
 }
}
''')
    classpath = str(IDE_LIB / "*")
    subprocess.run([str(JAVA / "javac"), "--release", "17", "-encoding", "UTF-8", "-cp", classpath,
                    "-sourcepath", str(ROOT / "javacvs-src"), "-implicit:class", "-d", str(tmp), str(harness)], check=True)
    subprocess.run([str(JAVA / "java"), "-cp", str(tmp) + os.pathsep + classpath, "ProgressOvershootTest"], check=True, timeout=60)
