using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading;
using System.Windows.Forms;
using Timer = System.Windows.Forms.Timer;

public class Settings
{
    public int min_speed = 50, max_speed = 150, fixed_speed = 100;
    public bool use_random_speed = true, hide_to_tray = true;
    public string hotkey = "ctrl+alt+v", stop_hotkey = "esc";
    public Settings Copy() { return (Settings)MemberwiseClone(); }
}

partial class InputTool : Form
{
    static readonly JsonSerializerOptions Json = new() { IncludeFields = true, WriteIndented = true };
    const string Title = "模拟输入工具";
    const string Instance = @"Local\SimulatedInputTool.SingleInstance";
    static string FileName = Path.Combine(Application.StartupPath, "config.json");
    static readonly uint ShowMessage = RegisterWindowMessage("SimulatedInputTool.ShowWindow");
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr window, int id, uint mods, uint key);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr window, int id);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern uint RegisterWindowMessage(string name);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr window, uint msg, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] static extern uint SendInput(uint count, Input[] events, int size);
    // Win64 INPUT: the union starts at byte 8, after DWORD type and 4 bytes of alignment.
    [StructLayout(LayoutKind.Explicit, Size = 40)]
    struct Input
    {
        [FieldOffset(0)] public uint type;
        [FieldOffset(8)] public ushort key;
        [FieldOffset(10)] public ushort scan;
        [FieldOffset(12)] public uint flags;
        [FieldOffset(16)] public uint time;
        [FieldOffset(24)] public UIntPtr extra;
    }
    const uint KeyboardInput = 1, KeyUpFlag = 2, UnicodeKey = 4;
    [STAThread]
    static void Main()
    {
        bool first;
        using (var mutex = new Mutex(false, Instance, out first))
        {
            if (!first) { PostMessage(new IntPtr(0xffff), ShowMessage, IntPtr.Zero, IntPtr.Zero); return; }
            Application.SetHighDpiMode(HighDpiMode.SystemAware);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var app = new InputTool()) Application.Run(app);
        }
    }

    readonly Color ink = Color.FromArgb(28, 42, 58), teal = Color.FromArgb(0, 111, 102), pale = Color.FromArgb(236, 242, 245);
    readonly Timer save = new Timer { Interval = 600 }, tick = new Timer();
    readonly Random random = new Random();
    readonly NotifyIcon tray = new NotifyIcon();
    readonly Font normal = new Font("Microsoft YaHei UI", 9.5f);
    Settings cfg = new Settings();
    Button startKey, stopKey, stop, modeRandom, modeFixed, reset;
    Label status, dash;
    TextBox low, high, fixedDelay;
    CheckBox hide;
    bool dirty, active;
    int recording, index, startVk;
    uint startMods;
    bool startDown;
    string text;
    delegate IntPtr KeyboardProc(int code, IntPtr message, IntPtr data);
    KeyboardProc keyboardProc;
    IntPtr keyboardHook;
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr GetModuleHandle(string name);
    [DllImport("user32.dll", EntryPoint = "SetWindowsHookExW", SetLastError = true)]
    static extern IntPtr SetWindowsHookEx(int kind, KeyboardProc proc, IntPtr module, uint thread);
    [DllImport("user32.dll")] static extern IntPtr CallNextHookEx(IntPtr hook, int code, IntPtr message, IntPtr data);
    [DllImport("user32.dll")] static extern bool UnhookWindowsHookEx(IntPtr hook);
    long nextChar;
    IntPtr target;
    readonly System.Diagnostics.Stopwatch elapsed = new System.Diagnostics.Stopwatch();

    T Add<T>(T c, string label, int x, int y, int w, int h) where T : Control
    {
        c.Text = label; c.SetBounds(x, y, w, h); Controls.Add(c); return c;
    }
    Label Caption(string label, int x, int y, int w)
    {
        return Add(new Label { TextAlign = ContentAlignment.MiddleLeft }, label, x, y, w, 32);
    }
    Button ActionButton(string label, int x, int y, int w, Action action)
    {
        var b = Add(new Button { FlatStyle = FlatStyle.Flat, BackColor = pale, Cursor = Cursors.Hand }, label, x, y, w, 34);
        b.FlatAppearance.BorderSize = 0;
        b.Click += delegate { action(); }; return b;
    }
    TextBox Delay(int x, int value)
    {
        var box = Add(new TextBox { TextAlign = HorizontalAlignment.Center, MaxLength = 9 }, value.ToString(), x, 105, 82, 28);
        box.TextChanged += delegate { dirty = true; save.Stop(); save.Start(); }; return box;
    }
    void SelectMode(bool range)
    {
        modeRandom.BackColor = range ? teal : pale;
        modeFixed.BackColor = range ? pale : teal;
        modeRandom.ForeColor = range ? Color.White : ink;
        modeFixed.ForeColor = range ? ink : Color.White;
        low.Visible = high.Visible = dash.Visible = range; fixedDelay.Visible = !range;
    }
    void ChangeMode(bool range)
    {
        if (!Flush()) return;
        var next = cfg.Copy(); next.use_random_speed = range;
        if (Commit(next)) SelectMode(range);
    }
    public InputTool()
    {
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Text = Title; Font = normal; BackColor = Color.White; ForeColor = ink;
        FormBorderStyle = FormBorderStyle.FixedSingle; MaximizeBox = false; StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.None; ClientSize = new Size(390, 372); KeyPreview = true;
        string error = null;
        if (File.Exists(FileName))
        {
            try
            {
                using (var stream = File.OpenRead(FileName))
                {
                    var loaded = JsonSerializer.Deserialize<Settings>(stream, Json);
                    if (loaded == null || loaded.min_speed < 0 || loaded.max_speed < loaded.min_speed || loaded.fixed_speed < 0 ||
                        String.IsNullOrWhiteSpace(loaded.hotkey) || String.IsNullOrWhiteSpace(loaded.stop_hotkey))
                        throw new InvalidDataException();
                    cfg = loaded;
                }
            }
            catch (Exception) { error = "配置无效，暂用默认设置"; }
        }
        SuspendLayout();
        var head = Caption("剪贴板输入", 22, 13, 160); head.Font = new Font(normal.FontFamily, 13, FontStyle.Bold);
        status = Caption("就绪", 176, 13, 192); status.TextAlign = ContentAlignment.MiddleRight; status.ForeColor = teal;
        Caption("输入速度", 22, 58, 110);
        modeRandom = ActionButton("随机", 144, 57, 110, delegate { ChangeMode(true); });
        modeFixed = ActionButton("固定", 256, 57, 112, delegate { ChangeMode(false); });
        Caption("字符间隔", 22, 101, 116);
        low = Delay(144, cfg.min_speed); high = Delay(252, cfg.max_speed); dash = Caption("–", 232, 101, 19);
        fixedDelay = Delay(144, cfg.fixed_speed); fixedDelay.Width = 190;
        Caption("ms", 342, 101, 32); SelectMode(cfg.use_random_speed);
        Add(new Panel { BackColor = pale }, "", 22, 148, 346, 1);
        Caption("开始快捷键", 22, 163, 118); Caption("停止快捷键", 22, 207, 118);
        startKey = ActionButton("", 144, 162, 224, delegate { Record(1); });
        stopKey = ActionButton("", 144, 206, 148, delegate { Record(2); });
        reset = ActionButton("用 Esc", 298, 206, 70, delegate { SetKey(2, "esc"); });
        DisplayKeys();
        hide = Add(new CheckBox { Checked = cfg.hide_to_tray }, "最小化到托盘", 22, 253, 340, 30);
        Resize += delegate
        {
            if (WindowState != FormWindowState.Minimized) return;
            Stop("已停止");
            if (cfg.hide_to_tray) Hide();
        };
        hide.Click += delegate { var next = cfg.Copy(); next.hide_to_tray = hide.Checked; if (!Commit(next)) hide.Checked = cfg.hide_to_tray; };
        ActionButton("复制测试文本", 22, 299, 166, delegate
        {
            try { Clipboard.SetText("这是一段测试文本，Hello 123！"); Status("已复制测试文本"); }
            catch (ExternalException) { Status("剪贴板忙，请重试"); }
        });
        stop = ActionButton("停止输入", 198, 299, 170, delegate { Stop("已停止"); }); stop.Enabled = false;
        stop.EnabledChanged += delegate { stop.BackColor = stop.Enabled ? Color.Firebrick : pale; stop.ForeColor = stop.Enabled ? Color.White : ink; };
        var hint = Caption("点击快捷键修改，切换窗口自动停止", 22, 336, 346); hint.ForeColor = Color.SlateGray;
        using (var g = CreateGraphics()) Scale(new SizeF(g.DpiX / 96f, g.DpiY / 96f));
        DisplayKeys();
        ResumeLayout();
        save.Tick += delegate { Flush(); }; tick.Tick += delegate { Step(); };
        tray.Text = Title; tray.Icon = Icon; tray.MouseClick += delegate (object sender, MouseEventArgs e) { if (e.Button == MouseButtons.Left) Restore(); };
        var menu = new ContextMenuStrip(); menu.Items.Add("显示窗口", null, delegate { Restore(); });
        menu.Items.Add("开始输入", null, delegate { BeginInvoke(new Action(BeginTyping)); });
        menu.Items.Add("停止输入", null, delegate { Stop("已停止"); });
        menu.Items.Add("退出", null, delegate { Close(); }); tray.ContextMenuStrip = menu;
        Shown += delegate
        {
            tray.Visible = true;
            if (!File.Exists(FileName)) Commit(cfg);
            if (!Listen(cfg.hotkey)) Status("开始键监听失败，点击修改");
            else Status(error ?? (File.Exists(FileName) ? "就绪" : "无法保存设置"));
        };
    }
    void Status(string value) { status.Text = value; }
    void Restore() { Show(); WindowState = FormWindowState.Normal; Activate(); }
    bool Commit(Settings next)
    {
        string temp = FileName + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var stream = File.Create(temp)) JsonSerializer.Serialize(stream, next, Json);
            if (File.Exists(FileName)) File.Replace(temp, FileName, null); else File.Move(temp, FileName);
            cfg = next; Status("已保存"); return true;
        }
        catch (Exception) { Status("保存失败，请检查目录权限"); return false; }
        finally { try { File.Delete(temp); } catch (IOException) { } catch (UnauthorizedAccessException) { } }
    }
    bool Flush()
    {
        save.Stop(); if (!dirty) return true;
        var next = cfg.Copy();
        if (!int.TryParse(low.Text, out next.min_speed) || !int.TryParse(high.Text, out next.max_speed) ||
           !int.TryParse(fixedDelay.Text, out next.fixed_speed) || next.min_speed < 0 || next.max_speed < next.min_speed || next.fixed_speed < 0)
        {
            Status("检查间隔和范围"); return false;
        }
        dirty = !Commit(next); return !dirty;
    }

    static bool ParseKey(string name, out uint mods, out int vk)
    {
        mods = 0; vk = 0;
        foreach (string part in name.ToLowerInvariant().Split('+'))
        {
            switch (part.Trim())
            {
                case "alt": mods |= 1; break;
                case "ctrl": case "control": mods |= 2; break;
                case "shift": mods |= 4; break;
                case "win": case "windows": mods |= 8; break;
                case "esc": vk = 27; break;
                default:
                    Keys key; string token = part.Trim();
                    if (token.Length == 1 && Char.IsDigit(token[0])) token = "D" + token;
                    if (!Enum.TryParse(token, true, out key) || vk != 0) return false;
                    vk = (int)key; break;
            }
        }
        return vk > 0 && vk < 256 && (vk == 27 || mods != 0);
    }
    bool Bind(int id, string name, out int vk)
    {
        uint mods;
        return ParseKey(name, out mods, out vk) && RegisterHotKey(Handle, id, mods | 0x4000, (uint)vk);
    }
    bool Listen(string name)
    {
        if (!ParseKey(name, out uint mods, out int vk) || mods == 0) return false;
        if (keyboardHook == IntPtr.Zero)
        {
            keyboardProc = OnKeyboard;
            keyboardHook = SetWindowsHookEx(13, keyboardProc, GetModuleHandle(null), 0); // WH_KEYBOARD_LL
            if (keyboardHook == IntPtr.Zero) return false;
        }
        startVk = vk; startMods = mods; startDown = false;
        return true;
    }
    static uint CurrentModifiers() =>
        (GetAsyncKeyState(18) < 0 ? 1u : 0) | (GetAsyncKeyState(17) < 0 ? 2u : 0) |
        (GetAsyncKeyState(16) < 0 ? 4u : 0) | (GetAsyncKeyState(91) < 0 || GetAsyncKeyState(92) < 0 ? 8u : 0);

    bool MatchStart(int flags, uint modifiers)
    {
        if ((flags & 0x10) != 0) return false; // Ignore injected events.
        if ((flags & 0x80) != 0) { startDown = false; return false; }
        if (startDown) return false;
        startDown = true;
        return modifiers == startMods && recording == 0 && !active;
    }
    IntPtr OnKeyboard(int code, IntPtr message, IntPtr data)
    {
        // Never consume input or access the clipboard inside the hook.
        if (code == 0 && Marshal.ReadInt32(data) == startVk && MatchStart(Marshal.ReadInt32(data, 8), CurrentModifiers()))
        {
            IntPtr original = GetForegroundWindow();
            if (IsHandleCreated && !Disposing) BeginInvoke(new Action(() =>
            {
                if (!IsDisposed && original == GetForegroundWindow()) BeginTyping();
            }));
        }
        return CallNextHookEx(IntPtr.Zero, code, message, data);
    }
    protected override void Dispose(bool disposing)
    {
        if (disposing && keyboardHook != IntPtr.Zero)
        {
            UnhookWindowsHookEx(keyboardHook);
            keyboardHook = IntPtr.Zero;
        }
        base.Dispose(disposing);
    }
    void DisplayKeys()
    {
        startKey.Text = cfg.hotkey.ToUpperInvariant().Replace("+", " + ");
        stopKey.Text = cfg.stop_hotkey.ToUpperInvariant().Replace("+", " + ");
        reset.Visible = cfg.stop_hotkey != "esc";
        stopKey.Width = cfg.stop_hotkey != "esc" ? reset.Left - stopKey.Left - (int)(6 * DeviceDpi / 96f) : startKey.Width;
        reset.Enabled = !active;
    }
    void Record(int id)
    {
        if (active) return;
        DisplayKeys(); recording = id;
        (id == 1 ? startKey : stopKey).Text = "请按组合键"; Status("Esc 取消");
    }
    protected override void OnDeactivate(EventArgs e)
    {
        if (recording != 0) { recording = 0; DisplayKeys(); Status("已取消"); }
        base.OnDeactivate(e);
    }
    protected override bool ProcessCmdKey(ref Message msg, Keys keys)
    {
        if (recording == 0) return base.ProcessCmdKey(ref msg, keys);
        Keys key = keys & Keys.KeyCode;
        if (key == Keys.Escape) { recording = 0; DisplayKeys(); Status("已取消"); return true; }
        if (key == Keys.ControlKey || key == Keys.ShiftKey || key == Keys.Menu || key == Keys.LWin || key == Keys.RWin) return true;
        string prefix = ((keys & Keys.Control) != 0 ? "ctrl+" : "") + ((keys & Keys.Alt) != 0 ? "alt+" : "") +
                      ((keys & Keys.Shift) != 0 ? "shift+" : "") + ((GetAsyncKeyState(91) < 0 || GetAsyncKeyState(92) < 0) ? "windows+" : "");
        if (prefix.Length == 0) { Status("请同时按修饰键"); return true; }
        string name = key.ToString().ToLowerInvariant();
        if (key >= Keys.D0 && key <= Keys.D9) name = name.Substring(1);
        SetKey(recording, prefix + name); return true;
    }
    void SetKey(int id, string name)
    {
        recording = 0; DisplayKeys();
        var next = cfg.Copy();
        if (id == 1) next.hotkey = name; else next.stop_hotkey = name;
        if (!ParseKey(next.hotkey, out uint mods, out int vk) || mods == 0 ||
            !ParseKey(next.stop_hotkey, out uint stopMods, out int stopVk)) { Status("快捷键不可用"); return; }
        if (mods == stopMods && vk == stopVk) { Status("快捷键不能相同"); return; }
        if (id == 1)
        {
            if (!Listen(name)) { Status("开始键监听失败"); return; }
            if (!Commit(next)) Listen(cfg.hotkey);
        }
        else
        {
            if (!Bind(3, name, out _)) { Status("停止键不可用"); return; }
            UnregisterHotKey(Handle, 3);
            Commit(next);
        }
        DisplayKeys();
    }
    protected override void WndProc(ref Message m)
    {
        if (m.Msg == ShowMessage && ShowMessage != 0) { Restore(); return; }
        if (m.Msg == 0x312)
        { // WM_HOTKEY
            if (m.WParam.ToInt32() == 3 && active) Stop("已停止");
            return;
        }
        base.WndProc(ref m);
    }
    void BeginTyping()
    {
        if (active || recording != 0 || !Flush()) return;
        target = GetForegroundWindow(); if (target == IntPtr.Zero || target == Handle) { Status("请先选择输入窗口"); return; }
        try { text = Clipboard.GetText().Replace("\r\n", "\n").Replace('\r', '\n'); }
        catch (ExternalException) { Status("剪贴板忙，请重试"); return; }
        if (text.Length == 0) { Status("剪贴板为空"); return; }
        StartText();
    }
    void StartText()
    {
        int ignored;
        if (!Bind(3, cfg.stop_hotkey, out ignored)) { text = null; Status("停止键不可用"); return; }
        nextChar = 0; index = 0; active = true; stop.Enabled = true; startKey.Enabled = stopKey.Enabled = reset.Enabled = false;
        elapsed.Restart(); tick.Interval = 1; tick.Start(); Status("准备输入");
    }
    Func<uint, Input[], int, uint> send = SendInput;
    bool Write(string s, int offset, int length)
    {
        var batch = new Input[length * 2];
        for (int i = 0; i < length; i++)
        {
            char ch = s[offset + i];
            var down = new Input { type = KeyboardInput, scan = ch, flags = UnicodeKey };
            if (ch == '\n' || ch == '\t') down = new Input { type = KeyboardInput, key = (ushort)(ch == '\n' ? 13 : 9) };
            batch[2 * i] = down; down.flags |= KeyUpFlag; batch[2 * i + 1] = down;
        }
        int size = Marshal.SizeOf<Input>();
        uint sent = send((uint)batch.Length, batch, size);
        // A short write ending on a key-down needs only its own matching key-up.
        if (sent < batch.Length && (sent & 1) != 0) send(1, new[] { batch[sent] }, size);
        return sent == batch.Length;
    }
    void Step()
    {
        if (!active) return;
        if (GetForegroundWindow() != target) { Stop("窗口已切换，已停止"); return; }
        if (GetAsyncKeyState(startVk) < 0 || GetAsyncKeyState(16) < 0 || GetAsyncKeyState(17) < 0 ||
            GetAsyncKeyState(18) < 0 || GetAsyncKeyState(91) < 0 || GetAsyncKeyState(92) < 0)
        {
            if (index != 0 || elapsed.ElapsedMilliseconds > 3000) Stop("按键干预，已停止");
            return;
        }
        long remaining = nextChar - elapsed.ElapsedMilliseconds;
        if (remaining > 0) { tick.Interval = (int)Math.Min(remaining, 30); return; }
        int length = Char.IsSurrogatePair(text, index) ? 2 : 1;
        if (!Write(text, index, length)) { Stop("输入失败，请检查权限"); return; }
        index += length;
        if (index == text.Length) { Stop("已完成 · " + index); return; }
        Status(index + " / " + text.Length);
        int delay = cfg.use_random_speed ? cfg.min_speed + (int)(random.NextDouble() * (cfg.max_speed - cfg.min_speed + 1.0)) : cfg.fixed_speed;
        nextChar = elapsed.ElapsedMilliseconds + delay;
        tick.Interval = Math.Clamp(delay, 1, 30);
    }
    void Stop(string reason)
    {
        if (!active) return;
        tick.Stop(); UnregisterHotKey(Handle, 3); active = false; text = null; stop.Enabled = false;
        startKey.Enabled = stopKey.Enabled = true; DisplayKeys(); Status(reason);
    }
    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        Stop("已停止");
        if (e.CloseReason == CloseReason.UserClosing)
        {
            Flush();
        }
        tray.Visible = false; tray.Dispose(); tick.Dispose(); save.Dispose();
        base.OnFormClosing(e);
    }
}
