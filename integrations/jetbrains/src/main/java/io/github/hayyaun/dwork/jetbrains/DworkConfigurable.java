package io.github.hayyaun.dwork.jetbrains;

import com.intellij.ide.util.PropertiesComponent;
import com.intellij.openapi.options.Configurable;
import com.intellij.openapi.options.ConfigurationException;
import com.intellij.ui.components.JBLabel;
import com.intellij.ui.components.JBTextField;
import org.jetbrains.annotations.Nls;
import org.jetbrains.annotations.Nullable;

import javax.swing.JComponent;
import javax.swing.JPanel;
import java.awt.BorderLayout;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;

/** Application-only preference: project settings cannot select an executable. */
public final class DworkConfigurable implements Configurable {
    private static final String KEY = "io.github.hayyaun.dwork.executable";
    private JBTextField executable;

    static String executable() {
        return PropertiesComponent.getInstance().getValue(KEY, "");
    }

    @Override
    public @Nls String getDisplayName() { return "Dwork Workspaces"; }

    @Override
    public @Nullable JComponent createComponent() {
        JPanel panel = new JPanel(new BorderLayout(8, 8));
        JPanel row = new JPanel(new BorderLayout(8, 8));
        executable = new JBTextField();
        JBLabel label = new JBLabel("Dwork executable (absolute path):");
        label.setLabelFor(executable);
        row.add(label, BorderLayout.WEST);
        row.add(executable, BorderLayout.CENTER);
        panel.add(row, BorderLayout.NORTH);
        panel.add(new JBLabel("Blank: search absolute PATH entries and ~/.local/bin/dwork."), BorderLayout.CENTER);
        return panel;
    }

    @Override
    public boolean isModified() { return executable != null && !executable.getText().trim().equals(executable()); }

    @Override
    public void apply() throws ConfigurationException {
        if (executable == null) return;
        String value = executable.getText().trim();
        try {
            if (!value.isEmpty() && !Path.of(value).isAbsolute())
                throw new ConfigurationException("Choose an absolute path, or leave the field empty.");
        } catch (InvalidPathException e) {
            throw new ConfigurationException("Invalid executable path.");
        }
        PropertiesComponent.getInstance().setValue(KEY, value, "");
    }

    @Override
    public void reset() { if (executable != null) executable.setText(executable()); }

    @Override
    public void disposeUIResources() { executable = null; }
}
