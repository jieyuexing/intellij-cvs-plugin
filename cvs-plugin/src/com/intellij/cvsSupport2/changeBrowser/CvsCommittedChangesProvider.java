// Copyright 2000-2020 JetBrains s.r.o. Use of this source code is governed by the Apache 2.0 license that can be found in the LICENSE file.
package com.intellij.cvsSupport2.changeBrowser;

import com.intellij.CvsBundle;
import com.intellij.cvsSupport2.CvsUtil;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.openapi.cvsIntegration.CvsResult;
import com.intellij.openapi.diagnostic.Logger;
import com.intellij.openapi.progress.ProcessCanceledException;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.util.Pair;
import com.intellij.openapi.util.Ref;
import com.intellij.openapi.util.Trinity;
import com.intellij.openapi.vcs.CachingCommittedChangesProvider;
import com.intellij.openapi.vcs.ChangeListColumn;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vcs.ProjectLevelVcsManager;
import com.intellij.openapi.vcs.RepositoryLocation;
import com.intellij.openapi.vcs.VcsException;
import com.intellij.openapi.vcs.actions.VcsContextFactory;
import com.intellij.cvsSupport2.util.CvsValidParent;
import com.intellij.openapi.vcs.changes.committed.RepositoryLocationGroup;
import com.intellij.openapi.vcs.changes.committed.VcsCommittedListsZipper;
import com.intellij.openapi.vcs.changes.committed.VcsCommittedListsZipperAdapter;
import com.intellij.openapi.vcs.history.VcsRevisionNumber;
import com.intellij.openapi.vcs.versionBrowser.ChangeBrowserSettings;
import com.intellij.openapi.vcs.versionBrowser.ChangesBrowserSettingsEditor;
import com.intellij.openapi.vcs.versionBrowser.CommittedChangeList;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.util.AsynchConsumer;
import gnu.trove.TObjectLongHashMap;
import java.io.DataInput;
import java.io.DataOutput;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Calendar;
import java.util.Collection;
import java.util.Collections;
import java.util.Date;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.stream.Collectors;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
import org.netbeans.lib.cvsclient.admin.AdminUtils;
import org.netbeans.lib.cvsclient.admin.Entries;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.log.Revision;

public class CvsCommittedChangesProvider implements CachingCommittedChangesProvider<CvsChangeList, ChangeBrowserSettings> {
  private static final Logger LOG = Logger.getInstance(CvsCommittedChangesProvider.class);
  private static final String CHANGES_CACHE_FILE = "com.intellij.openapi.vcs.changes.committed.ChangesCacheFile";

  private final Project myProject;

  public CvsCommittedChangesProvider(Project project) {
    myProject = project;
  }

  @NotNull
  @Override
  public ChangesBrowserSettingsEditor<ChangeBrowserSettings> createFilterUI(boolean showDateFilter) {
    return new CvsVersionFilterComponent(showDateFilter);
  }

  @Override
  @Nullable
  public VcsCommittedListsZipper getZipper() {
    return new MyZipper();
  }

  private static class MyZipper extends VcsCommittedListsZipperAdapter {
    private long lastNumber = 1;
    private final TObjectLongHashMap<CommittedChangeListKey> numberCache = new TObjectLongHashMap<>();

    private MyZipper() {
      super(new GroupCreator() {
        @Override
        public Object createKey(final RepositoryLocation location) {
          final CvsRepositoryLocation cvsLocation = (CvsRepositoryLocation) location;
          return cvsLocation.getEnvironment().getRepository();
        }

        @Override
        public RepositoryLocationGroup createGroup(final Object key, final Collection<RepositoryLocation> locations) {
          final RepositoryLocationGroup group = new RepositoryLocationGroup((String) key);
          for (RepositoryLocation location : locations) {
            group.add(location);
          }
          return group;
        }
      });
    }

