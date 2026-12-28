"""验证文本对比展示时的换行符恢复规则，以及不修改 BaseRevisions 缓存和原始字节（issue #8）。"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
CVS = os.environ.get("CVS_BINARY") or shutil.which("cvs") or "/opt/homebrew/bin/cvs"
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

HARNESS = r"""
package com.intellij.cvsSupport2.changeBrowser;

import com.intellij.cvsSupport2.CvsDiffProvider;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.SimpleRevision;
import com.intellij.cvsSupport2.cvsstatuses.CvsChangeProvider;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.cvsSupport2.util.CvsCharsetUtil;
import com.intellij.ide.highlighter.ArchiveFileType;
import com.intellij.openapi.application.Application;
import com.intellij.openapi.application.ApplicationManager;
import com.intellij.openapi.fileTypes.FileType;
import com.intellij.openapi.fileTypes.PlainTextFileType;
import com.intellij.openapi.fileTypes.UnknownFileType;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vcs.actions.VcsContextFactory;
import com.intellij.openapi.vcs.changes.ByteBackedContentRevision;
import com.intellij.openapi.vcs.changes.ContentRevision;
import com.intellij.openapi.vcs.history.VcsRevisionNumber;
import com.intellij.openapi.vfs.InvalidVirtualFileAccessException;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.testFramework.LightVirtualFile;
import org.netbeans.lib.cvsclient.command.log.Revision;

import java.io.File;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Date;
import java.util.HexFormat;
import java.util.function.Supplier;

public class CrlfCompareFixture {
  private static void check(boolean ok, String msg) {
    if (!ok) throw new AssertionError(msg);
  }

  private static VirtualFile workingFile(File file, FileType type) {
    return workingFile(file, () -> type);
  }

  private static VirtualFile workingFile(File file, Supplier<FileType> getType) {
    VirtualFile parent = new LightVirtualFile("wc") {
      @Override public String getPath() { return file.getParent(); }
      @Override public boolean isDirectory() { return true; }
      @Override public boolean isInLocalFileSystem() { return true; }
    };
    return file.isFile() ? new LightVirtualFile(file.getName()) {
      @Override public FileType getFileType() { return getType.get(); }
      @Override public VirtualFile getParent() { return parent; }
      @Override public String getPath() { return file.getPath(); }
      @Override public boolean isInLocalFileSystem() { return true; }
    } : null;
  }

  // 与平台 DiffActionExecutor.java:84-87 / ChangeDiffRequestProducer.java:451-456 一致：
  // 对 ByteBackedContentRevision 直接调用 getContentAsBytes()，不调 getContent()。
  private static byte[] loadPlatformBytes(ContentRevision revision) throws Exception {
    if (revision instanceof ByteBackedContentRevision bb) {
      return bb.getContentAsBytes();
    }
    String text = revision.getContent();
    return text == null ? null : text.getBytes(revision.getFile().getCharset());
  }

  private static CvsContentRevision newCvsContentRevision(File localFile, byte[] rawBytes) throws Exception {
    CvsContentRevision cr = new CvsContentRevision(new File("mod/" + localFile.getName()), localFile,
                                                   new SimpleRevision("1.1"), null, null);
    setContent(CvsContentRevision.class, cr, rawBytes);
    return cr;
  }

  private static void setContent(Class<?> owner, Object revision, byte[] bytes) throws Exception {
    Field content = owner.getDeclaredField("myContent");
    content.setAccessible(true);
    content.set(revision, bytes);
  }

  private static byte[] getRaw(Object rev) throws Exception {
    Method m = rev.getClass().getDeclaredMethod("getRawContentAsBytes");
    m.setAccessible(true);
    return (byte[]) m.invoke(rev);
  }

