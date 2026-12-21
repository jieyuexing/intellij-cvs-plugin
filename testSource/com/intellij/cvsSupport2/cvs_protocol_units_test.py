"""离线验证 CVS 修订排序、错误分类、合并备份模式和读取取消。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))


def run_fixture(name, harness, production, stubs=None, args=()):
    """从源码重编被测类，其余依赖使用离线构建产物和本机 IDEA 库。"""
    with tempfile.TemporaryDirectory(prefix="cvs-unit-") as temporary:
        tmp = Path(temporary)
        vcs_lib = IDE_LIB.parent / "plugins/platform-vcs-plugin/lib"
        classpath = os.pathsep.join(map(str, (
            tmp, PROJECT / "build/classes/java/main", PROJECT / "build/resources/main",
            IDE_LIB / "*", vcs_lib / "*", vcs_lib / "modules/*",
        )))
        generated = []
        for relative, text in {**(stubs or {}), name + ".java": harness}.items():
            source = tmp / relative
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_text(text, encoding="utf-8")
            generated.append(source)
        subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", classpath,
                        "-d", tmp, *generated, *(ROOT / path for path in production)], check=True)
        subprocess.run([JAVA / "java", "-Djava.io.tmpdir=" + temporary, "-cp", classpath,
                        name, tmp, *args], check=True, timeout=90)


HARNESS = r"""
import com.intellij.cvsSupport2.Progress;
import com.intellij.cvsSupport2.cvsoperations.common.UpdatedFilesManager;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorMessagesProcessor;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesTranslator;
import com.intellij.cvsSupport2.errorHandling.CvsException;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.cvsSupport2.javacvsImpl.io.InputStreamWrapper;
import com.intellij.cvsSupport2.javacvsImpl.io.ReadThread;
import com.intellij.cvsSupport2.javacvsImpl.io.ReadWriteStatistics;
import com.intellij.openapi.progress.ProcessCanceledException;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import org.netbeans.lib.cvsclient.ICvsCommandStopper;
import org.netbeans.lib.cvsclient.util.SimpleStringPattern;

public class CvsProtocolUnits {
  static void check(boolean ok, String message) {
    if (!ok) throw new AssertionError(message);
  }

  static void revisions() {
    String[][] cases = {
      {"1.2", "1.2", "0"}, {"1.1", "1.6", "-1"}, {"1.6", "1.2", "1"},
      {"1.1.10", "1.1", "1"}, {"1.1", "1.1.10", "-1"}, {"1.2", "1.11", "-1"}
    };
    for (var item : cases) {
      var left = new CvsRevisionNumber(item[0]);
      var right = new CvsRevisionNumber(new String(item[1]));
      int order = Integer.parseInt(item[2]);
      check(left.compareTo(right) == order, "修订顺序：" + left + " 对 " + right);
      check(left.equals(right) == (order == 0), "修订相等关系：" + left + " 对 " + right);
      if (order == 0) check(left.hashCode() == right.hashCode(), "相同修订的 hash");
    }
  }

  static void errors() {
    var processor = new ErrorMessagesProcessor();
    var translator = new CvsMessagesTranslator(processor, null, new UpdatedFilesManager(), "");
    check(processor.getErrors().isEmpty(), "无消息时错误列表为空");
    String text = "Any message";
    translator.messageSent(text, text.getBytes(StandardCharsets.UTF_8), true, false);
    check(processor.getErrors().isEmpty(), "普通文本带 error 标记后仍应等待分类");
    String abort = "cvs [server aborted] bla-bla-bla";
    translator.messageSent(abort, abort.getBytes(StandardCharsets.UTF_8), true, false);
    var errors = processor.getErrors();
    check(errors.size() == 1, "服务端中止只生成一条错误：" + errors);
    var error = errors.get(0);
    check(error instanceof CvsException && !error.isWarning(), "中止是 CVS 错误");
    check(Arrays.equals(error.getMessages(), new String[]{abort}), "中止原文应完整保留");
  }

  static void backupPattern() {
    var pattern = new SimpleStringPattern(".#*");
    check(pattern.doesMatch(".#file_name1.2.4"), "合并备份应匹配 .#*");
    check(!pattern.doesMatch("file_name1.2.4"), "普通文件不应匹配 .#*");
  }

