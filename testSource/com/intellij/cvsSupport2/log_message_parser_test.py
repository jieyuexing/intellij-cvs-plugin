"""离线运行真实 LogMessageParser：提交说明里粘贴的旧日志不改变修订元数据，说明文字完整保留；正常日志照旧解析（issue #9）。"""
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(os.environ.get("CVS_TEST_ROOT", Path(__file__).resolve().parents[4]))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))

SPLITTER = "-" * 28
FINAL = "=" * 77
# 长期维护的文件会有几千条分支，全部写在同一行。
MANY = ";  ".join(f"1.1.{i * 2}" for i in range(1, 20001))
PASTED = "\n".join((
    "restore old text",
    "RCS file: /old/repo/x.txt,v",
    "revision 1.7",
    "date: 2001/01/01 00:00:00;  author: nobody;  state: dead;  lines: +9 -9",
    "branches: main and next",
    "branches:  1.7.2;",
    "=============",
    "",
    "end of message"))
LOG = f"""
RCS file: /repo/mod/a.txt,v
Working file: a.txt
head: 1.3
branch:
locks: strict
\ttom: 1.3
access list:
symbolic names:
\tREL: 1.2
\tBR: 1.2.0.2
keyword substitution: kv
total revisions: 5;\tselected revisions: 5
description:
{SPLITTER}
revision 1.3\tlocked by: tom;
date: 2026-12-28 03:53:14 +0000;  author: ann;  state: Exp;  lines: +1 -2;  commitid: JMAvQPLiIN3Od29H;
{PASTED}
{SPLITTER}
revision 1.2
date: 2003/02/20 14:52:06;  author: tom;  state: dead;  lines: +0 -0
branches:  1.2.2;  1.2.4;
branches: is the first word here
second line
{SPLITTER}
revision 1.1
date: 2003/01/11 17:56:27;  author: tom;  state: Exp;
*** empty log message ***
{SPLITTER}
revision 1.2.2.1.4.1
date: 2003/03/01 00:00:00;  author: eve;  state: Exp;  lines: +1 -1
date: 2001/01/01 00:00:00;  author: nobody;  state: dead;
{SPLITTER}
revision 1.2.4.1
date: 2003/03/02 00:00:00;  author: eve;  state: dead;  lines: +0 -0

{FINAL}

RCS file: /repo/mod/Attic/b.txt,v
head: 1.1
branch:
locks: strict
access list:
symbolic names:
keyword substitution: b
total revisions: 1;\tselected revisions: 1
description:
{SPLITTER}
revision 1.1
date: 2003/01/11 17:56:27;  author: tom;  state: dead;
branches:  {MANY};
branches:  1.1.2;
file b
{FINAL}
"""
EXPECTED = [
    ("FILE /repo/mod/a.txt,v head=1.3 symbols=2 revisions=5", None),
    ("1.3|2026-12-28T03:53:14Z|ann|Exp|+1 -2|null", PASTED + "\n"),
    ("1.2|2003-02-20T14:52:06Z|tom|dead|+0 -0|1.2.2;  1.2.4", "branches: is the first word here\nsecond line\n"),
    ("1.1|2003-01-11T17:56:27Z|tom|Exp|null|null", "*** empty log message ***\n"),
    ("1.2.2.1.4.1|2003-03-01T00:00:00Z|eve|Exp|+1 -1|null", "date: 2001/01/01 00:00:00;  author: nobody;  state: dead;\n"),
    ("1.2.4.1|2003-03-02T00:00:00Z|eve|dead|+0 -0|null", "\n"),
    ("FILE /repo/mod/Attic/b.txt,v head=1.1 symbols=0 revisions=1", None),
    (f"1.1|2003-01-11T17:56:27Z|tom|dead|null|{MANY}", "branches:  1.1.2;\nfile b\n"),
]

HARNESS = r'''
import java.lang.reflect.*;
import java.nio.file.*;
import java.util.*;
import org.netbeans.lib.cvsclient.command.log.*;
import org.netbeans.lib.cvsclient.event.*;
import org.netbeans.lib.cvsclient.file.*;
public class LogMessageParserHarness {
  static <T> T proxy(Class<T> type, InvocationHandler handler) {
    return type.cast(Proxy.newProxyInstance(type.getClassLoader(), new Class<?>[]{type}, handler));
  }
  public static void main(String[] args) throws Exception {
    List<LogInformation> logs = new ArrayList<>();
    IEventSender sender = proxy(IEventSender.class, (p, m, a) -> {
      if (m.getName().equals("notifyFileInfoListeners")) logs.add((LogInformation)a[0]);
      return null;
    });
    ICvsFileSystem files = proxy(ICvsFileSystem.class, (p, m, a) ->
      m.getReturnType().isInterface() ? proxy((Class<?>)m.getReturnType(), (q, n, b) -> new java.io.File("x")) : null);
    LogMessageParser parser = new LogMessageParser(sender, files);
    for (String line : Files.readAllLines(Path.of(args[0]))) parser.parseLine(line, false);
    Method done = LogMessageParser.class.getDeclaredMethod("outputDone");
    done.setAccessible(true);
    done.invoke(parser);
    StringBuilder out = new StringBuilder();
    for (LogInformation log : logs) {
      out.append("FILE ").append(log.getRcsFileName()).append(" head=").append(log.getHeadRevision())
        .append(" symbols=").append(log.getAllSymbolicNames().size())
        .append(" revisions=").append(log.getRevisionList().size()).append('\0').append('\0');
      for (Revision r : log.getRevisionList()) {
        out.append(r.getNumber()).append('|').append(r.getDate() == null ? null : r.getDate().toInstant()).append('|').append(r.getAuthor())
          .append('|').append(r.getState()).append('|').append(r.getLines()).append('|').append(r.getBranches())
          .append('\0').append(r.getMessage()).append('\0');
      }
    }
    Files.writeString(Path.of(args[1]), out);
  }
}
'''

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cvs-log-parser-") as tmp_name:
        tmp = Path(tmp_name)
        (tmp / "LogMessageParserHarness.java").write_text(HARNESS, encoding="utf-8")
        (tmp / "log.txt").write_text(LOG[1:], encoding="utf-8", newline="\n")
        cp = str(IDE_LIB / "*")
        sources = os.pathsep.join(str(ROOT / name) for name in ("javacvs-src", "cvs-core/src"))
        subprocess.run([str(JAVA / "javac"), "--release", "17", "-encoding", "UTF-8", "-nowarn", "-cp", cp, "-sourcepath", sources,
                        "-implicit:class", "-d", str(tmp), str(tmp / "LogMessageParserHarness.java")], check=True)
        subprocess.run([str(JAVA / "java"), "-cp", str(tmp) + os.pathsep + cp, "LogMessageParserHarness",
                        str(tmp / "log.txt"), str(tmp / "out.txt")], check=True, timeout=60)
        fields = (tmp / "out.txt").read_bytes().decode("utf-8").split("\0")[:-1]
    actual = [(head, message or None) for head, message in zip(fields[::2], fields[1::2])]
    assert actual == EXPECTED, "解析结果不同：\n" + "\n".join(
        f"应为 {e!r}\n实际 {a!r}" for e, a in zip(EXPECTED + [None] * len(actual), actual + [None] * len(EXPECTED)) if e != a)
    print(f"LogMessageParser: OK，{len(actual)} 段全部一致")
