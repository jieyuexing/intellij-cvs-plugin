"""离线回归测试：覆盖 CvsFileOperationsTest 与 EntriesManagerTest 的生产处理器与缓存逻辑。"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

PROJECT = Path(__file__).resolve().parents[4]
SRC_ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JBR = Path(os.environ.get("JAVA_HOME") or os.environ["CVS_IDEA_JBR"])
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", JBR.parents[2] / "lib"))


def build_platform_cp():
    platform_vcs = IDE_LIB.parent / "plugins/platform-vcs-plugin/lib"
    return os.pathsep.join(str(p) for p in (
        PROJECT / "build/classes/java/main",
        PROJECT / "build/resources/main",
        PROJECT / "lib/trilead-ssh2-build213.jar",
        IDE_LIB / "*",
        platform_vcs / "*",
        platform_vcs / "modules/*",
    ))


# 最小平台与 Action 替身：运行真实的 CvsFileOperationsHandler、CvsStorageSupportingDeletionComponent、
# DeleteHandler、AddHandler、DeletedCVSDirectoryStorage、CvsEntriesManager、CvsInfo、CvsUtil。
STUBS = {
    "com/intellij/openapi/application/ApplicationManager.java": """
package com.intellij.openapi.application;
import java.lang.reflect.Proxy;
public class ApplicationManager {
  private static final Application APP = (Application)Proxy.newProxyInstance(
    ApplicationManager.class.getClassLoader(),
    new Class<?>[]{Application.class},
    (p, m, a) -> switch (m.getName()) {
      case "runReadAction", "invokeLater" -> { if (a != null && a.length > 0 && a[0] instanceof Runnable r) r.run(); yield null; }
      case "isUnitTestMode", "isReadAccessAllowed", "isWriteAccessAllowed", "isDispatchThread" -> true;
      case "isDisposed" -> false;
      default -> null;
    });
  public static Application getApplication() { return APP; }
}
""",
    "com/intellij/application/options/CodeStyle.java": r"""
package com.intellij.application.options;
public class CodeStyle {
  public static CodeStyle getDefaultSettings() { return new CodeStyle(); }
  public String getLineSeparator() { return "\n"; }
}
""",
    "com/intellij/openapi/application/PathManager.java": """
package com.intellij.openapi.application;
public class PathManager {
  public static String getSystemPath() { return System.getProperty("idea.system.path"); }
}
""",
    "com/intellij/openapi/components/ServiceManager.java": """
package com.intellij.openapi.components;
import com.intellij.openapi.project.Project;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
public class ServiceManager {
  public static final Map<Class<?>, Object> SERVICES = new ConcurrentHashMap<>();
  @SuppressWarnings("unchecked")
  public static <T> T getService(Class<T> cls) { return (T)SERVICES.get(cls); }
  @SuppressWarnings("unchecked")
  public static <T> T getService(Project project, Class<T> cls) { return (T)SERVICES.get(cls); }
}
""",
    "com/intellij/openapi/project/ProjectManager.java": """
package com.intellij.openapi.project;
public class ProjectManager {
  private static final ProjectManager INSTANCE = new ProjectManager();
  public static ProjectManager getInstance() { return INSTANCE; }
  public Project[] getOpenProjects() { return new Project[0]; }
}
""",
    "com/intellij/openapi/vcs/FileStatusManager.java": """
package com.intellij.openapi.vcs;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class FileStatusManager {
  private static final FileStatusManager INSTANCE = new FileStatusManager();
  public static FileStatusManager getInstance(Project p) { return INSTANCE; }
  public void fileStatusChanged(VirtualFile f) {}
}
""",
    "com/intellij/openapi/vcs/changes/VcsDirtyScopeManager.java": """
package com.intellij.openapi.vcs.changes;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class VcsDirtyScopeManager {
  private static final VcsDirtyScopeManager INSTANCE = new VcsDirtyScopeManager();
  public static VcsDirtyScopeManager getInstance(Project p) { return INSTANCE; }
  public void markEverythingDirty() {}
  public void fileDirty(VirtualFile f) {}
}
""",
    "com/intellij/openapi/vcs/changes/ChangeListManager.java": """
package com.intellij.openapi.vcs.changes;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class ChangeListManager {
  private static final ChangeListManager INSTANCE = new ChangeListManager();
  public static ChangeListManager getInstance(Project p) { return INSTANCE; }
  public boolean isIgnoredFile(VirtualFile f) { return false; }
}
""",
    "com/intellij/openapi/command/CommandEvent.java": """
package com.intellij.openapi.command;
import com.intellij.openapi.project.Project;
public class CommandEvent {
  private final Project myProject;
  private final String myName;
  public CommandEvent(Project project, String name) { myProject = project; myName = name; }
  public Project getProject() { return myProject; }
  public String getCommandName() { return myName; }
}
""",
    "com/intellij/openapi/command/undo/DocumentReferenceManager.java": """
