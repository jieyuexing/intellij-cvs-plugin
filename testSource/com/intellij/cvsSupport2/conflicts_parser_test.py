"""离线验证 CvsConflictsParser 三路冲突解析（迁移自 ProcessMergedWithConflictsFileTest.java）。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
SOURCE = ROOT / "cvs-plugin/src/com/intellij/cvsSupport2/actions/merge/CvsConflictsParser.java"

HARNESS = r'''
import com.intellij.cvsSupport2.actions.merge.CvsConflictsParser;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

public class ConflictsParserFixture {
  private static void assertBytes(String caseName, String side, String expected, String actual) {
    byte[] exp = expected.getBytes(StandardCharsets.UTF_8);
    byte[] act = actual.getBytes(StandardCharsets.UTF_8);
    if (!Arrays.equals(exp, act)) {
      throw new AssertionError(caseName + " [" + side + "] mismatch:\n--- expected ---\n<" + expected
                               + ">\n--- actual ---\n<" + actual + ">");
    }
  }

  private static void verify(String name, String original, String left, String center, String right)
    throws IOException {
    CvsConflictsParser parser = CvsConflictsParser.createOn(
      new ByteArrayInputStream(original.getBytes(StandardCharsets.UTF_8)));
    assertBytes(name, "left", left, parser.getLeftVersion());
    assertBytes(name, "center", center, parser.getCenterVersion());
    assertBytes(name, "right", right, parser.getRightVersion());
  }

  private static void verifyConflicts(String original, boolean expected) throws IOException {
    CvsConflictsParser parser = CvsConflictsParser.createOn(
      new ByteArrayInputStream(original.getBytes(StandardCharsets.UTF_8)));
    if (parser.hasConflicts() != expected) throw new AssertionError("hasConflicts 应为 " + expected + "：\n" + original);
  }

  public static void main(String[] args) throws IOException {
    switch (args[0]) {
      case "empty" -> verify("test0", "", "", "", "");
      case "single-no-trailing-nl" -> verify(
        "test1",
        "#include <stdlib.h>\n" +
        "#include <stdio.h>\n" +
        "\n" +
        "int main(int argc,\n" +
        "         char **argv)\n" +
        "{\n" +
        "    init_scanner();\n" +
        "    parse();\n" +
        "    if (argc != 1)\n" +
        "    {\n" +
        "        fprintf(stderr, \"tc: No args expected.\\n\");\n" +
        "        exit(1);\n" +
        "    }\n" +
        "    if (nerr == 0)\n" +
        "        gencode();\n" +
        "    else\n" +
        "        fprintf(stderr, \"No code generated.\\n\");\n" +
        "<<<<<<< driver.c\n" +
        "    exit(nerr == 0 ? EXIT_SUCCESS : EXIT_FAILURE);\n" +
        "=======\n" +
        "    exit(!!nerr);\n" +
        ">>>>>>> 1.6\n" +
        "}",
        "#include <stdlib.h>\n" +
        "#include <stdio.h>\n" +
        "\n" +
        "int main(int argc,\n" +
        "         char **argv)\n" +
        "{\n" +
        "    init_scanner();\n" +
        "    parse();\n" +
        "    if (argc != 1)\n" +
        "    {\n" +
        "        fprintf(stderr, \"tc: No args expected.\\n\");\n" +
        "        exit(1);\n" +
        "    }\n" +
        "    if (nerr == 0)\n" +
        "        gencode();\n" +
        "    else\n" +
        "        fprintf(stderr, \"No code generated.\\n\");\n" +
        "    exit(nerr == 0 ? EXIT_SUCCESS : EXIT_FAILURE);\n" +
        "}",
        "#include <stdlib.h>\n" +
        "#include <stdio.h>\n" +
        "\n" +
        "int main(int argc,\n" +
        "         char **argv)\n" +
        "{\n" +
        "    init_scanner();\n" +
        "    parse();\n" +
        "    if (argc != 1)\n" +
        "    {\n" +
        "        fprintf(stderr, \"tc: No args expected.\\n\");\n" +
        "        exit(1);\n" +
        "    }\n" +
        "    if (nerr == 0)\n" +
        "        gencode();\n" +
        "    else\n" +
        "        fprintf(stderr, \"No code generated.\\n\");\n" +
        "}",
        "#include <stdlib.h>\n" +
        "#include <stdio.h>\n" +
        "\n" +
        "int main(int argc,\n" +
        "         char **argv)\n" +
        "{\n" +
        "    init_scanner();\n" +
        "    parse();\n" +
        "    if (argc != 1)\n" +
        "    {\n" +
        "        fprintf(stderr, \"tc: No args expected.\\n\");\n" +
        "        exit(1);\n" +
        "    }\n" +
        "    if (nerr == 0)\n" +
        "        gencode();\n" +
        "    else\n" +
        "        fprintf(stderr, \"No code generated.\\n\");\n" +
        "    exit(!!nerr);\n" +
        "}"
      );
      case "nested-outer" -> verify(
        "test2",
        "<%-- \n" +
        "<<<<<<< test2.jsp \n" +
        "<<<<<<< test2.jsp \n" +
        "change 5.5 \n" +
        "=======\n" +
        "<<<<<<< test2.jsp \n" +
        "<<<<<<< test2.jsp \n" +
        "change 6 \n" +
        "=======\n" +
        "change 3 \n" +
        ">>>>>>> 1.6.6.1 \n" +
        "=======\n" +
        "change 2 \n" +
        ">>>>>>> 1.6.4.1 \n" +
        ">>>>>>> 1.6.6.2 \n" +
        "=======\n" +
        "change 2 \n" +
        ">>>>>>> 1.6.4.1 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "<<<<<<< test2.jsp \n" +
        "change 5.5 \n" +
        "=======\n" +
        "<<<<<<< test2.jsp \n" +
        "<<<<<<< test2.jsp \n" +
        "change 6 \n" +
        "=======\n" +
        "change 3 \n" +
        ">>>>>>> 1.6.6.1 \n" +
        "=======\n" +
        "change 2 \n" +
        ">>>>>>> 1.6.4.1 \n" +
        ">>>>>>> 1.6.6.2 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "change 2 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> "
      );
      case "nested-middle" -> verify(
        "test3",
        "<%-- \n" +
        "<<<<<<< test2.jsp \n" +
        "change 5.5 \n" +
        "=======\n" +
        "<<<<<<< test2.jsp \n" +
        "<<<<<<< test2.jsp \n" +
        "change 6 \n" +
        "=======\n" +
        "change 3 \n" +
        ">>>>>>> 1.6.6.1 \n" +
        "=======\n" +
        "change 2 \n" +
        ">>>>>>> 1.6.4.1 \n" +
        ">>>>>>> 1.6.6.2 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "change 5.5 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "<<<<<<< test2.jsp \n" +
        "<<<<<<< test2.jsp \n" +
        "change 6 \n" +
        "=======\n" +
        "change 3 \n" +
        ">>>>>>> 1.6.6.1 \n" +
        "=======\n" +
        "change 2 \n" +
        ">>>>>>> 1.6.4.1 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> "
      );
      case "nested-inner" -> verify(
        "test4",
        "<%-- \n" +
        "<<<<<<< test2.jsp \n" +
        "<<<<<<< test2.jsp \n" +
        "change 6 \n" +
        "=======\n" +
        "change 3 \n" +
        ">>>>>>> 1.6.6.1 \n" +
        "=======\n" +
        "change 2 \n" +
        ">>>>>>> 1.6.4.1 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "<<<<<<< test2.jsp \n" +
        "change 6 \n" +
        "=======\n" +
        "change 3 \n" +
        ">>>>>>> 1.6.6.1 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> ",
        "<%-- \n" +
        "change 2 \n" +
        "  Created by IntelliJ IDEA. \n" +
        "  User: $User$ $Id: test2.jsp,v 1.7 2005/06/30 17:32:36 lesya Exp $ \n" +
        "  $Revision: 1.7 $ \n" +
        "  Date: Jun 29, 2005 \n" +
        "  Time: 8:32:37 PM \n" +
        "  To change this template use File | Settings | File Templates. \n" +
        "--%> \n" +
        "<%@ page contentType=\"text/html;charset=UTF-8\" language=\"java\" %> \n" +
        "<html> \n" +
        "  <head><title>Simple jsp page</title></head> \n" +
        "  <body>Place your content here</body> \n" +
        "</html> "
      );
      case "glued-markers" -> verify(
        "test5",
        "<<<<<<< test.txt\n" +
        "two\n" +
        "    // View Object Manipulation\n" +
        "    three=======\n" +
        "one>>>>>>> 1.1",
        "two\n" +
        "    // View Object Manipulation\n" +
        "    three",
        "",
        "one"
      );
      case "multiple-and-consecutive" -> {
        verify(
          "multiple-blocks",
          "head\n" +
          "<<<<<<< f.txt\n" +
          "L1\n" +
          "=======\n" +
          "R1\n" +
          ">>>>>>> 1.2\n" +
          "mid\n" +
          "<<<<<<< f.txt\n" +
          "L2\n" +
          "=======\n" +
          "R2\n" +
          ">>>>>>> 1.3\n" +
          "tail",
          "head\nL1\nmid\nL2\ntail",
          "head\nmid\ntail",
          "head\nR1\nmid\nR2\ntail"
        );
        verify(
          "consecutive-blocks-empty-sides",
          "<<<<<<< a.txt\n" +
          "only-left\n" +
          "=======\n" +
          ">>>>>>> 1.2\n" +
          "<<<<<<< a.txt\n" +
          "=======\n" +
          "only-right\n" +
          ">>>>>>> 1.3",
          "only-left",
          "",
          "only-right"
        );
        verify(
          "glued-left-marker",
          "prefix<<<<<<< a.txt\n" +
          "L\n" +
          "=======\n" +
          "R\n" +
          ">>>>>>> 1.2",
          "prefix\nL",
          "prefix",
          "prefix\nR"
        );
      }
      case "utf8-and-crlf" -> verify(
        "utf8-crlf",
        "头行\r\n" +
        "<<<<<<< 中文.txt\r\n" +
        "左分支-日本語\r\n" +
        "=======\r\n" +
        "右分支-Кириллица\r\n" +
        ">>>>>>> 1.4\r\n" +
        "尾行",
        "头行\n左分支-日本語\n尾行",
        "头行\n尾行",
        "头行\n右分支-Кириллица\n尾行"
      );
      case "has-conflicts" -> {
        String block = "<<<<<<< a.txt\nL\n=======\nR\n>>>>>>> 1.2\n";
        verifyConflicts(block, true);
        // 前面有未闭合的标记时，后面的完整冲突块仍要识别。
        verifyConflicts("// see <<<<<<< here\n" + block, true);
        verifyConflicts("<<<<<<< a.txt\nL\n=======\nR\n" + block, true);
        verifyConflicts("see <<<<<<< and\n=======\n", false);
        verifyConflicts("=======\n>>>>>>> 1.2\n", false);
        verifyConflicts("<<<<<<< a\n<<<<<<< b\n>>>>>>> c\n", false);
      }
      default -> throw new AssertionError(args[0]);
    }
  }
}
'''


class ConflictsParserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        scratch = tempfile.TemporaryDirectory(prefix="cvs-conflicts-parser-")
        cls.addClassCleanup(scratch.cleanup)
        cls.scratch = Path(scratch.name)
        harness = cls.scratch / "ConflictsParserFixture.java"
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
             "ConflictsParserFixture", name],
            check=True, timeout=60,
        )

    def test_empty(self):
        self.run_case("empty")

    def test_single_conflict_without_trailing_newline(self):
        self.run_case("single-no-trailing-nl")

    def test_nested_outer(self):
        self.run_case("nested-outer")

    def test_nested_middle(self):
        self.run_case("nested-middle")

    def test_nested_inner(self):
        self.run_case("nested-inner")

    def test_glued_markers(self):
        self.run_case("glued-markers")

    def test_multiple_and_consecutive_blocks(self):
        self.run_case("multiple-and-consecutive")

    def test_utf8_and_crlf(self):
        self.run_case("utf8-and-crlf")

    def test_has_conflicts(self):
        self.run_case("has-conflicts")


if __name__ == "__main__":
    unittest.main(verbosity=2)