  private static ByteBackedContentRevision newUpToDateRevision(File localFile, byte[] rawBytes, boolean binary) throws Exception {
    Class<?> unsafe = Class.forName("sun.misc.Unsafe");
    Field unsafeField = unsafe.getDeclaredField("theUnsafe");
    unsafeField.setAccessible(true);
    Object provider = unsafe.getMethod("allocateInstance", Class.class).invoke(unsafeField.get(null), CvsChangeProvider.class);
    Field entries = CvsChangeProvider.class.getDeclaredField("myEntriesManager");
    entries.setAccessible(true);
    entries.set(provider, CvsEntriesManager.getInstance());

    String outer = CvsChangeProvider.class.getName();
    Class<?> base = Class.forName(outer + "$CvsUpToDateRevision");
    Class<?> type = binary ? Class.forName(outer + "$CvsUpToDateBinaryRevision") : base;
    Constructor<?> ctor = type.getDeclaredConstructor(CvsChangeProvider.class, FilePath.class, VcsRevisionNumber.class);
    ctor.setAccessible(true);
    FilePath path = VcsContextFactory.SERVICE.getInstance().createFilePathOn(localFile);
    ByteBackedContentRevision revision =
      (ByteBackedContentRevision)ctor.newInstance(provider, path, new CvsRevisionNumber("1.1"));
    setContent(base, revision, rawBytes);
    return revision;
  }

  private static void checkRevisions(File file, byte[] raw, byte[] expected) throws Exception {
    byte[] history = loadPlatformBytes(newCvsContentRevision(file, raw));
    byte[] upToDate = loadPlatformBytes(newUpToDateRevision(file, raw, false));
    check(Arrays.equals(history, expected) && Arrays.equals(upToDate, expected),
          file.getName() + " 的比较字节不符，history=" + HexFormat.of().formatHex(history) +
          " upToDate=" + HexFormat.of().formatHex(upToDate));
  }