package com.intellij.openapi.command.undo;
import com.intellij.openapi.vfs.VirtualFile;
public class DocumentReferenceManager {
  private static final DocumentReferenceManager INSTANCE = new DocumentReferenceManager();
  public static DocumentReferenceManager getInstance() { return INSTANCE; }
  public DocumentReference create(VirtualFile f) { return null; }
}
""",
    "com/intellij/openapi/command/undo/UndoManager.java": """
package com.intellij.openapi.command.undo;
import com.intellij.openapi.project.Project;
public class UndoManager {
  public static final UndoManager INSTANCE = new UndoManager();
  public int nonUndoableCount = 0;
  public static UndoManager getInstance(Project p) { return INSTANCE; }
  public void nonundoableActionPerformed(DocumentReference ref, boolean global) { nonUndoableCount++; }
}
""",
    "com/intellij/openapi/vfs/VirtualFileManager.java": """
package com.intellij.openapi.vfs;
import com.intellij.openapi.Disposable;
import java.util.*;
public class VirtualFileManager {
  public static final VirtualFileManager INSTANCE = new VirtualFileManager();
  public final List<VirtualFileListener> listeners = new ArrayList<>();
  public static VirtualFileManager getInstance() { return INSTANCE; }
  public static String constructUrl(String protocol, String path) { return protocol + "://" + path; }
  public static String extractPath(String url) {
    int idx = url.indexOf("://");
    return idx >= 0 ? url.substring(idx + 3) : url;
  }
  public void addVirtualFileListener(VirtualFileListener l, Disposable d) { listeners.add(l); }
  public void addVirtualFileManagerListener(VirtualFileManagerListener l, Disposable d) {}
}
""",
    "com/intellij/openapi/vfs/LocalFileSystem.java": """
package com.intellij.openapi.vfs;
import com.intellij.cvsSupport2.util.TestVirtualFile;
import java.io.File;
import java.util.*;
public class LocalFileSystem {
  public static final LocalFileSystem INSTANCE = new LocalFileSystem();
  public final List<LocalFileOperationsHandler> handlers = new ArrayList<>();
  public static LocalFileSystem getInstance() { return INSTANCE; }
  public void registerAuxiliaryFileOperationsHandler(LocalFileOperationsHandler h) { handlers.add(h); }
  public void unregisterAuxiliaryFileOperationsHandler(LocalFileOperationsHandler h) { handlers.remove(h); }
  public VirtualFile findFileByIoFile(File f) { return f != null && f.exists() ? TestVirtualFile.of(f) : null; }
  public VirtualFile findFileByPath(String p) { return p == null ? null : findFileByIoFile(new File(p)); }
  public VirtualFile refreshAndFindFileByIoFile(File f) { return findFileByIoFile(f); }
}
""",
    "com/intellij/openapi/vcs/ProjectLevelVcsManager.java": """
package com.intellij.openapi.vcs;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class ProjectLevelVcsManager {
  public static final ProjectLevelVcsManager INSTANCE = new ProjectLevelVcsManager();
  public AbstractVcs activeVcs;
  public static ProjectLevelVcsManager getInstance(Project p) { return INSTANCE; }
  public AbstractVcs getVcsFor(VirtualFile f) { return activeVcs; }
}
""",
    "com/intellij/cvsSupport2/CvsVcs2.java": """
package com.intellij.cvsSupport2;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.AbstractVcs;
import com.intellij.openapi.vcs.VcsShowConfirmationOption;
public class CvsVcs2 extends AbstractVcs {
  public static CvsVcs2 INSTANCE;
  public VcsShowConfirmationOption.Value removeMode = VcsShowConfirmationOption.Value.DO_ACTION_SILENTLY;
  public VcsShowConfirmationOption.Value addMode = VcsShowConfirmationOption.Value.DO_ACTION_SILENTLY;
  public CvsVcs2(Project p) { super(p, "CVS"); }
  public static CvsVcs2 init(Project p) { INSTANCE = new CvsVcs2(p); return INSTANCE; }
  public static CvsVcs2 getInstance(Project p) { return INSTANCE; }
  @Override public String getDisplayName() { return "CVS"; }
  public VcsShowConfirmationOption getRemoveConfirmation() {
    return new VcsShowConfirmationOption() {
      @Override public Value getValue() { return removeMode; }
      @Override public void setValue(Value v) { removeMode = v; }
      @Override public boolean isPersistent() { return false; }
    };
  }
  public VcsShowConfirmationOption getAddConfirmation() {
    return new VcsShowConfirmationOption() {
      @Override public Value getValue() { return addMode; }
      @Override public void setValue(Value v) { addMode = v; }
      @Override public boolean isPersistent() { return false; }
    };
  }
}
""",
    "com/intellij/cvsSupport2/config/CvsApplicationLevelConfiguration.java": """
