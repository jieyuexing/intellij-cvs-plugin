package com.intellij.cvsSupport2.cvsoperations.cvsLog;

import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.connections.CvsRootProvider;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
import org.netbeans.lib.cvsclient.command.Command;
import org.netbeans.lib.cvsclient.command.log.LogCommand;
import org.netbeans.lib.cvsclient.command.log.LogInformation;
import org.netbeans.lib.cvsclient.command.log.Revision;

import java.io.File;

/**
 * 查单个修订的 state，用来判断该修订是不是删除。
 */
public class RevisionStateOperation extends LocalPathIndifferentLogOperation {
  private final String myRevision;
  private boolean mySuccessful;

  /**
   * @param repositoryFile 相对仓库根的路径
   */
  public RevisionStateOperation(@NotNull CvsEnvironment environment, @NotNull File repositoryFile, @NotNull String revision) {
    super(environment);
    myRevision = revision;
    addFile(repositoryFile);
  }

  @Override
  protected Command createCommand(CvsRootProvider root, CvsExecutionEnvironment cvsExecutionEnvironment) {
    final LogCommand command = (LogCommand)super.createCommand(root, cvsExecutionEnvironment);
    command.setRevisionFilter(myRevision);
    return command;
  }

  @Override
  protected void commandCompleted(boolean successfully) {
    mySuccessful = successfully;
  }

  /**
   * @return 命令没有正常完成，或输出里没有这个修订时为 null
   */
  @Nullable
  public String getState() {
    final LogInformation log = mySuccessful ? getFirstLogInformation() : null;
    final Revision revision = log == null ? null : log.getRevision(myRevision);
    return revision == null ? null : revision.getState();
  }
}
