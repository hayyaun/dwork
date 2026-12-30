'use strict';

// Run with VS Code's --extensionTestsPath in an isolated development host,
// setting XDG_STATE_HOME to a disposable empty/fixture registry. Read-only.
const assert = require('node:assert/strict');

exports.run = async () => {
    const vscode = require('vscode');
    const extension = vscode.extensions.getExtension('hayyaun.dwork');
    assert.ok(extension);
    await extension.activate();
    await vscode.commands.executeCommand('dwork.refresh');
    const commands = await vscode.commands.getCommands(true);
    assert.ok(commands.includes('dwork.switch'));
    assert.ok(commands.includes('dwork.preview'));
    assert.ok(commands.includes('dwork.open'));
    console.log('DWORK_VSCODE_EXTENSION_HOST_PASS');
};
