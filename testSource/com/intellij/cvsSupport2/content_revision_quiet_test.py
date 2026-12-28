"""验证 CvsContentRevision.getContentAsBytes() 在后台线程静默执行，不再走派发线程，且取消与错误仍能抛出（issue #6）。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

STUBS = {
    "com/intellij/CvsBundle.java": """
package com.intellij;
public class CvsBundle {
  public static String message(String key, Object... args) { return key; }
}
""",
    "com/intellij/openapi/cvsIntegration/CvsResult.java": """
package com.intellij.openapi.cvsIntegration;
import com.intellij.openapi.vcs.VcsException;
import java.util.List;
public interface CvsResult {
  boolean isCanceled();
  boolean hasErrors();
  List<VcsException> getErrors();
  VcsException composeError();
}
""",
    "com/intellij/cvsSupport2/CvsResultEx.java": """
package com.intellij.cvsSupport2;
import com.intellij.cvsSupport2.cvshandlers.CvsHandler;
import com.intellij.openapi.cvsIntegration.CvsResult;
import com.intellij.openapi.vcs.VcsException;
import java.util.*;
public class CvsResultEx implements CvsResult {
  private final List<VcsException> myErrors = new ArrayList<>();
  private boolean myCanceled;
  public void addAllErrors(List<VcsException> errors) { myErrors.addAll(errors); }
  public void setIsCanceled() { myCanceled = true; }
  public boolean isCanceled() { return myCanceled; }
  public boolean hasErrors() { return !myErrors.isEmpty(); }
  public List<VcsException> getErrors() { return myErrors; }
  public VcsException composeError() {
    if (myErrors.isEmpty()) return null;
    return myErrors.get(0);
  }
  public boolean finishedUnsuccessfully(CvsHandler handler) { return myCanceled || hasErrors(); }
}
""",
    "com/intellij/cvsSupport2/config/CvsConfiguration.java": """
package com.intellij.cvsSupport2.config;
import com.intellij.openapi.project.Project;
public class CvsConfiguration {
  public boolean SHOW_OUTPUT = true;
  public static CvsConfiguration getInstance(Project project) { return new CvsConfiguration(); }
}
""",
    "com/intellij/cvsSupport2/ui/CvsTabbedWindow.java": """
package com.intellij.cvsSupport2.ui;
import com.intellij.openapi.project.Project;
import com.intellij.util.ui.ErrorTreeView;
public class CvsTabbedWindow {
  public static volatile int openCalls;
  public static CvsTabbedWindow getInstance(Project project) {
    openCalls++;
    throw new AssertionError("静默操作不应打开 CvsTabbedWindow");
  }
  public Object getOutput() { return new Object(); }
  public ErrorTreeView getErrorsTreeView() { throw new AssertionError("静默操作不应访问 ErrorsTreeView"); }
}
""",
    "com/intellij/cvsSupport2/connections/CvsEnvironment.java": """
package com.intellij.cvsSupport2.connections;
public interface CvsEnvironment {}
""",
    "com/intellij/cvsSupport2/cvsoperations/dateOrRevision/RevisionOrDate.java": """
package com.intellij.cvsSupport2.cvsoperations.dateOrRevision;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
public interface RevisionOrDate {
  CvsRevisionNumber getCvsRevisionNumber();
}
""",
    "com/intellij/cvsSupport2/history/CvsRevisionNumber.java": """
package com.intellij.cvsSupport2.history;
import com.intellij.openapi.vcs.history.VcsRevisionNumber;
public class CvsRevisionNumber implements VcsRevisionNumber {
  private final String myValue;
  public CvsRevisionNumber(String value) { myValue = value; }
  @Override public String asString() { return myValue; }
  @Override public int compareTo(VcsRevisionNumber o) { return 0; }
}
""",
    "com/intellij/cvsSupport2/util/CvsCharsetUtil.java": """
package com.intellij.cvsSupport2.util;
import java.nio.charset.Charset;
public class CvsCharsetUtil {
  public static String bytesToString(byte[] bytes, Charset charset) { return new String(bytes, charset); }
}
""",
    "com/intellij/cvsSupport2/CvsUtil.java": """
