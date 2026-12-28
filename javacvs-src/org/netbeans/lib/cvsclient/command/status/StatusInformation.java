/*****************************************************************************
 * Sun Public License Notice
 *
 * The contents of this file are subject to the Sun Public License Version
 * 1.0 (the "License"). You may not use this file except in compliance with
 * the License. A copy of the License is available at http://www.sun.com/
 *
 * The Original Code is the CVS Client Library.
 * The Initial Developer of the Original Code is Robert Greig.
 * Portions created by Robert Greig are Copyright (C) 2000.
 * All Rights Reserved.
 *
 * Contributor(s): Robert Greig.
 *****************************************************************************/
package org.netbeans.lib.cvsclient.command.status;

/**
 * Describes status information for a file. This is the result of doing a
 * cvs status command. The fields in instances of this object are populated
 * by response handlers.
 * @author  Robert Greig
 */
public final class StatusInformation {

	// Fields =================================================================

	private final String status;
	private String repositoryRevision;

	// Setup ==================================================================

	StatusInformation(String status) {
		this.status = status;
	}

	// Accessing ==============================================================

	/**
	 * 服务器原文，例如 "Up-to-date"、"Entry Invalid"。
	 */
	public String getStatus() {
		return status;
	}

	/**
	 * @return 具体修订号；空串表示仓库里没有对应修订（No revision control file）；null 表示没有读到这一行。
	 */
	public String getRepositoryRevision() {
		return repositoryRevision;
	}

	void setRepositoryRevision(String repositoryRevision) {
		this.repositoryRevision = repositoryRevision;
	}
}
