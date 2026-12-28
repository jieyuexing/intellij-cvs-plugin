// Copyright 2000-2026 JetBrains s.r.o. and contributors. Use of this source code is governed by the Apache 2.0 license that can be found in the LICENSE file.
package com.intellij.cvsSupport2.actions.merge;

import com.intellij.CvsBundle;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.cvsoperations.cvsContent.GetFileContentOperation;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.SimpleRevision;
import com.intellij.cvsSupport2.errorHandling.CannotFindCvsRootException;
import com.intellij.cvsSupport2.util.CvsVfsUtil;
import com.intellij.diff.DiffContentFactory;
import com.intellij.diff.DiffDialogHints;
import com.intellij.diff.DiffManager;
import com.intellij.diff.chains.DiffRequestProducer;
import com.intellij.diff.chains.SimpleDiffRequestChain;
import com.intellij.diff.requests.DiffRequest;
import com.intellij.diff.requests.ErrorDiffRequest;
import com.intellij.diff.requests.SimpleDiffRequest;
import com.intellij.diff.util.DiffUserDataKeys;
import com.intellij.openapi.cvsIntegration.CvsResult;
import com.intellij.openapi.diagnostic.Logger;
import com.intellij.openapi.progress.ProcessCanceledException;
import com.intellij.openapi.progress.ProgressIndicator;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.util.UserDataHolder;
import com.intellij.openapi.util.io.FileUtil;
import com.intellij.openapi.util.text.StringUtil;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vfs.VirtualFile;
import org.jetbrains.annotations.NotNull;
import org.netbeans.lib.cvsclient.admin.Entry;

import java.util.List;

/**
 * 用只读三栏对比展示 CVS 已自动合并的文件，不改工作文件和 CVS 管理文件。
 */
final class CleanMergeDiffProducer implements DiffRequestProducer {
  private static final Logger LOG = Logger.getInstance(CleanMergeDiffProducer.class);
  private final Project myProject;
  private final VirtualFile myFile;

  private CleanMergeDiffProducer(Project project, VirtualFile file) {
    myProject = project;
    myFile = file;
  }

  static void showDiff(Project project, List<VirtualFile> files) {
    if (files.isEmpty()) return;
    final List<CleanMergeDiffProducer> producers = files.stream().map(file -> new CleanMergeDiffProducer(project, file)).toList();
    DiffManager.getInstance().showDiff(project, SimpleDiffRequestChain.fromProducers(producers), DiffDialogHints.DEFAULT);
  }

  @Override
  public @NotNull String getName() {
    return myFile.getPresentableUrl();
  }

  @Override
  public @NotNull DiffRequest process(@NotNull UserDataHolder context, @NotNull ProgressIndicator indicator) {
    try {
      return createRequest(indicator);
    }
    catch (ProcessCanceledException e) {
      throw e;
    }
    catch (Exception e) {
      // 合并视图不捕获加载异常。返回错误请求后，其他文件仍可查看。
      LOG.info(e);
      return new ErrorDiffRequest(this, e);
    }
  }

  private DiffRequest createRequest(ProgressIndicator indicator) throws Exception {
    final String name = myFile.getName();
    final String originalRevision = CvsUtil.getOriginalRevisionForFile(myFile);
    if (StringUtil.isEmpty(originalRevision)) {
      throw new VcsException(CvsBundle.message("error.merge.original.revision.missing", name));
    }
    final byte[] local = CvsUtil.getStoredContentForFile(myFile, originalRevision);
    if (local == null) {
      throw new VcsException(CvsBundle.message("error.merge.backup.missing", name, originalRevision));
    }
    final Entry entry = CvsEntriesManager.getInstance().getEntryFor(myFile);
    if (entry == null) {
      throw new VcsException(CvsBundle.message("error.merge.repository.revision.missing", name));
    }
    final String revision = entry.getRevision();
    final byte[] merged = FileUtil.loadFileBytes(CvsVfsUtil.getFileFor(myFile));
    final byte[] repository = loadRepositoryContent(revision, indicator);

    final DiffContentFactory contents = DiffContentFactory.getInstance();
    final SimpleDiffRequest request = new SimpleDiffRequest(
      getName(),
      contents.createFromBytes(myProject, local, myFile),
      contents.createFromBytes(myProject, merged, myFile),
      contents.createFromBytes(myProject, repository, myFile),
      CvsBundle.message("diff.title.local.before.merge", originalRevision),
      CvsBundle.message("diff.title.merged.working.file"),
      CvsBundle.message("diff.title.repository.revision", revision));
    request.putUserData(DiffUserDataKeys.THREESIDE_DIFF_COLORS_MODE, DiffUserDataKeys.ThreeSideDiffColors.MERGE_RESULT);
    return request;
  }

  private byte[] loadRepositoryContent(String revision, ProgressIndicator indicator) throws VcsException, CannotFindCvsRootException {
    final byte[] cached = CvsUtil.getCachedStoredContent(myFile.getParent(), myFile.getName(), revision);
    if (cached != null) return cached;

    final GetFileContentOperation operation = GetFileContentOperation.createForFile(myFile, new SimpleRevision(revision));
    if (operation.getRoot().isOffline()) {
      throw new VcsException(CvsBundle.message("error.merge.repository.content.offline", myFile.getName(), revision));
    }
    final CvsResult result = CvsVcs2.executeQuietOperation(
      CvsBundle.message("operation.name.get.file.content"), operation, myProject).getResult();
    indicator.checkCanceled();
    if (result.isCanceled()) {
      throw new VcsException(CvsBundle.message("error.merge.repository.content.canceled", myFile.getName(), revision));
    }
    final byte[] content = operation.tryGetFileBytes();
    final List<VcsException> errors = result.getErrors();
    if (!errors.isEmpty() || content == null) {
      final String details = errors.isEmpty() ? "" : StringUtil.notNullize(errors.get(0).getMessage());
      throw new VcsException(CvsBundle.message("error.merge.repository.content.unavailable", myFile.getName(), revision, details).trim());
    }
    return content;
  }
}
