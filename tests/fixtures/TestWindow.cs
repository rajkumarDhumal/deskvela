// A harmless program to practise on. Shows without taking the focus unless started with "front".
// Every step is written to the file given as the first argument.
using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Practice Window")]

class TestWindow : Form
{
    readonly string log;
    readonly bool front;
    readonly TextBox name = new TextBox { AccessibleName = "Name", Left = 90, Top = 10, Width = 200 };
    readonly TextBox secret = new TextBox { AccessibleName = "Password", Left = 90, Top = 40, Width = 200, UseSystemPasswordChar = true, Text = "hunter2" };
    readonly TextBox notes = new TextBox { AccessibleName = "Notes", Left = 90, Top = 70, Width = 200, Height = 50, Multiline = true, AcceptsReturn = true, Text = "keep me" };
    readonly Label status = new Label { Left = 90, Top = 235, Width = 280, Text = "Idle" };
    readonly Panel drawn = new Panel { Left = 90, Top = 195, Width = 120, Height = 30, BackColor = Color.SteelBlue };

    TestWindow(string log, bool front)
    {
        this.log = log; this.front = front;
        Text = "Practice Window"; Width = 640; Height = 340;
        StartPosition = FormStartPosition.Manual; Left = 80; Top = 80;
        KeyPreview = true;
        KeyDown += (s, e) => Log("key " + e.KeyData);
        Controls.AddRange(new Control[] { name, secret, notes, status, drawn });
        Add("Greet", 90, () => Show("Hello " + name.Text));
        Add("Send", 170, () => Show("Sent"));
        Add("Ask me", 250, () => { MessageBox.Show(this, "Delete everything?", "Question", MessageBoxButtons.OKCancel); Show("Answered"); });
        var box = new CheckBox { Text = "Updates by mail", Left = 90, Top = 165, Width = 200 };
        box.CheckedChanged += (s, e) => Show("Mail " + box.Checked);
        Controls.Add(box);
        var show = new CheckBox { Text = "Show password", Left = 300, Top = 40, Width = 110 };
        show.CheckedChanged += (s, e) => { secret.UseSystemPasswordChar = !show.Checked; Log("Revealed"); };
        Controls.Add(show);
        var list = new ListBox { AccessibleName = "Entries", Left = 430, Top = 10, Width = 160, Height = 90 };
        for (var i = 1; i <= 40; i++) list.Items.Add("Entry " + i);
        list.SelectedIndexChanged += (s, e) => Log("Selected " + list.SelectedItem);
        Controls.Add(list);
        var freeze = new Button { Text = "Freeze", Left = 430, Top = 130, Width = 75 };
        freeze.Click += (s, e) => { Log("Frozen"); System.Threading.Thread.Sleep(8000); };
        Controls.Add(freeze);
        var menu = new MenuStrip { Dock = DockStyle.Bottom };
        var file = new ToolStripMenuItem("File");
        file.DropDownItems.Add("Choose file", null, (s, e) => {
            using (var dialog = new OpenFileDialog { InitialDirectory = Path.GetDirectoryName(Path.GetFullPath(log)), Title = "Choose a file" })
                Show(dialog.ShowDialog(this) == DialogResult.OK ? "Chose " + Path.GetFileName(dialog.FileName) : "Chose nothing");
        });
        file.DropDownItems.Add("Delete all", null, (s, e) => Show("Deleted all"));
        menu.Items.Add(file);
        Controls.Add(menu);
        drawn.Paint += (s, e) => e.Graphics.DrawString("Drawn", Font, Brushes.White, 35, 8);
        drawn.MouseClick += (s, e) => Show("Drawn clicked");
    }

    protected override bool ShowWithoutActivation { get { return !front; } }

    void Add(string text, int left, Action action)
    {
        var button = new Button { Text = text, Left = left, Top = 130, Width = 75 };
        button.Click += (s, e) => action();
        Controls.Add(button);
    }

    void Show(string text) { status.Text = text; Log(text); }

    void Log(string text) { File.AppendAllText(log, text + "\n"); }

    [STAThread]
    static void Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.Run(new TestWindow(args[0], args.Length > 1));
    }
}