    @Override
    public long getNumber(@NotNull CommittedChangeList list) {
      final long time = list.getCommitDate().getTime();
      final Long roundedTime = Long.valueOf(time - (time % CvsChangeList.SUITABLE_DIFF));
      final CommittedChangeListKey key = new CommittedChangeListKey(list.getCommitterName(), roundedTime, list.getComment());
      final long number = numberCache.get(key);
      if (number == 0) {
        numberCache.put(key, lastNumber);
        return lastNumber++;
      }
      return number;
    }
  }

  private static class CommittedChangeListKey extends Trinity<String, Long, String> {

    CommittedChangeListKey(String name, Long commitDate, String comment) {
      super(name, commitDate, comment);
    }
  }

  @Override
  @Nullable
  public CvsRepositoryLocation getLocationFor(@NotNull FilePath root) {
    if (!CvsUtil.fileIsUnderCvs(root.getIOFile())) {
      return null;
    }
    final VirtualFile rootDir = root.isDirectory() ? root.getVirtualFile() : root.getVirtualFileParent();
    final String module = CvsUtil.getModuleName(root);
    final CvsEnvironment connectionSettings = CvsEntriesManager.getInstance().getCvsConnectionSettingsFor(rootDir);
    return new CvsRepositoryLocation(root.getVirtualFile(), connectionSettings, module);
  }

  @Override
  public ChangeListColumn @NotNull [] getColumns() {
    return new ChangeListColumn[] { ChangeListColumn.DATE, ChangeListColumn.NAME, ChangeListColumn.DESCRIPTION, BRANCH_COLUMN };
  }

  @Override
  public int getUnlimitedCountValue() {
    return 0;
  }

  @Nullable
  @Override
  public Pair<CvsChangeList, FilePath> getOneList(@NotNull VirtualFile file, VcsRevisionNumber number) throws VcsException {
    final File ioFile = new File(file.getPath());
    final FilePath filePath = VcsContextFactory.SERVICE.getInstance().createFilePathOn(ioFile);
    final VirtualFile vcsRoot = ProjectLevelVcsManager.getInstance(myProject).getVcsRootFor(filePath);
    final CvsRepositoryLocation cvsLocation = getLocationFor(filePath);
    if (cvsLocation == null) return null;
    final String module = CvsUtil.getModuleName(vcsRoot);
    final CvsEnvironment connectionSettings = cvsLocation.getEnvironment();
    if (connectionSettings.isOffline()) {
      return null;
    }
    final CvsChangeListsBuilder builder = new CvsChangeListsBuilder(module, connectionSettings, myProject, vcsRoot);

    final Ref<CvsChangeList> result = new Ref<>();
    // 连同分支基点一起查，才能分清是修改还是在分支上新建
    final CvsRevisionNumber branchPoint = CvsChangeListsBuilder.getBranchPoint(new CvsRevisionNumber(number.asString()));
    final LoadHistoryOperation operation = new LoadHistoryOperation(connectionSettings, wrapper -> {
      CvsChangeListsBuilder.markFirstBranchChanges(wrapper);
      for (Revision revision : wrapper.getRevisions()) {
        if (number.asString().equals(revision.getNumber().trim())) {
          result.set(builder.addRevision(new RevisionWrapper(wrapper.getFile(), revision, null)));
        }
      }
    }, cvsLocation.getModuleName(), branchPoint == null ? new String[]{number.asString()}
                                                        : new String[]{number.asString(), branchPoint.asString()});
    final CvsResult executionResult = operation.run(myProject);

    if (executionResult.isCanceled()) {
      throw new ProcessCanceledException();
    }
    else if (executionResult.hasErrors()) {
      throw executionResult.composeError();
    }
    if (result.isNull()) {
      return null;
    }
    final Date commitDate = result.get().getCommitDate();
    final CvsEnvironment rootConnectionSettings = CvsEntriesManager.getInstance().getCvsConnectionSettingsFor(vcsRoot);
    final long t = commitDate.getTime();
    final Date dateFrom = new Date(t - CvsChangeList.SUITABLE_DIFF);
    final Date dateTo = new Date(t + CvsChangeList.SUITABLE_DIFF);

    final LoadHistoryOperation operation2 =
      new LoadHistoryOperation(rootConnectionSettings, module, dateFrom, dateTo, wrapper -> {
        final List<RevisionWrapper> wrappers = builder.revisionWrappersFromLog(wrapper);
        if (wrappers != null) {
          for (RevisionWrapper revisionWrapper : wrappers) {
            if (result.get().containsFileRevision(revisionWrapper)) {
              // otherwise a new change list will be created because the old change list already contains this file.
              continue;
            }
            builder.addRevision(revisionWrapper);
          }
        }
      });
    final CvsResult cvsResult = operation2.run(myProject);
    if (cvsResult.hasErrors()) {
      throw cvsResult.composeError();
    }
    return Pair.create(result.get(), filePath);
  }