package com.intellij.cvsSupport2.config;
public class CvsApplicationLevelConfiguration {
  private static final CvsApplicationLevelConfiguration INSTANCE = new CvsApplicationLevelConfiguration();
  public static CvsApplicationLevelConfiguration getInstance() { return INSTANCE; }
  public static String getCharset() { return "UTF-8"; }
  public static CvsRootConfiguration createNewConfiguration(CvsApplicationLevelConfiguration cfg) {
    return new CvsRootConfiguration();
  }
  public CvsRootConfiguration getConfigurationForCvsRoot(String root) {
    CvsRootConfiguration cfg = new CvsRootConfiguration();
    cfg.CVS_ROOT = root;
    return cfg;
  }
}
""",
    "com/intellij/cvsSupport2/actions/RemoveLocallyFileOrDirectoryAction.java": """
package com.intellij.cvsSupport2.actions;
import com.intellij.cvsSupport2.actions.cvsContext.CvsContext;
import java.util.*;
public class RemoveLocallyFileOrDirectoryAction {
  public static final List<String> RECORDED_REMOVALS = new ArrayList<>();
  public static RemoveLocallyFileOrDirectoryAction createAutomaticallyAction() {
    return new RemoveLocallyFileOrDirectoryAction();
  }
  public RemoveLocallyFileOrDirectoryAction setAutoSave(boolean autoSave) { return this; }
  public void actionPerformed(CvsContext ctx) {
    if (ctx.getDeletedFileNames() != null) RECORDED_REMOVALS.addAll(ctx.getDeletedFileNames());
  }
}
""",
    "com/intellij/cvsSupport2/actions/AddFileOrDirectoryAction.java": """
package com.intellij.cvsSupport2.actions;
import com.intellij.cvsSupport2.actions.cvsContext.CvsContext;
import com.intellij.openapi.vfs.VirtualFile;
import java.util.*;
public class AddFileOrDirectoryAction {
  public static final List<String> RECORDED_ADDS = new ArrayList<>();
  public static AddFileOrDirectoryAction createActionToAddNewFileAutomatically() {
    return new AddFileOrDirectoryAction();
  }
  public void actionPerformed(CvsContext ctx) {
    VirtualFile[] files = ctx.getSelectedFiles();
    if (files != null) {
      for (VirtualFile f : files) RECORDED_ADDS.add(f.getPath());
    }
  }
}
""",
    "com/intellij/cvsSupport2/util/TestVirtualFile.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.openapi.vfs.VirtualFileSystem;
import java.io.*;
import java.nio.file.Files;
import java.util.*;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
public class TestVirtualFile extends VirtualFile {
  private static final Map<String, TestVirtualFile> REGISTRY = new HashMap<>();
  private File myFile;
  private boolean myWasDirectory;
  private boolean myValid = true;
  private TestVirtualFile(File file) {
    myFile = canonical(file);
    myWasDirectory = myFile.isDirectory();
  }
  public static void resetRegistry() { REGISTRY.clear(); }
  private static File canonical(File f) {
    try { return f.getCanonicalFile(); } catch (IOException e) { return f.getAbsoluteFile(); }
  }
  public static TestVirtualFile of(File file) {
    File c = canonical(file);
    String key = c.getPath().replace(File.separatorChar, '/');
    return REGISTRY.computeIfAbsent(key, k -> new TestVirtualFile(c));
  }
  public void markInvalid() { myValid = false; }
  public File getIoFile() { return myFile; }
  private static final VirtualFileSystem FS = new VirtualFileSystem() {
    @Override public @NotNull String getProtocol() { return "file"; }
    @Override public VirtualFile findFileByPath(@NotNull String path) { return TestVirtualFile.of(new File(path)); }
    @Override public void refresh(boolean asynchronous) {}
    @Override public VirtualFile refreshAndFindFileByPath(@NotNull String path) { return findFileByPath(path); }
    @Override public void addVirtualFileListener(@NotNull com.intellij.openapi.vfs.VirtualFileListener listener) {}
    @Override public void removeVirtualFileListener(@NotNull com.intellij.openapi.vfs.VirtualFileListener listener) {}
    @Override protected void deleteFile(Object requestor, @NotNull VirtualFile vFile) {}
    @Override protected void moveFile(Object requestor, @NotNull VirtualFile vFile, @NotNull VirtualFile newParent) {}
    @Override protected void renameFile(Object requestor, @NotNull VirtualFile vFile, @NotNull String newName) {}
    @Override protected @NotNull VirtualFile createChildFile(Object requestor, @NotNull VirtualFile vDir, @NotNull String fileName) { throw new UnsupportedOperationException(); }
    @Override protected @NotNull VirtualFile createChildDirectory(Object requestor, @NotNull VirtualFile vDir, @NotNull String dirName) { throw new UnsupportedOperationException(); }
    @Override protected @NotNull VirtualFile copyFile(Object requestor, @NotNull VirtualFile virtualFile, @NotNull VirtualFile newParent, @NotNull String copyName) { throw new UnsupportedOperationException(); }
    @Override public boolean isReadOnly() { return false; }
  };
  @Override public @NotNull String getName() { return myFile.getName(); }
  @Override public @NotNull VirtualFileSystem getFileSystem() { return FS; }
  @Override public @NotNull String getPath() { return myFile.getPath().replace(File.separatorChar, '/'); }
  @Override public boolean isWritable() { return myFile.canWrite(); }
  @Override public boolean isDirectory() { return myFile.exists() ? myFile.isDirectory() : myWasDirectory; }
  @Override public boolean isValid() { return myValid && myFile.exists(); }
  @Override public VirtualFile getParent() {
    File p = myFile.getParentFile();
    return p == null ? null : TestVirtualFile.of(p);
  }
  @Override public VirtualFile[] getChildren() {
    File[] list = myFile.listFiles();
    if (list == null) return VirtualFile.EMPTY_ARRAY;
    VirtualFile[] out = new VirtualFile[list.length];
    for (int i = 0; i < list.length; i++) out[i] = TestVirtualFile.of(list[i]);
    return out;
  }
  @Override public @Nullable VirtualFile findChild(@NotNull String name) {
    File child = new File(myFile, name);
    return child.exists() ? TestVirtualFile.of(child) : null;
  }
  @Override public void delete(Object requestor) throws IOException {
    if (myFile.exists() && !myFile.delete()) throw new IOException("cannot delete " + myFile);
    myValid = false;
  }
  @Override public @NotNull OutputStream getOutputStream(Object r, long m, long t) throws IOException {
    return new FileOutputStream(myFile);
  }
  @Override public byte @NotNull [] contentsToByteArray() throws IOException {
    return Files.readAllBytes(myFile.toPath());
  }
  @Override public long getTimeStamp() { return myFile.lastModified(); }
  @Override public long getLength() { return myFile.length(); }
  @Override public void refresh(boolean a, boolean r, @Nullable Runnable p) {}
  @Override public @NotNull InputStream getInputStream() throws IOException {
    return new FileInputStream(myFile);
  }
  @Override public boolean equals(Object o) {
    return o instanceof TestVirtualFile && getPath().equals(((TestVirtualFile)o).getPath());
  }
  @Override public int hashCode() { return getPath().hashCode(); }
}
""",
    "com/intellij/cvsSupport2/util/CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
