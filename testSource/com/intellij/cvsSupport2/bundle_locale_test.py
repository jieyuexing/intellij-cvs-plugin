"""离线运行真实 JavaCvsSrcBundle 与 SmartCvsSrcBundle：系统语言是中文、IDE 没有选中文界面时，文案不得跟着系统语言变成中文；可用 CVS_TEST_ROOT 跑改动前的红样本。"""
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

with tempfile.TemporaryDirectory(prefix="cvs-bundle-locale-") as tmp_name:
    tmp = Path(tmp_name)
    harness = tmp / "BundleLocaleTest.java"
    harness.write_text(r'''
import org.netbeans.lib.cvsclient.JavaCvsSrcBundle;
import org.netbeans.lib.cvsclient.SmartCvsSrcBundle;
public class BundleLocaleTest {
 static void check(String actual, String expected) {
  if (!expected.equals(actual)) throw new AssertionError("系统语言 " + java.util.Locale.getDefault() + " 下应为 \"" + expected + "\"，实际 \"" + actual + "\"");
 }
 public static void main(String[] args) {
  check(JavaCvsSrcBundle.message("file.status.needs.merge"), "Needs Merge");
  check(SmartCvsSrcBundle.message("could.not.delete.file.error.message", "a.txt"), args[0]);
  System.out.println("JavaCvsSrcBundle / SmartCvsSrcBundle: OK");
 }
}
''')
    key = "could.not.delete.file.error.message="
    base = next(line for line in (ROOT / "smartcvs-src/messages/SmartCvsSrcBundle.properties").read_text(encoding="utf-8").splitlines()
                if line.startswith(key))[len(key):]
    expected = base.replace("''", "'").replace("{0}", "a.txt")
    classpath = os.pathsep.join([str(tmp), str(ROOT / "javacvs-src"), str(ROOT / "smartcvs-src"), str(IDE_LIB / "*")])
    sources = [harness, ROOT / "javacvs-src/org/netbeans/lib/cvsclient/JavaCvsSrcBundle.java",
               ROOT / "smartcvs-src/org/netbeans/lib/cvsclient/SmartCvsSrcBundle.java"]
    subprocess.run([str(JAVA / "javac"), "--release", "17", "-encoding", "UTF-8", "-cp", str(IDE_LIB / "*"), "-d", str(tmp), *map(str, sources)], check=True)
    subprocess.run([str(JAVA / "java"), "-Duser.language=zh", "-Duser.region=CN", "-cp", classpath, "BundleLocaleTest", expected], check=True, timeout=60)
