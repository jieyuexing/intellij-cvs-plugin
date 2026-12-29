"""构建后验证分支首个修订显示为修改还是新增，它在 Incoming 中是否仍待更新，以及切换分支时被移除的文件不连带清掉其他变更（issue #7）。"""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[4]
ROOT = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JAVA = Path(os.environ["JAVA_HOME"]) / "bin"
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", Path.home() / "Applications/IntelliJ IDEA.app/Contents/lib"))
PACKAGE = Path("com/intellij/cvsSupport2/changeBrowser")

STUBS = {
    "com/intellij/openapi/vfs/VirtualFile.java": """
package com.intellij.openapi.vfs;
public class VirtualFile {}
""",
    "com/intellij/openapi/vcs/FilePath.java": """
package com.intellij.openapi.vcs;
import com.intellij.openapi.vfs.VirtualFile;
import java.io.File;
public interface FilePath {
  String getName();
  VirtualFile getVirtualFileParent();
  File getIOFile();
  record Local(File file) implements FilePath {
    public static File directory;
    public File getIOFile() { return new File(directory, file.getName()); }
    public String getName() { return file.getName(); }
    public VirtualFile getVirtualFileParent() { return new VirtualFile(); }
  }
}
""",
    "com/intellij/openapi/vcs/actions/VcsContextFactory.java": """
package com.intellij.openapi.vcs.actions;
import com.intellij.openapi.vcs.FilePath;
import java.io.File;
public interface VcsContextFactory {
  class SERVICE { public static VcsContextFactory getInstance() { return new VcsContextFactory() {}; } }
  default FilePath createFilePathOn(File file) { return new FilePath.Local(file); }
}
""",
    "com/intellij/cvsSupport2/application/CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.admin.Entry;
public class CvsEntriesManager {
  public static String entry;
  public static CvsEntriesManager getInstance() { return new CvsEntriesManager(); }
  public Entry getEntryFor(VirtualFile parent, String name) { return entry == null ? null : Entry.createEntryForLine(entry); }
  public CvsInfo getCvsInfoFor(VirtualFile directory) { return new CvsInfo(); }
}
""",
    "com/intellij/cvsSupport2/application/CvsInfo.java": """
package com.intellij.cvsSupport2.application;
public class CvsInfo {
  public String getStickyTag() { return "TBR"; }
}
""",
    "com/intellij/cvsSupport2/util/CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import com.intellij.openapi.vfs.VirtualFile;
public class CvsVfsUtil {
  public static VirtualFile findFileByPath(String path) { return null; }
}
""",
    str(PACKAGE / "FirstBranchChangeFixture.java"): r'''
package com.intellij.cvsSupport2.changeBrowser;

import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.actions.update.UpdateSettingsOnCvsConfiguration;
import com.intellij.cvsSupport2.config.CvsConfiguration;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.FileMessage;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.cvsSupport2.updateinfo.UpdatedFilesProcessor;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vcs.VcsKey;
import com.intellij.openapi.vcs.changes.ByteBackedContentRevision;
import com.intellij.openapi.vcs.changes.Change;
import com.intellij.openapi.vcs.changes.ContentRevision;
import java.io.*;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import com.intellij.openapi.vcs.update.*;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.log.*;
import org.netbeans.lib.cvsclient.command.update.UpdatedFileInfo;

public class FirstBranchChangeFixture {
  private static int time;

  private static Revision revision(String number, String state, String lines) {
    Revision revision = new Revision(number);
    revision.setDate(new Date(1700000000000L + 600000L * time++));
    revision.setAuthor("fixture");
    revision.setMessage("message");
    revision.setState(state);
    if (lines != null) revision.setLines(lines);
    return revision;
  }

  private static List<CvsChangeList> lists(String file, String symbol, Revision... revisions) {
    SymbolicName name = new SymbolicName();
    name.setName("BR");
    name.setRevision(symbol);
    var builder = new CvsChangeListsBuilder("mod", null, null, null);
    builder.add(new LogInformationWrapper(file, List.of(revisions), List.of(name)));
    var result = builder.getVersions();
    result.sort(Comparator.comparing(CvsChangeList::getCommitDate));
    return result;
  }

  private static CvsChangeList reload(CvsChangeList list) throws IOException {
    var bytes = new ByteArrayOutputStream();
    list.writeToStream(new DataOutputStream(bytes));
    return new CvsChangeList(null, null, null, new DataInputStream(new ByteArrayInputStream(bytes.toByteArray())));
  }

  private static String number(ContentRevision revision) {
    return revision == null ? null : revision.getRevisionNumber().asString();
  }

  private static String shape(CvsChangeList list) {
    Change change = list.getChanges().iterator().next();
    return number(change.getBeforeRevision()) + " -> " + number(change.getAfterRevision());
  }

  private static void shapes(String name, List<CvsChangeList> lists) throws IOException {
    var result = new StringJoiner(", ");
    for (var list : lists) {
      if (!shape(list).equals(shape(reload(list)))) throw new AssertionError(name + "：缓存回读后不同");
      result.add(shape(list));
    }
    System.out.println(name + "\t" + result);
  }

  private static void available(String name, String entry, CvsChangeList list) throws IOException {
    available(name, entry, entry.split("/")[2], list);
  }

  // 本地没有文件时，平台传入的本地版本为 null
  private static void available(String name, String entry, String local, CvsChangeList list) throws IOException {
    var directory = Files.createTempDirectory("cvs");
    Files.createDirectory(directory.resolve("CVS"));
    Files.writeString(directory.resolve("CVS/Entries"), (entry == null ? "" : entry + "\n") + "D\n");
    available(name, entry, local, directory, list);
  }

  private static void available(String name, String entry, String local, Path directory, CvsChangeList list) throws IOException {
    FilePath.Local.directory = directory.toFile();
    CvsEntriesManager.entry = entry;
    list = reload(list);
    var after = list.getChanges().iterator().next().getAfterRevision();
    System.out.println(name + "\t" + new CvsCommittedChangesProvider(null).isChangeLocallyAvailable(
      after.getFile(), local == null ? null : new CvsRevisionNumber(local), after.getRevisionNumber(), list));
  }

  // 平台把事件的版本号存成字符串，再交给 CvsVcs2 解析，解析为 null 才会跳过
  private static void removed(String name, boolean switching, String directoryTag, String entry) throws Exception {
    var field = sun.misc.Unsafe.class.getDeclaredField("theUnsafe");
    field.setAccessible(true);
    var vcs = (CvsVcs2)((sun.misc.Unsafe)field.get(null)).allocateInstance(CvsVcs2.class);
    var directory = Files.createTempDirectory("removed");
    Files.createDirectory(directory.resolve("CVS"));
    if (directoryTag != null) Files.writeString(directory.resolve("CVS/Tag"), directoryTag + "\n");
    var files = UpdatedFiles.create();
    var info = new UpdatedFileInfo(null, directory.resolve("f").toFile(), UpdatedFileInfo.UpdatedType.REMOVED,
                                   Entry.createEntryForLine(entry));
    var processor = new UpdatedFilesProcessor(files, switching);
    processor.addFileMessage(new FileMessage(info, null));
    var stored = new org.jdom.Element("group");
    files.getGroupById(FileGroup.REMOVED_FROM_REPOSITORY_ID).writeExternal(stored);
    boolean skipped = vcs.parseRevisionNumber(stored.getChild("PATH").getAttributeValue("revision")) == null;
    if (skipped != processor.isIncomingRefreshNeeded()) throw new AssertionError(name);
    System.out.println(name + "\t" + (skipped ? "跳过" : "处理"));
  }

  private static void switching(String name, boolean reset, boolean useBranch, String branch, boolean useDate) {
    var configuration = new CvsConfiguration();
    configuration.UPDATE_DATE_OR_REVISION_SETTINGS.USE_BRANCH = useBranch;
    configuration.UPDATE_DATE_OR_REVISION_SETTINGS.BRANCH = branch;
    configuration.UPDATE_DATE_OR_REVISION_SETTINGS.USE_DATE = useDate;
    System.out.println(name + "\t" + new UpdateSettingsOnCvsConfiguration(configuration, false, reset).isSwitching());
  }

  public static void main(String[] args) throws Exception {
    var edit = lists("mod/f", "1.1.0.2", revision("1.1.2.1", "Exp", "+1 -1"));
    var nested = lists("mod/f", "1.1.2.1.0.2", revision("1.1.2.1.2.1", "Exp", "+1 -1"));
    var removal = lists("mod/f", "1.1.0.2", revision("1.1.2.1", "dead", "+0 -0"));
    var attic = lists("mod/Attic/f", "1.1.0.2", revision("1.2", "dead", "+0 -0"), revision("1.1.2.1", "Exp", "+1 -1"));

    shapes("已有文件首次修改", edit);
    shapes("后续修改和删除", lists("mod/f", "1.1.0.2", revision("1.1.2.2", "Exp", "+1 -1"), revision("1.1.2.3", "dead", "+0 -0")));
    shapes("分支的分支", nested);
    shapes("主干已删除", attic);
    shapes("分支上新建", lists("mod/Attic/f", "1.1.0.2", revision("1.1.2.1", "Exp", "+3 -0")));
    var placeholder = revision("1.1", "dead", null);
    placeholder.setMessage("file f was initially added on branch BR.");
    shapes("分支上新建，主干后来也有", lists("mod/f", "1.1.0.2", placeholder, revision("1.1.2.1", "Exp", "+3 -0")));
    shapes("首个修订就是删除", removal);
    shapes("首个修订就是删除，能看到基点", lists("mod/f", "1.1.0.2", revision("1.1", "Exp", null), revision("1.1.2.1", "dead", "+0 -0")));
    shapes("首个修订就是删除，后来又加回", lists("mod/f", "1.1.0.2", revision("1.1.2.1", "dead", "+0 -0"), revision("1.1.2.2", "Exp", "+1 -1")));
    var added = revision("1.1.2.1", "dead", "+0 -1");
    added.setMessage("file f was added on branch BR on 2026-12-29 04:25:50 +0000");
    shapes("主干已有的文件加到分支上", lists("mod/f", "1.1.0.2", added, revision("1.1.2.2", "Exp", "+1 -0")));
    shapes("cvs import", lists("mod/f", "1.1.1", revision("1.1.1.1", "Exp", "+0 -0")));
    shapes("在同一分支上改后删除", lists("mod/f", "1.1.0.2", revision("1.1.2.1", "Exp", "+1 -1"), revision("1.1.2.2", "dead", "+0 -0")));
    shapes("主干已删除，能看到基点", lists("mod/Attic/f", "1.1.0.2", revision("1.1", "Exp", null), revision("1.1.2.1", "Exp", "+1 -1")));
    shapes("在另一分支上删除过", lists("mod/f", "1.1.0.2", revision("1.1.4.2", "dead", "+0 -0"), revision("1.1.2.1", "Exp", "+1 -1")));

    available("分支副本停在基点", "/f/1.1/x//TBR", edit.get(0));
    available("分支副本停在基点，主干已删除", "/f/1.1/x//TBR", attic.get(1));
    available("分支的分支停在基点", "/f/1.1.2.1/x//TBR", nested.get(0));
    available("分支副本已更新", "/f/1.1.2.1/x//TBR", edit.get(0));
    available("主干副本", "/f/1.1/x//", edit.get(0));
    available("另一分支的副本", "/f/1.1/x//TOTHER", edit.get(0));
    available("主干副本，提交没有分支名", "/f/1.1/x//", lists("mod/f", "9.9", revision("1.1.2.1", "Exp", "+1 -1")).get(0));
    available("首个修订就是删除，停在基点", "/f/1.1/x//TBR", removal.get(0));
    available("首个修订就是删除，已更新", null, null, removal.get(0));
    var unreadable = Files.createTempDirectory("cvs");
    available("首个修订就是删除，读不到 CVS 条目", null, null, unreadable, removal.get(0));
    var parent = Files.createTempDirectory("cvs");
    Files.createDirectory(parent.resolve("CVS"));
    Files.writeString(parent.resolve("CVS/Entries"), "D/moved////\n");
    available("首个修订就是删除，目录已清理", null, null, parent.resolve("pruned"), removal.get(0));
    available("首个修订就是删除，目录被移走", null, null, parent.resolve("moved"), removal.get(0));
    Files.writeString(parent.resolve("CVS/Entries.Log"), "/f/1.1/x//TBR\n");
    available("首个修订就是删除，条目只在 Entries.Log", null, null, parent, removal.get(0));
    Files.delete(parent.resolve("CVS/Entries.Log"));
    var foreign = lists("mod/文件.txt", "1.1.0.2", revision("1.1.2.1", "dead", "+0 -0")).get(0);
    available("首个修订就是删除，中文名，没有条目", null, null, parent, foreign);
    Files.write(parent.resolve("CVS/Entries"), "/文件.txt/1.1/x//TBR\n".getBytes("GBK"));
    available("首个修订就是删除，条目是其他编码", null, null, parent, foreign);
    available("首个修订就是删除，只删了本地文件", "/f/1.1/x//TBR", null, removal.get(0));
    available("首个修订就是删除，主干副本", "/f/1.1/x//", removal.get(0));
    available("首个修订就是删除，另一分支的副本", "/f/1.1/x//TOTHER", removal.get(0));
    available("首次修改，本地没有文件", null, null, edit.get(0));
    removed("切换时被移除", true, "TBR", "/f/1.1/x//TBR");
    removed("普通更新时被移除，与目录同分支", false, "TBR", "/f/1.1/x//TBR");
    removed("普通更新时被移除，主干", false, null, "/f/1.1/x//");
    removed("普通更新时被移除，与目录同一粘性日期", false, "D2026.12.28.10.00.00", "/f/1.1/x//D2026.12.28.10.00.00");
    removed("普通更新时被移除，停在另一分支", false, "TBR", "/f/1.1/x//TOTHER");
    removed("普通更新时被移除，主干目录里的分支文件", false, null, "/f/1.1/x//TOTHER");
    switching("普通更新", false, false, "", false);
    switching("-A", true, false, "", false);
    switching("-r", false, true, "BR", false);
    switching("-D", false, false, "", true);
    switching("勾选分支但留空", false, true, "", false);
    var deletion = reload(removal.get(0)).getChanges().iterator().next();
    System.out.println("首个修订就是删除，界面\t" + deletion.getFileStatus().getId() + " " +
                       ((ByteBackedContentRevision)deletion.getAfterRevision()).getContentAsBytes().length);
  }
}
''',
}

