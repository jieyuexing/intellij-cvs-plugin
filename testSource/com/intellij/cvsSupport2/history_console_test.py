"""离线验证历史加载与 CVS 输出分批（issue #5）。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
SOURCE = ROOT / "cvs-plugin/src/com/intellij"
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

HARNESS = r'''
import com.intellij.openapi.application.Application;
import com.intellij.openapi.application.ApplicationManager;
import com.intellij.openapi.editor.*;
import com.intellij.util.ui.EditorAdapter;

import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Proxy;
import java.util.ArrayDeque;
import java.util.Deque;

public class HistoryConsoleTest extends ApplicationManager {
  private final Deque<Runnable> edt = new ArrayDeque<>();
  private final StringBuilder text = new StringBuilder();
  private int inserts;
  private int scrolls;
  private boolean disposed;

  private void run() {
    ourApplication = stub(Application.class, (proxy, method, args) -> {
      check(method.getName().equals("invokeLater"), method.getName());
      edt.addLast((Runnable)args[0]);
      return null;
    });
    Document document = stub(Document.class, (proxy, method, args) -> switch (method.getName()) {
      case "getTextLength" -> text.length();
      case "insertString" -> {
        text.insert((int)args[0], (CharSequence)args[1]);
        inserts++;
        yield null;
      }
      default -> throw new AssertionError(method.getName());
    });
    CaretModel caret = stub(CaretModel.class, (proxy, method, args) -> {
      check(method.getName().equals("moveToOffset") && (int)args[0] == text.length(), "光标应移至末尾");
      return null;
    });
    ScrollingModel scrolling = stub(ScrollingModel.class, (proxy, method, args) -> {
      check(method.getName().equals("scrollToCaret"), method.getName());
      scrolls++;
      return null;
    });
    Editor editor = stub(Editor.class, (proxy, method, args) -> switch (method.getName()) {
      case "isDisposed" -> disposed;
      case "getDocument" -> document;
      case "getCaretModel" -> caret;
      case "getScrollingModel" -> scrolling;
      default -> throw new AssertionError(method.getName());
    });

    EditorAdapter output = new EditorAdapter(editor, null, true);
    StringBuilder expected = new StringBuilder();
    output.appendString(null, null);
    for (int i = 0; i < 1000; i++) {
      String line = "revision " + i;
      output.appendString(i % 2 == 0 ? line : line + "\n", null);
      expected.append(line).append('\n');
    }
    check(edt.size() == 1 && inserts == 0, "1000 条消息的待执行 EDT 任务数应为 1，实际为 " + edt.size());
    edt.removeFirst().run();
    check(inserts == 1 && scrolls == 1, "每批应只插入与滚动一次");
    check(text.toString().contentEquals(expected), "需保留文本、消息顺序和原有换行规则");

    output.appendString("下一批", null);
    edt.removeFirst().run();
    check(inserts == 2 && text.toString().endsWith("下一批\n"), "后续批次应继续刷新");

    output.appendString("关闭后丢弃", null);
    disposed = true;
    edt.removeFirst().run();
    check(inserts == 2 && scrolls == 2, "已释放的编辑器不应再接收输出");
    System.out.println("CVS 输出：1000 条消息、1 个 EDT 任务、1 次文档插入");
  }

  private static <T> T stub(Class<T> type, InvocationHandler handler) {
    return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type}, handler));
  }

  private static void check(boolean condition, String message) {
    if (!condition) throw new AssertionError(message);
  }

  public static void main(String[] args) {
    new HistoryConsoleTest().run();
  }
}
'''


class HistoryConsoleTest(unittest.TestCase):
    def test_history_runs_quietly(self):
        source = (SOURCE / "cvsSupport2/changeBrowser/LoadHistoryOperation.java").read_text(encoding="utf-8")
        before_run = source.split("private CvsResult internalRun(Project project)", 1)[1].split(".performActionSync(", 1)[0]
        self.assertIn("executor.setIsQuietOperation(true);", before_run)

    def test_console_batches_document_writes(self):
        with tempfile.TemporaryDirectory(prefix="cvs-history-console-") as tmp_name:
            tmp = Path(tmp_name)
            harness = tmp / "HistoryConsoleTest.java"
            harness.write_text(HARNESS, encoding="utf-8")
            # 只替换平台写动作入口。队列、文档和编辑器使用平台接口。
            write_action = tmp / "DocumentUtil.java"
            write_action.write_text("""
package com.intellij.util;
public class DocumentUtil {
  public static void writeInRunUndoTransparentAction(Runnable action) { action.run(); }
}
""", encoding="utf-8")
            platform = str(IDE_LIB / "*")
            subprocess.run([str(JAVA / "javac"), "--release", "17", "-encoding", "UTF-8", "-cp", platform,
                            "-d", tmp, harness, write_action, SOURCE / "util/ui/EditorAdapter.java"], check=True)
            subprocess.run([str(JAVA / "java"), "-cp", os.pathsep.join((str(tmp), platform)),
                            "HistoryConsoleTest"], check=True, timeout=60)


if __name__ == "__main__":
    unittest.main()
