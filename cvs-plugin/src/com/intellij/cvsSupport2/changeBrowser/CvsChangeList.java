// Copyright 2000-2019 JetBrains s.r.o. Use of this source code is governed by the Apache 2.0 license that can be found in the LICENSE file.

package com.intellij.cvsSupport2.changeBrowser;

import com.intellij.cvsSupport2.CvsVcs2;
import com.intellij.cvsSupport2.application.CvsEntriesManager;
import com.intellij.cvsSupport2.connections.CvsEnvironment;
import com.intellij.cvsSupport2.cvsoperations.dateOrRevision.SimpleRevision;
import com.intellij.cvsSupport2.history.CvsRevisionNumber;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.util.text.StringUtil;
import com.intellij.openapi.vcs.AbstractVcs;
import com.intellij.openapi.vcs.FilePath;
import com.intellij.openapi.vcs.FileStatus;
import com.intellij.openapi.vcs.LocalFilePath;
import com.intellij.openapi.vcs.changes.Change;
import com.intellij.openapi.vcs.changes.ContentRevision;
import com.intellij.openapi.vcs.versionBrowser.CommittedChangeList;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.util.ArrayUtilRt;
import com.intellij.util.io.IOUtil;
import org.jetbrains.annotations.NonNls;
import org.jetbrains.annotations.NotNull;
import org.jetbrains.annotations.Nullable;
import org.netbeans.lib.cvsclient.admin.Entry;
import org.netbeans.lib.cvsclient.command.log.Revision;

import java.io.DataInput;
import java.io.DataOutput;
import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Date;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

public class CvsChangeList implements CommittedChangeList {
  private long myDate;
  private long myFinishDate;

  private long myNumber;
  @NotNull private String myDescription;

  private final VirtualFile myRootFile;
  private String myRootPath;

  private final List<RevisionWrapper> myRevisions = new ArrayList<>();
  private final Set<String> myFiles = new HashSet<>(4);

  private String myUser;
  public static final int SUITABLE_DIFF = 2 * 60 * 1000;
  private final CvsEnvironment myEnvironment;
  private final Project myProject;
  private List<Change> myChanges;
  private final Set<FilePath> myDeletedOnBranchStart = new HashSet<>();
  // 只有平台刷新 Incoming 时读入的列表才有
  @Nullable private CvsCommittedChangesProvider myIncomingRefreshProvider;
  @NonNls private static final String EXP_STATE = "Exp";
  @NonNls private static final String ADDED_STATE = "added";
  @NonNls public static final String DEAD_STATE = "dead";
  // 已有文件在分支上的首次修改，由 CvsChangeListsBuilder 标记并存入缓存。旧版本不认识它，仍按新增显示。
  @NonNls static final String FIRST_BRANCH_CHANGE_STATE = "first branch change";


  public CvsChangeList(final Project project,
                       final CvsEnvironment environment,
                       @Nullable final VirtualFile rootFile,
                       final long number,
                       @NotNull final String description,
                       final long date,
                       String user,
                       String rootPath) {
    myRootFile = rootFile;
    myDate = date;
    myFinishDate = date;
    myNumber = number;
    myDescription = description;
    myUser = user;
    myRootPath = rootPath;
    myEnvironment = environment;
    myProject = project;
  }

  public CvsChangeList(final Project project,
                       final CvsEnvironment environment,
                       @Nullable final VirtualFile rootFile,
                       @NotNull DataInput stream) throws IOException {
    myProject = project;
    myEnvironment = environment;
    myRootFile = rootFile;
    readFromStream(stream);
  }

  @Override
  public String getCommitterName() {
    return myUser;
  }

  @Override
  public Date getCommitDate() {
    return new Date(myDate);
  }

  @Override
  public long getNumber() {
    return myNumber;
  }

  @Override
  public AbstractVcs getVcs() {
    return CvsVcs2.getInstance(myProject);
  }

  @Override
  public boolean isModifiable() {
    return true;
  }

  @Override
  public void setDescription(String newMessage) {
    myDescription = newMessage;
  }

  @Override
  @Nullable
  public String getBranch() {
    if (myRevisions.size() > 0) {
      return myRevisions.get(0).getBranch();
    }
    return null;
  }

