"""本地 GNU CVS 集成测试：覆盖 CheckinProjectTest、RefactoringSupportTest、SynchronizedCvsOperationTest。"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

PROJECT = Path(__file__).resolve().parents[4]
SRC_ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
CVS = os.environ.get("CVS_BINARY") or shutil.which("cvs")
if not CVS:
    raise RuntimeError("GNU cvs is required")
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


# 最小平台替身：让真实生产 Operation / CvsUtil / CvsStatusProvider 在无头 JVM 中直连本地 GNU CVS。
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
  public static void registerCleaner(Runnable cleaner) {}
}
""",
    "com/intellij/application/options/CodeStyle.java": r"""
package com.intellij.application.options;
public class CodeStyle {
  public static CodeStyle getDefaultSettings() { return new CodeStyle(); }
  public String getLineSeparator() { return "\n"; }
}
""",
    "com/intellij/openapi/progress/ProgressManager.java": """
package com.intellij.openapi.progress;
public class ProgressManager {
  private static final ProgressManager INSTANCE = new ProgressManager();
  public static ProgressManager getInstance() { return INSTANCE; }
  public ProgressIndicator getProgressIndicator() { return null; }
  public static void checkCanceled() {}
}
""",
    "com/intellij/openapi/fileEditor/FileDocumentManager.java": r"""
package com.intellij.openapi.fileEditor;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
public class FileDocumentManager {
  private static final FileDocumentManager INSTANCE = new FileDocumentManager();
  public static FileDocumentManager getInstance() { return INSTANCE; }
  public Object getDocument(VirtualFile file) { return null; }
  public String getLineSeparator(VirtualFile file, Object project) {
    if (file == null) return "\n";
    Path p = Path.of(file.getPath());
    if (!Files.isRegularFile(p)) return "\n";
    try {
      String text = Files.readString(p);
      return text.contains("\r\n") ? "\r\n" : text.contains("\r") ? "\r" : "\n";
    } catch (IOException e) {
      return "\n";
    }
  }
}
""",
    "com/intellij/cvsSupport2/config/CvsApplicationLevelConfiguration.java": """
package com.intellij.cvsSupport2.config;
public class CvsApplicationLevelConfiguration {
  private static final CvsApplicationLevelConfiguration INSTANCE = new CvsApplicationLevelConfiguration();
  public boolean USE_GZIP = false;
  public boolean DO_OUTPUT = false;
  public boolean SEND_ENVIRONMENT_VARIABLES_TO_SERVER = false;
  public boolean MAKE_CHECKED_OUT_FILES_READONLY = false;
  public String PATH_TO_PASSWORD_FILE = "";
  public int TIMEOUT = 30;
  public static CvsApplicationLevelConfiguration getInstance() { return INSTANCE; }
  public static String getCharset() { return "UTF-8"; }
  public static CvsRootConfiguration createNewConfiguration(CvsApplicationLevelConfiguration cfg) {
    return new CvsRootConfiguration();
  }
}
""",
    "com/intellij/cvsSupport2/config/CvsConfiguration.java": """
package com.intellij.cvsSupport2.config;
import com.intellij.openapi.project.Project;
public class CvsConfiguration {
  public static final CvsConfiguration INSTANCE = new CvsConfiguration();
  public boolean MAKE_NEW_FILES_READONLY = false;
  public boolean PRUNE_EMPTY_DIRECTORIES = true;
  public static CvsConfiguration getInstance(Project project) { return INSTANCE; }
}
""",
    "com/intellij/cvsSupport2/connections/pserver/PServerCvsSettings.java": """
package com.intellij.cvsSupport2.connections.pserver;
public class PServerCvsSettings {
  public static int getTimeoutMillis() { return 30000; }
}
""",
    "com/intellij/cvsSupport2/util/IoVirtualFile.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.openapi.vfs.VirtualFileSystem;