  @NotNull
  @Override
  public List<CvsChangeList> getCommittedChanges(ChangeBrowserSettings settings, @NotNull RepositoryLocation location, int maxCount)
    throws VcsException {
    final CvsRepositoryLocation cvsLocation = (CvsRepositoryLocation)location;
    final String module = cvsLocation.getModuleName();
    final VirtualFile rootFile = cvsLocation.getRootFile();
    return loadCommittedChanges(settings, module, cvsLocation.getEnvironment(), rootFile);
  }

  @Override
  public void loadCommittedChanges(ChangeBrowserSettings settings,
                                   @NotNull RepositoryLocation location,
                                   int maxCount,
                                   @NotNull AsynchConsumer<? super CommittedChangeList> consumer) throws VcsException {
    try {
      final CvsRepositoryLocation cvsLocation = (CvsRepositoryLocation)location;
      final String module = cvsLocation.getModuleName();
      final CvsEnvironment connectionSettings = cvsLocation.getEnvironment();
      if (connectionSettings.isOffline()) {
        return;
      }
      final CvsChangeListsBuilder builder = new CvsChangeListsBuilder(module, connectionSettings, myProject, cvsLocation.getRootFile());
      final Date dateTo = settings.getDateBeforeFilter();
      Date dateFrom = settings.getDateAfterFilter();
      if (dateFrom == null) {
        final Calendar calendar = Calendar.getInstance();
        calendar.set(1970, Calendar.MARCH, 2);
        dateFrom = calendar.getTime();
      }
      final ChangeBrowserSettings.Filter filter = settings.createFilter();
      final Set<CvsChangeList> controlSet = new HashSet<>();
      final LoadHistoryOperation operation =
        new LoadHistoryOperation(connectionSettings, module, dateFrom, dateTo, wrapper -> {
          final List<RevisionWrapper> wrappers = builder.revisionWrappersFromLog(wrapper);
          if (wrappers != null) {
            for (RevisionWrapper revisionWrapper : wrappers) {
              final CvsChangeList changeList = builder.addRevision(revisionWrapper);
              if (controlSet.contains(changeList)) continue;
              controlSet.add(changeList);
              if (filter.accepts(changeList)) {
                consumer.consume(changeList);
              }
            }
          }
        });
      final CvsResult executionResult = operation.run(myProject);

      if (executionResult.isCanceled()) {
        throw new ProcessCanceledException();
      }
      else if (executionResult.hasErrors()) {
        throw executionResult.composeError();
      }
    }
    finally {
      consumer.finished();
    }
  }

