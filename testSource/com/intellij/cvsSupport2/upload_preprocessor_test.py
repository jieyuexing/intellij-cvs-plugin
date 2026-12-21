"""对照平台 LineReader 验证上传字节及临时文件的实际写次数。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
PACKAGE = "com.intellij.cvsSupport2.javacvsImpl.io"
SOURCE = ROOT / "cvs-plugin/src" / Path(*PACKAGE.split(".")) / "SendTextFilePreprocessor.java"

HARNESS = r'''
package com.intellij.cvsSupport2.javacvsImpl.io;

import com.intellij.util.text.LineReader;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

class CountingFileOutputStream extends FileOutputStream {
  static int writes;
  CountingFileOutputStream(File file) throws IOException { super(file); }
  @Override public void write(int value) throws IOException { writes++; super.write(value); }
  @Override public void write(byte[] data) throws IOException { writes++; super.write(data); }
  @Override public void write(byte[] data, int from, int size) throws IOException {
    writes++;
    super.write(data, from, size);
  }
}

public class UploadPreprocessorFixture {
  private static final SendTextFilePreprocessor CONVERTER = new SendTextFilePreprocessor();

  private static byte[] legacy(byte[] bytes) throws IOException {
    var result = new ByteArrayOutputStream();
    var lines = new LineReader(new ByteArrayInputStream(bytes)).readLines().iterator();
    while (lines.hasNext()) {
      result.write(lines.next());
      if (lines.hasNext()) result.write('\n');
    }
    return result.toByteArray();
  }

  private static void checkBytes(Path source, byte[] bytes, byte[] expected) throws IOException {
    Files.write(source, bytes);
    File converted = CONVERTER.getPreprocessedTextFile(source.toFile(), stream -> {
      throw new AssertionError("不应使用 writerFactory");
    });
    try {
      byte[] actual = Files.readAllBytes(converted.toPath());
      int mismatch = Arrays.mismatch(actual, expected);
      if (mismatch != -1) throw new AssertionError("字节差异位置 " + mismatch + "，输入字节数 " + bytes.length);
    }
    finally {
      CONVERTER.cleanup(converted);
    }
  }

  public static void main(String[] args) throws IOException {
    Path source = Path.of(args[1]);
    if (args[0].equals("count")) {
      String line = "0123456789".repeat(7);
      checkBytes(source, (line + "\r\n").repeat(300000).getBytes(StandardCharsets.US_ASCII),
                         (line + "\n").repeat(300000).getBytes(StandardCharsets.US_ASCII));
      System.out.println(CountingFileOutputStream.writes);
      return;
    }
    if (args[0].equals("cleanup")) {
      try {
        CONVERTER.getPreprocessedTextFile(source.toFile(), null);
        throw new AssertionError("缺失文件未报错");
      }
      catch (FileNotFoundException expected) {
        try (var files = Files.list(Path.of(System.getProperty("java.io.tmpdir")))) {
          if (files.findAny().isPresent()) throw new AssertionError("读取失败后残留上传临时文件");
        }
      }
      return;
    }

    for (int length = 0, combinations = 1; length <= 5; length++, combinations *= 3) {
      for (int pattern = 0; pattern < combinations; pattern++) {
        byte[] bytes = new byte[length];
        byte[] alphabet = {'x', '\r', '\n'};
        for (int i = 0, code = pattern; i < length; i++, code /= 3) bytes[i] = alphabet[code % 3];
        checkBytes(source, bytes, legacy(bytes));
      }
    }
    for (String encoding : List.of("UTF-8", "UTF-16", "GB18030", "windows-1252")) {
      byte[] bytes = ("\uFEFF中文 café\r\n" + "字".repeat(70000) + "\r尾").getBytes(encoding);
      checkBytes(source, bytes, legacy(bytes));
    }
    for (int offset : List.of(65534, 65535, 65536, 65537)) {
      byte[] bytes = ("x".repeat(offset) + "\r\r\n\r\r\rx\n\r\r").getBytes(StandardCharsets.US_ASCII);
      checkBytes(source, bytes, legacy(bytes));
    }
    System.out.println("上传字节等价");
  }
}
'''


class UploadPreprocessorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-upload-preprocessor-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        source = SOURCE.read_text(encoding="utf-8")
        cls.assert_instrumentation(source)
        actual = cls.scratch / SOURCE.name
        actual.write_text(source.replace("new FileOutputStream(", "new CountingFileOutputStream("), encoding="utf-8")
        harness = cls.scratch / "UploadPreprocessorFixture.java"
        harness.write_text(HARNESS, encoding="utf-8")
        platform = str(IDE_LIB / "*")
        cls.classpath = os.pathsep.join((str(cls.scratch), platform))
        sources = os.pathsep.join(str(ROOT / path) for path in ("javacvs-src", "smartcvs-src"))
        subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-cp", platform,
                        "-sourcepath", sources, "-d", cls.scratch, actual, harness], check=True)

    @staticmethod
    def assert_instrumentation(source):
        if source.count("new FileOutputStream(") != 1:
            raise RuntimeError("上传写流插桩入口变化")

    def run_fixture(self, case):
        temporary = self.scratch / case
        temporary.mkdir()
        return subprocess.check_output([JAVA / "java", "-XX:-UsePerfData", f"-Djava.io.tmpdir={temporary}",
                                        "-cp", self.classpath, f"{PACKAGE}.UploadPreprocessorFixture",
                                        case, self.scratch / f"{case}.txt"], text=True, timeout=60).strip()

    def test_bytes(self):
        self.assertEqual(self.run_fixture("bytes"), "上传字节等价")

    def test_writes(self):
        writes = int(self.run_fixture("count"))
        print(f"上传底层写次数 {writes}")
        self.assertLessEqual(writes, 400)

    def test_cleanup(self):
        self.run_fixture("cleanup")


if __name__ == "__main__":
    unittest.main(verbosity=2)
