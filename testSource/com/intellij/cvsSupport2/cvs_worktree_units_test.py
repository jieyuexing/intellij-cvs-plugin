"""回放 CVS 更新响应，并验证磁盘条目到 IDE 状态和变更基准的映射。"""
import sys

from cvs_protocol_units_test import run_fixture


# 替代未启动的 IDE 服务。更新响应、文件写入、Entries 和忽略规则使用生产类。
STUBS = {
    "CvsApplicationLevelConfiguration.java": """
package com.intellij.cvsSupport2.config;
public class CvsApplicationLevelConfiguration {
  public static String getCharset() { return "UTF-8"; }
}
""",
    "FileView.java": """
package fixture;
import com.intellij.testFramework.LightVirtualFile;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
public class FileView extends LightVirtualFile {
  private final File file;
  public FileView(File file) { super(file.getName()); this.file = file; }
  @Override public String getPath() { return file.getPath(); }
  @Override public VirtualFile getParent() { return new FileView(file.getParentFile()); }
  @Override public long getTimeStamp() { return file.lastModified(); }
  @Override public boolean isDirectory() { return file.isDirectory(); }
}
""",
    "CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
import fixture.FileView;
import java.io.File;
public class CvsVfsUtil {
  public static File getFileFor(VirtualFile file) { return new File(file.getPath()); }
  public static VirtualFile findFileByIoFile(File file) { return file.exists() ? new FileView(file) : null; }
  public static File getFileFor(VirtualFile parent, String name) { throw new AssertionError("本测试不扫描项目"); }
  public static long getTimeStamp(VirtualFile file) { return file.getTimeStamp(); }
  public static VirtualFile[] getChildrenOf(VirtualFile dir) { throw new AssertionError("未启动 VFS"); }
}
""",
    "FileDocumentManager.java": r"""
package com.intellij.openapi.fileEditor;
import com.intellij.openapi.editor.Document;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.*;
import java.nio.file.*;
public class FileDocumentManager {
  public static FileDocumentManager getInstance() { return new FileDocumentManager(); }
  public Document getDocument(VirtualFile file) { return null; }
  public boolean isFileModified(VirtualFile file) { throw new AssertionError("未启动文档编辑器"); }
  public String getLineSeparator(VirtualFile file, Project project) {
    try { return Files.readString(Path.of(file.getPath())).contains("\r") ? "\r" : "\n"; }
    catch (IOException failure) { throw new UncheckedIOException(failure); }
  }
}
""",
    "CodeStyle.java": r"""
package com.intellij.application.options;
public class CodeStyle {
  public static CodeStyle getDefaultSettings() { return new CodeStyle(); }
  public String getLineSeparator() { return "\n"; }
}
""",
    "CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.cvsIgnore.*;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.*;
import java.util.*;
import org.netbeans.lib.cvsclient.admin.*;
import org.netbeans.lib.cvsclient.util.SimpleStringPattern;
public class CvsEntriesManager {
  private static final CvsEntriesManager INSTANCE = new CvsEntriesManager();
  private final Map<String, IgnoredFilesInfo> filters = new HashMap<>();
  public static CvsEntriesManager getInstance() { return INSTANCE; }
  public boolean isActive() { return true; }
  public Entry getEntryFor(VirtualFile parent, String name) {
    var file = new File(new File(parent.getPath(), "CVS"), "Entries");
    if (!file.isFile()) return null;
    try {
      var entries = new Entries();
      entries.read(file, "UTF-8");
      return entries.getEntry(name);
    } catch (IOException failure) { throw new UncheckedIOException(failure); }
  }
  public boolean fileIsIgnored(VirtualFile file) {
    var directory = file.getParent().getPath();
    return filters.computeIfAbsent(directory, path -> IgnoredFilesInfoImpl.createForFile(CvsUtil.cvsignoreFileFor(path)))
                  .shouldBeIgnored(file);
  }
  public void clearCachedFiltersFor(VirtualFile directory) { filters.remove(directory.getPath()); }
  public UserDirIgnores getUserDirIgnores() {
    return new UserDirIgnores() {
      @Override public List<SimpleStringPattern> getPatterns() { return List.of(); }
    };
  }
  public CvsInfo getCvsInfoFor(VirtualFile dir) { throw new AssertionError("本测试不扫描项目"); }
}
""",
    "CvsVcs2.java": """
package com.intellij.cvsSupport2;
import com.intellij.cvsSupport2.cvsExecution.*;
import com.intellij.cvsSupport2.cvsoperations.common.CvsOperation;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.*;
public class CvsVcs2 extends AbstractVcs {
  public CvsVcs2(Project project) { super(project, "CVS"); }
  @Override public String getDisplayName() { return "CVS"; }
  public static VcsKey getKey() { throw new AssertionError("本测试不枚举变更"); }
  public static CvsOperationExecutor executeQuietOperation(String title, CvsOperation operation, Project project) {
    throw new AssertionError("本测试不连接仓库");
  }
}
""",
    "ProjectLevelVcsManager.java": """
package com.intellij.openapi.vcs;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class ProjectLevelVcsManager {
  public static ProjectLevelVcsManager getInstance(Project project) { return new ProjectLevelVcsManager(); }
  public VirtualFile[] getRootsUnderVcs(AbstractVcs vcs) { throw new AssertionError("本测试不扫描项目"); }
  public AbstractVcs getVcsFor(FilePath path) { throw new AssertionError("本测试不扫描项目"); }
  public boolean isIgnored(VirtualFile file) { throw new AssertionError("本测试不扫描项目"); }
  public boolean isFileInContent(VirtualFile file) { throw new AssertionError("本测试不扫描项目"); }
}
""",
    "ChangeListManager.java": """
package com.intellij.openapi.vcs.changes;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
public class ChangeListManager {
  public static ChangeListManager getInstance(Project project) { return new ChangeListManager(); }
  public String getSwitchedBranch(VirtualFile file) { throw new AssertionError("本测试不枚举变更"); }
}
""",
    "LocalHistory.java": """
package com.intellij.history;
import com.intellij.openapi.vfs.VirtualFile;
import java.util.*;
public class LocalHistory {
  private static final LocalHistory INSTANCE = new LocalHistory();
  public record Version(long time, byte[] content) {}
  public VirtualFile file;
  public List<Version> versions = List.of();
  public static LocalHistory getInstance() { return INSTANCE; }
  public byte[] getByteContent(VirtualFile file, FileRevisionTimestampComparator comparator) {
    if (file != this.file) throw new AssertionError("查询了错误文件的本地历史");
    for (var version : versions) if (comparator.isSuitable(version.time())) return version.content();
    return null;
  }
}
""",
}


