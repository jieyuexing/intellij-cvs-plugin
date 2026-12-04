"""大仓库同步 4 处硬伤的计数与等价性夹具（离线编译真实生产类，不连网络、不跑 Gradle）。

Q1 ReadWriteStatistics：真实 read()/send() + 记录型 Progress，判据是去掉连续重复后的文案序列。
Q2 UpdateCommand、Q3 LocalFiles：真实扫描器、AdminReader、LocalFileReader 与请求对象，
   假 IRequestProcessor 把请求串和要上传的文件正文记成字节流，判据是字节流的 sha256。
Q4 IOFilesBasedDirectoryPruner：真实修剪逻辑与真实 Entries 读写，判据是修剪后的目录树与各级 CVS/Entries。
等价性摘要写死为现行代码的输出；计数断言单独成条，修复时只改计数期望。
CVS_TEST_ROOT 可指向别的源码快照（例如 git archive 0889fec）。计时见同目录 sync_quick_wins_bench.py。
"""
import calendar
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
_IDEA = Path.home() / "Applications/IntelliJ IDEA.app/Contents"
JAVA_BIN = Path(os.environ.get("JAVA_HOME") or _IDEA / "jbr/Contents/Home") / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", _IDEA / "lib"))

BASE_STAMP = "Thu Jan 15 00:00:00 2026"
BASE_EPOCH = calendar.timegm((2026, 1, 15, 0, 0, 0))
MODIFIED_EPOCH = BASE_EPOCH + 2 * 86400 + 17  # 避开 3 秒与 ±1 小时的“视为相同”窗口
KB_LIMIT_NO_BATCH = 20 * 1024 * 1024
KB_LIMIT_BATCH = 64

# ---------------------------------------------------------------- Java 夹具源码

Q1_STUBS = {
    "com/intellij/CvsBundle.java": r'''package com.intellij;
public class CvsBundle { public static long calls;
 public static String message(String key, Object... params) { calls++;
  switch (key) {
   case "progress.text.kb.read": return "KB read";
   case "progress.text.kb.sent": return "KB sent";
   case "progress.text.sending.data.to.server": return "Sending data to server";
   case "progress.text.reading.data.from.server": return "Reading data from server";
   default: throw new AssertionError(key);
  } } }''',
    "com/intellij/cvsSupport2/Progress.java": r'''package com.intellij.cvsSupport2;
public abstract class Progress { public abstract void setText(String text);
 public static Progress create() { throw new AssertionError("fixture passes its own Progress"); } }''',
    "StatisticsHarness.java": r'''import com.intellij.cvsSupport2.Progress; import com.intellij.cvsSupport2.javacvsImpl.io.ReadWriteStatistics;
import java.security.MessageDigest; import java.nio.charset.StandardCharsets; import java.util.HexFormat;
public class StatisticsHarness {
 static final class Recording extends Progress { long calls; long distinct; String last; final MessageDigest digest;
  Recording() throws Exception { digest = MessageDigest.getInstance("SHA-256"); }
  @Override public void setText(String text) { calls++; if (!text.equals(last)) { distinct++; digest.update(text.getBytes(StandardCharsets.UTF_8)); digest.update((byte) 10); } last = text; } }
 // 收发交替、跨 1024/1025 边界、单次跨多个 KB、方向切换但 KB 不变、发送 KB 变化后读文案随之变化
 static void script(ReadWriteStatistics s) {
  for (int i = 0; i < 1100; i++) s.read(1);
  for (int i = 0; i < 1100; i++) s.send(1);
  for (int i = 0; i < 3000; i++) { s.read(1); s.send(1); }
  s.read(5000);
  for (int i = 0; i < 700; i++) s.send(3);
  for (int i = 0; i < 3; i++) s.read(1024);
  s.send(1);
  for (int i = 0; i < 2100; i++) s.read(1);
  s.send(4096); s.read(1);
 }
 public static void main(String[] args) throws Exception {
  if (args.length > 0 && args[0].equals("bench")) {
   long bytes = Long.parseLong(args[1]); int runs = Integer.parseInt(args[2]);
   for (int r = 0; r < runs; r++) { Recording p = new Recording(); ReadWriteStatistics s = new ReadWriteStatistics(p);
    long t = System.nanoTime(); for (long i = 0; i < bytes; i++) s.read(1);
    System.out.println("run=" + r + " ms=" + (System.nanoTime() - t) / 1_000_000.0 + " setText=" + p.calls + " distinct=" + p.distinct); }
   return; }
  Recording p = new Recording(); script(new ReadWriteStatistics(p));
  System.out.println("distinct=" + p.distinct + " sha256=" + HexFormat.of().formatHex(p.digest.digest()) + " setText=" + p.calls + " bundle=" + com.intellij.CvsBundle.calls);
 } }''',
}

