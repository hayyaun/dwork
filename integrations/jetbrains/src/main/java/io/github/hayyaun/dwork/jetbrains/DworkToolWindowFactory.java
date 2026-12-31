package io.github.hayyaun.dwork.jetbrains;

import com.intellij.ide.trustedProjects.TrustedProjects;
import com.intellij.ide.impl.ProjectUtil;
import com.intellij.openapi.Disposable;
import com.intellij.openapi.application.ApplicationManager;
import com.intellij.openapi.options.ShowSettingsUtil;
import com.intellij.openapi.project.DumbAware;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.wm.ToolWindow;
import com.intellij.openapi.wm.ToolWindowFactory;
import com.intellij.ui.components.JBLabel;
import com.intellij.ui.components.JBList;
import com.intellij.ui.components.JBScrollPane;
import com.intellij.ui.components.JBTextArea;
import com.intellij.ui.content.Content;
import com.intellij.ui.content.ContentFactory;
import org.jetbrains.annotations.NotNull;

import javax.swing.BorderFactory;
import javax.swing.DefaultListCellRenderer;
import javax.swing.DefaultListModel;
import javax.swing.JButton;
import javax.swing.JDialog;
import javax.swing.JLabel;
import javax.swing.JList;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JSplitPane;
import javax.swing.ListSelectionModel;
import javax.swing.SwingUtilities;
import java.awt.BorderLayout;
import java.awt.Component;
import java.awt.GridLayout;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicBoolean;

/** Lazy native tool window; all subprocess and filesystem IO is off the EDT. */
public final class DworkToolWindowFactory implements ToolWindowFactory, DumbAware {
    @Override
    public void createToolWindowContent(@NotNull Project project, @NotNull ToolWindow toolWindow) {
        var panel = new WorkspacePanel(project);
        Content content = ContentFactory.getInstance().createContent(panel.root, "", false);
        content.setDisposer(panel);
        toolWindow.getContentManager().addContent(content);
        panel.refresh();
    }

    private static final class WorkspacePanel implements Disposable {
        // One operation at a time across IDE project windows. The CLI is still
        // the final authority on cross-process and cross-client locking.
        private static final AtomicBoolean RUNNING = new AtomicBoolean();
        private final Project project;
        private final JPanel root = new JPanel(new BorderLayout(4, 4));
        private final DefaultListModel<DworkClient.Workspace> model = new DefaultListModel<>();
        private final JBList<DworkClient.Workspace> rows = new JBList<>(model);
        private final JBTextArea details = new JBTextArea();
        private final JBTextArea output = new JBTextArea();
        private final JBLabel status = new JBLabel("Loading registered workspaces…");
        private final JButton refresh = new JButton("Refresh");
        private final JButton configure = new JButton("Settings");
        private final JButton preview = new JButton("Preview");
        private final JButton start = new JButton("Start");
        private final JButton stop = new JButton("Stop");
        private final JButton switchProject = new JButton("Switch");
        private final JButton switchOpen = new JButton("Switch & Open");
        private final JButton openFolder = new JButton("Open Folder");
        private volatile boolean disposed;
        private boolean busy;
        private CompletableFuture<Boolean> pending;

        private WorkspacePanel(Project project) {
            this.project = project;
            status.putClientProperty("html.disable", true);
            root.setBorder(BorderFactory.createEmptyBorder(6, 6, 6, 6));
            JPanel header = new JPanel(new BorderLayout(4, 4));
            JPanel toolbar = new JPanel(new GridLayout(1, 2, 4, 4));
            toolbar.add(refresh); toolbar.add(configure);
            header.add(toolbar, BorderLayout.NORTH);
            header.add(status, BorderLayout.CENTER);
            root.add(header, BorderLayout.NORTH);

            rows.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
            rows.setCellRenderer(new DefaultListCellRenderer() {
                @Override public Component getListCellRendererComponent(JList<?> list, Object value,
                        int index, boolean selected, boolean focus) {
                    JLabel label = (JLabel) super.getListCellRendererComponent(list, "", index, selected, focus);
                    if (value instanceof DworkClient.Workspace workspace) {
                        label.putClientProperty("html.disable", true);
                        label.setText(workspace.name() + "   ·   " + workspace.status());
                    }
                    return label;
                }
            });
            details.setEditable(false);
            details.setLineWrap(true);
            details.setWrapStyleWord(true);
            output.setEditable(false);
            output.setLineWrap(true);
            output.setWrapStyleWord(true);
            JPanel center = new JPanel(new BorderLayout(4, 4));
            center.add(new JBScrollPane(rows), BorderLayout.CENTER);
            JPanel lower = new JPanel(new BorderLayout(4, 4));
            var detailScroll = new JBScrollPane(details);
            detailScroll.setBorder(BorderFactory.createTitledBorder("Selected workspace"));
            lower.add(detailScroll, BorderLayout.CENTER);
            var actions = new JPanel(new GridLayout(2, 3, 4, 4));
            for (var button : List.of(preview, start, stop, switchProject, switchOpen, openFolder)) actions.add(button);
            lower.add(actions, BorderLayout.SOUTH);
            var detailSplit = new JSplitPane(JSplitPane.VERTICAL_SPLIT, center, lower);
            detailSplit.setResizeWeight(0.65);
            var outputScroll = new JBScrollPane(output);
            outputScroll.setBorder(BorderFactory.createTitledBorder("Dwork output"));
            var split = new JSplitPane(JSplitPane.VERTICAL_SPLIT, detailSplit, outputScroll);
            split.setResizeWeight(0.6);
            root.add(split, BorderLayout.CENTER);
            rows.addListSelectionListener(e -> { if (!e.getValueIsAdjusting()) selectionChanged(); });
            refresh.addActionListener(e -> refresh());
            configure.addActionListener(e -> {
                ShowSettingsUtil.getInstance().showSettingsDialog(project, DworkConfigurable.class);
                refresh();
            });
            preview.addActionListener(e -> choosePreview());
            start.addActionListener(e -> operate(DworkClient.Action.START, false, false));
            stop.addActionListener(e -> operate(DworkClient.Action.STOP, false, false));
            switchProject.addActionListener(e -> operate(DworkClient.Action.SWITCH, false, false));
            switchOpen.addActionListener(e -> operate(DworkClient.Action.SWITCH, false, true));
            openFolder.addActionListener(e -> openOnly());
            updateControls();
        }