package com.intellij.cvsSupport2;
import com.intellij.openapi.vcs.FilePath;
public class CvsUtil {
  public static byte[] restoreWorkingFileLineSeparators(byte[] content, FilePath path, boolean isBinary) {
    return content;
  }
}
""",
    "com/intellij/cvsSupport2/cvsExecution/ModalityContext.java": """
package com.intellij.cvsSupport2.cvsExecution;
import com.intellij.openapi.project.Project;
import org.jetbrains.annotations.NotNull;
public interface ModalityContext {
  void runInDispatchThread(@NotNull Runnable action, Project project);
}
""",
    "com/intellij/cvsSupport2/cvsExecution/ModalityContextImpl.java": """
package com.intellij.cvsSupport2.cvsExecution;
import com.intellij.openapi.application.ModalityState;
import com.intellij.openapi.project.Project;
import org.jetbrains.annotations.NotNull;
public class ModalityContextImpl implements ModalityContext {
  public static volatile int dispatchCalls;
  public ModalityContextImpl(ModalityState state) {}
  @Override public void runInDispatchThread(@NotNull Runnable action, Project project) {
    dispatchCalls++;
    throw new IllegalStateException("Calling invokeAndWait from read-action leads to possible deadlock.");
  }
}
""",
    "com/intellij/cvsSupport2/cvsExecution/CvsOperationExecutorCallback.java": """
package com.intellij.cvsSupport2.cvsExecution;
public interface CvsOperationExecutorCallback {
  CvsOperationExecutorCallback EMPTY = new CvsOperationExecutorCallback() {};
  default void executeInProgressAfterAction(ModalityContext context) {}
  default void executionFinished(boolean successfully) {}
  default void executionFinishedSuccessfully() {}
}
""",
    "com/intellij/cvsSupport2/cvshandlers/CvsHandler.java": """
package com.intellij.cvsSupport2.cvshandlers;
import com.intellij.cvsSupport2.cvsExecution.ModalityContext;
import com.intellij.openapi.progress.PerformInBackgroundOption;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.VcsException;
import java.util.*;
public class CvsHandler {
  public static final CvsHandler NULL = new CvsHandler("null");
  private final String myTitle;
  public CvsHandler(String title) { myTitle = title; }
  public String getTitle() { return myTitle; }
  public boolean canBeCanceled() { return true; }
  public PerformInBackgroundOption getBackgroundOption(Project project) { return null; }
  public void beforeLogin() {}
  public void run(Project project, ModalityContext context) {}
  public void finish() {}
  public void connectToOutputView(Object output, Project project) {
    throw new AssertionError("静默操作不应连接输出窗口");
  }
  public List<VcsException> getErrors() { return Collections.emptyList(); }
  public List<VcsException> getErrorsExceptAborted() { return Collections.emptyList(); }
}
""",
    "com/intellij/cvsSupport2/cvsoperations/cvsContent/GetFileContentOperation.java": """
package com.intellij.cvsSupport2.cvsoperations.cvsContent;
import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.RevisionOrDate;
import com.intellij.openapi.progress.ProcessCanceledException;
import com.intellij.openapi.vcs.VcsException;
import java.io.File;
import java.util.*;
public class GetFileContentOperation {
  public static volatile String mode = "success";
  public static volatile byte[] payload = "hello".getBytes();
  public static volatile VcsException error = new VcsException("load failed");
  private boolean myLoaded;
  private byte[] myBytes;
  private final List<VcsException> myErrors = new ArrayList<>();
  public GetFileContentOperation(File file, CvsEnvironment env, RevisionOrDate rev) {}
  public void executeForTest() {
    if ("cancel".equals(mode)) {
      throw new ProcessCanceledException();
    }
    if ("error".equals(mode)) {
      myErrors.add(error);
      return;
    }
    myLoaded = true;
    myBytes = payload;
  }
  public List<VcsException> getErrors() { return myErrors; }
  public boolean isLoaded() { return myLoaded; }
  public byte[] getFileBytes() { return myBytes; }
}
""",
    "com/intellij/cvsSupport2/cvshandlers/CommandCvsHandler.java": """