HARNESS = r"""
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.common.*;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorMessagesProcessor;
import com.intellij.cvsSupport2.cvsstatuses.*;
import com.intellij.cvsSupport2.javacvsImpl.ProjectContentInfoProvider;
import com.intellij.cvsSupport2.javacvsImpl.io.*;
import com.intellij.history.LocalHistory;
import com.intellij.openapi.application.*;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FileStatus;
import com.intellij.openapi.vfs.VirtualFile;
import fixture.FileView;
import java.io.*;
import java.lang.reflect.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.stream.IntStream;
import org.netbeans.lib.cvsclient.*;
import org.netbeans.lib.cvsclient.admin.*;
import org.netbeans.lib.cvsclient.event.EventManager;
import org.netbeans.lib.cvsclient.file.*;
import org.netbeans.lib.cvsclient.response.*;

public class CvsWorktreeUnits {
  static final CvsEntriesManager ENTRIES = CvsEntriesManager.getInstance();
  static void check(boolean ok, String message) { if (!ok) throw new AssertionError(message); }
  static byte[] bytes(String text) { return text.getBytes(StandardCharsets.UTF_8); }

  static <T> T service(Class<T> type, InvocationHandler handler) {
    return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type}, handler));
  }

  static void response(Path file, String responseName, String entry, String content) throws IOException {
    var root = new CvsRoot("", "/repo", ":local:/repo");
    var fs = new CvsFileSystem(file.getParent().toFile(), "/repo");
    var errors = new ErrorMessagesProcessor();
    var projectFiles = new ProjectContentInfoProvider() {
      public boolean fileIsUnderProject(File path) { return true; }
      public boolean fileIsUnderProject(VirtualFile path) { return true; }
    };
    var writer = new StoringLineSeparatorsLocalFileWriter(
      new ReceiveTextFilePreprocessor(ReceivedFileProcessor.DEFAULT), errors,
      new UpdatedFilesManager(), root.getCvsRoot(), projectFiles);
    var admin = new AdminWriter("\n", "UTF-8");
    IFileReadOnlyHandler readOnly = (path, value) -> {};
    var env = service(IClientEnvironment.class, (proxy, method, args) -> switch (method.getName()) {
      case "getCvsFileSystem" -> fs;
      case "getLocalFileWriter" -> writer;
      case "getAdminWriter" -> admin;
      case "getCvsRoot" -> root;
      case "getFileReadOnlyHandler" -> readOnly;
      default -> throw new AssertionError(method);
    });
    var events = new EventManager("UTF-8");
    var services = service(IResponseServices.class, (proxy, method, args) -> switch (method.getName()) {
      case "getNextFileDate" -> null;
      case "getEventSender" -> events;
      default -> throw new AssertionError(method);
    });
    String header = "./\n/repo/" + file.getFileName() + "\n" + entry + "\nu=rw,g=r,o=r\n" +
                    bytes(content).length + "\n";
    var input = new ByteArrayInputStream(bytes(header + content + "NEXT\n"));
    IReaderFactory readers = inputStream -> new InputStreamReader(inputStream, StandardCharsets.UTF_8);
    var streams = service(IConnectionStreams.class, (proxy, method, args) -> switch (method.getName()) {
      case "getLoggedInputStream", "getInputStream" -> input;
      case "getReaderFactory" -> readers;
      default -> throw new AssertionError(method);
    });
    new ResponseParser(new DefaultResponseHandler(), "UTF-8").processResponse(responseName, streams, services, env);
    check(errors.getErrors().isEmpty(), "文件写入异常：" + errors.getErrors());
    check(Arrays.equals(input.readAllBytes(), bytes("NEXT\n")), "更新只应消费声明长度的正文");
  }

  static void crUpdates(Path work) throws IOException {
    var original = IntStream.range(0, 1000).mapToObj(i -> "String " + i).toList();
    var prefixed = new ArrayList<>(List.of("", "", "change", ""));
    prefixed.addAll(original);
    var swapped = new ArrayList<>(List.of("", "", "", ""));
    for (int i = 0; i < original.size() - 12; i += 2) {
      swapped.add(original.get(i + 1));
      swapped.add(original.get(i));
    }
    Map<String, List<String>> changes = new LinkedHashMap<>();
    changes.put("add-first", prefixed);
    changes.put("remove-first", original.subList(1, original.size()));
    changes.put("swap-lines", swapped);
    for (var item : changes.entrySet()) {
      String name = item.getKey();
      Path file = work.resolve(name);
      Files.write(file, bytes(String.join("\r", original)));
      response(file, "Updated", "/" + name + "/1.2///", String.join("\n", item.getValue()));
      check(Arrays.equals(Files.readAllBytes(file), bytes(String.join("\r", item.getValue()))),
            name + "：必须保留 CR、空行、行顺序及无尾换行");
      check("1.2".equals(ENTRIES.getEntryFor(new FileView(work.toFile()), name).getRevision()),
            name + "：已写入新 Entries 修订");
    }
  }

  static void status(Path work) throws IOException {
    Path tracked = Files.writeString(work.resolve("tracked"), "local\n");
    var file = new FileView(tracked.toFile());
    response(tracked, "Merged", "/tracked/1.2/Result of merge+=//", "<<<<<<< local\n=======\nremote\n>>>>>>>\n");
    check(CvsStatusProvider.getStatus(file) == FileStatus.MERGED_WITH_CONFLICTS, "合并带冲突状态");
    response(tracked, "Merged", "/tracked/1.3/Result of merge//", "local\nremote\n");
    check(CvsStatusProvider.getStatus(file) == FileStatus.MERGE, "后续无冲突合并应清除冲突状态");
    Path clean = Files.writeString(work.resolve("clean"), "local\n");
    response(clean, "Merged", "/clean/1.2/Result of merge//", "local\nremote\n");
    check(CvsStatusProvider.getStatus(new FileView(clean.toFile())) == FileStatus.MERGE, "独立无冲突合并状态");

    var ignored = new FileView(Files.createFile(work.resolve("noise")).toFile());
    check(CvsStatusProvider.getStatus(ignored) == FileStatus.UNKNOWN, "忽略前为未跟踪");
    CvsUtil.ignoreFile(ignored);
    check(Files.readAllLines(work.resolve(".cvsignore")).equals(List.of("noise")), "显式忽略写入规则");
    check(CvsStatusProvider.getStatus(ignored) == FileStatus.IGNORED, "写规则后应刷新忽略状态");
    var backup = new FileView(Files.createFile(work.resolve(".#tracked.1.2")).toFile());
    check(CvsStatusProvider.getStatus(backup) == FileStatus.IGNORED, "默认忽略合并备份");
  }

  static void baseline(Path work) throws Exception {
    Project project = service(Project.class, (proxy, method, args) -> switch (method.getName()) {
      case "getService", "getBasePath" -> null;
      default -> throw new AssertionError(method);
    });
    var provider = new CvsChangeProvider(new CvsVcs2(project), ENTRIES);
    var history = LocalHistory.getInstance();
    Path admin = Files.createDirectories(work.resolve("CVS"));
    Path file = Files.writeString(work.resolve("tracked"), "edited");
    var vf = new FileView(file.toFile());
    Path entries = admin.resolve("Entries");
    long time = 1_735_689_600_000L;
    String timestamp = Entry.formatLastModifiedDate(new Date(time));
    Files.writeString(entries, "/tracked/1.2/" + timestamp + "//\n");
    check(provider.getUpToDateTimeForFile(vf) == time, "基准时间来自 Entries");
    history.file = vf;
    history.versions = List.of(version(time + 10_000, "edited"), version(time, "initial"));
    expectBase(provider, vf, "initial");
    for (int delta : new int[]{1000, 2000, 2500, 2999, 3000, 3500}) {
      history.versions = List.of(version(time + delta, "new"), version(time, "initial"));
      expectBase(provider, vf, delta < 3000 ? "new" : "initial");
    }
    history.versions = List.of(version(time + 3500, "four"), version(time + 2500, "three"));
    expectBase(provider, vf, "three");
    for (long skew : new long[]{3_600_000, -3_600_000}) {
      history.versions = List.of(version(time + skew, "shifted"), version(time, "initial"));
      expectBase(provider, vf, "shifted");
    }

    // 新文件已有首次入库的 Entry 和历史；超过容差的后续编辑不可作为基准。
    var recent = new FileView(Files.writeString(work.resolve("recent"), "new edit").toFile());
    Files.writeString(entries, "/tracked/1.2/" + timestamp + "//\n/recent/1.1/" + timestamp + "//\n");
    history.file = recent;
    history.versions = List.of(version(time + 10_000, "new edit"), version(time, "first content"));
    expectBase(provider, recent, "first content");

    Path cache = Files.createDirectories(admin.resolve("BaseRevisions")).resolve(".#tracked.1.2");
    Files.writeString(cache, "cached");
    history.file = vf;
    history.versions = List.of(version(time, "local history"));
    expectBase(provider, vf, "local history");
    history.versions = List.of(version(time + 10_000, "unrelated"));
    expectBase(provider, vf, "cached");
    Files.delete(cache);
    expectBase(provider, vf, null);

    Files.writeString(entries, "/tracked/1.2/Result of merge//\n");
    Files.writeString(cache, "cached");
    Path backup = Files.writeString(work.resolve(".#tracked.1.2"), "merge backup");
    history.file = null;
    expectBase(provider, vf, "merge backup");
    Files.delete(backup);
    expectBase(provider, vf, "cached");
  }

  static LocalHistory.Version version(long time, String value) {
    return new LocalHistory.Version(time, bytes(value));
  }

  static void expectBase(CvsChangeProvider provider, VirtualFile file, String expected) {
    byte[] actual = provider.getLastUpToDateContentFor(file);
    check(Arrays.equals(actual, expected == null ? null : bytes(expected)),
          file.getName() + " 的变更基准应为 " + expected + "，实际为 " +
          (actual == null ? null : new String(actual, StandardCharsets.UTF_8)));
  }

  public static void main(String[] args) throws Exception {
    // 先初始化轻量 VFS，再挂载仅执行同步读取的应用替身。
    Class.forName(FileView.class.getName());
    ApplicationManager.setApplication(service(Application.class, (proxy, method, values) -> switch (method.getName()) {
      case "runReadAction" -> { ((Runnable)values[0]).run(); yield null; }
      case "isUnitTestMode" -> true;
      case "toString" -> "CVS 离线测试应用";
      default -> throw new AssertionError(method);
    }));
    var cases = args.length == 1 ? List.of("cr", "status", "baseline") : List.of(args[1]);
    for (String name : cases) {
      Path work = Files.createDirectory(Path.of(args[0]).resolve(name));
      switch (name) {
        case "cr" -> crUpdates(work);
        case "status" -> status(work);
        case "baseline" -> baseline(work);
        default -> throw new IllegalArgumentException(name);
      }
      System.out.println(name + "：通过");
    }
  }
}
"""

if __name__ == "__main__":
    run_fixture("CvsWorktreeUnits", HARNESS, [
        "cvs-plugin/src/com/intellij/cvsSupport2/cvsIgnore/IgnoredFilesInfoImpl.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/cvsstatuses/CvsChangeProvider.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/cvsstatuses/CvsStatusProvider.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/javacvsImpl/io/LineReader.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/javacvsImpl/io/ReceiveTextFilePreprocessor.java",
        "cvs-plugin/src/com/intellij/cvsSupport2/javacvsImpl/io/StoringLineSeparatorsLocalFileWriter.java",
        "javacvs-src/org/netbeans/lib/cvsclient/response/DefaultResponseHandler.java",
        "javacvs-src/org/netbeans/lib/cvsclient/response/ResponseParser.java",
    ], stubs=STUBS, args=sys.argv[1:])
