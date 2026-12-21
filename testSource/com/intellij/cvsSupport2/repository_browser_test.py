"""用本机 GNU CVS 验证检出权限、注解、空文件日志和仓库浏览。"""
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True

from repository_integration_test import CVS, JAVA as UPLOAD_JAVA, Lab, SERVICES, STUBS, cvs, edit
from root_configuration_test import CODE_STYLE_SERVICES, JDK, PLUGIN, SERVICE_MANAGER, compile_fixture

JAVA = r"""
import java.io.*;
import java.nio.file.*;
import java.time.*;
import java.util.*;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.config.*;
import com.intellij.cvsSupport2.cvsBrowser.*;
import com.intellij.cvsSupport2.cvsoperations.common.*;
import com.intellij.cvsSupport2.cvsoperations.cvsAnnotate.*;
import com.intellij.cvsSupport2.cvsoperations.cvsCheckOut.CheckoutProjectOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.*;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesAdapter;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorProcessor;
import com.intellij.cvsSupport2.errorHandling.InvalidModuleDescriptionException;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.cvsSupport2.cvsoperations.cvsLog.LocalPathIndifferentLogOperation;
import com.intellij.cvsSupport2.javacvsImpl.io.ReadWriteStatistics;
import com.intellij.openapi.components.ServiceManager;
import org.netbeans.lib.cvsclient.connection.IConnection;
import org.netbeans.lib.cvsclient.file.ICvsFileSystem;

public class RepositoryBrowserTest {
  private static final class LocalRoot extends CvsRootConfiguration {
    private final String repo;
    LocalRoot(String repo) { this.repo = repo; CVS_ROOT = ":local:" + repo; }
    @Override public IConnection createConnection(ReadWriteStatistics statistics) {
      return new UploadIntegration.Conn(repo);
    }
  }

  static void equal(Object expected, Object actual, String context) {
    if (!Objects.equals(expected, actual)) {
      throw new AssertionError(context + " expected " + expected + ", got " + actual);
    }
  }

  private static final class Results extends CvsMessagesAdapter implements ErrorProcessor {
    final List<String> errors = new ArrayList<>();
    final List<VcsException> fileErrors = new ArrayList<>();
    @Override public void addError(VcsException error) { fileErrors.add(error); }
    @Override public List<VcsException> getErrors() { return fileErrors; }
    @Override public void addError(String message, String path, ICvsFileSystem fs, String root, boolean warning) {
      errors.add(message);
    }
  }

  static Results execute(CvsOperation operation) throws Exception {
    var results = new Results();
    var env = new CvsExecutionEnvironment(results, CvsExecutionEnvironment.DUMMY_STOPPER, results, PostCvsActivity.DEAF, null);
    operation.execute(env, false);
    equal(List.of(), results.fileErrors, "local file errors");
    return results;
  }

  static void checkout(LocalRoot root, File path, boolean readOnly) throws Exception {
    var result = execute(CheckoutProjectOperation.create(root, new String[]{"project"}, path, false, readOnly));
    equal(List.of(), result.errors, "checkout errors");
  }

  static void annotate(File work, String author) throws Exception {
    for (String user : List.of("User", "Another User", "Yet Another User Name")) {
      String line = "1.1          (" + user + " 04-May-04): some: text";
      var annotation = Annotation.createOnMessage(line);
      equal("1.1", annotation.getRevision(), "sample revision");
      equal(user, annotation.getUserName(), "sample user");
      equal(LocalDate.of(2004, 5, 4), day(annotation), "sample date");
      equal("some: text", Annotation.createMessageOn(line), "sample body");
    }
    var operation = AnnotateOperation.createForFile(new File(work, "lines.txt"));
    execute(operation);
    var annotations = operation.getLineAnnotations();
    equal(4, annotations.length, "annotation line count");
    var revisions = List.of("1.1", "1.2", "1.1", "1.1");
    for (int i = 0; i < annotations.length; i++) {
      equal(author, annotations[i].getUserName(), "author on line " + i);
      equal(revisions.get(i), annotations[i].getRevision(), "revision on line " + i);
      var today = LocalDate.now(ZoneOffset.UTC);
      if (!day(annotations[i]).equals(today) && !day(annotations[i]).equals(today.minusDays(1))) {
        throw new AssertionError("unexpected annotation date on line " + i + ": " + day(annotations[i]));
      }
    }
    equal("1\nchanged\n3\n\n", operation.getContent(), "ordered annotation body");
  }

  static LocalDate day(Annotation annotation) {
    return annotation.getDate().toInstant().atZone(ZoneOffset.UTC).toLocalDate();
  }

  static void history(File work) throws Exception {
    File file = new File(work, "empty.txt");
    equal(0L, Files.size(file.toPath()), "working file size");
    var operation = new LocalPathIndifferentLogOperation(file);
    var result = execute(operation);
    equal(List.of(), result.errors, "log errors");
    var info = operation.getFirstLogInformation();
    equal(1, operation.getLogInformationList().size(), "file log count");
    equal("1.1", info.getHeadRevision(), "empty file head");
    equal(1, info.getRevisionList().size(), "empty file revisions");
    if (info.getRevision("1.1") == null) throw new AssertionError("missing log revision 1.1");
  }

  static void modules(LocalRoot root) throws Exception {
    var raw = new GetModulesListOperation(root);
    equal(List.of(), execute(raw).errors, "list modules errors");
    var options = new TreeMap<String, String>();
    for (var module : raw.getModulesInRepository()) options.put(module.getModuleName(), module.getOptions());
    equal(Map.of("alias", "-a project", "broken", "-a no-such-target",
                 "nested", "project/one &part", "part", "project/two",
                 "renamed", "-d another-directory project/one",
                 "synonyms", "-a syn1 syn2", "wrapped", "-d target project/one"),
          options, "module definitions");
    var top = new RootDataProvider(root).createDirectoryContentProvider("");
    equal(List.of(), execute((CvsOperation) top).errors, "root browse errors");
    equal(List.of("alias", "broken", "nested", "part", "renamed", "synonyms", "wrapped"),
          top.getDirectoryContent().getSubModules(), "root modules");
    equal(List.of("CVSROOT", "project"), top.getDirectoryContent().getSubDirectories(), "root folders");

    var folder = new FolderDataProvider(root).createDirectoryContentProvider("project");
    equal(List.of(), execute((CvsOperation) folder).errors, "folder browse errors");
    equal(List.of("one", "two"), folder.getDirectoryContent().getSubDirectories(), "project folders");
    equal(List.of("empty.txt", "lines.txt"), folder.getDirectoryContent().getFiles(), "project files");

    module(root, "nested", List.of("project/one/deeper"), List.of("project/one/file.txt"));
    module(root, "renamed", List.of("project/one/deeper"), List.of("project/one/file.txt"));
    module(root, "alias", List.of("project/one", "project/two"), List.of("project/empty.txt", "project/lines.txt"));
    new NestedModuleResponse(root).verify();

    var broken = new GetModuleContentOperation(root, "broken");
    var content = new DirectoryContent();
    broken.setStreamingListener(content::copyDataFrom);
    try {
      execute(broken);
      throw new AssertionError("unresolved alias should fail");
    } catch (InvalidModuleDescriptionException expected) {
      equal("Cannot expand 'broken'", expected.getLocalizedMessage(), "unresolved alias diagnostic");
    }
    equal(0, content.getTotalSize(), "invalid alias content");
  }

  private static final class NestedModuleResponse extends GetModuleContentOperation {
    NestedModuleResponse(LocalRoot root) { super(root, "nested"); }

    void verify() {
      // GNU CVS 当前不发送这条旧版响应，单独回放，验证插件仍能识别嵌套模块。
      var listContent = (CvsCommandOperation) getSubOperations().get(1);
      listContent.messageSent("cvs server: ignoring module part", new byte[0], false, false);
      equal(List.of("part"), getDirectoryContent().getSubModules(), "legacy nested module response");
    }
  }

  static void module(LocalRoot root, String name, List<String> directories, List<String> files) throws Exception {
    var operation = new GetModuleContentOperation(root, name);
    var aggregated = new DirectoryContent();
    operation.setStreamingListener(aggregated::copyDataFrom);
    equal(List.of(), execute(operation).errors, name + " browse errors");
    equal(directories, aggregated.getSubDirectories(), name + " directories");
    equal(files, aggregated.getFiles(), name + " files");
  }

  public static void main(String[] args) throws Exception {
    var config = new CvsApplicationLevelConfiguration();
    config.ENCODING = "UTF-8";
    ServiceManager.register(CvsApplicationLevelConfiguration.class, config);
    var root = new LocalRoot(args[1]);
    var work = new File(args[2]);
    var entries = CvsEntriesManager.getInstance();
    entries.fixtureRoot = root;
    entries.load(work);
    switch (args[0]) {
      case "checkout" -> checkout(root, work, Boolean.parseBoolean(args[3]));
      case "annotate" -> annotate(work, args[3]);
      case "history" -> history(work);
      case "modules" -> modules(root);
      default -> throw new IllegalArgumentException(args[0]);
    }
    System.out.println("PASS " + args[0]);
  }
}
"""