SCAN_HARNESS = r'''import java.io.*; import java.lang.reflect.*; import java.nio.file.*; import java.security.MessageDigest; import java.util.*;
import org.netbeans.lib.cvsclient.*; import org.netbeans.lib.cvsclient.admin.*; import org.netbeans.lib.cvsclient.command.update.*;
import org.netbeans.lib.cvsclient.connection.*; import org.netbeans.lib.cvsclient.event.*; import org.netbeans.lib.cvsclient.file.*;
import org.netbeans.lib.cvsclient.progress.*; import org.netbeans.lib.cvsclient.progress.sending.*; import org.netbeans.lib.cvsclient.request.*;
import org.netbeans.lib.cvsclient.util.*;
public class ScanHarness {
 static long rootScans, dirReads, isModified; static String localFilesType = "-";
 static Object call(Object target, Method m, Object[] a) throws Throwable { try { return m.invoke(target, a); } catch (InvocationTargetException e) { throw e.getCause(); } }
 @SuppressWarnings("unchecked") static <T> T proxy(Class<T> type, InvocationHandler h) { return (T) Proxy.newProxyInstance(ScanHarness.class.getClassLoader(), new Class[]{type}, h); }
 static <T> T inert(Class<T> type) { return proxy(type, (p, m, a) -> { Class<?> r = m.getReturnType(); if (r == boolean.class) return false; if (r == int.class) return 0; if (r == long.class) return 0L; if (r == double.class) return 0.0; return null; }); }
 // 固定且故意不按字母序的列举顺序，消除各平台 listFiles 的差异
 static final Comparator<String> ORDER = Comparator.comparing((String s) -> new StringBuilder(s).reverse().toString());
 static IClientEnvironment env(File root) {
  AdminReader admin = new AdminReader("UTF-8");
  IAdminReader countingAdmin = proxy(IAdminReader.class, (p, m, a) -> {
   if (m.getName().equals("getEntries")) { dirReads++; if (((DirectoryObject) a[0]).isRoot()) rootScans++; }
   if (m.getName().equals("isModified")) isModified++;
   return call(admin, m, a); });
  LocalFileReader files = new LocalFileReader(new ISendTextFilePreprocessor() { public File getPreprocessedTextFile(File f, IWriterFactory w) { return f; } public void cleanup(File f) {} });
  ILocalFileReader orderedFiles = proxy(ILocalFileReader.class, (p, m, a) -> {
   if (m.getName().equals("isWritable")) return !((FileObject) a[0]).getName().startsWith("ro-");
   if (!m.getName().equals("listFilesAndDirectories")) return call(files, m, a);
   @SuppressWarnings("unchecked") Collection<String> names = (Collection<String>) a[1], dirs = (Collection<String>) a[2];
   if (names != null) localFilesType = names.getClass().getSimpleName();
   List<String> n = new ArrayList<>(), d = new ArrayList<>();
   files.listFilesAndDirectories((DirectoryObject) a[0], names == null ? null : n, dirs == null ? null : d, (ICvsFileSystem) a[3]);
   n.sort(ORDER); d.sort(ORDER); if (names != null) names.addAll(n); if (dirs != null) dirs.addAll(d); return null; });
  IConnection connection = proxy(IConnection.class, (p, m, a) -> m.getName().equals("getRepository") ? "/repo" : null);
  DefaultIgnoreFileFilter ignore = new DefaultIgnoreFileFilter(); ignore.addPattern("*.o");
  return new ClientEnvironment(connection, root, root, new CvsRoot("", "/repo", ":local:/repo"), orderedFiles,
   inert(ILocalFileWriter.class), countingAdmin, inert(IAdminWriter.class), ignore, inert(IFileReadOnlyHandler.class), "UTF-8");
 }
 static final class Processor implements IRequestProcessor {
  final IClientEnvironment env; final MessageDigest digest; long rounds, bytes; boolean inBatch;
  Processor(IClientEnvironment env) throws Exception { this.env = env; digest = MessageDigest.getInstance("SHA-256"); }
  void put(byte[] b) { digest.update(b); bytes += b.length; }
  void put(String s) { put(s.getBytes(java.nio.charset.StandardCharsets.UTF_8)); }
  @Override public boolean processRequests(Requests requests, IRequestsProgressHandler handler) {
   rounds++; put("#round " + rounds + "\n");
   try {
    for (IRequest r : requests.getRequests()) {
     put(r.getRequestString());
     FileDetails d = r.getFileForTransmission();
     if (d == null) continue;
     File f = env.getCvsFileSystem().getLocalFileSystem().getFile(d.getFileObject());
     byte[] body = Files.readAllBytes(f.toPath()); put((d.isBinary() ? "B" : "T") + body.length + "\n"); put(body);
     if (inBatch) acceptUpload(f);
    }
    put(requests.getResponseExpectingRequest().getRequestString());
   } catch (IOException e) { throw new UncheckedIOException(e); }
   return true;
  }
  // 模拟服务器在分批轮里回写 Entries：时间戳对齐磁盘，最终整体轮重扫后该文件应变成 Unchanged
  void acceptUpload(File f) throws IOException {
   EntriesHandler h = new EntriesHandler(f.getParentFile()); h.read("UTF-8");
   Entry e = h.getEntries().getEntry(f.getName()); e.parseConflictString(Entry.formatLastModifiedDate(new Date(f.lastModified())));
   h.write("\n", "UTF-8");
  }
 }
 static String run(File root, long limit, String target) throws Exception {
  rootScans = dirReads = isModified = 0; localFilesType = "-";
  IClientEnvironment env = env(root); Processor processor = new Processor(env);
  UpdateCommand command = new UpdateCommand(); command.setBuildDirectories(true); command.setUploadBatchLimit(limit);
  if (target != null) { command.addFileObject(DirectoryObject.createInstance(target)); command.setRecursive(false); }
  command.setUploadBatchProgress(new UpdateCommand.UploadBatchProgress() {
   public void started(int index, int count, long bytes) { processor.inBatch = true; }
   public void finished() { processor.inBatch = false; } });
  long t = System.nanoTime();
  if (!command.execute(processor, inert(IEventSender.class), inert(ICvsListenerRegistry.class), env, inert(IProgressViewer.class))) throw new AssertionError("update failed");
  double ms = (System.nanoTime() - t) / 1_000_000.0;
  return "rounds=" + processor.rounds + " bytes=" + processor.bytes + " sha256=" + HexFormat.of().formatHex(processor.digest.digest())
   + " rootScans=" + rootScans + " dirReads=" + dirReads + " isModified=" + isModified + " localFiles=" + localFilesType + " ms=" + ms;
 }
 public static void main(String[] args) throws Exception {
  File root = new File(args[0]); long limit = Long.parseLong(args[1]); int runs = Integer.parseInt(args[2]); String target = args.length > 3 ? args[3] : null;
  for (int r = 0; r < runs; r++) System.out.println(run(root, limit, target));
 } }'''