        private boolean alive() { return !disposed && !project.isDisposed(); }

        private boolean supported() {
            String os = System.getProperty("os.name").toLowerCase(java.util.Locale.ROOT);
            // Native Windows, remote clients and split mode have not been validated.
            return os.contains("linux") || os.contains("mac");
        }

        private boolean canRun() {
            return alive() && supported() && TrustedProjects.isProjectTrusted(project);
        }

        private void onUi(Runnable action) {
            SwingUtilities.invokeLater(() -> { if (alive()) action.run(); });
        }

        private void refresh() {
            if (busy || !alive()) return;
            var selected = rows.getSelectedValue();
            model.clear();
            if (!canRun()) {
                status.setText(!supported() ? "Dwork needs a local Linux or macOS IDE."
                        : "Dwork commands are disabled in Safe Mode. Trust the project and refresh.");
                updateControls();
                return;
            }
            busy = true;
            status.setText("Refreshing…");
            updateControls();
            String executable = DworkConfigurable.executable();
            ApplicationManager.getApplication().executeOnPooledThread(() -> {
                try {
                    var workspaces = DworkClient.connect(executable).workspaces();
                    onUi(() -> {
                        for (var workspace : workspaces) model.addElement(workspace);
                        if (selected != null) {
                            for (int i = 0; i < model.size(); i++)
                                if (model.get(i).name().equals(selected.name())) rows.setSelectedIndex(i);
                        }
                        if (rows.getSelectedIndex() < 0 && !model.isEmpty()) rows.setSelectedIndex(0);
                        status.setText(workspaces.size() + " registered workspace(s)");
                        busy = false;
                        updateControls();
                    });
                } catch (Exception error) {
                    onUi(() -> {
                        busy = false;
                        status.setText("Inventory unavailable. See output.");
                        output.setText(message(error));
                        updateControls();
                    });
                }
            });
        }

        private void selectionChanged() {
            var row = rows.getSelectedValue();
            if (row == null) details.setText("");
            else details.setText(row.path() + "\nStatus: " + row.status()
                    + "\nDirectory: " + (row.directoryAvailable() ? "available" : "unavailable")
                    + "\nContainers: " + pair(row.containersRunning(), row.containersTotal())
                    + "\nTasks: " + row.tasksRunning() + " running; " + row.tasksUnresolved() + " unresolved"
                    + "\nHost services active: " + pair(row.activeHostServices(), row.hostServicesTotal())
                    + "\nProtection: " + (row.protectedWorkspace() ? "locked / protected / kept" : "none reported"));
            updateControls();
        }

        private static String pair(Integer running, Integer total) {
            return running == null || total == null ? "unknown / unavailable" : running + " / " + total;
        }

        private void updateControls() {
            var row = rows.getSelectedValue();
            boolean ready = !busy && canRun() && row != null;
            refresh.setEnabled(!busy && alive());
            configure.setEnabled(!busy && alive());
            preview.setEnabled(ready);
            start.setEnabled(ready && row.directoryAvailable());
            stop.setEnabled(ready); // the CLI owns decisions about unavailable directories and retained resources
            switchProject.setEnabled(ready && row.directoryAvailable());
            switchOpen.setEnabled(ready && row.directoryAvailable());
            openFolder.setEnabled(ready && row.directoryAvailable());
        }

        private void choosePreview() {
            if (rows.getSelectedValue() == null || !canRun()) return;
            Object choice = JOptionPane.showInputDialog(root, "Preview a Dwork operation:", "Dwork dry run",
                    JOptionPane.QUESTION_MESSAGE, null, DworkClient.Action.values(), DworkClient.Action.SWITCH);
            if (choice instanceof DworkClient.Action action) operate(action, true, false);
        }