package com.intellij.cvsSupport2.cvshandlers;
import com.intellij.cvsSupport2.cvsExecution.ModalityContext;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.GetFileContentOperation;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.VcsException;
import java.util.List;
public class CommandCvsHandler extends CvsHandler {
  private final GetFileContentOperation myOperation;
  public CommandCvsHandler(String title, GetFileContentOperation op) {
    super(title);
    myOperation = op;
  }
  @Override public void run(Project project, ModalityContext context) {
    myOperation.executeForTest();
  }
  @Override public List<VcsException> getErrors() { return myOperation.getErrors(); }
  @Override public List<VcsException> getErrorsExceptAborted() { return myOperation.getErrors(); }
}
""",
    "com/intellij/openapi/application/ApplicationManager.java": """
package com.intellij.openapi.application;
import java.lang.reflect.*;
public class ApplicationManager {
  public static Application getApplication() {
    return (Application) Proxy.newProxyInstance(
      Application.class.getClassLoader(),
      new Class<?>[]{Application.class},
      (proxy, method, args) -> {
        String name = method.getName();
        if ("isDispatchThread".equals(name)) return Boolean.FALSE;
        if ("isUnitTestMode".equals(name)) return Boolean.FALSE;
        if ("getDefaultModalityState".equals(name)) return ModalityState.nonModal();
        if ("invokeLater".equals(name)) return null;
        if ("invokeAndWait".equals(name)) {
          throw new IllegalStateException("Calling invokeAndWait from read-action leads to possible deadlock.");
        }
        Class<?> rt = method.getReturnType();
        if (rt == boolean.class) return Boolean.FALSE;
        if (rt == int.class) return 0;
        return null;
      }
    );
  }
}
""",
    "com/intellij/openapi/progress/ProgressManager.java": """
package com.intellij.openapi.progress;
import com.intellij.openapi.project.Project;
public class ProgressManager {
  private static final ProgressManager INSTANCE = new ProgressManager();
  public static ProgressManager getInstance() { return INSTANCE; }
  public ProgressIndicator getProgressIndicator() { return null; }
  public void run(Task task) { throw new AssertionError("后台线程不应启动 ProgressManager Task"); }
  public boolean runProcessWithProgressSynchronously(Runnable r, String title, boolean canBeCanceled, Project project) {
    throw new AssertionError("后台线程不应启动同步进度条");
  }
}
""",
    "com/intellij/openapi/ui/Messages.java": """
package com.intellij.openapi.ui;
public class Messages {
  public static volatile int errorDialogCalls;
  public static void showErrorDialog(String message, String title) {
    errorDialogCalls++;
    throw new AssertionError("静默操作不应弹错误对话框: " + message);
  }
}
""",
    "com/intellij/openapi/wm/StatusBar.java": """
package com.intellij.openapi.wm;
import com.intellij.openapi.project.Project;
public interface StatusBar {
  final class Info {
    public static void set(String text, Project project) {}
  }
}
""",
    "com/intellij/openapi/vcs/actions/VcsContextFactory.java": """
package com.intellij.openapi.vcs.actions;
import com.intellij.openapi.vcs.FilePath;
import java.io.File;
import java.lang.reflect.*;
public interface VcsContextFactory {
  final class SERVICE {
    public static VcsContextFactory getInstance() {
      return (VcsContextFactory) Proxy.newProxyInstance(
        VcsContextFactory.class.getClassLoader(),
        new Class<?>[]{VcsContextFactory.class},
        (p, m, a) -> {
          if ("createFilePathOn".equals(m.getName())) {
            File f = (File) a[0];
            return Proxy.newProxyInstance(
              FilePath.class.getClassLoader(),
              new Class<?>[]{FilePath.class},
              (fp, fm, fa) -> {
                if ("getIOFile".equals(fm.getName())) return f;
                if ("getName".equals(fm.getName())) return f.getName();
                if ("getPath".equals(fm.getName())) return f.getPath();
                if ("getCharset".equals(fm.getName())) return java.nio.charset.StandardCharsets.UTF_8;
                return null;
              }
            );
          }
          return null;
        }
      );
    }
  }
  FilePath createFilePathOn(File file);
}
""",
    "ContentRevisionQuietFixture.java": """