public class CvsVfsUtil {
  public static VirtualFile findFileByIoFile(File f) { return f != null && f.exists() ? TestVirtualFile.of(f) : null; }
  public static VirtualFile findFileByPath(String p) { return p == null ? null : findFileByIoFile(new File(p)); }
  public static VirtualFile refreshAndFindFileByIoFile(File f) { return findFileByIoFile(f); }
  public static VirtualFile getParentFor(File f) { return f == null ? null : findFileByIoFile(f.getParentFile()); }
  public static File getFileFor(VirtualFile f) { return f == null ? null : new File(f.getPath()); }
  public static File getFileFor(VirtualFile p, String n) { return p == null ? new File(n) : new File(p.getPath(), n); }
  public static VirtualFile findChild(VirtualFile p, String n) { return p == null ? null : p.findChild(n); }
  public static long getTimeStamp(VirtualFile f) { return f.getTimeStamp(); }
  public static boolean isWritable(VirtualFile f) { return f.isWritable(); }
}
""",
}

DRIVER = r"""
package com.intellij.cvsSupport2.application;

import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.actions.AddFileOrDirectoryAction;
import com.intellij.cvsSupport2.actions.RemoveLocallyFileOrDirectoryAction;
import com.intellij.cvsSupport2.cvsstatuses.CvsStatusProvider;
import com.intellij.cvsSupport2.util.TestVirtualFile;
import com.intellij.openapi.command.CommandEvent;
import com.intellij.openapi.command.CommandListener;
import com.intellij.openapi.command.undo.UndoManager;
import com.intellij.openapi.components.ServiceManager;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FileStatus;
import com.intellij.openapi.vcs.ProjectLevelVcsManager;
import com.intellij.openapi.vcs.VcsShowConfirmationOption;
import com.intellij.openapi.vfs.*;
import com.intellij.util.messages.MessageBus;
import com.intellij.util.messages.MessageBusConnection;
import com.intellij.util.messages.Topic;
import java.io.*;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import org.netbeans.lib.cvsclient.admin.Entry;

public class FileOpsCacheFixture {
  private static void check(boolean cond, String msg) {
    if (!cond) throw new AssertionError(msg);
  }

  private static CommandListener capturedCommandListener;
  private static Project fakeProject;