import java.io.*;
import java.nio.file.Files;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
public class IoVirtualFile extends VirtualFile {
  private final File myFile;
  public IoVirtualFile(File file) {
    try { myFile = file.getCanonicalFile(); }
    catch (IOException e) { throw new UncheckedIOException(e); }
  }
  public File getIoFile() { return myFile; }
  @Override public @NotNull String getName() { return myFile.getName(); }
  @Override public @NotNull VirtualFileSystem getFileSystem() { throw new UnsupportedOperationException(); }
  @Override public @NotNull String getPath() { return myFile.getPath().replace(File.separatorChar, '/'); }
  @Override public boolean isWritable() { return myFile.canWrite(); }
  @Override public boolean isDirectory() { return myFile.isDirectory(); }
  @Override public boolean isValid() { return myFile.exists(); }
  @Override public VirtualFile getParent() {
    File p = myFile.getParentFile();
    return p == null ? null : new IoVirtualFile(p);
  }
  @Override public VirtualFile[] getChildren() {
    File[] list = myFile.listFiles();
    if (list == null) return VirtualFile.EMPTY_ARRAY;
    VirtualFile[] out = new VirtualFile[list.length];
    for (int i = 0; i < list.length; i++) out[i] = new IoVirtualFile(list[i]);
    return out;
  }
  @Override public @Nullable VirtualFile findChild(@NotNull String name) {
    File child = new File(myFile, name);
    return child.exists() ? new IoVirtualFile(child) : null;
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
    return o instanceof IoVirtualFile && myFile.equals(((IoVirtualFile)o).myFile);
  }
  @Override public int hashCode() { return myFile.hashCode(); }
  @Override public String toString() { return "IoVirtualFile:" + getPath(); }
}
""",
    "com/intellij/cvsSupport2/util/CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
public class CvsVfsUtil {
  public static VirtualFile findFileByIoFile(File f) { return f != null && f.exists() ? new IoVirtualFile(f) : null; }
  public static VirtualFile findFileByPath(String p) { return p == null ? null : findFileByIoFile(new File(p)); }
  public static VirtualFile getParentFor(File f) { return f == null ? null : findFileByIoFile(f.getParentFile()); }
  public static File getFileFor(VirtualFile f) {
    if (f instanceof IoVirtualFile) return ((IoVirtualFile)f).getIoFile();
    return f == null ? null : new File(f.getPath());
  }
  public static File getFileFor(VirtualFile parent, String name) {
    return parent == null ? new File(name) : new File(getFileFor(parent), name);
  }
  public static VirtualFile refreshAndFindFileByIoFile(File f) { return findFileByIoFile(f); }
  public static VirtualFile refreshAndfFindChild(VirtualFile parent, String name) {
    return findFileByIoFile(new File(getFileFor(parent), name));
  }
  public static VirtualFile[] getChildrenOf(VirtualFile dir) {
    return dir != null && dir.isValid() ? dir.getChildren() : VirtualFile.EMPTY_ARRAY;
  }
  public static long getTimeStamp(VirtualFile f) { return f.getTimeStamp(); }
  public static boolean isWritable(VirtualFile f) { return f.isWritable(); }
  public static String getPresentablePathFor(VirtualFile f) { return f.getPath(); }
  public static VirtualFile findChild(VirtualFile parent, String name) { return parent == null ? findFileByIoFile(new File(name)) : parent.findChild(name); }
}
""",
    "com/intellij/cvsSupport2/application/CvsInfo.java": """
package com.intellij.cvsSupport2.application;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.connections.CvsConnectionSettings;
import com.intellij.cvsSupport2.config.CvsRootConfiguration;
import com.intellij.cvsSupport2.connections.login.CvsLoginWorker;
import com.intellij.cvsSupport2.errorHandling.ErrorRegistry;
import com.intellij.cvsSupport2.javacvsImpl.io.ReadWriteStatistics;
import com.intellij.openapi.project.Project;
import java.io.File;
import org.netbeans.lib.cvsclient.admin.Entries;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.CommandException;
import org.netbeans.lib.cvsclient.connection.IConnection;
public class CvsInfo {
  private static final CvsConnectionSettings ABSENT = new CvsConnectionSettings(new CvsRootConfiguration()) {
    @Override public int getDefaultPort() { return 0; }
    @Override public IConnection createConnection(ReadWriteStatistics s) { throw new RuntimeException("invalid root"); }
    @Override protected IConnection createOriginalConnection(ErrorRegistry r, CvsRootConfiguration c) { throw new RuntimeException("invalid root"); }
    @Override public CommandException processException(CommandException t) { return t; }
    @Override public void setOffline(boolean o) {}
    @Override public boolean isOffline() { return true; }
    @Override public CvsLoginWorker getLoginWorker(Project p) { return null; }
    @Override public boolean isValid() { return false; }
  };
  private final File myDir;
  private Entries myEntries;
  public CvsInfo(File dir) { myDir = dir; }
  public static CvsConnectionSettings getAbsentSettings() { return ABSENT; }
  public synchronized Entry getEntryNamed(String name) {
    if (myEntries == null) {
      Entries loaded = CvsUtil.getEntriesIn(myDir);
      myEntries = loaded == null ? new Entries() : loaded;
    }
    return myEntries.getEntry(name);
  }
  public synchronized void clearAll() { myEntries = null; }
  public synchronized void clearStickyInformation() {}
}
""",
    "com/intellij/cvsSupport2/application/CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.connections.CvsConnectionSettings;
