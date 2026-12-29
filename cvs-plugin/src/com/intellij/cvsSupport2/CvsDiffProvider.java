/*
 * Copyright 2000-2009 JetBrains s.r.o.
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 * http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package com.intellij.cvsSupport2;

import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.changeBrowser.CvsBinaryContentRevision;
import com.intellij.cvsSupport2.changeBrowser.CvsContentRevision;
import com.intellij.cvsSupport2.connections.CvsConnectionSettings;
import com.intellij.cvsSupport2.cvsoperations.common.CvsExecutionEnvironment;
import com.intellij.cvsSupport2.cvsoperations.common.CvsOperation;
import com.intellij.cvsSupport2.cvsoperations.common.PostCvsActivity;
import com.intellij.cvsSupport2.cvsoperations.cvsErrors.ErrorMessagesProcessor;
import com.intellij.cvsSupport2.cvsoperations.cvsLog.RevisionStateOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsListenerWithProgress;
import com.intellij.cvsSupport2.cvsoperations.cvsMessages.CvsMessagesAdapter;
import com.intellij.cvsSupport2.cvsoperations.cvsStatus.RepositoryFileAccessOperation;
import com.intellij.cvsSupport2.cvsoperations.cvsStatus.RepositoryStatusOperation;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.RevisionOrDate;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.RevisionOrDateImpl;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.SimpleRevision;
import com.intellij.cvsSupport2.errorHandling.CvsProcessException;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.openapi.progress.ProgressManager;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vcs.changes.ContentRevision;
import com.intellij.openapi.vcs.diff.DiffProvider;
import com.intellij.openapi.vcs.diff.ItemLatestState;
import com.intellij.openapi.vcs.history.VcsRevisionNumber;
import com.intellij.openapi.vfs.LocalFileSystem;
import com.intellij.openapi.vfs.VirtualFile;
import org.jetbrains.annotations.Nullable;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.CommandAbortedException;
import org.netbeans.lib.cvsclient.command.status.StatusInformation;

import java.io.File;
import java.util.Set;

public class CvsDiffProvider implements DiffProvider{
  // 服务器只在对应修订未删除时给出这些状态，其余状态要再查修订本身（见 GNU CVS 的 classify.c）。
  private static final Set<String> LIVE_STATUSES = Set.of("Up-to-date", "Needs Checkout", "Needs Patch", "Locally Removed");
  private static final String DEAD_STATE = "dead";

  private final Project myProject;

  public CvsDiffProvider(final Project project) {
    myProject = project;
  }

  @Override
  public VcsRevisionNumber getCurrentRevision(VirtualFile file) {
    final Entry entry = CvsEntriesManager.getInstance().getEntryFor(file);
    final String revision = entry == null ? null : entry.getRevision();
    return revision == null ? null : new CvsRevisionNumber(revision);
  }

  @Nullable
  @Override
  public ItemLatestState getLastRevision(VirtualFile virtualFile) {
    //return getLastRevision(CvsVfsUtil.getFileFor(virtualFile));
    if (virtualFile.getParent() == null) {
      return null;
    }
    return getLastState(virtualFile.getParent(), virtualFile.getName());
  }

  @Override
  public ContentRevision createFileContent(final VcsRevisionNumber revisionNumber, VirtualFile selectedFile) {
    if ((revisionNumber instanceof CvsRevisionNumber)) {
      final CvsConnectionSettings settings = CvsEntriesManager.getInstance().getCvsConnectionSettingsFor(selectedFile.getParent());
      final File file = new File(CvsUtil.getModuleName(selectedFile));
      final File localFile = selectedFile.isInLocalFileSystem() ? new File(selectedFile.getPath()) : file;
      final CvsRevisionNumber cvsRevisionNumber = ((CvsRevisionNumber)revisionNumber);
      final RevisionOrDate versionInfo;
      if (cvsRevisionNumber.getDateOrRevision() != null) {
        versionInfo = RevisionOrDateImpl.createOn(cvsRevisionNumber.getDateOrRevision());
      }
      else {
        versionInfo = new SimpleRevision(cvsRevisionNumber.asString());
      }

      if (selectedFile.getFileType().isBinary()) {
        return new CvsBinaryContentRevision(file, localFile, versionInfo, settings, myProject);
      }
      else {
        return new CvsContentRevision(file, localFile, versionInfo, settings, myProject);
      }

    } else {
      return null;
    }
  }

  @Nullable
  @Override
  public ItemLatestState getLastRevision(FilePath filePath) {
    //return getLastRevision(filePath.getIOFile());
    VirtualFile parent = filePath.getVirtualFileParent();
    if (parent == null) {
      parent = LocalFileSystem.getInstance().refreshAndFindFileByIoFile(filePath.getParentPath().getIOFile());
    }
    if (parent != null) {
      return getLastState(parent, filePath.getName());
    }
    return null;
  }

  @Override
  public VcsRevisionNumber getLatestCommittedRevision(VirtualFile vcsRoot) {
    // todo
    return null;
  }

  /**
   * 查不出最新修订时返回 null，平台会显示加载失败。不能返回 HEAD：平台比较时会真的去取主干内容。
   */
  @Nullable
  private ItemLatestState getLastState(final VirtualFile parent, final String name) {
    final CvsEntriesManager entriesManager = CvsEntriesManager.getInstance();
    final Entry entry = entriesManager.getEntryFor(parent, name);
    if (entry == null || entry.isDirectory()) return null;

    final CvsConnectionSettings settings = entriesManager.getCvsConnectionSettingsFor(parent);
    final File repositoryFile = new File(entriesManager.getRepositoryFor(parent), name);
    final RepositoryStatusOperation statusOperation = new RepositoryStatusOperation(settings, repositoryFile, parent, entry);
    execute(statusOperation);
    final StatusInformation status = statusOperation.getStatus();
    if (status == null) return null;

    final String revision = status.getRepositoryRevision();
    if (revision.isEmpty()) {
      // 本地新增的文件也要确认，别人可能已经提交了同名文件。
      final RepositoryFileAccessOperation accessOperation = new RepositoryFileAccessOperation(settings, repositoryFile);
      execute(accessOperation);
      if (!accessOperation.isConclusive()) return null;
      return new ItemLatestState(new CvsRevisionNumber(entry.getRevision()), false, false);
    }
    if (LIVE_STATUSES.contains(status.getStatus())) {
      return new ItemLatestState(new CvsRevisionNumber(revision), true, false);
    }
    final RevisionStateOperation stateOperation = new RevisionStateOperation(settings, repositoryFile, revision);
    execute(stateOperation);
    final String state = stateOperation.getState();
    return state == null ? null : new ItemLatestState(new CvsRevisionNumber(revision), !DEAD_STATE.equals(state), false);
  }

  // 在调用线程上直接执行，不登录、不弹窗、不等待界面线程。命令是否正常完成由各操作自己记录。
  private void execute(final CvsOperation operation) {
    final CvsExecutionEnvironment environment = new CvsExecutionEnvironment(
      new CvsMessagesAdapter(), CvsListenerWithProgress.createOnProgress(), new ErrorMessagesProcessor(), PostCvsActivity.DEAF, myProject);
    try {
      operation.execute(environment, false);
    }
    catch (VcsException | CommandAbortedException | CvsProcessException e) {
      // 用户取消也会包装成 VcsException，不能当成普通失败。
      ProgressManager.checkCanceled();
    }
  }
}