  public static void main(String[] args) throws Exception {
    Path dir = Path.of(args[0]);
    String mode = args[1];
    VcsContextFactory.SERVICE.virtualFile = file -> workingFile(file, PlainTextFileType.INSTANCE);
    new LightVirtualFile("初始化离线 VFS");
    ApplicationManager.setApplication((Application)Proxy.newProxyInstance(
      Application.class.getClassLoader(), new Class<?>[]{Application.class},
      (p, m, a) -> switch (m.getName()) {
        case "isDispatchThread" -> mode.equals("edt");
        case "isReadAccessAllowed" -> mode.equals("read-action");
        case "isUnitTestMode" -> true;
        case "toString" -> "CVS 离线测试应用";
        default -> throw new AssertionError(m);
      }));

    byte[] repoLf = "line1\nline2\n".getBytes(StandardCharsets.UTF_8);
    byte[] repoCrlf = "line1\r\nline2\r\n".getBytes(StandardCharsets.UTF_8);
    byte[] repoBareCr = "line1\rline2\n".getBytes(StandardCharsets.UTF_8);
    byte[] repoNoNl = "single-line".getBytes(StandardCharsets.UTF_8);

    Path crlfFile = dir.resolve("crlf.txt");
    Files.write(crlfFile, "line1\r\nline2\r\n".getBytes(StandardCharsets.UTF_8));
    Path crlfDiffFile = dir.resolve("crlf_diff.txt");
    Files.write(crlfDiffFile, "line1\r\nchanged\r\n".getBytes(StandardCharsets.UTF_8));
    Path lfFile = dir.resolve("lf.txt");
    Files.write(lfFile, "line1\nline2\n".getBytes(StandardCharsets.UTF_8));
    Path mixedFile = dir.resolve("mixed.txt");
    Files.write(mixedFile, "line1\r\nline2\n".getBytes(StandardCharsets.UTF_8));
    Path missingFile = dir.resolve("missing.txt");

    Path admin = Files.createDirectories(dir.resolve("CVS"));
    Files.writeString(admin.resolve("Repository"), "mod\n");
    Files.writeString(admin.resolve("Root"), ":local:/repo\n");
    Files.writeString(admin.resolve("Entries"),
                      "/crlf.txt/1.1///\n/crlf_diff.txt/1.1///\n/lf.txt/1.1///\n/mixed.txt/1.1///\n" +
                      "/missing.txt/1.1///\n/u16.txt/1.1///\n/dynamic.txt/1.1///\nD\n");

    switch (mode) {
      case "crlf-identical" -> {
        // 按平台 ByteBackedContentRevision 字节入口验证两个类
        CvsContentRevision cr = newCvsContentRevision(crlfFile.toFile(), repoLf);
        check(Arrays.equals(loadPlatformBytes(cr), repoCrlf), "CvsContentRevision.getContentAsBytes() 应返回 CRLF");
        check(Arrays.equals(getRaw(cr), repoLf), "CvsContentRevision.getRawContentAsBytes() 应保持 LF");
        ByteBackedContentRevision up = newUpToDateRevision(crlfFile.toFile(), repoLf, false);
        check(Arrays.equals(loadPlatformBytes(up), repoCrlf), "CvsUpToDateRevision.getContentAsBytes() 应返回 CRLF");
        check(Arrays.equals(getRaw(up), repoLf), "CvsUpToDateRevision.getRawContentAsBytes() 应保持 LF");
      }
      case "crlf-real-diff" -> {
        CvsContentRevision cr = newCvsContentRevision(crlfDiffFile.toFile(), repoLf);
        String repoText = new String(loadPlatformBytes(cr), StandardCharsets.UTF_8);
        String localText = Files.readString(crlfDiffFile, StandardCharsets.UTF_8);
        check(!repoText.equals(localText), "真实内容差异应保留");
        check(repoText.replace("line2", "changed").equals(localText), "替换差异行后应完全一致");
        ByteBackedContentRevision up = newUpToDateRevision(crlfDiffFile.toFile(), repoLf, false);
        check(Arrays.equals(loadPlatformBytes(up), repoCrlf), "CvsUpToDateRevision 字节入口应保留真实差异且对齐 CRLF");
      }
      case "keep-unchanged" -> {
        checkRevisions(crlfFile.toFile(), repoCrlf, repoCrlf);
        checkRevisions(crlfFile.toFile(), repoBareCr, repoBareCr);
        checkRevisions(crlfFile.toFile(), repoNoNl, repoNoNl);
        checkRevisions(lfFile.toFile(), repoLf, repoLf);
        checkRevisions(mixedFile.toFile(), repoLf, repoLf);
        checkRevisions(missingFile.toFile(), repoLf, repoLf);
        CvsBinaryContentRevision binCr = new CvsBinaryContentRevision(new File("mod/crlf.txt"), crlfFile.toFile(),
                                                                      new SimpleRevision("1.1"), null, null);
        setContent(CvsContentRevision.class, binCr, repoLf);
        check(Arrays.equals(binCr.getBinaryContent(), repoLf), "CvsBinaryContentRevision.getBinaryContent() 应返回原始 LF");
        check(Arrays.equals(loadPlatformBytes(binCr), repoLf), "CvsBinaryContentRevision.getContentAsBytes() 应返回原始 LF");
        ByteBackedContentRevision binUp = newUpToDateRevision(crlfFile.toFile(), repoLf, true);
        check(Arrays.equals(loadPlatformBytes(binUp), repoLf), "CvsUpToDateBinaryRevision.getContentAsBytes() 应返回原始 LF");
      }
      case "utf16-utf32" -> {
        byte[] u16le = concat(new byte[]{(byte) 0xff, (byte) 0xfe}, "a\nb\n".getBytes(StandardCharsets.UTF_16LE));
        byte[] u16be = concat(new byte[]{(byte) 0xfe, (byte) 0xff}, "a\nb\n".getBytes(StandardCharsets.UTF_16BE));
        byte[] u32le = concat(new byte[]{(byte) 0xff, (byte) 0xfe, 0, 0}, "a\nb\n".getBytes(Charset.forName("UTF-32LE")));
        byte[] u32be = concat(new byte[]{0, 0, (byte) 0xfe, (byte) 0xff}, "a\nb\n".getBytes(Charset.forName("UTF-32BE")));
        byte[] u16NoBom = "a\nb\n".getBytes(StandardCharsets.UTF_16LE);

        Path u16Crlf = dir.resolve("u16.txt");
        Files.write(u16Crlf, concat(new byte[]{(byte) 0xff, (byte) 0xfe}, "a\r\nb\r\n".getBytes(StandardCharsets.UTF_16LE)));

        for (byte[] wide : new byte[][]{u16le, u16be, u32le, u32be, u16NoBom}) {
          checkRevisions(crlfFile.toFile(), wide, wide);
        }
        checkRevisions(u16Crlf.toFile(), repoLf, repoLf);

        // “上”的编码含 0A，不是换行。JDK 有些宽编码名以 X- 开头。
        byte[] wideText = "上中上".getBytes(StandardCharsets.UTF_16LE);
        Files.write(u16Crlf, new byte[]{0x0d, 0x0a, 0x0d, 0x0a});
        for (String name : new String[]{"UTF-16LE", "x-UTF-16LE-BOM", "X-UTF-32LE-BOM", "X-UTF-32BE-BOM"}) {
          VcsContextFactory.SERVICE.charset = Charset.forName(name);
          checkRevisions(u16Crlf.toFile(), wideText, wideText);
        }
      }
      case "diff-provider-local-file" -> {
        VirtualFile vf = workingFile(crlfFile.toFile(), PlainTextFileType.INSTANCE);
        ContentRevision rev = new CvsDiffProvider(null).createFileContent(new CvsRevisionNumber("1.1"), vf);
        check(rev != null, "createFileContent 不应返回 null");
        check(rev.getFile().getIOFile().equals(crlfFile.toFile()),
              "localFile 应为真实工作文件，实际=" + rev.getFile().getIOFile());
      }
      case "idea-binary", "unknown-type", "entry-missing", "entry-kb", "entry-kB", "binary-history" -> {
        byte[] raw = "P5\n2 1\n255\n\001ÿ".getBytes(StandardCharsets.ISO_8859_1);
        Files.write(crlfFile, "P5\r\n2 1\r\n255\r\n\001ÿ".getBytes(StandardCharsets.ISO_8859_1));
        FileType type = switch (mode) {
          case "idea-binary", "binary-history" -> ArchiveFileType.INSTANCE;
          case "unknown-type" -> UnknownFileType.INSTANCE;
          default -> PlainTextFileType.INSTANCE;
        };
        VcsContextFactory.SERVICE.virtualFile = file -> workingFile(file, type);
        if (mode.equals("entry-missing")) Files.writeString(admin.resolve("Entries"), "D\n");
        if (mode.equals("entry-kb") || mode.equals("entry-kB")) {
          Files.writeString(admin.resolve("Entries"), "/crlf.txt/1.1//-" + mode.substring(6) + "/\nD\n");
        }
        if (mode.equals("binary-history")) {
          CvsChangeList list = new CvsChangeList(null, null, null, 1, "sample", 0, "user", "mod");
          Revision revision = new Revision("1.1");
          revision.setState("Exp");
          revision.setDate(new Date());
          list.addFileRevision(new RevisionWrapper(crlfFile.toString(), revision, null));
          ContentRevision history = list.getChanges().iterator().next().getAfterRevision();
          check(history.getClass() == CvsContentRevision.class, "历史列表应构造普通修订");
          setContent(CvsContentRevision.class, history, raw);
          check(Arrays.equals(loadPlatformBytes(history), raw), "历史列表的二进制修订应保持原始字节");
        }
        else {
          checkRevisions(crlfFile.toFile(), raw, raw);
        }
      }
      case "edt", "read-action" -> {
        VcsContextFactory.SERVICE.virtualFile = file -> workingFile(file, () -> {
          throw new AssertionError("EDT 或读动作中调用了文件类型识别");
        });
        checkRevisions(crlfFile.toFile(), repoLf, repoLf);
      }
      case "deleted-during-type-detection" -> {
        VcsContextFactory.SERVICE.virtualFile = file -> workingFile(file, () -> {
          throw new InvalidVirtualFileAccessException(file.getPath());
        });
        checkRevisions(crlfFile.toFile(), repoLf, repoLf);
      }
      case "legacy-charsets" -> {
        for (String name : new String[]{"Shift_JIS", "GBK", "EUC-JP"}) {
          Charset charset = Charset.forName(name);
          VcsContextFactory.SERVICE.charset = charset;
          byte[] raw = "日本\n中文\n".getBytes(charset);
          byte[] expected = "日本\r\n中文\r\n".getBytes(charset);
          Files.write(crlfFile, expected);
          checkRevisions(crlfFile.toFile(), raw, expected);
        }
      }
      case "content-revision-display-only" -> {
        // 1) 动态工作文件换行变化不得返回过期缓存，且不得重复转换或污染 myContent
        Path dynamic = dir.resolve("dynamic.txt");
        Files.write(dynamic, "line1\r\nline2\r\n".getBytes(StandardCharsets.UTF_8));
        CvsContentRevision rev = newCvsContentRevision(dynamic.toFile(), repoLf);
        ByteBackedContentRevision up = newUpToDateRevision(dynamic.toFile(), repoLf, false);

        check(Arrays.equals(loadPlatformBytes(rev), repoCrlf), "CRLF 时 CvsContentRevision.getContentAsBytes() 应为 CRLF");
        check(Arrays.equals(loadPlatformBytes(rev), repoCrlf), "重复调用不得产生 \\r\\r\\n");
        check("line1\r\nline2\r\n".equals(rev.getContent()), "getContent() 不得重复转换，实际=" + repr(rev.getContent()));
        check(Arrays.equals(getRaw(rev), repoLf), "myContent 必须保持原始 LF");
        check(Arrays.equals(loadPlatformBytes(up), repoCrlf), "CRLF 时 CvsUpToDateRevision.getContentAsBytes() 应为 CRLF");
        check("line1\r\nline2\r\n".equals(up.getContent()), "CvsUpToDateRevision.getContent() 应为 CRLF");
        check(Arrays.equals(getRaw(up), repoLf), "CvsUpToDateRevision 内部 myContent 必须保持原始 LF");

        // 工作文件从 CRLF 改成 LF 后，再次读取必须返回 LF
        Files.write(dynamic, "line1\nline2\n".getBytes(StandardCharsets.UTF_8));
        check(Arrays.equals(loadPlatformBytes(rev), repoLf), "工作文件改为 LF 后 CvsContentRevision 不得返回过期 CRLF");
        check(Arrays.equals(loadPlatformBytes(up), repoLf), "工作文件改为 LF 后 CvsUpToDateRevision 不得返回过期 CRLF");

        // 工作文件再改回 CRLF，再次读取必须返回 CRLF
        Files.write(dynamic, "line1\r\nline2\r\n".getBytes(StandardCharsets.UTF_8));
        check(Arrays.equals(loadPlatformBytes(rev), repoCrlf), "工作文件改回 CRLF 后应重新返回 CRLF");
        check(Arrays.equals(loadPlatformBytes(up), repoCrlf), "工作文件改回 CRLF 后 CvsUpToDateRevision 应重新返回 CRLF");

        // 2) BaseRevisions 缓存内容保持原始 LF，展示转换不回写缓存，状态判断仍基于原始 cachedContent
        VirtualFile vf = workingFile(crlfFile.toFile(), PlainTextFileType.INSTANCE);
        VirtualFile parent = vf.getParent();
        CvsUtil.storeContentForRevision(vf, "1.1", repoLf);
        byte[] cached = CvsUtil.getCachedStoredContent(parent, "crlf.txt", "1.1");
        check(Arrays.equals(cached, repoLf), "BaseRevisions 缓存必须保持原始 LF");
        check(!CvsCharsetUtil.bytesToString(cached, StandardCharsets.UTF_8).equals(Files.readString(crlfFile, StandardCharsets.UTF_8)),
              "状态判断读取原始 cachedContent，不被展示转换影响");
        byte[] forDisplay = loadPlatformBytes(newCvsContentRevision(crlfFile.toFile(), cached));
        check(Arrays.equals(forDisplay, repoCrlf), "展示转换结果应为 CRLF");
        check(Arrays.equals(CvsUtil.getCachedStoredContent(parent, "crlf.txt", "1.1"), repoLf), "展示转换不得修改磁盘缓存");
      }
      default -> throw new IllegalArgumentException(mode);
    }
    System.out.println(mode + ": OK");
  }