import com.intellij.cvsSupport2.config.CvsRootConfiguration;
import com.intellij.cvsSupport2.connections.login.CvsLoginWorker;
import com.intellij.cvsSupport2.errorHandling.ErrorRegistry;
import com.intellij.cvsSupport2.javacvsImpl.io.ReadWriteStatistics;
import com.intellij.cvsSupport2.util.CvsVfsUtil;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.*;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import org.netbeans.lib.cvsclient.CvsRoot;
import org.netbeans.lib.cvsclient.admin.Entries;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.CommandException;
import org.netbeans.lib.cvsclient.connection.AuthenticationException;
import org.netbeans.lib.cvsclient.connection.IConnection;
import org.netbeans.lib.cvsclient.io.IStreamLogger;
public class CvsEntriesManager {
  private static final CvsEntriesManager INSTANCE = new CvsEntriesManager();
  private final Map<File, CvsInfo> infos = new ConcurrentHashMap<>();
  public static CvsEntriesManager getInstance() { return INSTANCE; }
  public boolean isActive() { return true; }
  public void reset() { infos.clear(); }
  private File canonical(File f) {
    try { return f.getCanonicalFile(); } catch (IOException e) { return f.getAbsoluteFile(); }
  }
  public CvsInfo getCvsInfoFor(VirtualFile dir) {
    if (dir == null) return new CvsInfo(new File("."));
    File f = canonical(CvsVfsUtil.getFileFor(dir));
    return infos.computeIfAbsent(f, CvsInfo::new);
  }
  public Entry getEntryFor(VirtualFile file) {
    return file == null ? null : getEntryFor(file.getParent(), file.getName());
  }
  public Entry getEntryFor(VirtualFile parent, String name) {
    if (parent == null) return null;
    return getCvsInfoFor(parent).getEntryNamed(name);
  }
  public Entry getCachedEntry(VirtualFile parent, String name) { return getEntryFor(parent, name); }
  public Collection<Entry> getEntriesIn(VirtualFile parent) {
    Entries entries = CvsUtil.getEntriesIn(CvsVfsUtil.getFileFor(parent));
    return entries == null ? Collections.emptyList() : entries.getEntries();
  }
  public void clearCachedEntriesFor(VirtualFile parent) {
    if (parent == null) return;
    CvsInfo info = infos.get(canonical(CvsVfsUtil.getFileFor(parent)));
    if (info != null) info.clearAll();
  }
  public void clearCachedFiltersFor(VirtualFile parent) {}
  public void setEntryForFile(VirtualFile parent, Entry e) { clearCachedEntriesFor(parent); }
  public void removeEntryForFile(File parent, String name) {
    if (parent == null) return;
    CvsInfo info = infos.get(canonical(parent));
    if (info != null) info.clearAll();
  }
  public boolean fileIsIgnored(VirtualFile file) { return false; }
  public String getRepositoryFor(VirtualFile parent) { return CvsUtil.loadRepositoryFrom(CvsVfsUtil.getFileFor(parent)); }
  public String getStickyTagFor(VirtualFile parent) { return CvsUtil.loadStickyTagFrom(CvsVfsUtil.getFileFor(parent)); }
  public CvsConnectionSettings getCvsConnectionSettingsFor(VirtualFile dir) {
    return dir == null ? CvsInfo.getAbsentSettings() : getCvsConnectionSettingsFor(CvsVfsUtil.getFileFor(dir));
  }
  public CvsConnectionSettings getCvsConnectionSettingsFor(File dir) {
    if (dir == null) return CvsInfo.getAbsentSettings();
    String root = CvsUtil.loadRootFrom(dir);
    if (root == null) return CvsInfo.getAbsentSettings();
    String repo = root.startsWith(":local:") ? root.substring(":local:".length()) : root;
    return new LocalServerSettings(repo, root);
  }