ENTRIES_FIXTURE = """
  public com.intellij.cvsSupport2.config.CvsRootConfiguration fixtureRoot;
  public com.intellij.cvsSupport2.config.CvsRootConfiguration getCvsConnectionSettingsFor(File file) {
    return fixtureRoot;
  }
"""


def fixture_sources():
    sources = {**STUBS, **SERVICES, **CODE_STYLE_SERVICES, "UploadIntegration.java": UPLOAD_JAVA, "RepositoryBrowserTest.java": JAVA,
               "com/intellij/openapi/components/ServiceManager.java": SERVICE_MANAGER}
    for name in ("com/intellij/CvsBundle.java", "com/intellij/cvsSupport2/config/CvsApplicationLevelConfiguration.java",
                 "com/intellij/cvsSupport2/CvsUtil.java", "com/intellij/openapi/diagnostic/Logger.java",
                 "com/intellij/openapi/application/PathManager.java"):
        del sources[name]
    name = "com/intellij/cvsSupport2/application/CvsEntriesManager.java"
    sources[name] = sources[name].rstrip().removesuffix("}") + ENTRIES_FIXTURE + "}\n"
    return sources


def run_case(cp, lab, case, work, *args):
    run = lab.tmp / case
    run.mkdir(exist_ok=True)
    subprocess.run([JDK / "bin/java", f"-Dcvs.binary={CVS}", "-Duser.timezone=UTC", f"-Duser.home={run}",
                    f"-Djava.io.tmpdir={run}", f"-Didea.system.path={run}", "-Duser.language=en", "-cp", cp,
                    "RepositoryBrowserTest", case, lab.repo, work, *args],
                   cwd=run, check=True, timeout=45)