  @NotNull
  private List<CvsChangeList> loadCommittedChanges(final ChangeBrowserSettings settings,
                                                   final String module,
                                                   CvsEnvironment connectionSettings,
                                                   final VirtualFile rootFile) throws VcsException {
    if (connectionSettings.isOffline()) {
      return Collections.emptyList();
    }
    final CvsChangeListsBuilder builder = new CvsChangeListsBuilder(module, connectionSettings, myProject, rootFile);
    final Date dateTo = settings.getDateBeforeFilter();
    Date dateFrom = settings.getDateAfterFilter();
    if (dateFrom == null) {
      final Calendar calendar = Calendar.getInstance();
      calendar.set(1970, Calendar.MARCH, 2);
      dateFrom = calendar.getTime();
    }
    final LoadHistoryOperation operation =
      new LoadHistoryOperation(connectionSettings, module, dateFrom, dateTo, logInformationWrapper -> builder.add(logInformationWrapper));
    final CvsResult executionResult = operation.run(myProject);

    if (executionResult.isCanceled()) {
      throw new ProcessCanceledException();
    }
    else if (executionResult.hasErrors()) {
      throw executionResult.composeError();
    }
    else {
      final List<CvsChangeList> versions = builder.getVersions();
      settings.filterChanges(versions);
      return versions;
    }
  }

  @Override
  public int getFormatVersion() {
    return 3;
  }

  @Override
  public void writeChangeList(@NotNull DataOutput stream, @NotNull CvsChangeList list) throws IOException {
    list.writeToStream(stream);
  }

  @NotNull
  @Override
  public CvsChangeList readChangeList(@NotNull RepositoryLocation location, @NotNull DataInput stream) throws IOException {
    final CvsRepositoryLocation cvsLocation = (CvsRepositoryLocation)location;
    final CvsChangeList changeList = new CvsChangeList(myProject, cvsLocation.getEnvironment(), cvsLocation.getRootFile(), stream);
    if (isRefreshingIncoming()) changeList.setIncomingRefreshProvider(this);
    return changeList;
  }

  /**
   * 平台刷新 Incoming 时读入的提交只供这次刷新判断，不会交给界面。平台出错时不通知刷新结束，所以每次读取都看调用栈：
   * 只看紧邻的 ChangesCacheFile 各层里有没有 refreshIncomingChanges，认不出就按普通读取处理。
   */
  private static boolean isRefreshingIncoming() {
    return StackWalker.getInstance().walk(frames -> frames
      .dropWhile(frame -> frame.getClassName().equals(CvsCommittedChangesProvider.class.getName()))
      .takeWhile(frame -> frame.getClassName().startsWith(CHANGES_CACHE_FILE))
      .anyMatch(frame -> frame.getMethodName().equals("refreshIncomingChanges")));
  }

  @Override
  public boolean isMaxCountSupported() {
    return false;
  }

  @Override
  public boolean refreshCacheByNumber() {
    return false;
  }

  @Override
  public String getChangelistTitle() {
    return null;
  }

  @Override
  public boolean isChangeLocallyAvailable(@NotNull FilePath filePath,
                                          @Nullable VcsRevisionNumber localRevision,
                                          @NotNull VcsRevisionNumber changeRevision,
                                          @NotNull CvsChangeList changeList) {
    if (localRevision instanceof CvsRevisionNumber && changeRevision instanceof CvsRevisionNumber) {
      final CvsRevisionNumber cvsLocalRevision = (CvsRevisionNumber)localRevision;
      final CvsRevisionNumber cvsChangeRevision = (CvsRevisionNumber)changeRevision;
      final int[] localSubRevisions = cvsLocalRevision.getSubRevisions();
      final int[] changeSubRevisions = cvsChangeRevision.getSubRevisions();
      if (localSubRevisions != null && changeSubRevisions != null) {
        if (localSubRevisions.length != changeSubRevisions.length) {
          // 分支副本停在分支基点时，分支上的修订仍待更新。标签是否一致由下面的 isDifferentBranch 判断。
          final boolean atBranchPoint = changeList.getBranch() != null &&
                                        cvsChangeRevision.removeTailVersions(2).equals(cvsLocalRevision);
          // local is trunk, change is branch / vice versa
          if (!atBranchPoint) return true;
        }
        for(int i=2; i<localSubRevisions.length; i += 2) {
          if (localSubRevisions [i] != changeSubRevisions [i]) {
            // local is one branch, change is a different branch
            return true;
          }
        }
      }
    }

    if (localRevision == null && changeList.isDeletedOnBranchStart(filePath) && !mayHaveEntry(filePath.getIOFile())) {
      // 本地既没有文件也没有条目，删除已经生效
      return true;
    }
    return isDifferentBranch(filePath, changeList) || (localRevision != null && localRevision.compareTo(changeRevision) >= 0);
  }