  private static void initServices() {
    capturedCommandListener = null;
    RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.clear();
    AddFileOrDirectoryAction.RECORDED_ADDS.clear();
    UndoManager.INSTANCE.nonUndoableCount = 0;
    VirtualFileManager.INSTANCE.listeners.clear();
    LocalFileSystem.INSTANCE.handlers.clear();
    TestVirtualFile.resetRegistry();

    MessageBusConnection conn = (MessageBusConnection)Proxy.newProxyInstance(
      FileOpsCacheFixture.class.getClassLoader(),
      new Class<?>[]{MessageBusConnection.class},
      (p, m, a) -> {
        if ("subscribe".equals(m.getName()) && a != null && a.length == 2 && a[1] instanceof CommandListener) {
          capturedCommandListener = (CommandListener)a[1];
        }
        return null;
      });
    MessageBus bus = (MessageBus)Proxy.newProxyInstance(
      FileOpsCacheFixture.class.getClassLoader(),
      new Class<?>[]{MessageBus.class},
      (p, m, a) -> "connect".equals(m.getName()) ? conn : null);
    fakeProject = (Project)Proxy.newProxyInstance(
      FileOpsCacheFixture.class.getClassLoader(),
      new Class<?>[]{Project.class},
      (p, m, a) -> {
        if ("getMessageBus".equals(m.getName())) return bus;
        if ("equals".equals(m.getName())) return p == a[0];
        if ("hashCode".equals(m.getName())) return System.identityHashCode(p);
        return null;
      });

    CvsVcs2.init(fakeProject);
    ProjectLevelVcsManager.INSTANCE.activeVcs = CvsVcs2.INSTANCE;
    CvsVcs2.INSTANCE.removeMode = VcsShowConfirmationOption.Value.DO_ACTION_SILENTLY;
    CvsVcs2.INSTANCE.addMode = VcsShowConfirmationOption.Value.DO_ACTION_SILENTLY;

    CvsEntriesManager entriesManager = new CvsEntriesManager();
    ServiceManager.SERVICES.put(CvsEntriesManager.class, entriesManager);
    CvsStorageSupportingDeletionComponent comp = new CvsStorageSupportingDeletionComponent(fakeProject);
    ServiceManager.SERVICES.put(CvsStorageSupportingDeletionComponent.class, comp);
  }

  private static void writeCvsDir(File dir, String repoRel, String... entryLines) throws IOException {
    File cvs = new File(dir, "CVS");
    cvs.mkdirs();
    Files.writeString(new File(cvs, "Root").toPath(), ":local:/fixture-repo\n", StandardCharsets.UTF_8);
    Files.writeString(new File(cvs, "Repository").toPath(), repoRel + "\n", StandardCharsets.UTF_8);
    StringBuilder sb = new StringBuilder();
    for (String line : entryLines) sb.append(line).append("\n");
    Files.writeString(new File(cvs, "Entries").toPath(), sb.toString(), StandardCharsets.UTF_8);
  }

  private static void startCmd() {
    capturedCommandListener.commandStarted(new CommandEvent(fakeProject, "test"));
  }

  private static void finishCmd() {
    capturedCommandListener.commandFinished(new CommandEvent(fakeProject, "test"));
  }

