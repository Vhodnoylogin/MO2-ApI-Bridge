// Disposable window for the busy/launch tests. No game, filesystem writes or network.
using System;
using System.Windows.Forms;

class BridgeProbe
{
    [STAThread]
    static void Main()
    {
        using (var form = new Form { Text = "BridgeProbe" })
        using (var timer = new Timer { Interval = 80000 })
        {
            var close = new Button { Text = "Close", Dock = DockStyle.Bottom };
            close.Click += (s, e) => form.Close();
            form.Controls.Add(new TextBox {
                Multiline = true, ReadOnly = true, Dock = DockStyle.Fill,
                Lines = new[] { Environment.CommandLine, Environment.CurrentDirectory }
            });
            form.Controls.Add(close);
            timer.Tick += (s, e) => form.Close();
            timer.Start();
            Application.Run(form);
        }
    }
}
