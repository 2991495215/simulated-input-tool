using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;

class NativeTests
{
    [STAThread]
    static void Main()
    {
        Application.SetHighDpiMode(HighDpiMode.SystemAware);
        Application.EnableVisualStyles();
        InputTool.Test();
    }
}

partial class InputTool
{
    static void Check(bool pass, string test)
    {
        if (!pass) throw new Exception(test);
        Console.WriteLine("OK " + test);
    }
    internal static void Test()
    {
        FileName = Path.Combine(Application.StartupPath, Guid.NewGuid() + ".json");
        try
        {
            using (var app = new InputTool())
            {
                app.send = delegate { throw new InvalidOperationException("Unexpected input"); };
                app.Show(); Application.DoEvents();
                app.Verify();
            }
        }
        finally { File.Delete(FileName); }
    }
    void Verify()
    {
        Check(Icon != null && tray.Icon == Icon, "window and tray share application icon");
        Check(keyboardHook != IntPtr.Zero && startVk == 'V' && startMods == 3, "Ctrl+Alt+V listener installed");
        bool reserved = RegisterHotKey(Handle, 90, 3, 'V');
        Console.WriteLine(reserved ? "Reserved Ctrl+Alt+V for test" : "Ctrl+Alt+V already occupied");
        try
        {
            Check(Listen("ctrl+alt+v") && MatchStart(0x20, 3), "shared shortcut accepted");
            Check(!MatchStart(0x20, 3) && !MatchStart(0x80, 3), "no auto-repeat");
            Check(!MatchStart(0x10, 3) && !MatchStart(0, 7), "ignore simulated input and extra modifiers");
            MatchStart(0x80, 0);
            Record(1);
            Check(!MatchStart(0, 3), "no start while recording");
            recording = 0; MatchStart(0x80, 0);
            SetKey(1, "alt+f8");
            Check(startVk == (int)Keys.F8 && startMods == 1, "change shortcut");
            SetKey(1, "ctrl+alt+v");
            Check(startVk == 'V' && cfg.hotkey == "ctrl+alt+v" && MatchStart(0, 3), "restore occupied shortcut");
            MatchStart(0x80, 0);
        }
        finally { if (reserved) UnregisterHotKey(Handle, 90); }
        Check(IntPtr.Size == 8 && Marshal.SizeOf<Input>() == 40 &&
            Marshal.OffsetOf<Input>(nameof(Input.key)) == 8 && Marshal.OffsetOf<Input>(nameof(Input.scan)) == 10 &&
            Marshal.OffsetOf<Input>(nameof(Input.flags)) == 12 && Marshal.OffsetOf<Input>(nameof(Input.time)) == 16 &&
            Marshal.OffsetOf<Input>(nameof(Input.extra)) == 24, "Win64 INPUT offsets");
        VerifyPackets();
        if (Environment.GetEnvironmentVariable("INPUT_TOOL_PREVIEW") == "1")
        {
            using (var bitmap = new Bitmap(Width, Height))
            {
                DrawToBitmap(bitmap, new Rectangle(0, 0, Width, Height));
                bitmap.Save(Path.Combine(Application.StartupPath, "ui.png"));
            }
        }
        Check(low.Visible && high.Visible && !fixedDelay.Visible, "range mode");
        modeFixed.PerformClick();
        Check(!low.Visible && fixedDelay.Visible && !cfg.use_random_speed, "fixed mode");
        fixedDelay.Text = "-1";
        Check(!Flush() && cfg.fixed_speed == 100, "negative rejected");
        fixedDelay.Text = "0";
        Check(Flush() && File.ReadAllText(FileName).Contains("\"fixed_speed\": 0"), "saved to disk");
        string dest = FileName; FileName = Application.StartupPath;
        fixedDelay.Text = "1";
        Check(!Flush() && cfg.fixed_speed == 0, "write failure rollback");
        FileName = dest; fixedDelay.Text = "0"; Flush();
        SetKey(2, "alt+ctrl+v");
        Check(cfg.stop_hotkey == "esc", "shortcut conflict rejected");
        var output = "";
        send = (count, batch, size) => { output += (char)batch[0].scan; return count; };
        target = GetForegroundWindow(); text = "AB"; StartText(); Step(); Stop("stop");
        text = "XYZ"; StartText(); Step(); Step(); Step();
        Check(output == "AXYZ" && !active, "restart without interleaving");
        text = "AB"; StartText(); target = new IntPtr(-1); Step();
        Check(!active && output == "AXYZ" && status.Text.Contains("切换"), "window change");
        WindowState = FormWindowState.Minimized;
        Check(!Visible, "minimize to tray"); Restore(); Check(Visible, "restore");
        text = "AB"; StartText(); Check(active, "started before close");
        Close();
        Check(IsDisposed && !active && text == null && keyboardHook == IntPtr.Zero, "close releases listener during input");
    }
    void VerifyPackets()
    {
        // Read bytes at the native offsets, independently of the managed field names.
        foreach (string value in new[] { "A", "中", "😀", "\n", "\t" })
        {
            string received = "";
            send = (count, batch, size) =>
            {
                var raw = MemoryMarshal.AsBytes(batch.AsSpan());
                if (count != value.Length * 2 || size != 40 || raw.Length != count * size) return 0;
                for (int i = 0; i < count; i++)
                {
                    var packet = raw.Slice(i * size, size);
                    char ch = value[i / 2];
                    int vk = ch == '\n' ? 13 : ch == '\t' ? 9 : 0;
                    int flags = (vk == 0 ? 4 : 0) | ((i % 2) * 2);
                    if (BitConverter.ToUInt32(packet) != 1 || BitConverter.ToUInt16(packet[8..]) != vk ||
                        BitConverter.ToUInt16(packet[10..]) != (vk == 0 ? ch : 0) ||
                        BitConverter.ToUInt32(packet[12..]) != flags || BitConverter.ToUInt32(packet[16..]) != 0 ||
                        BitConverter.ToUInt64(packet[24..]) != 0) return 0;
                    if (i % 2 == 0) received += ch;
                }
                return count;
            };
            Check(Write(value, 0, value.Length) && received == value, "paired key events U+" + char.ConvertToUtf32(value, 0).ToString("X"));
        }
        int calls = 0;
        send = (count, batch, size) =>
        {
            if (++calls == 1) return 1;
            Check(count == 1 && batch[0].key == 13 && batch[0].flags == 2, "only release incomplete Enter");
            return 1;
        };
        Check(!Write("\n", 0, 1) && calls == 2, "partial input stops");
        calls = 0;
        send = (count, batch, size) => { calls++; return 0; };
        Check(!Write("A", 0, 1) && calls == 1, "no release after rejected input");
    }
}