  @Override
  public Collection<Change> getChanges() {
    if (myChanges == null) {
      myChanges = new ArrayList<>();
      for(RevisionWrapper wrapper: myRevisions) {
        final Revision revision = wrapper.getRevision();
        final String state = revision.getState();
        String path = wrapper.getFile();
        final File localFile;
        if (myRootFile != null) {
          final String directorySuffix = myRootFile.isDirectory() ? "/" : "";
          if (StringUtil.startsWithConcatenation(path, myRootPath, directorySuffix)) {
            path = path.substring(myRootPath.length() + directorySuffix.length());
            localFile = new File(myRootFile.getPresentableUrl(), path);
          }
          else {
            localFile = new File(wrapper.getFile());
          }
        }
        else {
          localFile = new File(wrapper.getFile());
        }
        final boolean dead = DEAD_STATE.equals(state);
        final boolean deletedOnBranchStart = dead && isAdded(revision);
        final boolean added = !dead && isAdded(revision);
        final CvsRevisionNumber number = new CvsRevisionNumber(revision.getNumber());
        final CvsRevisionNumber previousNumber =
          deletedOnBranchStart || FIRST_BRANCH_CHANGE_STATE.equals(state) ? number.removeTailVersions(2) : number.getPrevNumber();
        if ((added || dead && !deletedOnBranchStart) && isOnOtherLine(localFile, number)) {
          final ContentRevision separate = createSeparateRevision(wrapper, localFile, added ? number : previousNumber);
          myChanges.add(added ? new Change(null, separate) : new Change(separate, null));
          continue;
        }
        final ContentRevision beforeRevision = added
          ? null
          : new CvsContentRevision(new File(wrapper.getFile()), localFile,
                                   new SimpleRevision(previousNumber.asString()),
                                   myEnvironment, myProject);
        if (deletedOnBranchStart) {
          // 没有 after 时，平台按路径登记删除，会误清其他分支上同一文件的待更新修改，因此保留内容为空的 after
          final ContentRevision deletedRevision = new CvsContentRevision(new File(wrapper.getFile()), localFile,
                                                                         new SimpleRevision(revision.getNumber()),
                                                                         myEnvironment, myProject) {
            @Override
            protected byte[] getRawContentAsBytes() {
              return ArrayUtilRt.EMPTY_BYTE_ARRAY;
            }
          };
          myDeletedOnBranchStart.add(deletedRevision.getFile());
          myChanges.add(new Change(beforeRevision, deletedRevision, FileStatus.DELETED));
          continue;
        }
        final ContentRevision afterRevision = dead
          ? null
          : new CvsContentRevision(new File(wrapper.getFile()), localFile,
                                   new SimpleRevision(revision.getNumber()),
                                   myEnvironment, myProject);
        myChanges.add(new Change(beforeRevision, afterRevision));
      }
    }
    return myChanges;
  }

  void setIncomingRefreshProvider(@NotNull final CvsCommittedChangesProvider provider) {
    myIncomingRefreshProvider = provider;
  }

  /**
   * 刷新 Incoming 时，这个修订是否不属于本地文件当前所在的线，或者本地已经越过它。
   */
  private boolean isOnOtherLine(final File localFile, final CvsRevisionNumber number) {
    if (myIncomingRefreshProvider == null) return false;
    final FilePath path = new LocalFilePath(localFile.getPath(), false);
    final VirtualFile file = path.getVirtualFile();
    final Entry entry = file == null ? null : CvsEntriesManager.getInstance().getEntryFor(file);
    // 条目没有版本号，例如同名目录，看不出本地在哪条线上
    if (entry != null && StringUtil.isEmpty(entry.getRevision())) return true;
    final CvsRevisionNumber localRevision = entry == null ? null : new CvsRevisionNumber(entry.getRevision());
    return myIncomingRefreshProvider.isChangeLocallyAvailable(path, localRevision, number, this);
  }