  public static class LocalServerSettings extends CvsConnectionSettings {
    private final String repo;
    private final String rootString;
    public LocalServerSettings(String repo, String rootString) {
      super(new CvsRootConfiguration());
      this.repo = repo;
      this.rootString = rootString;
      this.REPOSITORY = repo;
    }
    @Override public String getCvsRootAsString() { return rootString; }
    @Override public CvsRoot getCvsRoot() { return new CvsRoot(System.getProperty("user.name"), repo, rootString); }
    @Override public int getDefaultPort() { return 0; }
    @Override public boolean isValid() { return true; }
    @Override public boolean isOffline() { return false; }
    @Override public void setOffline(boolean o) {}
    @Override public CommandException processException(CommandException t) { return t; }
    @Override public CvsLoginWorker getLoginWorker(Project p) { return null; }
    @Override protected IConnection createOriginalConnection(ErrorRegistry r, CvsRootConfiguration c) { return createConnection(null); }
    @Override public IConnection createConnection(ReadWriteStatistics s) { return new LocalCvsConnection(repo); }
    @Override public boolean equals(Object o) {
      return o instanceof LocalServerSettings && rootString.equals(((LocalServerSettings)o).rootString);
    }
    @Override public int hashCode() { return rootString.hashCode(); }
  }

  public static class LocalCvsConnection implements IConnection {
    private final String repo;
    private Process process;
    public LocalCvsConnection(String repo) { this.repo = repo; }
    @Override public String getRepository() { return repo; }
    @Override public InputStream getInputStream() { return process.getInputStream(); }
    @Override public OutputStream getOutputStream() { return process.getOutputStream(); }
    @Override public void verify(IStreamLogger l) {}
    @Override public void open(IStreamLogger l) throws AuthenticationException {
      try {
        process = new ProcessBuilder(System.getProperty("cvs.binary"), "-f", "server").start();
      } catch (IOException e) {
        throw new AuthenticationException(e.getMessage(), e);
      }
    }
    @Override public void close() throws IOException {
      if (process != null) {
        process.getOutputStream().close();
        process.destroy();
      }
    }
  }
}
""",
    "com/intellij/cvsSupport2/CvsVcs2.java": """
package com.intellij.cvsSupport2;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import com.intellij.cvsSupport2.cvsoperations.common.CvsOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorProcessor;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesAdapter;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.VcsException;
import java.util.ArrayList;
import java.util.List;
import org.netbeans.lib.cvsclient.file.ICvsFileSystem;
public class CvsVcs2 {
  public static Object getKey() { return null; }
  public static void executeOperation(String title, CvsOperation operation, Project project) throws VcsException {
    List<VcsException> errors = new ArrayList<>();
    ErrorProcessor ep = new ErrorProcessor() {
      @Override public void addError(VcsException e) { errors.add(e); }
      @Override public List<VcsException> getErrors() { return errors; }
    };
    CvsMessagesAdapter listener = new CvsMessagesAdapter() {
      @Override public void addError(String message, String rel, ICvsFileSystem fs, String cvsRoot, boolean isWarning) {
        VcsException ex = new VcsException(message);
        ex.setIsWarning(isWarning);
        errors.add(ex);
      }
    };
    CvsExecutionEnvironment env = new CvsExecutionEnvironment(
      listener, CvsExecutionEnvironment.DUMMY_STOPPER, ep,
      com.intellij.cvsSupport2.cvsoperations.common.PostCvsActivity.DEAF, project);
    try {
      operation.execute(env, false);
    } catch (org.netbeans.lib.cvsclient.command.CommandAbortedException e) {
      throw new VcsException(e);
    }
    for (VcsException e : errors) {
      if (!e.isWarning()) throw e;
    }
  }
}
""",
}

DRIVER = r"""
import com.intellij.cvsSupport2.CvsStandardOperationsProvider;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import com.intellij.cvsSupport2.cvsoperations.cvsAdd.AddFileOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsCommit.CommitFilesOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsRemove.RemoveFilesOperation;
import com.intellij.cvsSupport2.cvsstatuses.CvsStatusProvider;
import com.intellij.cvsSupport2.util.CvsVfsUtil;
import com.intellij.openapi.vcs.FileStatus;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.KeywordSubstitution;

public class CheckinFixture {
  private static void check(boolean cond, String msg) {
    if (!cond) throw new AssertionError(msg);
  }

  private static void writeWithShift(File f, String content, long deltaMs) throws IOException {
    long base = f.exists() ? f.lastModified() : System.currentTimeMillis();
    Files.writeString(f.toPath(), content, StandardCharsets.UTF_8);
    f.setLastModified(base + deltaMs);
  }

  private static String cvsRead(String cvsRoot, String repoPath) throws Exception {
    Process p = new ProcessBuilder(System.getProperty("cvs.binary"), "-f", "-Q", "-d", cvsRoot, "checkout", "-p", repoPath).start();
    byte[] out = p.getInputStream().readAllBytes();
    byte[] err = p.getErrorStream().readAllBytes();
    int rc = p.waitFor();
    if (rc != 0) throw new IOException("checkout -p failed(" + rc + "): " + new String(err, StandardCharsets.UTF_8));
    return new String(out, StandardCharsets.UTF_8);
  }