def run_tests(tmp, cp):
    lab = Lab(tmp / "lab", cp)
    work, writer = lab.seed("project", {"empty.txt": b"", "lines.txt": b"1\n2\n3\n\n",
                                       "one/file.txt": b"nested\n", "two/file.txt": b"part\n"})
    (writer / "one/deeper").mkdir()
    cvs("add", "one/deeper", cwd=writer)
    (writer / "one/deeper/file.txt").write_text("deep\n", encoding="utf-8")
    cvs("add", "one/deeper/file.txt", cwd=writer)
    edit(writer / "lines.txt", b"1\nchanged\n3\n\n")
    cvs("commit", "-m", "second revision", cwd=writer)
    cvs("-d", lab.root, "update", cwd=work)
    # GNU CVS 的 annotate 协议把作者显示为最多 8 个字符。
    run_case(cp, lab, "annotate", work, pwd.getpwuid(os.geteuid()).pw_name[:8])
    run_case(cp, lab, "history", work)

    for read_only in (True, False):
        target = tmp / f"checkout-{read_only}"
        target.mkdir()
        run_case(cp, lab, "checkout", target, str(read_only).lower())
        file = target / "project/lines.txt"
        assert file.read_bytes() == b"1\nchanged\n3\n\n", f"checkout contents with readOnly={read_only}"
        writable = bool(file.stat().st_mode & stat.S_IWUSR)
        assert writable is not read_only, f"checkout mode with readOnly={read_only}: {file.stat().st_mode:o}"
        print(f"PASS checkout permission readOnly={read_only}: {file.stat().st_mode:o}", flush=True)

    admin = lab.checkout("CVSROOT", "admin")
    (admin / "modules").write_text(
        "alias -a project\nbroken -a no-such-target\nnested project/one &part\n"
        "part project/two\nrenamed -d another-directory project/one\n"
        "synonyms -a syn1 syn2\nwrapped -d target \\\nproject/one\n",
        encoding="utf-8",
    )
    cvs("commit", "-m", "module definitions", "modules", cwd=admin)
    run_case(cp, lab, "modules", work)


if __name__ == "__main__":
    os.environ.update(LC_ALL="C", TZ="UTC")
    os.environ.pop("CVSREAD", None)
    with tempfile.TemporaryDirectory(prefix="cvs-browser-test-") as temp:
        tmp = Path(temp)
        cp = compile_fixture(tmp, fixture_sources(), [
            f"{PLUGIN}/cvsoperations/cvsAnnotate/AnnotateOperation.java",
            f"{PLUGIN}/cvsoperations/cvsCheckOut/CheckoutProjectOperation.java",
            f"{PLUGIN}/cvsoperations/cvsLog/LocalPathIndifferentLogOperation.java",
            f"{PLUGIN}/cvsoperations/cvsContent/GetModulesListOperation.java",
            f"{PLUGIN}/cvsoperations/cvsContent/DirectoryContentListener.java",
        ])
        run_tests(tmp, cp)