  /**
   * 平台刷新时按路径登记删除和新增，不分分支：异线删除会把本线待更新的修改算作已收到，异线新增会把其他线待更新的删除算作已收到。
   * 这里的路径只与自身相等，登记后不影响任何其他提交；这条提交自己的判断只用到文件，不受影响。
   */
  private ContentRevision createSeparateRevision(final RevisionWrapper wrapper, final File localFile, final CvsRevisionNumber number) {
    final FilePath path = new LocalFilePath(localFile.getPath(), false) {
      @Override
      public boolean equals(final Object o) {
        return this == o;
      }
    };
    return new CvsContentRevision(new File(wrapper.getFile()), localFile, new SimpleRevision(number.asString()), myEnvironment, myProject) {
      @Override
      public FilePath getFile() {
        return path;
      }
    };
  }

  /**
   * 文件在分支上的首个修订就是删除。它的 Change 仍带有 after，平台不按删除处理，而是询问 isChangeLocallyAvailable。
   */
  boolean isDeletedOnBranchStart(@NotNull final FilePath path) {
    getChanges();
    return myDeletedOnBranchStart.contains(path);
  }

  @Override
  @NotNull
  public String getName() {
    return myDescription;
  }

  @Override
  public String getComment() {
    return myDescription;
  }

  public boolean containsDate(long date) {
    if (date >= myDate && date <= myFinishDate) {
      return true;
    }

    if (Math.abs(date - myDate) < SUITABLE_DIFF) {
      return true;
    }

    if (Math.abs(date - myFinishDate) < SUITABLE_DIFF) {
      return true;
    }

    return false;
  }

  public boolean containsFile(final String file) {
    return myFiles.contains(file);
  }

  public void addFileRevision(RevisionWrapper revision) {
    appendRevision(revision);
    final long revisionTime = revision.getTime();
    if (revisionTime < myDate) {
      myDate = revisionTime;
    }
    if (revisionTime > myFinishDate) {
      myFinishDate = revisionTime;
    }
  }

  private void appendRevision(RevisionWrapper revision) {
    myRevisions.add(revision);
    myFiles.add(revision.getFile());
  }

  public boolean containsFileRevision(RevisionWrapper revision) {
    return myRevisions.contains(revision);
  }

  private static boolean isAdded(final Revision revision) {
    final String revisionState = revision.getState();
    if (EXP_STATE.equals(revisionState) && revision.getLines() == null) {
      return true;
    }
    if (ADDED_STATE.equals(revisionState)) {
      return true;
    }
    if (FIRST_BRANCH_CHANGE_STATE.equals(revisionState)) {
      return false;
    }
    // files added on branch
    final int[] subRevisions = new CvsRevisionNumber(revision.getNumber()).getSubRevisions();
    if (subRevisions != null && subRevisions.length > 2 && subRevisions [subRevisions.length-1] == 1) {
      return true;
    }
    return false;
  }

  public static boolean isAncestor(final String parent, final String child) {
    return child.equals(parent) || StringUtil.startsWithConcatenation(child, parent, "/");
  }

  public boolean equals(final Object o) {
    if (this == o) return true;
    if (o == null || getClass() != o.getClass()) return false;

    final CvsChangeList that = (CvsChangeList)o;

    if (!myRevisions.equals(that.myRevisions)) return false;

    return true;
  }

  public int hashCode() {
    int result = (int)(myNumber ^ (myNumber >>> 32));
    result = 31 * result + myDescription.hashCode();
    return result;
  }

  public String toString() {
    return myDescription;
  }

  public void writeToStream(@NotNull DataOutput stream) throws IOException {
    stream.writeLong(myDate);
    stream.writeLong(myFinishDate);
    stream.writeLong(myNumber);
    IOUtil.writeUTFTruncated(stream, myDescription);
    stream.writeUTF(myUser);
    stream.writeUTF(myRootPath);
    stream.writeInt(myRevisions.size());
    for (RevisionWrapper revision : myRevisions) {
      revision.writeToStream(stream);
    }
  }

  private void readFromStream(@NotNull DataInput stream) throws IOException {
    myDate = stream.readLong();
    myFinishDate = stream.readLong();
    myNumber = stream.readLong();
    myDescription = stream.readUTF();
    myUser = stream.readUTF();
    myRootPath = stream.readUTF();
    final int revisionCount = stream.readInt();
    for (int i = 0; i < revisionCount; i++) {
      appendRevision(RevisionWrapper.readFromStream(stream));
    }
  }
}