  private static boolean existsInRepo(File repoDir, String relPath) {
    return new File(repoDir, relPath + ",v").isFile();
  }

  private static boolean existsInAttic(File repoDir, String relPath) {
    File f = new File(repoDir, relPath + ",v");
    return new File(new File(f.getParentFile(), "Attic"), f.getName()).isFile();
  }

  private static String cvsLog(File work, String name) throws Exception {
    Process p = new ProcessBuilder(System.getProperty("cvs.binary"), "-f", "log", name).directory(work).start();
    String out = new String(p.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
    int rc = p.waitFor();
    if (rc != 0) throw new IOException("cvs log failed: " + rc);
    return out;
  }

  private static void addDirAndCommit(CvsStandardOperationsProvider provider, File dir) throws Exception {
    dir.mkdirs();
    provider.addDirectory(dir.getParent(), dir.getName(), null, null);
    provider.commit("init dir");
  }

  private static void addFileAndCommit(CvsStandardOperationsProvider provider, File f) throws Exception {
    if (!f.exists()) Files.writeString(f.toPath(), "init\n", StandardCharsets.UTF_8);
    provider.addFile(f.getParent(), f.getName(), null, null);
    provider.commit("init");
  }

  public static void main(String[] args) throws Exception {
    String mode = args[0];
    File work = new File(args[1]).getCanonicalFile();
    File repo = new File(args[2]).getCanonicalFile();
    String cvsRoot = ":local:" + repo.getPath();
    String module = args[3];
    CvsEntriesManager.getInstance().reset();

    switch (mode) {
      case "add-and-duplicate" -> {
        var provider = new CvsStandardOperationsProvider(null);
        File file = new File(work, "added.txt");
        Files.writeString(file.toPath(), "hello\n", StandardCharsets.UTF_8);
        provider.addFile(work.getPath(), file.getName(), null, null);
        provider.commit("add file");
        check(existsInRepo(repo, module + "/added.txt"), "added.txt should exist in repo");
        check("hello\n".equals(cvsRead(cvsRoot, module + "/added.txt")), "added.txt content mismatch");

        // 目录新增
        File dir = new File(work, "subdir");
        dir.mkdir();
        provider.addDirectory(work.getPath(), dir.getName(), null, null);
        provider.commit("add dir");
        check(new File(repo, module + "/subdir").isDirectory(), "subdir should exist in repo");
        check(new File(dir, "CVS/Entries").isFile(), "subdir/CVS/Entries should exist");

        // 重复 add 后提交应抛出 VcsException（旧 CheckinProjectTest.testCommitBehavior）
        provider.addFile(work.getPath(), file.getName(), null, null);
        boolean threw = false;
        try {
          provider.commit("dup add");
        } catch (VcsException expected) {
          threw = true;
        }
        check(threw, "duplicate add + commit must throw VcsException");
      }

      case "delete-and-subdir" -> {
        var provider = new CvsStandardOperationsProvider(null);
        File file = new File(work, "del.txt");
        addFileAndCommit(provider, file);
        check(existsInRepo(repo, module + "/del.txt"), "del.txt should be in repo");

        // 仅排队 remove 未提交时，仓库仍保留该文件
        check(file.delete(), "delete del.txt locally");
        provider.removeFile(file.getAbsolutePath(), null, null);
        check(existsInRepo(repo, module + "/del.txt"), "del.txt must still be in repo before commit");
        provider.commit("remove del.txt");
        check(!existsInRepo(repo, module + "/del.txt"), "del.txt must not be live in repo after commit");
        check(existsInAttic(repo, module + "/del.txt"), "del.txt should move to Attic");

        // 子目录内新增并删除（旧 testWorkingInSubdirectory & testDeletingNotEmptyDirectory 文件入 Attic）
        File dir = new File(work, "nested");
        addDirAndCommit(provider, dir);
        File child = new File(dir, "fileInDirectory.txt");
        addFileAndCommit(provider, child);
        check(existsInRepo(repo, module + "/nested/fileInDirectory.txt"), "child should exist in repo");
        check(child.delete(), "delete child locally");
        provider.removeFile(child.getAbsolutePath(), null, null);
        provider.commit("remove child");
        check(!existsInRepo(repo, module + "/nested/fileInDirectory.txt"), "child must be removed from live repo");
        check(existsInAttic(repo, module + "/nested/fileInDirectory.txt"), "child should move to Attic");
      }

      case "scoped-mixed-rollback" -> {
        var provider = new CvsStandardOperationsProvider(null);
        File target = new File(work, "target.txt");
        File exclude = new File(work, "exclude.txt");
        File toRemove = new File(work, "remove.txt");
        addFileAndCommit(provider, target);
        addFileAndCommit(provider, exclude);
        addFileAndCommit(provider, toRemove);

        // 1) 单文件范围提交：只提交 target，exclude 仓库版本保持 init
        writeWithShift(target, "new-target\n", 120_000);
        writeWithShift(exclude, "new-exclude\n", 120_000);
        provider.checkinFile(target.getAbsolutePath(), null, null);
        check("init\n".equals(cvsRead(cvsRoot, module + "/target.txt")), "target must not change before commit");
        provider.commit("scoped commit");
        check("new-target\n".equals(cvsRead(cvsRoot, module + "/target.txt")), "target must update after commit");
        check("init\n".equals(cvsRead(cvsRoot, module + "/exclude.txt")), "exclude must remain unchanged");

        // 2) rollback 后仓库不变，且再 commit 也不提交已回滚的队列
        File rbAdd = new File(work, "rb_add.txt");
        Files.writeString(rbAdd.toPath(), "rb\n", StandardCharsets.UTF_8);
        writeWithShift(target, "rb-edit\n", 120_000);
        check(toRemove.delete(), "delete toRemove for rollback");
        provider.addFile(work.getPath(), rbAdd.getName(), null, null);
        provider.removeFile(toRemove.getAbsolutePath(), null, null);
        provider.checkinFile(target.getAbsolutePath(), null, null);
        check(provider.getFilesToProcessCount() == 8, "expected 8 messages for 1 add + 1 remove + 1 modify, got " + provider.getFilesToProcessCount());

        provider.rollback();
        check(!existsInRepo(repo, module + "/rb_add.txt"), "rb_add must not be in repo after rollback");
        check(existsInRepo(repo, module + "/remove.txt"), "remove.txt must still be in repo after rollback");
        check("new-target\n".equals(cvsRead(cvsRoot, module + "/target.txt")), "target must stay new-target after rollback");

        provider.commit("after-rollback");
        check(!existsInRepo(repo, module + "/rb_add.txt"), "rb_add must still not be in repo after empty commit");
        check(existsInRepo(repo, module + "/remove.txt"), "remove.txt must still be in repo after empty commit");
        check("new-target\n".equals(cvsRead(cvsRoot, module + "/target.txt")), "target must stay new-target after empty commit");

        // 3) 混合 add + remove + modify 提交且验证提交注释入库
        File mixedAdd = new File(work, "mixed_add.txt");
        Files.writeString(mixedAdd.toPath(), "added-body\n", StandardCharsets.UTF_8);
        provider.addFile(work.getPath(), mixedAdd.getName(), null, null);
        provider.removeFile(toRemove.getAbsolutePath(), null, null);
        provider.checkinFile(target.getAbsolutePath(), null, null);
        check(provider.getFilesToProcessCount() == 8, "mixed count must be 8");
        String comment = "MIXED_COMMIT_COMMENT_42";
        provider.commit(comment);
        check(existsInRepo(repo, module + "/mixed_add.txt"), "mixed_add must be in repo");
        check(!existsInRepo(repo, module + "/remove.txt"), "remove.txt must be removed");
        check("rb-edit\n".equals(cvsRead(cvsRoot, module + "/target.txt")), "target must have updated body");
        check("init\n".equals(cvsRead(cvsRoot, module + "/exclude.txt")), "exclude must still not be committed");
        check(cvsLog(work, "mixed_add.txt").contains(comment), "log for mixed_add must contain comment");
        check(cvsLog(work, "target.txt").contains(comment), "log for target must contain comment");
      }

      case "small-no-eol" -> {
        var provider = new CvsStandardOperationsProvider(null);
        File file = new File(work, "tiny.txt");
        addFileAndCommit(provider, file);

        writeWithShift(file, "1", 120_000);
        provider.checkinFile(file.getAbsolutePath(), null, null);
        provider.commit("tiny 1");
        check("1".equals(cvsRead(cvsRoot, module + "/tiny.txt")), "repo must have exact '1'");

        writeWithShift(file, "2", 120_000);
        provider.checkinFile(file.getAbsolutePath(), null, null);
        provider.commit("tiny 2");
        check("2".equals(cvsRead(cvsRoot, module + "/tiny.txt")), "repo must have exact '2'");
        Entry e = CvsUtil.getEntryFor(file);
        check(e != null && "1.3".equals(e.getRevision()), "expected revision 1.3, got " + e);
      }

      case "restore-removed" -> {
        var provider = new CvsStandardOperationsProvider(null);
        // 1) 三层子目录重建已本地删除文件（旧 CheckinProjectTest.testAddingLocallyRemovedFile）
        File f1 = new File(work, "folder1"); addDirAndCommit(provider, f1);
        File f2 = new File(f1, "folder2"); addDirAndCommit(provider, f2);
        File f3 = new File(f2, "folder3"); addDirAndCommit(provider, f3);
        File deepFile = new File(f3, "file.txt");
        addFileAndCommit(provider, deepFile);

        check(deepFile.delete(), "delete deepFile from fs");
        RemoveFilesOperation removeOp = new RemoveFilesOperation();
        removeOp.addFile(deepFile.getAbsolutePath());
        CvsVcs2.executeOperation("remove", removeOp, null);
        check(CvsUtil.fileIsLocallyRemoved(deepFile), "deepFile must be locally removed (-1.1)");

        String content = "new content";
        Files.writeString(deepFile.toPath(), content, StandardCharsets.UTF_8);
        long fixedStamp = (System.currentTimeMillis() / 1000L) * 1000L;
        deepFile.setLastModified(fixedStamp);
        long expectedStamp = deepFile.lastModified();

        VirtualFile vFile = CvsVfsUtil.findFileByIoFile(deepFile);
        CvsUtil.restoreFile(vFile);

        check(content.equals(Files.readString(deepFile.toPath(), StandardCharsets.UTF_8)), "restored content mismatch");
        check(expectedStamp == deepFile.lastModified(), "restored mtime changed: " + expectedStamp + " vs " + deepFile.lastModified());
        check(CvsUtil.fileIsUnderCvs(vFile), "restored file must be under CVS");
        check(!CvsUtil.fileIsLocallyRemoved(vFile), "restored file must not be locally removed");
        check(FileStatus.MODIFIED.equals(CvsStatusProvider.getStatus(vFile)), "restored file status must be MODIFIED, got " + CvsStatusProvider.getStatus(vFile));
        Entry restoredEntry = CvsUtil.getEntryFor(deepFile);
        check(restoredEntry != null && "1.1".equals(restoredEntry.getRevision()), "restored entry rev must be 1.1");

        // 确认恢复后可正常提交为 1.2
        provider.checkinFile(deepFile.getAbsolutePath(), null, null);
        provider.commit("commit restored");
        check(content.equals(cvsRead(cvsRoot, module + "/folder1/folder2/folder3/file.txt")), "committed restored content mismatch");

        // 2) 重命名/替换场景（旧 RefactoringSupportTest.testRenameClassAndCreateInterfaceWithTheSameName，无 sleep）
        File classFile = new File(work, "Class.java");
        Files.writeString(classFile.toPath(), "class Class {}", StandardCharsets.UTF_8);
        provider.addFile(work.getPath(), classFile.getName(), null, null);
        provider.commit("add class");

        check(classFile.delete(), "delete Class.java");
        RemoveFilesOperation rmClass = new RemoveFilesOperation();
        rmClass.addFile(classFile.getAbsolutePath());
        CvsVcs2.executeOperation("remove class", rmClass, null);
        check(CvsUtil.fileIsLocallyRemoved(classFile), "Class.java must be locally removed");

        String interfaceContent = "interface Class{}";
        Files.writeString(classFile.toPath(), interfaceContent, StandardCharsets.UTF_8);
        VirtualFile vClass = CvsVfsUtil.findFileByIoFile(classFile);
        CvsUtil.restoreFile(vClass);

        check(interfaceContent.equals(Files.readString(classFile.toPath(), StandardCharsets.UTF_8)), "interface content mismatch");
        check(FileStatus.MODIFIED.equals(CvsStatusProvider.getStatus(vClass)), "Class.java status must be MODIFIED");
        provider.checkinFile(classFile.getAbsolutePath(), null, null);
        provider.commit("commit interface");
        check(interfaceContent.equals(cvsRead(cvsRoot, module + "/Class.java")), "repo Class.java must have interface body");
      }

      case "concurrent-add" -> {
        int count = 24;
        List<File> files = new ArrayList<>();
        for (int i = 0; i < count; i++) {
          File f = new File(work, "file" + i + ".txt");
          Files.writeString(f.toPath(), "body-" + i + "\n", StandardCharsets.UTF_8);
          files.add(f);
        }
        CyclicBarrier barrier = new CyclicBarrier(count);
        ExecutorService pool = Executors.newFixedThreadPool(count);
        List<Future<Throwable>> futures = new ArrayList<>();
        try {
          for (File f : files) {
            futures.add(pool.submit(() -> {
              try {
                barrier.await(15, TimeUnit.SECONDS);
                AddFileOperation op = new AddFileOperation(KeywordSubstitution.NO_SUBSTITUTION);
                op.addFile(f.getAbsolutePath());
                CvsVcs2.executeOperation("add " + f.getName(), op, null);
                return null;
              } catch (Throwable t) {
                return t;
              }
            }));
          }
          List<Throwable> failures = new ArrayList<>();
          for (Future<Throwable> fut : futures) {
            Throwable err = fut.get(60, TimeUnit.SECONDS);
            if (err != null) failures.add(err);
          }
          if (!failures.isEmpty()) {
            AssertionError ae = new AssertionError("concurrent add failed with " + failures.size() + " errors: " + failures.get(0));
            failures.forEach(ae::addSuppressed);
            throw ae;
          }
        } finally {
          pool.shutdownNow();
        }
        CvsEntriesManager.getInstance().reset();
        for (File f : files) {
          check(CvsUtil.fileIsLocallyAdded(f), "file not locally added: " + f.getName());
          Entry e = CvsUtil.getEntryFor(f);
          check(e != null && "0".equals(e.getRevision()) && "-ko".equals(e.getOptions()),
                "unexpected entry for " + f.getName() + ": " + e);
        }
        CommitFilesOperation commitAll = new CommitFilesOperation("concurrent commit", false);
        for (File f : files) commitAll.addFile(f.getAbsolutePath());
        CvsVcs2.executeOperation("commit all", commitAll, null);
        for (int i = 0; i < count; i++) {
          String got = cvsRead(cvsRoot, module + "/file" + i + ".txt");
          check(("body-" + i + "\n").equals(got), "repo content mismatch for file" + i + ".txt");
        }
      }

      default -> throw new IllegalArgumentException(mode);
    }
    System.out.println("PASS " + mode);
  }
}
"""


PRODUCTION_SOURCES = (
    "cvs-plugin/src/com/intellij/cvsSupport2/CvsStandardOperationsProvider.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/CvsUtil.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsstatuses/CvsStatusProvider.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CompositeOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/RepositoryModificationOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CvsOperationOnFiles.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/common/CvsCommandOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsAdd/AddFileOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsRemove/RemoveFilesOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/cvsCommit/CommitFilesOperation.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/cvsoperations/javacvsSpecificImpls/AdminWriterOnCache.java",
    "cvs-plugin/src/com/intellij/cvsSupport2/connections/CvsRootOnFileSystem.java",
)


def cvs_cli(*args, cwd=None):
    subprocess.run([CVS, "-f", *args], cwd=cwd, check=True,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class CheckinIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory(prefix="cvs-checkin-")
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.tmp = Path(cls.scratch.name)
        cls.classes = cls.tmp / "classes"
        cls.classes.mkdir()
        sources = []
        for rel, code in {**STUBS, "CheckinFixture.java": DRIVER}.items():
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
        repo = case_dir / "repo"
        root = f":local:{repo}"
        cvs_cli("-d", root, "init")
        (repo / "mod").mkdir()
        work = case_dir / "work"
        cvs_cli("-d", root, "checkout", "-d", str(work), "mod")
        res = subprocess.run(
            [str(JBR / "bin/java"), "-XX:-UsePerfData", f"-Dcvs.binary={CVS}",
             f"-Djava.io.tmpdir={case_dir}", f"-Didea.system.path={case_dir}",
             "-cp", self.cp, "CheckinFixture", mode, str(work), str(repo), "mod"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90,
        )
        if res.returncode != 0:
            self.fail(f"{mode} failed (rc={res.returncode}):\n{res.stdout}")
        self.assertIn(f"PASS {mode}", res.stdout)

    def test_add_file_directory_and_duplicate_add(self):
        self.run_case("add-and-duplicate")

    def test_delete_visibility_and_subdirectory_delete(self):
        self.run_case("delete-and-subdir")

    def test_scoped_checkin_mixed_transaction_and_rollback(self):
        self.run_case("scoped-mixed-rollback")

    def test_consecutive_small_no_eol_commits(self):
        self.run_case("small-no-eol")

    def test_restore_locally_removed_file_and_refactoring_replace(self):
        self.run_case("restore-removed")

    def test_concurrent_add_operations(self):
        self.run_case("concurrent-add")


if __name__ == "__main__":
    unittest.main(verbosity=2)