EXPECTED = {
    "已有文件首次修改": "1.1 -> 1.1.2.1",
    "后续修改和删除": "1.1.2.1 -> 1.1.2.2, 1.1.2.2 -> null",
    "分支的分支": "1.1.2.1 -> 1.1.2.1.2.1",
    # 看不到基点时，Attic 里的文件也可能是在分支上新建的，仍按新增显示。
    "主干已删除": "1.1 -> null, null -> 1.1.2.1",
    "主干已删除，能看到基点": "null -> 1.1, 1.1 -> 1.1.2.1",
    "分支上新建": "null -> 1.1.2.1",
    "分支上新建，主干后来也有": "null -> 1.1.2.1",
    # 带着 after 交给平台，状态和空内容让界面显示为删除。
    "首个修订就是删除": "1.1 -> 1.1.2.1",
    "首个修订就是删除，能看到基点": "null -> 1.1, 1.1 -> 1.1.2.1",
    "首个修订就是删除，后来又加回": "1.1 -> 1.1.2.1, 1.1.2.1 -> 1.1.2.2",
    # CVS 先写的占位修订与真实删除无法可靠区分，照常列出。
    "主干已有的文件加到分支上": "1.1 -> 1.1.2.1, 1.1.2.1 -> 1.1.2.2",
    "首个修订就是删除，界面": "DELETED 0",
    "cvs import": "null -> 1.1.1.1",
    "在同一分支上改后删除": "1.1 -> 1.1.2.1, 1.1.2.1 -> null",
    "在另一分支上删除过": "1.1.4.1 -> null, 1.1 -> 1.1.2.1",
    "分支副本停在基点": "false",
    "分支副本停在基点，主干已删除": "false",
    "分支的分支停在基点": "false",
    "分支副本已更新": "true",
    "主干副本": "true",
    "另一分支的副本": "true",
    "主干副本，提交没有分支名": "true",
    "首个修订就是删除，停在基点": "false",
    "首个修订就是删除，已更新": "true",
    "首个修订就是删除，读不到 CVS 条目": "false",
    "首个修订就是删除，目录已清理": "true",
    "首个修订就是删除，目录被移走": "false",
    "首个修订就是删除，条目只在 Entries.Log": "false",
    "首个修订就是删除，中文名，没有条目": "true",
    "首个修订就是删除，条目是其他编码": "false",
    # CVS 条目还在，更新时才会处理这次删除。
    "首个修订就是删除，只删了本地文件": "false",
    "首个修订就是删除，主干副本": "true",
    "首个修订就是删除，另一分支的副本": "true",
    "首次修改，本地没有文件": "false",
    "切换时被移除": "跳过",
    "普通更新时被移除，与目录同分支": "处理",
    "普通更新时被移除，主干": "处理",
    "普通更新时被移除，与目录同一粘性日期": "处理",
    "普通更新时被移除，停在另一分支": "跳过",
    "普通更新时被移除，主干目录里的分支文件": "跳过",
    "普通更新": "false",
    "-A": "true",
    "-r": "true",
    "-D": "true",
    "勾选分支但留空": "false",
}