  /**
   * 清除后的提示不会再出现，所以拿不准时都算还有条目。只在 CVS/Entries 和 Entries.Log 的原文里找文件名，不依赖格式和编码。
   * 目录不在时看上级是否还登记着它：更新时清理掉的空目录没有登记，只是被移走的目录还有。
   */
  private static boolean mayHaveEntry(@NotNull File file) {
    final File directory = file.getParentFile();
    if (directory == null) return true;
    if (Files.notExists(directory.toPath())) return mayHaveEntry(directory);
    final Pattern entry = Pattern.compile(
      Arrays.stream(file.getName().split("[^\\p{ASCII}]+", -1)).map(Pattern::quote).collect(Collectors.joining("[^/]+", "/", "/")),
      Pattern.CASE_INSENSITIVE);
    try {
      synchronized (Entries.class) {
        // CVS 把 Entries.Log 并入 Entries 后才删除它，先读它才不会两边都错过
        final Path log = AdminUtils.createEntriesDotLogFile(directory).toPath();
        return !Files.notExists(log) && entry.matcher(Files.readString(log, StandardCharsets.ISO_8859_1)).find() ||
               entry.matcher(Files.readString(AdminUtils.createEntriesFile(directory).toPath(), StandardCharsets.ISO_8859_1)).find();
      }
    }
    catch (IOException e) {
      LOG.info(e);
      return true;
    }
  }

  private static boolean isDifferentBranch(@NotNull FilePath filePath, final CvsChangeList changeList) {
    final String localTag;
    final CvsEntriesManager cvsEntriesManager = CvsEntriesManager.getInstance();
    final VirtualFile parent = filePath.getVirtualFileParent();
    if (parent != null) {
      final Entry entry = cvsEntriesManager.getEntryFor(parent, filePath.getName());
      if (entry != null) {
        localTag = entry.getStickyTag();
      }
      else {
        localTag = getDirectoryTag(parent);
      }
    }
    else {
      final VirtualFile validParent = CvsValidParent.find(filePath);
      if (validParent == null) return false;
      localTag = getDirectoryTag(validParent);
    }
    final String remoteTag = changeList.getBranch();
    if (!Objects.equals(localTag, remoteTag)) {
      if (LOG.isDebugEnabled()) LOG.info(filePath + ": local tag " + localTag + ", remote tag " + remoteTag);
      return true;
    }
    return false;
  }

  @Nullable
  private static String getDirectoryTag(@NotNull final VirtualFile parent) {
    final String dirTag = CvsEntriesManager.getInstance().getCvsInfoFor(parent).getStickyTag();
    if (dirTag == null || !CvsUtil.isNonDateTag(dirTag)) return null;
    return dirTag.substring(1);
  }

  @Override
  public boolean refreshIncomingWithCommitted() {
    return true;
  }

  private final ChangeListColumn<CvsChangeList> BRANCH_COLUMN = new ChangeListColumn<CvsChangeList>() {
    @Override
    public String getTitle() {
      return CvsBundle.message("changelist.column.branch");
    }

    @Override
    public Object getValue(final CvsChangeList changeList) {
      final String branch = changeList.getBranch();
      return branch == null ? "HEAD" : branch;
    }
  };
}
