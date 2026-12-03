"""提取生产 getChanges/路径计划/232 scope 方法，验证嵌套扫描调度和边界。
Entries 与 ChangelistBuilder 使用替身；真实 IDE Changes 发布另见人工清单。
"""
import os,re,subprocess,tempfile
from pathlib import Path
ROOT=Path(os.environ.get('CVS_TEST_ROOT',Path(__file__).resolve().parents[4]))
s=(ROOT/'cvs-plugin/src/com/intellij/cvsSupport2/cvsstatuses/CvsChangeProvider.java').read_text()
def method(name):
 m=re.search(r'^  (?:public|private|protected|static) [^\n]*\b'+name+r'\(',s,re.M)
 assert m,name
 start=s.index('{',m.start());end=start+1;depth=1
 while depth:
  depth+=(s[end]=='{')-(s[end]=='}');end+=1
 return s[m.start():end]
methods='\n'.join(method(n) for n in ['getChanges','collapseNestedPaths','normalizeDirtyPath','addNormalizedPath','isCoveredByRecursivePath','getNestedCvsRoots','belongsToScope','containsSamePath'])
assert '!recursively && !belongsToScope(path, scope)' in s,'232 递归授权丢失'
assert 'if (myVcsManager.getVcsFor(path) != myVcs) return;' in s,'跨 VCS 边界未保护'
assert 'visitedDirectories.add(normalizeDirtyPath(path))' in s,'目录缺少去重'
HARNESS=r'''
import java.util.*;import java.nio.file.*;import java.lang.annotation.*;
public class ScopeTest {
 @Target({ElementType.TYPE_USE,ElementType.PARAMETER,ElementType.METHOD}) @interface NotNull {}
 static class Logger {boolean isDebugEnabled(){return false;}void debug(String s){}void warn(String s,Throwable t){}}
 static final Logger LOG=new Logger();
 static String vfs(Path p){return p.toAbsolutePath().normalize().toString().replace('\\','/');}
 static String norm(Path p){return p.toAbsolutePath().normalize().toString();}
 static Path base;
 static Path wc,wcSrc,nested,wc2,other,outside;
 record VirtualFile(String path){String getPath(){return path;}}
 record FilePath(String path){String getPath(){return path;}boolean isDirectory(){return true;}VirtualFile getVirtualFile(){return new VirtualFile(path);}}
 static class VfsUtilCore {static boolean isAncestor(VirtualFile a,VirtualFile b,boolean strict){Path pa=Path.of(a.path).toAbsolutePath().normalize(),pb=Path.of(b.path).toAbsolutePath().normalize();return !pa.equals(pb)&&pb.startsWith(pa);}}
 static class FileUtil {static boolean pathsEqual(String a,String b){return Path.of(a).toAbsolutePath().normalize().equals(Path.of(b).toAbsolutePath().normalize());}}
 static class ContainerUtil {static <T> HashSet<T> newHashSet(T[] a){return new HashSet<>(Arrays.asList(a));}}
 static class FindAllRootsHelper {static boolean isAtOrUnderAnyRoot(Path p,Collection<Path> roots){Path np=p.toAbsolutePath().normalize();return roots.stream().anyMatch(r->np.startsWith(r.toAbsolutePath().normalize()));}}
 static class VcsDirtyScope {List<FilePath> recursive;List<FilePath> files;
  VcsDirtyScope(){recursive=List.of(new FilePath(vfs(wc)),new FilePath(vfs(nested)));files=List.of(new FilePath(vfs(wcSrc)));}
  Collection<FilePath> getRecursivelyDirtyDirectories(){return recursive;}Collection<FilePath> getDirtyFiles(){return files;}Collection<FilePath> getDirtyFilesNoExpand(){return files;}
  boolean belongsTo(FilePath path){return false;} // 重现 232 明确 scope 根不属于自己的情形
 }
 static class ChangelistBuilder{} static class ProgressIndicator{} static class ChangeListManagerGate{} static class VcsException extends Exception{}
 final Object myVcs=new Object();
 static class Manager {VirtualFile[] getRootsUnderVcs(Object vcs){return new VirtualFile[]{new VirtualFile(vfs(wc)),new VirtualFile(vfs(nested)),new VirtualFile(vfs(other))};}}
 final Manager myVcsManager=new Manager();final Map<String,Integer> scanned=new LinkedHashMap<>();
 static List<Path> toPaths(Collection<VirtualFile> roots){return roots.stream().map(v->Path.of(v.path).toAbsolutePath().normalize()).toList();}
 void showBranchImOn(Object b,Object s,Object r){}void processFile(Object p,Object b,Object r,Object i){}
 void processEntriesIn(VirtualFile dir,VcsDirtyScope scope,ChangelistBuilder b,boolean recursive,Collection<VirtualFile> roots,Collection<Path> paths,ProgressIndicator progress,Set<String> visited){
  if(!visited.add(dir.path))return;scanned.merge(dir.path,1,Integer::sum);
  // 普通 Entries 只列 src；vendor/nested 不在 Entries，必须由真实 getChanges 另行调度。
  if(dir.path.equals(vfs(wc)))processEntriesIn(new VirtualFile(vfs(wcSrc)),scope,b,true,roots,paths,progress,visited);
 }
 METHODS
 public static void main(String[] args)throws Exception{
  base=Path.of(args[0]).toAbsolutePath().normalize();
  wc=base.resolve("wc");wcSrc=wc.resolve("src");nested=wc.resolve("vendor/nested");wc2=base.resolve("wc2");other=base.resolve("other");outside=base.resolve("outside");
  ScopeTest t=new ScopeTest();VcsDirtyScope scope=new VcsDirtyScope();
  if(!belongsToScope(new FilePath(vfs(wc)),scope)||!belongsToScope(new FilePath(vfs(wcSrc)),scope)||belongsToScope(new FilePath(vfs(outside)),scope))throw new AssertionError("232 scope");
  t.getChanges(scope,new ChangelistBuilder(),new ProgressIndicator(),new ChangeListManagerGate());
  if(!t.scanned.equals(Map.of(vfs(wc),1,vfs(wcSrc),1,vfs(nested),1)))throw new AssertionError(t.scanned);
  if(!collapseNestedPaths(List.of(vfs(wc),vfs(wcSrc),norm(wc),vfs(wc2))).equals(List.of(norm(wc),norm(wc2))))throw new AssertionError("前缀边界");
  System.out.println("Changes 调度：232 scope 根/显式目录/嵌套独立根/Entries 子目录/重叠去重/路径前缀：通过");
 }
}'''.replace('METHODS',methods)
with tempfile.TemporaryDirectory(prefix='cvs-scope-') as tmp:
 p=Path(tmp)/'ScopeTest.java';p.write_text(HARNESS,encoding='utf-8');java=Path(os.environ['JAVA_HOME'])/'bin'
 subprocess.run([str(java/'javac'),'--release','17','-encoding','UTF-8','-d',tmp,str(p)],check=True)
 subprocess.run([str(java/'java'),'-cp',tmp,'ScopeTest',tmp],check=True)
