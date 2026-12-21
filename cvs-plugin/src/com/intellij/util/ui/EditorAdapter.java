// Compatibility shim for removed platform class com.intellij.util.ui.EditorAdapter.
package com.intellij.util.ui;

import com.intellij.openapi.application.ApplicationManager;
import com.intellij.openapi.editor.Document;
import com.intellij.openapi.editor.Editor;
import com.intellij.openapi.editor.ScrollType;
import com.intellij.openapi.editor.markup.TextAttributes;
import com.intellij.openapi.project.Project;
import com.intellij.util.DocumentUtil;
import org.jetbrains.annotations.NotNull;

/**
 * Minimal stand-in: appends text to the editor document (attributes ignored).
 */
public class EditorAdapter {
  private final Editor myEditor;
  private final StringBuilder myPendingOutput = new StringBuilder();

  public EditorAdapter(@NotNull Editor editor, Project project, boolean scrollToEnd) {
    myEditor = editor;
  }

  public void appendString(String message, TextAttributes attributes) {
    if (message == null) return;
    synchronized (myPendingOutput) {
      // 从空到非空时才排一个 EDT 任务，避免每条消息都触发编辑器重算尺寸。
      boolean flushScheduled = myPendingOutput.length() > 0;
      myPendingOutput.append(message);
      if (!message.endsWith("\n")) myPendingOutput.append('\n');
      if (flushScheduled) return;
    }
    ApplicationManager.getApplication().invokeLater(this::flush);
  }

  private void flush() {
    final String text;
    synchronized (myPendingOutput) {
      text = myPendingOutput.toString();
      myPendingOutput.setLength(0);
    }
    if (myEditor.isDisposed()) return;
    DocumentUtil.writeInRunUndoTransparentAction(() -> {
      Document document = myEditor.getDocument();
      document.insertString(document.getTextLength(), text);
      myEditor.getCaretModel().moveToOffset(document.getTextLength());
      myEditor.getScrollingModel().scrollToCaret(ScrollType.MAKE_VISIBLE);
    });
  }
}