PRUNE_STUBS = {
    "com/intellij/CvsBundle.java": "package com.intellij; public class CvsBundle { public static String message(String key, Object... params) { return key; } }",
    "com/intellij/cvsSupport2/config/CvsApplicationLevelConfiguration.java":
        "package com.intellij.cvsSupport2.config; public class CvsApplicationLevelConfiguration { public static String getCharset() { return \"UTF-8\"; } }",
    # 照 CvsUtil.removeEntryForOrThrow：读父目录 Entries、删条目、写回；换行固定为 \n，读取次数单独记
    "com/intellij/cvsSupport2/CvsUtil.java": r'''package com.intellij.cvsSupport2;
import java.io.*; import org.netbeans.lib.cvsclient.admin.*;
public class CvsUtil { public static final String CVS = "CVS"; public static long removeReads, removes;
 public static void removeEntryFor(File file) { long before = EntriesHandler.READS; removes++;
  try { EntriesHandler h = new EntriesHandler(file.getParentFile()); h.read("UTF-8"); h.getEntries().removeEntry(file.getName()); h.write("\n", "UTF-8"); }
  catch (IOException e) { throw new UncheckedIOException(e); }
  finally { removeReads += EntriesHandler.READS - before; } } }''',
    "PruneHarness.java": r'''import java.io.File; import com.intellij.cvsSupport2.CvsUtil; import com.intellij.cvsSupport2.cvshandlers.IOFilesBasedDirectoryPruner;
import org.netbeans.lib.cvsclient.admin.EntriesHandler;
public class PruneHarness { public static void main(String[] args) {
 IOFilesBasedDirectoryPruner pruner = new IOFilesBasedDirectoryPruner(null);
 for (String root : args) pruner.addFile(new File(root));
 long t = System.nanoTime(); pruner.execute(); double ms = (System.nanoTime() - t) / 1_000_000.0;
 System.out.println("prunerReads=" + (EntriesHandler.READS - CvsUtil.removeReads) + " removeReads=" + CvsUtil.removeReads + " removes=" + CvsUtil.removes + " ms=" + ms);
} }''',
}

