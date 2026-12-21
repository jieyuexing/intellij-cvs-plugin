"""验证 CVS 根、口令文件路径、配置相等性和登录分组，全部使用假数据。"""
import os
from pathlib import Path
import subprocess
import tempfile

PROJECT = Path(__file__).resolve().parents[4]
SOURCE = Path(os.environ.get("CVS_TEST_ROOT", PROJECT))
JDK = Path(os.environ["JAVA_HOME"])
IDE_LIB = Path(os.environ.get("CVS_IDEA_LIB", JDK.parents[2] / "lib"))
PLUGIN = "cvs-plugin/src/com/intellij/cvsSupport2"
CORE = "cvs-core/src/com/intellij/cvsSupport2"

SERVICE_MANAGER = """
package com.intellij.openapi.components;
import java.util.HashMap;
import java.util.Map;
public class ServiceManager {
  private static final Map<Class<?>, Object> SERVICES = new HashMap<>();
  public static <T> void register(Class<T> type, T instance) { SERVICES.put(type, instance); }
  public static <T> T getService(Class<T> type) { return type.cast(SERVICES.get(type)); }
}
"""

CODE_STYLE = r"""
package com.intellij.application.options;
import com.intellij.psi.codeStyle.CodeStyleSettings;
public class CodeStyle {
  public static CodeStyleSettings getDefaultSettings() { return new CodeStyleSettings(); }
}
"""

CODE_STYLE_SERVICES = {
    "com/intellij/application/options/CodeStyle.java": CODE_STYLE,
    "com/intellij/psi/codeStyle/CodeStyleSettings.java": r"""
package com.intellij.psi.codeStyle;
public class CodeStyleSettings {
  public String getLineSeparator() { return "\n"; }
}
""",
}

STUBS = {
    **CODE_STYLE_SERVICES,
    "com/intellij/openapi/components/ServiceManager.java": SERVICE_MANAGER,
    "com/intellij/openapi/vfs/VirtualFile.java": """
package com.intellij.openapi.vfs;
import java.io.File;
public class VirtualFile {
  public final File file;
  public VirtualFile(File file) { this.file = file; }
  public String getPath() { return file.getPath(); }
  public boolean isDirectory() { return file.isDirectory(); }
}
""",
    "com/intellij/cvsSupport2/application/CvsEntriesManager.java": """
package com.intellij.cvsSupport2.application;
import java.io.File;
import com.intellij.cvsSupport2.connections.CvsConnectionSettings;
import com.intellij.cvsSupport2.application.CvsInfo;
import com.intellij.openapi.vfs.VirtualFile;
import org.netbeans.lib.cvsclient.admin.Entry;
public class CvsEntriesManager {
  private static final CvsEntriesManager INSTANCE = new CvsEntriesManager();
  public static CvsEntriesManager getInstance() { return INSTANCE; }
  public File checkout;
  public CvsConnectionSettings settings;
  public Entry getEntryFor(VirtualFile parent, String name) { return null; }
  public CvsConnectionSettings getCvsConnectionSettingsFor(File path) {
    return path.equals(checkout) ? settings : CvsInfo.getAbsentSettings();
  }
}
""",
    "com/intellij/cvsSupport2/util/CvsVfsUtil.java": """
package com.intellij.cvsSupport2.util;
import java.io.File;
import com.intellij.openapi.vfs.VirtualFile;
public class CvsVfsUtil {
  public static VirtualFile getParentFor(File file) { return new VirtualFile(file.getParentFile()); }
}
""",
}

