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
package com.intellij.cvsSupport2.javacvsImpl.io;

import com.intellij.openapi.util.io.FileUtil;
import org.jetbrains.annotations.NonNls;
import org.netbeans.lib.cvsclient.file.ISendTextFilePreprocessor;
import org.netbeans.lib.cvsclient.file.IWriterFactory;

import java.io.*;

/**
 * author: lesya
 */
public class SendTextFilePreprocessor implements ISendTextFilePreprocessor {
  @NonNls private static final String TEMP_FILE_PREFIX = "send";
  private static final int BUFFER_SIZE = 64 * 1024;

  @Override
  public File getPreprocessedTextFile(File originalTextFile, IWriterFactory writerFactory) throws IOException {
    final File preprocessedTextFile = FileUtil.createTempFile(TEMP_FILE_PREFIX, null);
    try (InputStream input = new FileInputStream(originalTextFile);
         OutputStream output = new BufferedOutputStream(new FileOutputStream(preprocessedTextFile), BUFFER_SIZE)) {
      copyWithLf(input, output);
    }
    catch (IOException | RuntimeException e) {
      cleanup(preprocessedTextFile);
      throw e;
    }

    return preprocessedTextFile;
  }

  private static void copyWithLf(InputStream input, OutputStream output) throws IOException {
    byte[] source = new byte[BUFFER_SIZE];
    byte[] converted = new byte[BUFFER_SIZE + 2];
    int pendingCr = 0;
    int length;
    while ((length = input.read(source)) != -1) {
      int size = 0;
      for (int i = 0; i < length; i++) {
        byte value = source[i];
        if (value == '\r') {
          if (pendingCr == 2) {
            converted[size++] = '\n';
          }
          else {
            pendingCr++;
          }
        }
        else if (value == '\n') {
          converted[size++] = '\n';
          pendingCr = 0;
        }
        else {
          while (pendingCr > 0) {
            converted[size++] = '\n';
            pendingCr--;
          }
          converted[size++] = value;
        }
      }
      output.write(converted, 0, size);
    }
    // 原 LineReader 将 CRLF 和 CRCRLF 视为单个换行，并忽略 EOF 前待定的 CR。
  }

  @Override
  public void cleanup(File preprocessedTextFile) {
    preprocessedTextFile.delete();
  }
}