# ---------------------------------------------------------------- 编译与运行


def java_tool(name):
    return str(JAVA_BIN / name)


def classpath(*extra):
    return os.pathsep.join([*map(str, extra), str(IDE_LIB / "*")])


def write_sources(base, sources):
    paths = []
    for name, content in sources.items():
        target = base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        paths.append(str(target))
    return paths


def compile_q1(out):
    sources = write_sources(out / "src", Q1_STUBS)
    sources.append(str(ROOT / "cvs-core/src/com/intellij/cvsSupport2/javacvsImpl/io/ReadWriteStatistics.java"))
    subprocess.run([java_tool("javac"), "--release", "17", "-encoding", "UTF-8", "-d", str(out), *sources], check=True)


def compile_scan(out):
    sources = write_sources(out / "src", {"ScanHarness.java": SCAN_HARNESS})
    subprocess.run([java_tool("javac"), "--release", "17", "-encoding", "UTF-8", "-nowarn", "-cp", classpath(),
                    "-sourcepath", os.pathsep.join([str(ROOT / "javacvs-src"), str(ROOT / "smartcvs-src")]),
                    "-implicit:class", "-d", str(out), *sources], check=True, stderr=subprocess.DEVNULL)


def instrumented_entries_handler():
    """真实 EntriesHandler 源码只加一个读取计数，其余逐字不动。"""
    source = (ROOT / "smartcvs-src/org/netbeans/lib/cvsclient/admin/EntriesHandler.java").read_text(encoding="utf-8")
    anchor = "public boolean read(String charsetName) throws IOException {"
    if source.count(anchor) != 1:
        raise RuntimeError("EntriesHandler.read 的签名变了，计数插桩失效")
    return source.replace(anchor, "public static long READS;\n\t" + anchor + " READS++;")