JAVA = r"""
import java.io.File;
import java.nio.file.*;
import java.util.*;
import java.util.function.Consumer;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.config.*;
import com.intellij.cvsSupport2.connections.*;
import com.intellij.cvsSupport2.connections.local.LocalConnectionSettings;
import com.intellij.cvsSupport2.connections.login.CvsLoginWorker;
import com.intellij.cvsSupport2.connections.pserver.*;
import com.intellij.cvsSupport2.cvsoperations.common.LoginPerformer;
import com.intellij.cvsSupport2.cvsoperations.cvsAdd.AddFilesOperation;
import com.intellij.openapi.components.ServiceManager;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.util.ThreeState;
import org.netbeans.lib.cvsclient.command.KeywordSubstitution;
import org.netbeans.lib.cvsclient.connection.PServerPasswordScrambler;

public class RootConfigurationTest {
  private static final String FALLBACK = "synthetic-provider-value";
  private static final List<String> LOOKUPS = new ArrayList<>();
  private static int logins;

  static void equal(Object expected, Object actual, String context) {
    if (!Objects.equals(expected, actual)) {
      throw new AssertionError(context + " expected " + expected + ", got " + actual);
    }
  }

  static CvsRootConfiguration config(String root) {
    var result = new CvsRootConfiguration();
    result.CVS_ROOT = root;
    return result;
  }

  static PServerCvsSettings pserver(String root, String user, String host, int port, String repo, String password) {
    var settings = (PServerCvsSettings) config(root).createSettings();
    equal(user, settings.USER, root + " user");
    equal(host, settings.HOST, root + " host");
    equal(port, settings.PORT, root + " port");
    equal(repo, settings.REPOSITORY, root + " repository");
    equal(password, settings.PASSWORD, root + " password");
    return settings;
  }

  static void roots() {
    String prefix = ":pserver:user";
    pserver(prefix + ":fake@host:repo", "user", "host", 2401, "repo",
            PServerPasswordScrambler.getInstance().scramble("fake"));
    String[] suffixes = {"@host:repo", "@host:1234:repo", "@host:1234/repo",
                         "@host/repo", "@host:c:/repo", "@host/repo/"};
    String[] repos = {"repo", "repo", "/repo", "/repo", "c:/repo", "/repo"};
    int[] ports = {2401, 1234, 1234, 2401, 2401, 2401};
    List<String> expectedLookups = new ArrayList<>();
    for (int i = 0; i < suffixes.length; i++) {
      String root = prefix + suffixes[i];
      pserver(root, "user", "host", ports[i], repos[i], FALLBACK);
      expectedLookups.add(root);
    }
    for (String root : List.of("c:/repo", ":local:c:/repo")) {
      var local = (LocalConnectionSettings) config(root).createSettings();
      equal("c:/repo", local.REPOSITORY, root);
    }
    String proxyRoot = ":pserver;proxy=proxyhost;proxyport=8080:user@host/repo/";
    var proxy = pserver(proxyRoot, "user", "host", 2401, "/repo", FALLBACK);
    equal("proxyhost", proxy.PROXY_HOST, "proxy host");
    equal("8080", proxy.PROXY_PORT, "proxy port");
    equal(true, proxy.getProxySettings().USE_PROXY, "proxy enabled");
    equal("proxyhost", proxy.getProxySettings().PROXY_HOST, "configured proxy host");
    equal(8080, proxy.getProxySettings().PROXY_PORT, "configured numeric proxy port");
    expectedLookups.add(proxyRoot);

    String win = ":pserver;username=Username;hostname=Hostname:c:/cvs ";
    pserver(win, "Username", "Hostname", 2401, "c:/cvs", FALLBACK);
    expectedLookups.add(win);
    win = ":pserver;username=USER_NAME;password=FAKE;test;test=;hostname=HOST_NAME;port=1234;"
          + "proxy=PROXY_NAME;proxyport=PROXY_PORT_NUMBER;tunnel=TUNNEL;"
          + "proxyuser=FAKE_USER;proxypassword=FAKE_PROXY:REPOSITORY_PATH";
    var winProxy = pserver(win, "USER_NAME", "HOST_NAME", 1234, "REPOSITORY_PATH", "FAKE");
    equal("PROXY_NAME", winProxy.PROXY_HOST, "WinCVS proxy host");
    equal("PROXY_PORT_NUMBER", winProxy.PROXY_PORT, "WinCVS proxy port");

    win = ":pserver;username=user:host:/repository";
    var noProxy = pserver(win, "user", "host", 2401, "/repository", FALLBACK);
    equal(null, noProxy.PROXY_HOST, "WinCVS proxy host absent");
    equal(null, noProxy.PROXY_PORT, "WinCVS proxy port absent");
    expectedLookups.add(win);
    equal(expectedLookups, LOOKUPS, "provider fallbacks");
  }

  static void paths() {
    String[][] cases = {
      {"c:/Documents and Settings", "$userdir/.cvspass", "c:/Documents and Settings/.cvspass"},
      {"c:/Documents and Settings$", "$userdir/.cvspass", "c:/Documents and Settings$/.cvspass"},
      {"c:/Documents and Settings", "userdir/.cvspass", "userdir/.cvspass"},
    };
    String oldHome = System.getProperty("user.home");
    try {
      for (var sample : cases) {
        System.setProperty("user.home", sample[0].replace('/', File.separatorChar));
        equal(sample[2].replace('/', File.separatorChar),
              CvsApplicationLevelConfiguration.convertToIOFilePath(sample[1]), sample[1]);
      }
    } finally {
      System.setProperty("user.home", oldHome);
    }
  }

  static void different(CvsRootConfiguration original, String label, Consumer<CvsRootConfiguration> alter) {
    var copy = original.clone();
    alter.accept(copy);
    equal(false, original.equals(copy), label);
    equal(false, copy.equals(original), label + " symmetric");
  }

  static void configuration() {
    String raw = ":method:user@host:port:repository";
    var original = config(raw);
    var copy = original.clone();
    equal(raw, original.getCvsRootAsString(), "raw root");
    equal(original, copy, "clone equality");
    equal(original.hashCode(), copy.hashCode(), "clone hash");
    different(original, "CVS root", c -> c.CVS_ROOT = ":local:/other");
    different(original, "proxy", c -> c.PROXY_SETTINGS.USE_PROXY = true);
    different(original, "ext", c -> c.EXT_CONFIGURATION.CVS_RSH = "another-client");
    different(original, "ssh", c -> c.SSH_CONFIGURATION.USE_PPK = true);
    different(original, "ssh for ext", c -> c.SSH_FOR_EXT_CONFIGURATION.USE_PPK = true);
    different(original, "local", c -> c.LOCAL_CONFIGURATION.PATH_TO_CVS_CLIENT = "another-cvs");
    different(original, "revision", c -> c.DATE_OR_REVISION_SETTINGS.USE_BRANCH = true);
    copy.PATH_TO_WORKING_FOLDER = "another-workspace";
    equal(original, copy, "working folder excluded from equality");
    equal(original.hashCode(), copy.hashCode(), "working folder excluded from hash");
  }

  static void login(Path temp) throws Exception {
    var checkout = Files.createDirectory(temp.resolve("checkout"));
    var admin = Files.createDirectory(checkout.resolve("CVS"));
    String root = ":pserver:user@host:/repository";
    Files.writeString(admin.resolve("Root"), root + "\n");
    Files.writeString(admin.resolve("Repository"), "module\n");
    Files.writeString(admin.resolve("Entries"), "");
    var entries = CvsEntriesManager.getInstance();
    entries.checkout = checkout.toFile();
    entries.settings = config(root).createSettings();

    var operation = new AddFilesOperation();
    for (int i = 0; i < 10; i++) {
      Path file = Files.createFile(checkout.resolve("file" + i + ".txt"));
      // 分到两个 AddFileOperation，验证汇总根时也会去重。
      operation.addFile(new VirtualFile(file.toFile()), i % 2 == 0 ? null : KeywordSubstitution.BINARY);
    }
    equal(10, operation.getFilesToProcessCount(), "files to add");
    var roots = new HashSet<CvsEnvironment>();
    operation.appendSelfCvsRootProvider(roots);
    equal(1, roots.size(), "distinct add roots");
    equal(root, roots.iterator().next().getCvsRootAsString(), "login target");
    var performer = new LoginPerformer(null, new LinkedList<>(roots), e -> { throw new AssertionError(e); });
    equal(true, performer.loginAll(), "login result");
    equal(1, logins, "login count");
  }

  public static void main(String[] args) throws Exception {
    ServiceManager.register(CvsApplicationLevelConfiguration.class, new CvsApplicationLevelConfiguration());
    PServerLoginProvider.registerPasswordProvider(new PServerLoginProvider() {
      public String getScrambledPasswordForCvsRoot(String root) {
        LOOKUPS.add(root);
        return FALLBACK;
      }
      public CvsLoginWorker getLoginWorker(Project project, PServerCvsSettings settings) {
        return new CvsLoginWorker() {
          public ThreeState silentLogin(boolean forceCheck) { logins++; return ThreeState.YES; }
          public boolean promptForPassword() { throw new AssertionError("unexpected prompt"); }
          public void goOffline() { throw new AssertionError("unexpected offline"); }
        };
      }
    });
    switch (args[0]) {
      case "roots" -> roots();
      case "paths" -> paths();
      case "configuration" -> configuration();
      case "login" -> login(Path.of(args[1]));
      default -> throw new IllegalArgumentException(args[0]);
    }
    System.out.println("PASS " + args[0]);
  }
}
"""