import com.intellij.cvsSupport2.changeBrowser.CvsContentRevision;
import com.intellij.cvsSupport2.cvsExecution.ModalityContextImpl;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.GetFileContentOperation;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.cvsSupport2.ui.CvsTabbedWindow;
import com.intellij.openapi.progress.ProcessCanceledException;
import com.intellij.openapi.ui.Messages;
import com.intellij.openapi.vcs.VcsException;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

public class ContentRevisionQuietFixture {
  private static void check(boolean ok, String msg) {
    if (!ok) throw new AssertionError(msg);
  }

  private static CvsContentRevision newRevision() {
    return new CvsContentRevision(new File("a.txt"), new File("a.txt"), () -> new CvsRevisionNumber("1.1"), null, null);
  }

  public static void main(String[] args) throws Exception {
    String mode = args[0];
    ModalityContextImpl.dispatchCalls = 0;
    CvsTabbedWindow.openCalls = 0;
    Messages.errorDialogCalls = 0;
    GetFileContentOperation.mode = mode;

    switch (mode) {
      case "success" -> {
        byte[] expected = "content-ok".getBytes(StandardCharsets.UTF_8);
        GetFileContentOperation.payload = expected;
        byte[] actual = newRevision().getContentAsBytes();
        check(Arrays.equals(expected, actual), "返回字节与预期不符");
      }
      case "cancel" -> {
        boolean canceled = false;
        try {
          newRevision().getContentAsBytes();
        } catch (ProcessCanceledException e) {
          canceled = true;
        }
        check(canceled, "取消异常未被抛出");
      }
      case "error" -> {
        boolean threw = false;
        String message = null;
        try {
          newRevision().getContentAsBytes();
        } catch (VcsException e) {
          threw = true;
          message = e.getMessage();
        }
        check(threw, "VcsException 未被抛出");
        check(message != null && message.contains("load failed"), "错误信息丢失: " + message);
      }
      default -> throw new IllegalArgumentException(mode);
    }

    check(ModalityContextImpl.dispatchCalls == 0, "后台线程不应调用 runInDispatchThread，实际次数=" + ModalityContextImpl.dispatchCalls);
    check(CvsTabbedWindow.openCalls == 0, "静默操作不应打开输出窗口");
    check(Messages.errorDialogCalls == 0, "静默操作不应弹出错误对话框");
    System.out.println(mode + ": OK");
  }
}
""",
}


class ContentRevisionQuietTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-content-rev-quiet-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        sources = []
        for rel, content in STUBS.items():
            path = cls.scratch / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            sources.append(path)
        for rel in (
            "cvs-plugin/src/com/intellij/cvsSupport2/changeBrowser/CvsContentRevision.java",
            "cvs-plugin/src/com/intellij/cvsSupport2/cvsExecution/CvsOperationExecutor.java",
        ):
            sources.append(ROOT / rel)
        platform = os.pathsep.join(str(path) for path in (
            IDE_LIB / "*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        subprocess.run(
            [JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform, "-d", cls.scratch, *sources],
            check=True,
        )

    def run_case(self, mode):
        proc = subprocess.run(
            [JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath, "ContentRevisionQuietFixture", mode],
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, msg=f"{mode} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn(f"{mode}: OK", proc.stdout)

    def test_background_success_skips_dispatch(self):
        self.run_case("success")

    def test_background_cancel_propagates_without_dispatch(self):
        self.run_case("cancel")

    def test_background_error_propagates_without_dispatch(self):
        self.run_case("error")


if __name__ == "__main__":
    unittest.main(verbosity=2)