  private static byte[] concat(byte[] a, byte[] b) {
    byte[] out = new byte[a.length + b.length];
    System.arraycopy(a, 0, out, 0, a.length);
    System.arraycopy(b, 0, out, a.length, b.length);
    return out;
  }

  private static String repr(String s) {
    return s == null ? "null" : s.replace("\r", "\\r").replace("\n", "\\n");
  }
}
"""


class CrlfCompareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-crlf-compare-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        cls.classes = cls.scratch / "classes"
        cls.classes.mkdir()

        stub_dir = cls.scratch / "src"
        # 最小桩：避免拉起完整 IDEA 服务
        stubs = {
            "com/intellij/cvsSupport2/application/CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import com.intellij.cvsSupport2.connections.CvsConnectionSettings;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.admin.Entry;
import java.io.*;
import java.nio.file.*;
public class CvsEntriesManager {
  private static final CvsEntriesManager INSTANCE = new CvsEntriesManager();
  public static CvsEntriesManager getInstance() { return INSTANCE; }
  public CvsConnectionSettings getCvsConnectionSettingsFor(VirtualFile parent) { return null; }
  public String getRepositoryFor(VirtualFile parent) {
    try { return Files.readString(Path.of(parent.getPath(), "CVS", "Repository")).trim(); }
    catch (IOException e) { return ""; }
  }
  public Entry getEntryFor(VirtualFile file) {
    return file == null ? null : getEntryFor(file.getParent(), file.getName());
  }
  public Entry getEntryFor(VirtualFile parent, String name) {
    if (parent == null) return null;
    Path p = Path.of(parent.getPath(), "CVS", "Entries");
    if (!Files.isRegularFile(p)) return null;
    try {
      for (String line : Files.readAllLines(p)) {
        if (line.isEmpty() || line.equals("D") || line.startsWith("D/")) continue;
        Entry e = Entry.createEntryForLine(line);
        if (name.equals(e.getFileName())) return e;
      }
    } catch (IOException ignored) {}
    return null;
  }
  public void removeEntryForFile(File parent, String name) {}
  public void clearCachedFiltersFor(VirtualFile directory) {}
  public void clearCachedEntriesFor(VirtualFile directory) {}
  public CvsInfo getCvsInfoFor(VirtualFile directory) { return null; }
}
""",
            "com/intellij/openapi/application/ApplicationInfo.java": """
package com.intellij.openapi.application;
import com.intellij.openapi.util.BuildNumber;
public class ApplicationInfo {
  public static ApplicationInfo getInstance() { return new ApplicationInfo(); }
  public BuildNumber getBuild() { return BuildNumber.fromString("262.1"); }
}
""",
            "com/intellij/openapi/vcs/actions/VcsContextFactory.java": """
package com.intellij.openapi.vcs.actions;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
import java.lang.reflect.*;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.function.Function;
public interface VcsContextFactory {
  final class SERVICE {
    public static Function<File, VirtualFile> virtualFile = file -> null;
    public static Charset charset = StandardCharsets.UTF_8;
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
                if ("getCharset".equals(fm.getName())) return charset;
                if ("getVirtualFile".equals(fm.getName())) return virtualFile.apply(f);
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
            "CrlfCompareFixture.java": HARNESS,
        }
        sources = []
        for rel, content in stubs.items():
            p = stub_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            sources.append(p)

        for rel in (
            "cvs-plugin/src/com/intellij/cvsSupport2/CvsUtil.java",
            "cvs-plugin/src/com/intellij/cvsSupport2/CvsDiffProvider.java",
            "cvs-plugin/src/com/intellij/cvsSupport2/changeBrowser/CvsContentRevision.java",
            "cvs-plugin/src/com/intellij/cvsSupport2/changeBrowser/CvsBinaryContentRevision.java",
        ):
            sources.append(ROOT / rel)

        platform = os.pathsep.join(str(p) for p in (
            PROJECT / "build/classes/java/main",
            IDE_LIB / "*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.classes), platform))
        subprocess.run(
            [JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform, "-d", cls.classes, *sources],
            check=True,
        )

    def run_mode(self, mode):
        work = Path(tempfile.mkdtemp(dir=self.scratch, prefix=f"{mode}-"))
        proc = subprocess.run(
            [JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath, "com.intellij.cvsSupport2.changeBrowser.CrlfCompareFixture", str(work), mode],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, msg=f"{mode} failed:\nstdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn(f"{mode}: OK", proc.stdout)

    def test_crlf_identical(self):
        self.run_mode("crlf-identical")

    def test_crlf_real_diff(self):
        self.run_mode("crlf-real-diff")

    def test_keep_unchanged(self):
        self.run_mode("keep-unchanged")

    def test_utf16_utf32_untouched(self):
        self.run_mode("utf16-utf32")

    def test_diff_provider_uses_local_file(self):
        self.run_mode("diff-provider-local-file")

    def test_content_revision_display_only(self):
        self.run_mode("content-revision-display-only")

    def test_idea_binary(self):
        self.run_mode("idea-binary")

    def test_missing_entry(self):
        self.run_mode("entry-missing")

    def test_kb_entry(self):
        self.run_mode("entry-kb")

    def test_binary_delta_entry(self):
        self.run_mode("entry-kB")

    def test_deleted_during_type_detection(self):
        self.run_mode("deleted-during-type-detection")

    def test_unknown_type(self):
        self.run_mode("unknown-type")

    def test_binary_history(self):
        self.run_mode("binary-history")

    def test_edt(self):
        self.run_mode("edt")

    def test_read_action(self):
        self.run_mode("read-action")

    def test_legacy_charsets(self):
        self.run_mode("legacy-charsets")

    @unittest.skipUnless(shutil.which(CVS), "needs a cvs binary")
    def test_real_cvs_co_p_preserves_cr_and_lf(self):
        work = Path(tempfile.mkdtemp(dir=self.scratch, prefix="cvs-co-p-"))
        repo = work / "repo"
        repo.mkdir()
        env = os.environ.copy()
        env["TZ"] = "UTC"
        subprocess.run([CVS, "-d", str(repo), "init"], cwd=work, env=env, check=True)
        imp = work / "imp"
        imp.mkdir()
        subprocess.run([CVS, "-d", str(repo), "import", "-m", "init", "mod", "v", "r0"], cwd=imp, env=env, check=True)
        wc = work / "wc"
        subprocess.run([CVS, "-d", str(repo), "checkout", "-d", "wc", "mod"], cwd=work, env=env, check=True)
        (wc / "crlf.txt").write_bytes(b"line1\r\nline2\r\n")
        (wc / "lf.txt").write_bytes(b"line1\nline2\n")
        subprocess.run([CVS, "add", "crlf.txt", "lf.txt"], cwd=wc, env=env, check=True)
        subprocess.run([CVS, "commit", "-m", "c1"], cwd=wc, env=env, check=True)

        def server_co_p(filename):
            reqs = (
                f"Root {repo}\n"
                "Valid-responses ok error Valid-requests M E Checked-in Unchanged Updated Merged Removed Created "
                "Mod-time MT Clear-static-directory Clear-sticky Set-static-directory Set-sticky\n"
                "Argument -p\n"
                f"Argument mod/{filename}\n"
                "co\n"
            ).encode()
            proc = subprocess.run([CVS, "-f", "server"], input=reqs, env=env, capture_output=True, check=True)
            return [line[2:] for line in proc.stdout.split(b"\n") if line.startswith(b"M ")]

        self.assertEqual(server_co_p("crlf.txt"), [b"line1\r", b"line2\r"])
        self.assertEqual(server_co_p("lf.txt"), [b"line1", b"line2"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