class FirstBranchChangeTest(unittest.TestCase):
    maxDiff = None

    def test_first_branch_change(self):
        with tempfile.TemporaryDirectory(prefix="cvs-first-branch-change-") as name:
            scratch = Path(name)
            sources = []
            for rel, code in STUBS.items():
                path = scratch / "src" / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(code, encoding="utf-8")
                sources.append(path)
            platform = os.pathsep.join(str(path) for path in (
                ROOT / "build/classes/java/main", ROOT / "build/resources/main", IDE_LIB / "*",
                IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/*",
                IDE_LIB.parent / "plugins/platform-vcs-plugin/lib/modules/*"))
            classes = scratch / "classes"
            classes.mkdir()
            subprocess.run([JAVA / "javac", "--release", "17", "-encoding", "UTF-8", "-proc:none", "-nowarn",
                            "-cp", platform, "-d", classes, *sources], check=True)
            result = subprocess.run([JAVA / "java", "-XX:-UsePerfData", f"-Djava.io.tmpdir={scratch}", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
                                     "-cp", os.pathsep.join((str(classes), platform)),
                                     ".".join(PACKAGE.parts) + ".FirstBranchChangeFixture"],
                                    capture_output=True, timeout=60)
        output = result.stdout.decode("utf-8")
        self.assertEqual(0, result.returncode, output + result.stderr.decode("utf-8", "replace"))
        self.assertEqual(EXPECTED, dict(line.split("\t") for line in output.splitlines()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
