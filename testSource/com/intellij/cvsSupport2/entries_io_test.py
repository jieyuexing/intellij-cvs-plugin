"""离线验证 Entries 损坏输入解析与 EntriesHandler 同目录并发读写。

迁移自 EntriesReaderTest.java、EntriesReadWriteTest.java，
并纳入 InvalidEntryLineTest.java 的反斜杠样本（旧测试断言读出 fileName=null 的条目，
与现行 Entry.parseLine 抛出 InvalidEntryFormatException 的实现冲突，以现行实现为准）。
缺第 2–4 个斜杠的截断行（如 /a/b、D/a/b、/a/b/c、/a/b/c/d）也必须报格式错误。
"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
SOURCES = [
    ROOT / "javacvs-src/org/netbeans/lib/cvsclient/admin/Entries.java",
    ROOT / "javacvs-src/org/netbeans/lib/cvsclient/admin/Entry.java",
    ROOT / "javacvs-src/org/netbeans/lib/cvsclient/admin/InvalidEntryFormatException.java",
    ROOT / "smartcvs-src/org/netbeans/lib/cvsclient/admin/EntriesHandler.java",
    ROOT / "smartcvs-src/org/netbeans/lib/cvsclient/admin/EntriesDotLog.java",
]

HARNESS = r'''
import org.netbeans.lib.cvsclient.admin.Entries;
import org.netbeans.lib.cvsclient.admin.EntriesHandler;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.admin.InvalidEntryFormatException;

import java.io.File;
import java.io.IOException;
import java.io.StringReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

public class EntriesIoFixture {
  private static void check(boolean condition, String message) {
    if (!condition) throw new AssertionError(message);
  }

  private static void checkSkipped(String label, String content, Path tempDir) throws IOException {
    Entries fromReader = new Entries();
    fromReader.read(new StringReader(content));
    check(fromReader.size() == 0, label + " StringReader expected empty, got " + fromReader.size());

    File file = tempDir.resolve("skip-" + Math.abs(label.hashCode()) + ".entries").toFile();
    Files.writeString(file.toPath(), content, StandardCharsets.UTF_8);
    Entries fromFile = new Entries();
    fromFile.read(file, "UTF-8");
    check(fromFile.size() == 0, label + " File expected empty, got " + fromFile.size());
  }

  private static void checkInvalid(String label, String content, Path tempDir) throws IOException {
    try {
      new Entries().read(new StringReader(content));
      throw new AssertionError(label + " StringReader expected InvalidEntryFormatException");
    } catch (InvalidEntryFormatException expected) {
      check(expected.getEntriesFile() == null, label + " StringReader should have null entriesFile");
    } catch (Throwable other) {
      throw new AssertionError(label + " StringReader threw unexpected " + other.getClass().getName()
                               + ": " + other.getMessage(), other);
    }

    File file = tempDir.resolve("bad-" + Math.abs(label.hashCode()) + ".entries").toFile();
    Files.writeString(file.toPath(), content, StandardCharsets.UTF_8);
    try {
      new Entries().read(file, "UTF-8");
      throw new AssertionError(label + " File expected InvalidEntryFormatException");
    } catch (InvalidEntryFormatException expected) {
      check(file.equals(expected.getEntriesFile()),
            label + " expected entriesFile=" + file + ", got=" + expected.getEntriesFile());
    } catch (Throwable other) {
      throw new AssertionError(label + " File threw unexpected " + other.getClass().getName()
                               + ": " + other.getMessage(), other);
    }
  }

  private static void runReaderCases(Path tempDir) throws IOException {
    // 空白与单独的 D 行按现行实现跳过，不抛异常。
    checkSkipped("empty", "", tempDir);
    checkSkipped("blank-lines", "\n\n\n", tempDir);
    checkSkipped("whitespace-lines", "   \n   \n", tempDir);
    checkSkipped("bare-D", "D", tempDir);
    checkSkipped("bare-D-lf", "D\n", tempDir);
    checkSkipped("trailing-space-D-lf", "D  \n", tempDir);

    // 损坏输入（含 InvalidEntryLineTest 的反斜杠样本）必须只抛 InvalidEntryFormatException。
    checkInvalid("leading-space-D-crlf", "  D  \r\n", tempDir);
    checkInvalid("garbage", "asdf\ndfgh\nhjkl", tempDir);
    checkInvalid("slash-D", "/D", tempDir);
    checkInvalid("single-slash", "/", tempDir);
    checkInvalid("backslash", "\\", tempDir);
    checkInvalid("dir-only-name", "D/onlyname", tempDir);
    // 截断行缺第 2–4 个斜杠：旧实现越界或静默吞掉，把剩余字段错读成 Tag。
    checkInvalid("truncated-2", "/a/b", tempDir);
    checkInvalid("truncated-dir-2", "D/a/b", tempDir);
    checkInvalid("truncated-3", "/a/b/c", tempDir);
    checkInvalid("truncated-4", "/a/b/c/d", tempDir);
  }

  private static List<String> serializedEntries(Entries entries) {
    List<String> lines = new ArrayList<>();
    for (Entry entry : entries.getEntries()) {
      lines.add(entry.toString());
    }
    return lines;
  }

  private static void runConcurrentCases(Path tempDir) throws Exception {
    Path dir = Files.createDirectory(tempDir.resolve("concurrent-dir"));
    Path cvsDir = Files.createDirectory(dir.resolve("CVS"));
    Path entriesPath = cvsDir.resolve("Entries");

    // 顺序按 EntriesComparator：目录优先，随后按 Unicode 码点字典序（U+0444 'ф' < U+4E2D '中'）。
    List<String> expectedLines = List.of(
      "D/alpha////",
      "D/目录////",
      "/added.txt/0/dummy timestamp//",
      "/conflict.txt/1.5/+Fri Jan 05 00:00:00 2024//",
      "/plain.txt/1.2/Mon Jan 01 00:00:00 2024//",
      "/removed.txt/-1.4/Thu Jan 04 00:00:00 2024//",
      "/файл.bin/1.3/Wed Jan 03 00:00:00 2024/-kb/",
      "/中文文件.txt/1.11/Tue Jan 02 00:00:00 2024//Trel-1"
    );
    String expectedContent = String.join("\n", expectedLines) + "\n";
    Files.writeString(entriesPath, expectedContent, StandardCharsets.UTF_8);

    final int threadCount = 20;
    final int rounds = 5;
    CyclicBarrier barrier = new CyclicBarrier(threadCount);
    ExecutorService pool = Executors.newFixedThreadPool(threadCount);
    List<Future<Void>> futures = new ArrayList<>(threadCount);
    try {
      for (int i = 0; i < threadCount; i++) {
        futures.add(pool.submit(() -> {
          barrier.await(30, TimeUnit.SECONDS);
          for (int r = 0; r < rounds; r++) {
            EntriesHandler handler = new EntriesHandler(new File(dir.toAbsolutePath().toString()));
            handler.read("UTF-8");
            check(handler.getEntries().size() == expectedLines.size(),
                  "concurrent read lost entries: got " + handler.getEntries().size()
                  + ", expected " + expectedLines.size());
            handler.write("\n", "UTF-8");
          }
          return null;
        }));
      }

      List<Throwable> errors = new ArrayList<>();
      for (Future<Void> future : futures) {
        try {
          future.get(30, TimeUnit.SECONDS);
        } catch (Throwable ex) {
          errors.add(ex);
        }
      }
      if (!errors.isEmpty()) {
        AssertionError agg = new AssertionError("Concurrent read/write had " + errors.size() + " failed thread(s)");
        for (Throwable err : errors) {
          agg.addSuppressed(err);
        }
        throw agg;
      }
    } finally {
      pool.shutdownNow();
      check(pool.awaitTermination(10, TimeUnit.SECONDS), "thread pool did not terminate");
    }

    Path tempSibling = cvsDir.resolve("Entries~");
    check(!Files.exists(tempSibling), "leftover temp file exists: " + tempSibling);

    String actualRaw = Files.readString(entriesPath, StandardCharsets.UTF_8);
    check(actualRaw.equals(expectedContent),
          "final Entries content mismatch:\n--- expected ---\n" + expectedContent
          + "--- actual ---\n" + actualRaw);

    Entries reparsed = new Entries();
    reparsed.read(entriesPath.toFile(), "UTF-8");
    check(reparsed.size() == expectedLines.size(),
          "reparsed size=" + reparsed.size() + ", expected=" + expectedLines.size());
    for (String line : expectedLines) {
      Entry expected = Entry.createEntryForLine(line);
      Entry actual = reparsed.getEntry(expected.getFileName());
      check(actual != null, "missing entry after concurrent write: " + expected.getFileName());
      check(line.equals(actual.toString()),
            "entry mismatch for " + expected.getFileName() + ": expected=" + line + ", actual=" + actual);
    }

    // 确认 CRLF 行尾写回也可正常往返解析。
    EntriesHandler crlfHandler = new EntriesHandler(dir.toFile());
    crlfHandler.read("UTF-8");
    crlfHandler.write("\r\n", "UTF-8");
    String crlfRaw = Files.readString(entriesPath, StandardCharsets.UTF_8);
    check(crlfRaw.equals(String.join("\r\n", expectedLines) + "\r\n"), "CRLF write mismatch");
    Entries crlfReparsed = new Entries();
    crlfReparsed.read(entriesPath.toFile(), "UTF-8");
    check(crlfReparsed.size() == expectedLines.size(), "CRLF reparsed size mismatch");
    check(!serializedEntries(crlfReparsed).isEmpty(), "CRLF reparsed entries empty");
    check(!Files.exists(tempSibling), "leftover temp file after CRLF write");
  }

  public static void main(String[] args) throws Exception {
    Path tempDir = Files.createTempDirectory(Path.of(args[1]), "entries-case-");
    switch (args[0]) {
      case "reader" -> runReaderCases(tempDir);
      case "concurrent" -> runConcurrentCases(tempDir);
      default -> throw new AssertionError(args[0]);
    }
  }
}
'''


class EntriesIoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-entries-io-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        harness = cls.scratch / "EntriesIoFixture.java"
        harness.write_text(HARNESS, encoding="utf-8")
        platform = os.pathsep.join(str(path) for path in (
            PROJECT / "build/classes/java/main",
            IDE_LIB / "*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        subprocess.run(
            [JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform,
             "-d", cls.scratch, harness, *SOURCES],
            check=True,
        )

    def run_case(self, name):
        subprocess.run(
            [JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath,
             "EntriesIoFixture", name, self.scratch],
            check=True, timeout=60,
        )

    def test_malformed_and_blank_entries(self):
        self.run_case("reader")

    def test_concurrent_read_write(self):
        self.run_case("concurrent")


if __name__ == "__main__":
    unittest.main(verbosity=2)