def compile_prune(out):
    stubs = dict(PRUNE_STUBS)
    stubs["org/netbeans/lib/cvsclient/admin/EntriesHandler.java"] = instrumented_entries_handler()
    sources = write_sources(out / "src", stubs)
    sources.append(str(ROOT / "cvs-plugin/src/com/intellij/cvsSupport2/cvshandlers/IOFilesBasedDirectoryPruner.java"))
    subprocess.run([java_tool("javac"), "--release", "17", "-encoding", "UTF-8", "-nowarn", "-cp", classpath(),
                    "-sourcepath", os.pathsep.join([str(ROOT / "javacvs-src"), str(ROOT / "smartcvs-src")]),
                    "-implicit:class", "-d", str(out), *sources], check=True, stderr=subprocess.DEVNULL)


def run_java(out, main, *args, timeout=600):
    result = subprocess.run([java_tool("java"), "-Djava.io.tmpdir=" + str(out), "-cp", classpath(out), main, *map(str, args)],
                            capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{main} 失败：\n{result.stdout}{result.stderr}")
    return [dict(item.split("=", 1) for item in line.split()) for line in result.stdout.splitlines() if "=" in line]


# ---------------------------------------------------------------- 工作副本夹具


def entry(name, revision="1.1", stamp=BASE_STAMP, options=""):
    return f"/{name}/{revision}/{stamp}/{options}/"


def cvs_dir(directory, repository, lines):
    admin = directory / "CVS"
    admin.mkdir(parents=True, exist_ok=True)
    (admin / "Root").write_bytes(b":local:/repo\n")
    (admin / "Repository").write_bytes((repository + "\n").encode())
    (admin / "Entries").write_bytes("".join(line + "\n" for line in lines).encode())


def put(path, content, epoch):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    os.utime(path, (epoch, epoch))


def flat_directory(directory, repository, count, tracked_every=3):
    """平铺目录：按序号轮流放未入库、未改、已改与本地删除。"""
    lines = []
    for i in range(count):
        name = f"f{i:05d}.txt"
        kind = i % tracked_every if tracked_every > 1 else 1
        if kind == 0:
            put(directory / name, f"untracked {i}\n".encode(), BASE_EPOCH)
            continue
        lines.append(entry(name))
        if i % 11 == 5:
            continue  # 本地删除：Entries 有、磁盘无
        modified = i % 7 == 2
        put(directory / name, f"flat {i} {'local' if modified else 'base'}\n".encode(), MODIFIED_EPOCH if modified else BASE_EPOCH)
    cvs_dir(directory, repository, lines + ["D"])


def build_scan_tree(root, flat_count=300):
    """Q2/Q3 工作副本：覆盖未改、已改、只读已改、本地删除、标记删除、冲突、空时间戳、新增、二进制、未入库、忽略、子目录、平铺目录。"""
    put(root / "unchanged.txt", b"base\n", BASE_EPOCH)
    put(root / "modified.txt", b"local edit, longer than base\n", MODIFIED_EPOCH)
    put(root / "ro-modified.txt", b"read-only local edit\n", MODIFIED_EPOCH)
    put(root / "conflict.txt", b"<<<<<<< conflict.txt\nmine\n=======\ntheirs\n>>>>>>> 1.2\n", BASE_EPOCH)
    put(root / "notime.txt", b"timestamp field is empty\n", BASE_EPOCH)
    put(root / "added.txt", b"locally added\n", BASE_EPOCH)
    put(root / "binary.bin", bytes(range(256)) * 2, MODIFIED_EPOCH)
    put(root / "untracked.txt", b"not under cvs\n", BASE_EPOCH)
    put(root / "build.o", b"ignored by pattern\n", BASE_EPOCH)
    put(root / "plain-dir/loose.txt", b"directory unknown to Entries\n", BASE_EPOCH)
    cvs_dir(root, "module", [
        entry("unchanged.txt"), entry("modified.txt"), entry("ro-modified.txt"), entry("deleted.txt"),
        entry("removed.txt", "-1.1", "dummy timestamp"), entry("conflict.txt", "1.2", "Result of merge+" + BASE_STAMP),
        entry("notime.txt", stamp=""), entry("added.txt", "0", "dummy timestamp"), entry("binary.bin", options="-kb"),
        "D/sub////", "D/flat////"])
    put(root / "sub/x.txt", b"sub modified\n", MODIFIED_EPOCH)
    put(root / "sub/y.txt", b"sub base\n", BASE_EPOCH)
    put(root / "sub/new.txt", b"sub untracked\n", BASE_EPOCH)
    cvs_dir(root / "sub", "module/sub", [entry("x.txt"), entry("y.txt"), "D/deep////"])
    put(root / "sub/deep/z.txt", b"deep modified\n", MODIFIED_EPOCH)
    cvs_dir(root / "sub/deep", "module/sub/deep", [entry("z.txt")])
    flat_directory(root / "flat", "module/flat", flat_count)


def build_prune_tree(root):
    """Q4：空 CVS 目录、只剩 CVS 的嵌套空目录、有文件的目录、有条目无文件的目录、Entries.Log 补的条目、非 CVS 目录。"""
    put(root / "top.txt", b"top\n", BASE_EPOCH)
    cvs_dir(root, "module", [entry("top.txt"), "D/empty////", "D/nested////", "D/withfile////", "D/ghost////",
                             "D/logged////", "D/mixed////"])
    cvs_dir(root / "empty", "module/empty", [])
    cvs_dir(root / "nested", "module/nested", ["D/inner////"])
    cvs_dir(root / "nested/inner", "module/nested/inner", ["D/deeper////"])
    cvs_dir(root / "nested/inner/deeper", "module/nested/inner/deeper", [])
    cvs_dir(root / "withfile", "module/withfile", [entry("a.txt")])
    put(root / "withfile/a.txt", b"kept\n", BASE_EPOCH)
    cvs_dir(root / "ghost", "module/ghost", [entry("gone.txt")])
    cvs_dir(root / "logged", "module/logged", [])
    (root / "logged/CVS/Entries.Log").write_bytes(("A " + entry("late.txt") + "\n").encode())
    cvs_dir(root / "mixed", "module/mixed", ["D/e1////", "D/e2////"])
    cvs_dir(root / "mixed/e1", "module/mixed/e1", [])
    cvs_dir(root / "mixed/e2", "module/mixed/e2", [])
    (root / "mixed/e2/notcvs").mkdir()
    (root / "mixed/loose").mkdir()
    put(root / "plain/readme.txt", b"not a cvs directory\n", BASE_EPOCH)


def build_prune_bench_tree(root, groups):
    """计时用：每组 1 个有文件目录 + 1 个空目录 + 1 条三层只剩 CVS 的空链。"""
    lines = []
    for g in range(groups):
        name = f"g{g:04d}"
        lines.append(f"D/{name}////")
        group = root / name
        cvs_dir(group, f"module/{name}", [entry("keep.txt"), "D/empty////", "D/chain////"])
        put(group / "keep.txt", b"keep\n", BASE_EPOCH)
        cvs_dir(group / "empty", f"module/{name}/empty", [])
        cvs_dir(group / "chain", f"module/{name}/chain", ["D/a////"])
        cvs_dir(group / "chain/a", f"module/{name}/chain/a", [])
    cvs_dir(root, "module", lines)


def tree_digest(root):
    rows = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix()
        rows.append(rel + "/" if path.is_dir() else rel + " " + hashlib.sha256(path.read_bytes()).hexdigest())
    return hashlib.sha256("\n".join(rows).encode()).hexdigest(), len(rows)


# ---------------------------------------------------------------- 期望值（取自 0889fec 现行代码）

EXPECTED_EQUIVALENCE = {
    "Q1 文案序列": "6016:f9d6ccf30eee2ed927258dcea2d029359f347a5a4582d8fe28b724e798e854c6",
    "Q2 未分批请求字节流": "1:13605:cf39ac3b073ea8da45c602d2ef37be2a1100fa981d17c2cf47f6d4ab68b824c8",
    "Q2 已分批请求字节流": "12:16844:3bd25655589dce25674ac941a4b01aa6d69926176b2c2f9f74c4296668c90ebd",
    "Q3 单遍扫描请求字节流": "1:13605:cf39ac3b073ea8da45c602d2ef37be2a1100fa981d17c2cf47f6d4ab68b824c8",
    "Q4 修剪后目录树": "36:e89752cb687edad167c3b22688187e2d43ddfa4791e92a8ebb4851bcd0c8f692",
}
EXPECTED_COUNTS = {
    "Q1 setText 次数": "6016",
    "Q2 未分批 全树扫描/isModified": "1/378",
    "Q2 已分批 全树扫描/isModified": "2/412",
    "Q3 LocalFiles 名单集合": "LinkedHashSet",
    "Q4 Entries 读取（修剪判断/删条目）": "11/5",
}


def main():
    results = []

    def case(name, actual, expected):
        ok = actual == expected
        results.append((name, ok))
        print(f"{'PASS' if ok else 'FAIL'} {name}: {actual}" + ("" if ok else f" (期望 {expected})"))

    with tempfile.TemporaryDirectory(prefix="cvs-sync-quick-wins-") as temporary:
        base = Path(temporary)
        q1, scan, prune = base / "q1", base / "scan", base / "prune"
        compile_q1(q1)
        compile_scan(scan)
        compile_prune(prune)

        (r,) = run_java(q1, "StatisticsHarness")
        case("Q1 文案序列", f"{r['distinct']}:{r['sha256']}", EXPECTED_EQUIVALENCE["Q1 文案序列"])
        case("Q1 setText 次数", r["setText"], EXPECTED_COUNTS["Q1 setText 次数"])

        runs = {}
        for label, limit in (("未分批", KB_LIMIT_NO_BATCH), ("已分批", KB_LIMIT_BATCH), ("单遍", 0)):
            work = base / ("work-" + str(limit))
            build_scan_tree(work)
            (runs[label],) = run_java(scan, "ScanHarness", work, limit, 1)
        for label in ("未分批", "已分批"):
            r = runs[label]
            case(f"Q2 {label}请求字节流", f"{r['rounds']}:{r['bytes']}:{r['sha256']}", EXPECTED_EQUIVALENCE[f"Q2 {label}请求字节流"])
            case(f"Q2 {label} 全树扫描/isModified", f"{r['rootScans']}/{r['isModified']}", EXPECTED_COUNTS[f"Q2 {label} 全树扫描/isModified"])
        r = runs["单遍"]
        case("Q3 单遍扫描请求字节流", f"{r['rounds']}:{r['bytes']}:{r['sha256']}", EXPECTED_EQUIVALENCE["Q3 单遍扫描请求字节流"])
        case("Q3 LocalFiles 名单集合", r["localFiles"], EXPECTED_COUNTS["Q3 LocalFiles 名单集合"])
        if runs["未分批"]["sha256"] != r["sha256"]:
            case("Q2 未分批与单遍路径请求一致", runs["未分批"]["sha256"], r["sha256"])

        tree = base / "prune-tree"
        build_prune_tree(tree)
        (r,) = run_java(prune, "PruneHarness", tree)
        digest, rows = tree_digest(tree)
        case("Q4 修剪后目录树", f"{rows}:{digest}", EXPECTED_EQUIVALENCE["Q4 修剪后目录树"])
        case("Q4 Entries 读取（修剪判断/删条目）", f"{r['prunerReads']}/{r['removeReads']}", EXPECTED_COUNTS["Q4 Entries 读取（修剪判断/删条目）"])

    failed = [name for name, ok in results if not ok]
    print(("FAIL " + ", ".join(failed)) if failed else f"sync quick wins: PASS ({len(results)} cases)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