  public static void main(String[] args) throws Exception {
    String mode = args[0];
    File work = new File(args[1]).getCanonicalFile();
    work.mkdirs();
    initServices();

    CvsStorageSupportingDeletionComponent comp = CvsStorageSupportingDeletionComponent.getInstance(fakeProject);
    CvsEntriesManager entriesManager = CvsEntriesManager.getInstance();
    comp.activate();
    CvsFileOperationsHandler handler = (CvsFileOperationsHandler)LocalFileSystem.INSTANCE.handlers.get(0);

    try {
      switch (mode) {
        case "delete-file-and-added" -> {
          File tracked = new File(work, "Class.java");
          File localAdded = new File(work, "local_new.txt");
          Files.writeString(tracked.toPath(), "class Class {}\n", StandardCharsets.UTF_8);
          Files.writeString(localAdded.toPath(), "new\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod",
            "/Class.java/1.1/Mon Jan 01 00:00:00 2024//",
            "/local_new.txt/0/dummy timestamp//");

          TestVirtualFile vfTracked = TestVirtualFile.of(tracked);
          TestVirtualFile vfAdded = TestVirtualFile.of(localAdded);

          startCmd();
          check(!handler.delete(vfTracked), "deleting regular file should return false so VFS deletes it");
          vfTracked.delete(null);
          check(!handler.delete(vfAdded), "deleting locally added file should return false");
          vfAdded.delete(null);
          finishCmd();

          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(vfTracked.getPath()),
                "tracked file must be queued for cvs remove: " + RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS);
          check(!RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(vfAdded.getPath()),
                "locally added file must NOT be queued for cvs remove");
          String entriesText = Files.readString(new File(work, "CVS/Entries").toPath(), StandardCharsets.UTF_8);
          check(!entriesText.contains("/local_new.txt/"), "locally added entry must be deleted from CVS/Entries");
          check(entriesText.contains("/Class.java/"), "tracked entry stays until remove action runs");
        }

        case "delete-dir" -> {
          File dirA = new File(work, "A");
          File sub = new File(dirA, "sub");
          sub.mkdirs();
          File f1 = new File(dirA, "1.txt");
          File f2 = new File(sub, "2.txt");
          Files.writeString(f1.toPath(), "one\n", StandardCharsets.UTF_8);
          Files.writeString(f2.toPath(), "two\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod", "D/A////");
          writeCvsDir(dirA, "mod/A", "/1.txt/1.1/Mon Jan 01 00:00:00 2024//", "D/sub////");
          writeCvsDir(sub, "mod/A/sub", "/2.txt/1.1/Mon Jan 01 00:00:00 2024//");

          TestVirtualFile vfDirA = TestVirtualFile.of(dirA);
          startCmd();
          check(handler.delete(vfDirA), "deleting CVS directory must return true to keep skeleton");
          finishCmd();

          check(dirA.isDirectory(), "dir A must remain on disk until commit prunes it");
          check(new File(dirA, "CVS").isDirectory(), "A/CVS skeleton must remain");
          check(new File(sub, "CVS").isDirectory(), "A/sub/CVS skeleton must remain");
          check(!f1.exists(), "A/1.txt must be deleted from disk");
          check(!f2.exists(), "A/sub/2.txt must be deleted from disk");
          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.size() == 2,
                "expected 2 removed files, got " + RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS);
          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(TestVirtualFile.of(f1).getPath()), "missing 1.txt");
          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(TestVirtualFile.of(f2).getPath()), "missing 2.txt");
        }

        case "rename-and-move-dir" -> {
          // 1) 重命名目录 A -> B
          File dirA = new File(work, "A");
          dirA.mkdirs();
          File f1 = new File(dirA, "1.txt");
          Files.writeString(f1.toPath(), "content-1\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod", "D/A////", "D/dest////");
          writeCvsDir(dirA, "mod/A", "/1.txt/1.1/Mon Jan 01 00:00:00 2024//");

          TestVirtualFile vfA = TestVirtualFile.of(dirA);
          int undoBefore = UndoManager.INSTANCE.nonUndoableCount;
          startCmd();
          check(handler.rename(vfA, "B"), "renaming CVS dir must return true");
          finishCmd();

          check(dirA.isDirectory() && new File(dirA, "CVS").isDirectory(), "old dir A and A/CVS must stay");
          check(!f1.exists(), "old A/1.txt must be moved away");
          File dirB = new File(work, "B");
          check(dirB.isDirectory(), "new dir B must exist");
          check(!new File(dirB, "CVS").exists(), "old CVS admin dir must NOT be copied into B");
          check("content-1\n".equals(Files.readString(new File(dirB, "1.txt").toPath(), StandardCharsets.UTF_8)),
                "B/1.txt must contain original bytes");
          check(UndoManager.INSTANCE.nonUndoableCount == undoBefore + 1, "rename dir must mark non-undoable");
          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(TestVirtualFile.of(f1).getPath()),
                "old A/1.txt must be scheduled for removal");

          // 2) 移动目录 src/child -> dest/child
          RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.clear();
          File src = new File(work, "src");
          File child = new File(src, "child");
          File dest = new File(work, "dest");
          child.mkdirs();
          dest.mkdirs();
          File cf = new File(child, "moved.txt");
          Files.writeString(cf.toPath(), "moved-body\n", StandardCharsets.UTF_8);
          writeCvsDir(src, "mod/src", "D/child////");
          writeCvsDir(child, "mod/src/child", "/moved.txt/1.1/Mon Jan 01 00:00:00 2024//");
          writeCvsDir(dest, "mod/dest");

          startCmd();
          check(handler.move(TestVirtualFile.of(child), TestVirtualFile.of(dest)), "moving CVS dir must return true");
          finishCmd();

          check(child.isDirectory() && new File(child, "CVS").isDirectory(), "old src/child and CVS must stay");
          check(!cf.exists(), "old src/child/moved.txt must be moved away");
          File movedChild = new File(dest, "child");
          check(movedChild.isDirectory() && !new File(movedChild, "CVS").exists(), "dest/child must exist without old CVS/");
          check("moved-body\n".equals(Files.readString(new File(movedChild, "moved.txt").toPath(), StandardCharsets.UTF_8)),
                "dest/child/moved.txt content mismatch");
          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(TestVirtualFile.of(cf).getPath()),
                "old src/child/moved.txt must be scheduled for removal");
        }

        case "rename-file-and-rename-to-deleted" -> {
          // 1) 普通文件重命名 1.txt -> 2.txt
          File f1 = new File(work, "1.txt");
          Files.writeString(f1.toPath(), "v1\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod", "/1.txt/1.1/Mon Jan 01 00:00:00 2024//");

          TestVirtualFile vf1 = TestVirtualFile.of(f1);
          startCmd();
          check(!handler.rename(vf1, "2.txt"), "file rename must return false");
          File f2 = new File(work, "2.txt");
          check(f1.renameTo(f2), "os rename 1.txt -> 2.txt");
          TestVirtualFile vf2 = TestVirtualFile.of(f2);
          comp.fileCreated(new VirtualFileEvent(null, vf2, vf2.getName(), vf2.getParent(), 0, 0));
          finishCmd();

          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(vf1.getPath()), "1.txt must be scheduled for removal");
          check(AddFileOrDirectoryAction.RECORDED_ADDS.contains(vf2.getPath()), "2.txt must be scheduled for addition");

          // 2) 同一命令中先删 a.txt，再把 b.txt 重命名为 a.txt（旧 CvsFileOperationsTest.testRenameToDeleted）
          RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.clear();
          AddFileOrDirectoryAction.RECORDED_ADDS.clear();
          File a = new File(work, "a.txt");
          File b = new File(work, "b.txt");
          Files.writeString(a.toPath(), "old-a\n", StandardCharsets.UTF_8);
          Files.writeString(b.toPath(), "from-b\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod",
            "/a.txt/1.1/Mon Jan 01 00:00:00 2024//",
            "/b.txt/1.1/Mon Jan 01 00:00:00 2024//");
          entriesManager.clearAll();

          TestVirtualFile vfA = TestVirtualFile.of(a);
          TestVirtualFile vfB = TestVirtualFile.of(b);
          startCmd();
          handler.delete(vfA);
          vfA.delete(null);
          handler.rename(vfB, "a.txt");
          check(b.renameTo(a), "os rename b.txt -> a.txt");
          TestVirtualFile.resetRegistry();
          TestVirtualFile vfNewA = TestVirtualFile.of(a);
          // fileCreated 触发 DeleteHandler.removeDeletedRoot(a.txt)，防止 finishCmd 时把新 a.txt 误删
          comp.fileCreated(new VirtualFileEvent(null, vfNewA, vfNewA.getName(), vfNewA.getParent(), 0, 0));
          finishCmd();

          check(a.exists(), "renamed target a.txt must still exist after command finishes");
          check("from-b\n".equals(Files.readString(a.toPath(), StandardCharsets.UTF_8)), "a.txt must retain b.txt content");
          check(!RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(vfNewA.getPath()),
                "a.txt must be removed from DeleteHandler after recreate/rename");
          check(RemoveLocallyFileOrDirectoryAction.RECORDED_REMOVALS.contains(vfB.getPath()),
                "b.txt must remain in DeleteHandler");

          // 3) 若文件已是本地删除（-1.1），新建同名文件时 AddHandler 自动调用 CvsUtil.restoreFile
          AddFileOrDirectoryAction.RECORDED_ADDS.clear();
          File r = new File(work, "restored.txt");
          Files.writeString(r.toPath(), "reborn\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod", "/restored.txt/-1.1/Mon Jan 01 00:00:00 2024//");
          entriesManager.clearAll();
          TestVirtualFile vfR = TestVirtualFile.of(r);
          check(CvsUtil.fileIsLocallyRemoved(vfR), "restored.txt should start locally removed");
          comp.fileCreated(new VirtualFileEvent(null, vfR, vfR.getName(), vfR.getParent(), 0, 0));
          check(!CvsUtil.fileIsLocallyRemoved(vfR), "AddHandler must restore locally removed file entry");
          check(FileStatus.MODIFIED.equals(CvsStatusProvider.getStatus(vfR)), "restored file must be MODIFIED");
          check(!AddFileOrDirectoryAction.RECORDED_ADDS.contains(vfR.getPath()), "restored file must not be added as new");
        }

        case "entries-manager-cache-invalidation" -> {
          // 完整覆盖旧 EntriesManagerTest.testEntriesWillBeDroppedAfterMoveOrCopyDirectory + 扩展缓存失效边界
          File dir = new File(work, "dir");
          File subDir = new File(dir, "subDir");
          File sibling = new File(work, "sibling");
          subDir.mkdirs();
          sibling.mkdirs();
          File file = new File(subDir, "file.txt");
          File keep = new File(sibling, "keep.txt");
          Files.writeString(file.toPath(), "hello\n", StandardCharsets.UTF_8);
          Files.writeString(keep.toPath(), "keep\n", StandardCharsets.UTF_8);
          writeCvsDir(work, "mod", "D/dir////", "D/sibling////");
          writeCvsDir(dir, "mod/dir", "D/subDir////");
          writeCvsDir(subDir, "mod/dir/subDir", "/file.txt/1.1/Mon Jan 01 00:00:00 2024//");
          writeCvsDir(sibling, "mod/sibling", "/keep.txt/1.1/Mon Jan 01 00:00:00 2024//");

          TestVirtualFile dirVF = TestVirtualFile.of(dir);
          TestVirtualFile subDirVF = TestVirtualFile.of(subDir);
          TestVirtualFile siblingVF = TestVirtualFile.of(sibling);

          // 预热缓存
          Entry loaded = entriesManager.getEntryFor(subDirVF, "file.txt");
          Entry siblingLoaded = entriesManager.getEntryFor(siblingVF, "keep.txt");
          check(loaded != null && "1.1".equals(loaded.getRevision()), "pre-rename entry must be loaded");
          check(entriesManager.getCachedEntry(subDirVF, "file.txt") != null, "subDir entry must be cached");
          check(siblingLoaded != null && entriesManager.getCachedEntry(siblingVF, "keep.txt") != null, "sibling entry must be cached");

          // 触发真实 CvsEntriesManager.beforePropertyChange（父目录 rename 前）
          VirtualFilePropertyEvent renameEvt = new VirtualFilePropertyEvent(
            null, dirVF, VirtualFile.PROP_NAME, "dir", "newName");
          entriesManager.beforePropertyChange(renameEvt);

          // 模拟磁盘重命名完成，并调用 comp.sync()
          File newDir = new File(work, "newName");
          check(dir.renameTo(newDir), "rename dir -> newName");
          comp.sync();

          // 断言：旧 subDirVF 缓存已被清空，且重读返回 null；无关兄弟目录缓存仍在
          check(entriesManager.getCachedEntry(subDirVF, "file.txt") == null,
                "cached entry for subDir must be cleared after parent rename");
          check(entriesManager.getEntryFor(subDirVF, "file.txt") == null,
                "getEntryFor on old subDirVF must return null after parent moved away");
          check(entriesManager.getCachedEntry(siblingVF, "keep.txt") != null,
                "unrelated sibling cache must remain intact");

          // 新路径 newName/subDir 能正常重新加载
          File newSubDir = new File(newDir, "subDir");
          TestVirtualFile newSubDirVF = TestVirtualFile.of(newSubDir);
          Entry reloaded = entriesManager.getEntryFor(newSubDirVF, "file.txt");
          check(reloaded != null && "1.1".equals(reloaded.getRevision()), "new path must load entry cleanly");

          // 额外验证：beforeFileMovement（移动父目录）也会递归清空子目录缓存
          TestVirtualFile newDirVF = TestVirtualFile.of(newDir);
          check(entriesManager.getCachedEntry(newSubDirVF, "file.txt") != null, "newSubDir should be cached before move");
          VirtualFileMoveEvent moveEvt = new VirtualFileMoveEvent(
            null, newDirVF, TestVirtualFile.of(work), TestVirtualFile.of(sibling));
          entriesManager.beforeFileMovement(moveEvt);
          check(entriesManager.getCachedEntry(newSubDirVF, "file.txt") == null,
                "cached entry for subDir must be cleared on parent beforeFileMovement");

          // 额外验证：修改 CVS/Entries 内容触发 beforeContentsChange 清除对应父目录缓存
          check(entriesManager.getEntryFor(siblingVF, "keep.txt") != null, "reload sibling");
          check(entriesManager.getCachedEntry(siblingVF, "keep.txt") != null, "sibling cached");
          TestVirtualFile entriesVf = TestVirtualFile.of(new File(sibling, "CVS/Entries"));
          entriesManager.beforeContentsChange(new VirtualFileEvent(null, entriesVf, "Entries", entriesVf.getParent(), 0, 0));
          check(entriesManager.getCachedEntry(siblingVF, "keep.txt") == null,
                "modifying CVS/Entries must clear parent directory cache");
        }

        default -> throw new IllegalArgumentException(mode);
      }
    } finally {
      comp.deactivate();
    }
    System.out.println("PASS " + mode);
  }
}
"""


PRODUCTION_SOURCES = (
    "cvs-plugin/src/com/intellij/cvsSupport2/CvsUtil.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsstatuses/CvsStatusProvider.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/CvsFileOperationsHandler.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/CvsStorageSupportingDeletionComponent.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/DeleteHandler.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/AddHandler.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/DeletedCVSDirectoryStorage.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/CvsEntriesManager.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/application/CvsInfo.java",
)


class FileOperationsAndCacheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix="cvs-fileops-cache-")
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.tmp = Path(cls.scratch.name)
        cls.classes = cls.tmp / "classes"
        cls.classes.mkdir()
        sources = []
        driver_rel = "com/intellij/cvsSupport2/application/FileOpsCacheFixture.java"
        for rel, code in {**STUBS, driver_rel: DRIVER}.items():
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
        work = case_dir / "work"
        sys_dir = case_dir / "sys"
        sys_dir.mkdir()
        res = subprocess.run(
            [str(JBR / "bin/java"), "-XX:-UsePerfData",
             f"-Djava.io.tmpdir={case_dir}", f"-Didea.system.path={sys_dir}",
             "-cp", self.cp, "com.intellij.cvsSupport2.application.FileOpsCacheFixture", mode, str(work)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60,
        )
        if res.returncode != 0:
            self.fail(f"{mode} failed (rc={res.returncode}):\n{res.stdout}")
        self.assertIn(f"PASS {mode}", res.stdout)

    def test_delete_file_and_locally_added_entry(self):
        self.run_case("delete-file-and-added")

    def test_delete_directory_preserves_cvs_skeleton(self):
        self.run_case("delete-dir")

    def test_rename_and_move_directory_keep_old_cvs(self):
        self.run_case("rename-and-move-dir")

    def test_rename_file_and_rename_to_deleted(self):
        self.run_case("rename-file-and-rename-to-deleted")

    def test_entries_manager_cache_invalidation(self):
        self.run_case("entries-manager-cache-invalidation")


if __name__ == "__main__":
    unittest.main(verbosity=2)
