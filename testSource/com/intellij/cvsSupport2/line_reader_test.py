"""离线验证插件 LineReader 行分割、UTF-8 多字节、小缓冲边界与长度上限（迁移自 LineReaderTest.java）。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
SOURCE = ROOT / "cvs-plugin/src/com/intellij/cvsSupport2/javacvsImpl/io/LineReader.java"

HARNESS = r'''
import com.intellij.cvsSupport2.javacvsImpl.io.LineReader;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

public class LineReaderFixture {
  private static void verify(String label, byte[] content, String[] expected, int bufferSize) throws IOException {
    LineReader reader = new LineReader(new ByteArrayInputStream(content), Integer.MAX_VALUE, bufferSize);
    List<byte[]> lines = new ArrayList<>();
    for (byte[] line = reader.readLine(); line != null; line = reader.readLine()) {
      lines.add(line);
    }
    if (expected.length != lines.size()) {
      throw new AssertionError(label + " (buf=" + bufferSize + ") line count mismatch: expected="
                               + expected.length + " " + Arrays.toString(expected)
                               + ", actual=" + lines.size() + " " + decodeAll(lines));
    }
    for (int i = 0; i < expected.length; i++) {
      byte[] expBytes = expected[i].getBytes(StandardCharsets.UTF_8);
      if (!Arrays.equals(expBytes, lines.get(i))) {
        throw new AssertionError(label + " (buf=" + bufferSize + ") line " + i + " mismatch: expected=<"
                                 + expected[i] + ">, actual=<"
                                 + new String(lines.get(i), StandardCharsets.UTF_8) + ">");
      }
    }
  }

  private static List<String> decodeAll(List<byte[]> lines) {
    List<String> out = new ArrayList<>(lines.size());
    for (byte[] line : lines) {
      out.add(new String(line, StandardCharsets.UTF_8));
    }
    return out;
  }

  private static void verifyText(String label, String content, String[] expected, int bufferSize) throws IOException {
    verify(label, content.getBytes(StandardCharsets.UTF_8), expected, bufferSize);
  }

  private static void verifyLengthBoundary(String content, String[] expected, int bufferSize) throws IOException {
    byte[] payload = content.getBytes(StandardCharsets.UTF_8);
    byte[] trailing = "NEXT_RESPONSE\n".getBytes(StandardCharsets.UTF_8);
    byte[] combined = new byte[payload.length + trailing.length];
    System.arraycopy(payload, 0, combined, 0, payload.length);
    System.arraycopy(trailing, 0, combined, payload.length, trailing.length);

    ByteArrayInputStream in = new ByteArrayInputStream(combined);
    LineReader reader = new LineReader(in, payload.length, bufferSize);
    List<byte[]> lines = new ArrayList<>();
    for (byte[] line = reader.readLine(); line != null; line = reader.readLine()) {
      lines.add(line);
    }
    if (expected.length != lines.size()) {
      throw new AssertionError("length boundary (buf=" + bufferSize + ") count mismatch: expected="
                               + expected.length + ", actual=" + lines.size() + " " + decodeAll(lines));
    }
    for (int i = 0; i < expected.length; i++) {
      byte[] expBytes = expected[i].getBytes(StandardCharsets.UTF_8);
      if (!Arrays.equals(expBytes, lines.get(i))) {
        throw new AssertionError("length boundary (buf=" + bufferSize + ") line " + i + " mismatch");
      }
    }
    byte[] rest = in.readAllBytes();
    if (!Arrays.equals(trailing, rest)) {
      throw new AssertionError("length boundary (buf=" + bufferSize + ") consumed trailing bytes: expected=<"
                               + new String(trailing, StandardCharsets.UTF_8) + ">, actual=<"
                               + new String(rest, StandardCharsets.UTF_8) + ">");
    }
  }

  public static void main(String[] args) throws IOException {
    switch (args[0]) {
      case "basic" -> {
        verifyText("lf-trailing", "1\n2\n", new String[]{"1", "2", ""}, 2);
        verifyText("lf-no-trailing", "1\n2", new String[]{"1", "2"}, 2);
        verifyText("repeated-cr-lf", "aa\r\r\nbb\r\r\n", new String[]{"aa", "", "bb", "", ""}, 3);
        verifyText("repeated-cr-mid", "a\r\rb", new String[]{"a", "", "b"}, 2);
        verifyText("empty", "", new String[]{""}, 2);
        verifyText("only-repeated-cr-lf", "\r\r\n", new String[]{"", "", ""}, 4);
        verifyText("mixed-eol", "aa\r\r\naa\r\r\nbb\rcc\r\rmm\nuu\r\nee\n\rqq",
                   new String[]{"aa", "", "aa", "", "bb", "cc", "", "mm", "uu", "ee", "qq"}, 2);
      }
      case "utf8" -> {
        // 原始 LineReaderTest.testEncodingUTF8 的西里尔字母向量
        String a = new String(new byte[]{(byte)208, (byte)176}, StandardCharsets.UTF_8);
        String b = new String(new byte[]{(byte)208, (byte)177}, StandardCharsets.UTF_8);
        if (a.equals(b)) throw new AssertionError("distinct UTF-8 characters expected");
        verify("utf8-cyrillic-100",
               new byte[]{(byte)208, (byte)176, (byte)10, (byte)208, (byte)177},
               new String[]{a, b}, 100);

        // 2/3/4 字节 UTF-8 跨 2-5 字节缓冲边界
        String multi = a + b + "中文\r\n" + "😀测试\r\r" + "end";
        String[] expected = new String[]{a + b + "中文", "😀测试", "", "end"};
        for (int buf : new int[]{2, 3, 4, 5}) {
          verifyText("utf8-multi", multi, expected, buf);
        }
      }
      case "buffer-break" -> {
        verifyText("break-5", "aaa\r\rbbb\ra\rc", new String[]{"aaa", "", "bbb", "a", "c"}, 5);
        verifyText("break-2", "a\r\rb\r\r", new String[]{"a", "", "b", "", ""}, 2);
        for (int buf : new int[]{2, 3, 4, 5}) {
          verifyText("break-sweep-mixed", "aa\r\r\naa\r\r\nbb\rcc\r\rmm\nuu\r\nee\n\rqq",
                     new String[]{"aa", "", "aa", "", "bb", "cc", "", "mm", "uu", "ee", "qq"}, buf);
          verifyText("break-sweep-trailing", "1\n2\n", new String[]{"1", "2", ""}, buf);
          // 连续 LF 产生空行，与连续 CR 对称；旧 LineReaderTest 漏了这一项
          verifyText("break-sweep-double-lf", "a\n\nb\n\n", new String[]{"a", "", "b", "", ""}, buf);
        }
      }
      case "bytes-expected" -> {
        for (int buf : new int[]{2, 3, 4, 5, 16}) {
          verifyLengthBoundary("a\r\n中文\n", new String[]{"a", "中文", ""}, buf);
          verifyLengthBoundary("", new String[]{""}, buf);
        }
        try {
          new LineReader(new ByteArrayInputStream(new byte[0]), 0, 1);
          throw new AssertionError("bufferSize=1 must throw IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
          // expected
        }
      }
      default -> throw new AssertionError(args[0]);
    }
  }
}
'''


class LineReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-line-reader-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        harness = cls.scratch / "LineReaderFixture.java"
        harness.write_text(HARNESS, encoding="utf-8")
        platform = os.pathsep.join(str(path) for path in (
            IDE_LIB / "*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
            IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*",
        ))
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        subprocess.run(
            [JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform,
             "-d", cls.scratch, harness, SOURCE],
            check=True,
        )

    def run_case(self, name):
        subprocess.run(
            [JAVA / "java", "-XX:-UsePerfData", "-cp", self.classpath,
             "LineReaderFixture", name],
            check=True, timeout=60,
        )

    def test_read_line(self):
        self.run_case("basic")

    def test_encoding_utf8(self):
        self.run_case("utf8")

    def test_line_break_on_buffer_break(self):
        self.run_case("buffer-break")

    def test_bytes_expected_boundary_and_min_buffer(self):
        self.run_case("bytes-expected")


if __name__ == "__main__":
    unittest.main(verbosity=2)
