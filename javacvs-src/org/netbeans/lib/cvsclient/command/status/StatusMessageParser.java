/*
 *                 Sun Public License Notice
 *
 * The contents of this file are subject to the Sun Public License
 * Version 1.0 (the "License"). You may not use this file except in
 * compliance with the License. A copy of the License is available at
 * http://www.sun.com/
 *
 * The Original Code is NetBeans. The Initial Developer of the Original
 * Code is Sun Microsystems, Inc. Portions Copyright 1997-2000 Sun
 * Microsystems, Inc. All Rights Reserved.
 */
package org.netbeans.lib.cvsclient.command.status;

import org.netbeans.lib.cvsclient.command.AbstractMessageParser;
import org.netbeans.lib.cvsclient.event.IEventSender;
import org.netbeans.lib.cvsclient.util.BugLog;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Handles the building of a status information object and the firing of
 * events when complete objects are built.
 *
 * @author  Milos Kleint
 * @author  Thomas Singer
 */
final class StatusMessageParser extends AbstractMessageParser {

	// Constants ==============================================================

	// "File: a.txt  <tab>Status: Up-to-date"，本地缺失时为 "File: no file a.txt<tab><tab>Status: Needs Checkout"
	private static final Pattern FILE = Pattern.compile("File: .*\\sStatus:\\s*(.*?)\\s*");
	private static final Pattern REPOSITORY_REVISION =
		Pattern.compile("\\s*Repository revision:\\s*(?:(\\d+(?:\\.\\d+)+)(?:\\s.*)?|No revision control file\\s*)");

	// Fields =================================================================

	private final IEventSender eventSender;

	private StatusInformation statusInformation;

	// Setup ==================================================================

	StatusMessageParser(IEventSender eventSender) {
		BugLog.getInstance().assertNotNull(eventSender);

		this.eventSender = eventSender;
	}

	// Implemented ============================================================

	@Override
        protected void outputDone() {
		if (statusInformation != null) {
			eventSender.notifyFileInfoListeners(statusInformation);
			statusInformation = null;
		}
	}

	@Override
        public void parseLine(String line, boolean isErrorMessage) {
		if (isErrorMessage) {
			return;
		}

		final Matcher file = FILE.matcher(line);
		if (file.matches()) {
			outputDone();
			statusInformation = new StatusInformation(file.group(1));
			return;
		}

		if (statusInformation != null) {
			final Matcher revision = REPOSITORY_REVISION.matcher(line);
			if (revision.matches()) {
				statusInformation.setRepositoryRevision(revision.group(1) == null ? "" : revision.group(1));
			}
		}
	}
}
