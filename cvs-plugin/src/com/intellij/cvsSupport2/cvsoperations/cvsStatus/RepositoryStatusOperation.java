package com.intellij.cvsSupport2.cvsoperations.cvsStatus;

import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.connections.CvsRootProvider;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import com.intellij.cvsSupport2.cvsoperations.common.LocalPathIndifferentOperation;
import com.intellij.cvsSupport2.cvsoperations.javacvsSpecificImpls.AdminReaderForLightFiles;
import com.intellij.cvsSupport2.cvsoperations.javacvsSpecificImpls.ConstantLocalFileReader;
import com.intellij.openapi.vfs.VirtualFile;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.Command;
import org.netbeans.lib.cvsclient.command.status.StatusCommand;
import org.netbeans.lib.cvsclient.command.status.StatusInformation;
import org.netbeans.lib.cvsclient.file.DirectoryObject;
import org.netbeans.lib.cvsclient.file.FileObject;
import org.netbeans.lib.cvsclient.file.ICvsFileSystem;
import org.netbeans.lib.cvsclient.file.ILocalFileReader;

import java.io.File;
import java.util.Collections;

/**
 * 对单个受控文件执行 cvs status，用来取仓库修订。不上传内容，不反映本地是否改动，也不改动工作副本。
 */
public class RepositoryStatusOperation extends LocalPathIndifferentOperation {
  private final File myRepositoryFile;
  private final File myLocalFile;
  private StatusInformation myStatus;
  private boolean mySuccessful;

  /**
   * @param repositoryFile 相对仓库根的路径
   * @param parent         文件所在的本地目录
   */
  public RepositoryStatusOperation(@NotNull CvsEnvironment environment,
                                   @NotNull File repositoryFile,
                                   @NotNull VirtualFile parent,
                                   @NotNull Entry entry) {
    super(new AdminReaderForLightFiles(Collections.singletonMap(repositoryFile, withoutLocalState(entry))) {
      @Override
      public String getStickyTagForDirectory(DirectoryObject directoryObject, ICvsFileSystem cvsFileSystem) {
        return CvsEntriesManager.getInstance().getStickyTagFor(parent);
      }
    }, environment);
    myRepositoryFile = repositoryFile;
    myLocalFile = new File(parent.getPath(), entry.getFileName());
  }

  /**
   * 条目来自共享缓存，改副本。时间栏里的合并冲突标记也算本地改动，CVS 1.11 会因此去读没有上传的正文。
   */
  private static Entry withoutLocalState(Entry entry) {
    final Entry copy = Entry.createEntryForLine(entry.toString());
    copy.parseConflictString(null);
    return copy;
  }

  @Override
  protected Command createCommand(CvsRootProvider root, CvsExecutionEnvironment cvsExecutionEnvironment) {
    final StatusCommand command = new StatusCommand();
    final String directory = "/" + myRepositoryFile.getParent().replace(File.separatorChar, '/');
    command.addFileObject(FileObject.createInstance(DirectoryObject.createInstance(directory), "/" + myRepositoryFile.getName()));
    return command;
  }

  @Override
  protected ILocalFileReader createLocalFileReader() {
    return myLocalFile.isFile() ? ConstantLocalFileReader.FOR_EXISTING_FILE : ConstantLocalFileReader.FOR_ABSENT_FILE;
  }

  @Override
  public void fileInfoGenerated(Object info) {
    super.fileInfoGenerated(info);
    if (info instanceof StatusInformation) {
      myStatus = (StatusInformation)info;
    }
  }

  @Override
  protected void commandCompleted(boolean successfully) {
    mySuccessful = successfully;
  }

  /**
   * @return 命令没有正常完成，或输出里没有 Repository revision 时为 null
   */
  @Nullable
  public StatusInformation getStatus() {
    return mySuccessful && myStatus != null && myStatus.getRepositoryRevision() != null ? myStatus : null;
  }

  @Override
  protected String getOperationName() {
    return "status";
  }

  @Override
  public boolean runInReadThread() {
    return false;
  }
}