        private void openOnly() {
            var row = rows.getSelectedValue();
            if (busy || row == null || !row.directoryAvailable() || !canRun()) return;
            busy = true;
            updateControls();
            String executable = DworkConfigurable.executable();
            ApplicationManager.getApplication().executeOnPooledThread(() -> {
                try {
                    var current = DworkClient.connect(executable).recheckSelection(row);
                    if (!current.directoryAvailable()) throw new IllegalStateException("Workspace directory is unavailable.");
                    onUi(() -> {
                        busy = false;
                        updateControls();
                        openWorkspace(current);
                    });
                } catch (Exception error) {
                    onUi(() -> {
                        output.setText(message(error));
                        busy = false;
                        updateControls();
                    });
                }
            });
        }

        private void openWorkspace(DworkClient.Workspace workspace) {
            if (!canRun()) return;
            // Let the IDE use its normal project import and trust flow.
            // Never replace an existing frame or close unsaved editor buffers.
            ProjectUtil.openOrImport(workspace.path(), null, true);
        }

        private void operate(DworkClient.Action action, boolean dryRun, boolean openAfter) {
            DworkClient.Workspace row = rows.getSelectedValue();
            if (busy || row == null || !canRun() || (!dryRun && action != DworkClient.Action.STOP && !row.directoryAvailable())) return;
            if (!RUNNING.compareAndSet(false, true)) {
                status.setText("Another Dwork operation is running. Refresh after it finishes.");
                return;
            }
            busy = true;
            updateControls();
            status.setText((dryRun ? "Previewing " : "Running ") + action + " · " + row.name());
            output.setText("");
            String executable = DworkConfigurable.executable();
            ApplicationManager.getApplication().executeOnPooledThread(() -> {
                String result;
                boolean open = false;
                try {
                    var client = DworkClient.connect(executable);
                    var current = client.recheckSelection(row);
                    if (!dryRun && action != DworkClient.Action.STOP && !current.directoryAvailable())
                        throw new IllegalStateException("Workspace directory is unavailable.");
                    if (dryRun) result = client.preview(action, row.name());
                    else {
                        var outcome = client.run(action, row.name(), this::confirm);
                        result = outcome.output() + "\nExit code: " + outcome.exitCode()
                                + (outcome.preflightTimedOut() ? " (preflight timed out)"
                                : outcome.declined() ? " (consent declined or incomplete)" : "");
                        if (openAfter && outcome.exitCode() == 0 && !outcome.declined()) {
                            try {
                                open = client.recheckSelection(row).directoryAvailable();
                            } catch (Exception error) {
                                result += "\nDid not open folder: " + message(error);
                            }
                        }
                    }
                } catch (Exception error) {
                    result = message(error);
                } finally {
                    RUNNING.set(false);
                }
                String text = result;
                boolean shouldOpen = open;
                onUi(() -> {
                    output.setText(text);
                    output.setCaretPosition(0);
                    busy = false;
                    status.setText(dryRun ? "Preview finished; no approval granted." : "Operation finished. See output.");
                    updateControls();
                    if (!dryRun) refresh();
                    if (shouldOpen) openWorkspace(row);
                });
            });
        }

        private CompletableFuture<Boolean> confirm(DworkClient.Prompt prompt, String plan) {
            var future = new CompletableFuture<Boolean>();
            SwingUtilities.invokeLater(() -> {
                if (future.isDone() || !canRun()) { future.complete(false); return; }
                pending = future;
                // Plain text, scrollable, full captured plan; never interpret
                // project-controlled output as HTML or silently truncate a plan.
                var text = new JBTextArea(plan + "\n\n" + prompt.text(), 22, 72);
                text.setEditable(false);
                text.setLineWrap(true);
                text.setWrapStyleWord(true);
                text.setCaretPosition(0);
                var pane = new JOptionPane(new JBScrollPane(text), JOptionPane.WARNING_MESSAGE,
                        JOptionPane.YES_NO_OPTION, null, new Object[]{"Decline", "Approve"}, "Decline");
                JDialog dialog = pane.createDialog(root, "Review fresh Dwork plan");
                dialog.setDefaultCloseOperation(JDialog.DISPOSE_ON_CLOSE);
                future.whenComplete((value, error) -> SwingUtilities.invokeLater(dialog::dispose));
                try {
                    dialog.setVisible(true);
                    future.complete(canRun() && "Approve".equals(pane.getValue()));
                } finally {
                    if (pending == future) pending = null;
                    dialog.dispose();
                }
            });
            return future;
        }

        private static String message(Exception error) {
            return error.getMessage() == null || error.getMessage().isBlank()
                    ? error.getClass().getSimpleName() : error.getMessage();
        }

        @Override public void dispose() {
            disposed = true;
            if (pending != null) pending.complete(false);
        }
    }
}
