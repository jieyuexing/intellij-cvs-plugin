package com.intellij.cvsSupport2.cvsoperations.cvsStatus;

import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.connections.CvsRootProvider;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import com.intellij.cvsSupport2.cvsoperations.common.LocalPathIndifferentOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsLog.RlogCommand;
import org.jetbrains.annotations.NotNull;
import org.netbeans.lib.cvsclient.command.Command;
import org.netbeans.lib.cvsclient.command.log.LogInformation;

import java.io.File;

/**
 * cvs status 报告“No revision control file”时，服务器没有权限读修订文件和文件确实不存在的输出完全一样。
 * 这里用 rlog 区分：读得到文件时给出日志；文件不存在时报找不到模块；读不了时正常结束但没有日志。
 */
public class RepositoryFileAccessOperation extends LocalPathIndifferentOperation {
  private static final String NOT_FOUND = "cannot find module";

  private final String myRepositoryPath;
  private boolean mySuccessful;
  private boolean myLogReceived;
  private boolean myNotFound;

  /**
   * @param repositoryFile 相对仓库根的路径
   */
  public RepositoryFileAccessOperation(@NotNull CvsEnvironment environment, @NotNull File repositoryFile) {
    super(environment);
    myRepositoryPath = repositoryFile.getPath().replace(File.separatorChar, '/');
  }

  @Override
  protected Command createCommand(CvsRootProvider root, CvsExecutionEnvironment cvsExecutionEnvironment) {
    final RlogCommand command = new RlogCommand();
    command.setModuleName(myRepositoryPath);
    command.setNoTags(true);
    command.setSuppressEmptyHeaders(false);
    return command;
  }

  @Override
  public void fileInfoGenerated(Object info) {
    super.fileInfoGenerated(info);
    myLogReceived |= info instanceof LogInformation;
  }

  @Override
  public void messageSent(String message, byte[] byteMessage, boolean error, boolean tagged) {
    super.messageSent(message, byteMessage, error, tagged);
    myNotFound |= error && message.contains(NOT_FOUND);
  }

  @Override
  protected void commandCompleted(boolean successfully) {
    mySuccessful = successfully;
  }

  /**
   * @return 能确认修订文件读得到，或确实不存在
   */
  public boolean isConclusive() {
    return mySuccessful ? myLogReceived : myNotFound;
  }

  @Override
  protected String getOperationName() {
    return "rlog";
  }

  @Override
  public boolean runInReadThread() {
    return false;
  }
}