  static final class Stopper implements ICvsCommandStopper {
    final AtomicBoolean aborted = new AtomicBoolean();
    public boolean isAborted() { return aborted.get(); }
    public boolean isAlive() { return true; }
    public void resetAlive() {}
  }

  static final class Stream extends InputStreamWrapper {
    private Thread worker;

    Stream(InputStream input, Stopper stopper) {
      super(input, stopper, new ReadWriteStatistics(Progress.DEAF));
    }

    @Override
    protected void startThread(Runnable task) {
      worker = new Thread(task, "测试 CVS 读取");
      worker.setDaemon(true);
      worker.start();
    }
  }

  static void awaitExit(Stream stream) throws InterruptedException {
    stream.worker.join(10_000);
    check(!stream.worker.isAlive(), "关闭后读线程应退出");
    check(ReadThread.READ_THREADS.isEmpty(), "读线程退出后应注销");
  }

  static void readAndClose() throws Exception {
    byte[] data = new byte[300_000];
    for (int i = 0; i < data.length; i++) data[i] = (byte)i;
    Stream bulk = new Stream(new ByteArrayInputStream(data), new Stopper());
    try (bulk) {
      check(Arrays.equals(data, bulk.readAllBytes()), "跨缓冲批量读取应保持字节顺序和长度");
      check(bulk.read() == -1, "批量读取后的 EOF");
    }
    awaitExit(bulk);

    Stream single = new Stream(new ByteArrayInputStream(Arrays.copyOf(data, 256)), new Stopper());
    try (single) {
      for (int i = 0; i < 256; i++) {
        check(single.read() == i, "逐字节读取应返回无符号值：" + i);
      }
      check(single.read() == -1, "逐字节读取后的 EOF");
    }
    awaitExit(single);

    for (int i = 0; i < 32; i++) {
      Stream stream = new Stream(new ByteArrayInputStream(new byte[]{1, 2}), new Stopper());
      try (stream) {
        check(stream.read() == 1, "重复打开不能提前 EOF，轮次 " + i);
      }
      awaitExit(stream);
    }
  }

  static void cancelBlockedRead() throws Exception {
    var entered = new CountDownLatch(1);
    var release = new CountDownLatch(1);
    var input = new InputStream() {
      public int read() throws IOException {
        entered.countDown();
        try { release.await(); }
        catch (InterruptedException failure) { throw new IOException(failure); }
        return -1;
      }
    };
    var stopper = new Stopper();
    Stream stream = new Stream(input, stopper);
    var reader = Executors.newSingleThreadExecutor();
    try (stream) {
      var result = reader.submit(() -> {
        try { return stream.read(); }
        catch (ProcessCanceledException expected) { return expected; }
      });
      check(entered.await(10, TimeUnit.SECONDS), "底层流应进入阻塞读取");
      stopper.aborted.set(true);
      Object value;
      try { value = result.get(15, TimeUnit.SECONDS); }
      catch (TimeoutException failure) {
        throw new AssertionError("底层仍阻塞时，读取方应收到取消", failure);
      }
      check(value instanceof ProcessCanceledException, "读取方应收到取消，实际：" + value);
    }
    finally {
      release.countDown();
      reader.shutdownNow();
      awaitExit(stream);
    }
  }

  public static void main(String[] args) throws Exception {
    var cases = args.length == 1 ? List.of("revision", "errors", "pattern", "stream", "cancel") : List.of(args[1]);
    for (String name : cases) {
      switch (name) {
        case "revision" -> revisions();
        case "errors" -> errors();
        case "pattern" -> backupPattern();
        case "stream" -> readAndClose();
        case "cancel" -> cancelBlockedRead();
        default -> throw new IllegalArgumentException(name);
      }
      System.out.println(name + "：通过");
    }
  }
}
"""

if __name__ == "__main__":
    run_fixture("CvsProtocolUnits", HARNESS, [
        "cvs-core/src/com/intellij/cvsSupport2/history/CvsRevisionNumber.java",
        "cvs-core/src/com/intellij/cvsSupport2/javacvsImpl/io/InputStreamWrapper.java",
        "cvs-core/src/com/intellij/cvsSupport2/javacvsImpl/io/ReadThread.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsErrors/ErrorMessagesProcessor.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsMessages/CvsMessagesTranslator.java",
        "javacvs-src/org/netbeans/lib/cvsclient/util/SimpleStringPattern.java",
    ], args=sys.argv[1:])
