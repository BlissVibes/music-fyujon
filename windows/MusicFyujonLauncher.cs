using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

namespace MusicFyujonLauncher
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string venvPythonW = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
            string venvPython = Path.Combine(baseDir, ".venv", "Scripts", "python.exe");
            string startPs1 = Path.Combine(baseDir, "start.ps1");

            try
            {
                if (!File.Exists(venvPython))
                {
                    if (!File.Exists(startPs1))
                    {
                        MessageBox.Show(
                            "Could not find start.ps1 next to MusicFyujon.exe.",
                            "Music Fyujon",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error
                        );
                        return;
                    }
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = "powershell.exe",
                        Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + startPs1 + "\"",
                        WorkingDirectory = baseDir,
                        UseShellExecute = true
                    });
                    return;
                }

                string pyExe = File.Exists(venvPythonW) ? venvPythonW : venvPython;
                Process.Start(new ProcessStartInfo
                {
                    FileName = pyExe,
                    Arguments = "-m src.desktop",
                    WorkingDirectory = baseDir,
                    UseShellExecute = false,
                    CreateNoWindow = true
                });
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Failed to launch Music Fyujon:\n" + ex.Message,
                    "Music Fyujon",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