def compile_fixture(tmp, sources, production):
    platform = IDE_LIB.parent / "plugins/platform-vcs-plugin/lib"
    cp = os.pathsep.join(map(str, (tmp, PROJECT / "build/classes/java/main",
                                  PROJECT / "build/resources/main", PROJECT / "lib/trilead-ssh2-build213.jar",
                                  IDE_LIB / "*", platform / "*", platform / "modules/*")))
    for name, code in sources.items():
        path = tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
    subprocess.run([JDK / "bin/javac", "--release", "17", "-encoding", "UTF-8",
                    "-cp", cp, "-d", tmp, *(tmp / name for name in sources),
                    *(SOURCE / path for path in production)], check=True)
    return cp


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cvs-root-test-") as temp:
        tmp = Path(temp)
        cp = compile_fixture(tmp, {**STUBS, "RootConfigurationTest.java": JAVA}, [
            f"{CORE}/connections/RootFormatter.java",
            f"{PLUGIN}/config/CvsApplicationLevelConfiguration.java",
            f"{PLUGIN}/config/CvsRootConfiguration.java",
            f"{PLUGIN}/connections/CvsRootOnFileSystem.java",
        ])
        for case in ("roots", "paths", "configuration", "login"):
            subprocess.run([JDK / "bin/java", f"-Duser.home={tmp}", "-cp", cp,
                            "RootConfigurationTest", case, tmp], timeout=30, check=True)
