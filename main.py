import ctypes
import sys
import os
import importlib.util
import tempfile

def enable_dpi_awareness():
    if sys.platform != 'win32':
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

def foreground_window():
    get_window = ctypes.windll.user32.GetForegroundWindow
    get_window.restype = ctypes.c_void_p
    return get_window()


import tkinter as tk
from tkinter import messagebox, ttk, font as tkfont
import threading
import random
import json
import time

keyboard = None
pyperclip = None
pystray = None
HAS_PYSTRAY = importlib.util.find_spec("pystray") is not None

def load_keyboard():
    global keyboard
    if keyboard is None:
        import keyboard as keyboard_module
        keyboard = keyboard_module
    return keyboard

def load_pyperclip():
    global pyperclip
    if pyperclip is None:
        import pyperclip as pyperclip_module
        pyperclip = pyperclip_module
    return pyperclip

def load_tray():
    global pystray
    if pystray is None:
        import pystray as pystray_module
        pystray = pystray_module
    from PIL import Image, ImageDraw
    return pystray, Image, ImageDraw

def get_config_path():
    if getattr(sys, 'frozen', False):
        # 程序被打包成 exe
        base_dir = os.path.dirname(sys.executable)
    else:
        # 普通 Python 脚本
        base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, "config.json")

CONFIG_FILE = get_config_path()
DEFAULT_CONFIG = {
    "min_speed": 50,
    "max_speed": 150,
    "hotkey": "ctrl+alt+v",
    "stop_hotkey": "esc",
    "use_random_speed": True,
    "fixed_speed": 100,
    "hide_to_tray": True
}

INSTANCE_MUTEX_NAME = r'Local\SimulatedInputTool.SingleInstance'

def acquire_instance():
    if sys.platform != 'win32':
        return None
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexExW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
    kernel.CreateMutexExW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexExW(None, INSTANCE_MUTEX_NAME, 0, 0x00100000)
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    if error == 183:
        kernel.CloseHandle(handle)
        user = ctypes.windll.user32
        user.FindWindowW.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR)
        user.FindWindowW.restype = wintypes.HWND
        user.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
        user.SetForegroundWindow.argtypes = (wintypes.HWND,)
        window = user.FindWindowW('TkTopLevel', '模拟输入工具')
        if window:
            user.ShowWindow(window, 9)
            user.SetForegroundWindow(window)
        return None
    return handle

class SimulatedInputApp:
    def __init__(self, root):
        self.root = root
        self.root.title("模拟输入工具")
        self.root.resizable(True, True)
        self.root.configure(bg='#f7f8fa')
        
        self.config_error = None
        self.config = self.load_config()
        self.typing_timer = None
        self.stop_requested = threading.Event()
        self.save_timer = None
        self.dirty = False
        self.recording = None
        self.tray_icon = None
        self.start_hotkey_hook = None
        self.stop_hotkey_hook = None

        self.setup_ui()
        self.root.update_idletasks()
        width = self.root.winfo_reqwidth()
        height = self.root.winfo_reqheight()
        self.root.geometry(f'{width}x{height}')
        self.root.minsize(width, height)
        
        self.root.after_idle(self.initialize_background_features)
        
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
    def initialize_background_features(self):
        if not os.path.exists(CONFIG_FILE) and not self.save_config(self.config):
            self.config_error = self.status_var.get()
        self.init_keyboard()
        if HAS_PYSTRAY:
            self.setup_tray()
    
    def init_keyboard(self):
        try:
            self.start_hotkey_hook = self.bind_start(self.config['hotkey'])
        except Exception as exc:
            self.status_var.set(f'快捷键注册失败：{exc}')
            return
        self.status_var.set(self.config_error or f"开始 {self.config['hotkey']}   停止 {self.config['stop_hotkey']}")

    def load_config(self):
        try:
            with open(CONFIG_FILE, encoding='utf-8') as file:
                data = json.load(file)
            if not isinstance(data, dict):
                raise ValueError('配置格式错误')
            config = DEFAULT_CONFIG | data
            for key, default in DEFAULT_CONFIG.items():
                value = config[key]
                if (type(value) is not type(default) or (type(value) is int and value < 0)
                        or (isinstance(value, str) and not value.strip())):
                    config[key] = default
                    self.config_error = '部分设置无效，已使用默认值'
            if config['hotkey'].lower() == config['stop_hotkey'].lower():
                config.update(hotkey=DEFAULT_CONFIG['hotkey'], stop_hotkey='esc')
                self.config_error = '快捷键冲突，已使用默认值'
            if config['min_speed'] > config['max_speed']:
                config['min_speed'], config['max_speed'] = config['max_speed'], config['min_speed']
            return config
        except FileNotFoundError:
            return DEFAULT_CONFIG.copy()
        except (OSError, ValueError) as exc:
            self.config_error = f'读取设置失败：{exc}'
            return DEFAULT_CONFIG.copy()

    def save_config(self, config):
        path = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=os.path.dirname(CONFIG_FILE), delete=False) as file:
                path = file.name
                json.dump(config, file, ensure_ascii=False, indent=2)
            os.replace(path, CONFIG_FILE)
        except OSError as exc:
            if path:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            self.status_var.set(f'保存失败：{exc}')
            return False
        self.config = config
        self.config_error = None
        self.status_var.set('设置已保存')
        return True

    def setup_ui(self):
        self.font = ('Microsoft YaHei UI', 10)
        self.font_small = ('Microsoft YaHei UI', 9)
        self.font_title = ('Microsoft YaHei UI', 18, 'bold')
        self.mono_font = ('Cascadia Mono', 10)
        tkfont.nametofont('TkDefaultFont').configure(family=self.font[0], size=10)
        tkfont.nametofont('TkTextFont').configure(family=self.font[0], size=10)

        style = ttk.Style(self.root)
        style.theme_use('clam')
        if sys.platform == 'win32':
            style.element_create('App.Checkbutton.indicator', 'from', 'vista', 'Checkbutton.indicator')
            style.layout('App.TCheckbutton', [('Checkbutton.padding', {'sticky': 'nswe', 'children': [
                ('App.Checkbutton.indicator', {'side': 'left', 'sticky': ''}),
                ('Checkbutton.focus', {'side': 'left', 'sticky': 'w', 'children': [
                    ('Checkbutton.label', {'sticky': 'nswe'})
                ]})
            ]})])
        style.configure('App.TFrame', background='#f7f8fa')
        style.configure('Title.TLabel', background='#f7f8fa', foreground='#17202a', font=self.font_title)
        style.configure('Muted.TLabel', background='#f7f8fa', foreground='#64748b', font=self.font_small)
        style.configure('App.TCheckbutton', background='#ffffff', foreground='#334155', font=self.font)
        style.map('App.TCheckbutton', background=[('active', '#ffffff')])
        style.configure('App.TEntry', fieldbackground='#ffffff', foreground='#17202a', padding=(9, 6))
        style.configure('Secondary.TButton', background='#eef2f6', foreground='#334155', padding=(12, 7), borderwidth=0, font=self.font)
        style.map('Secondary.TButton', background=[('active', '#e2e8f0')])
        style.configure('Primary.TButton', background='#0f6cbd', foreground='#ffffff', padding=(16, 9), borderwidth=0, font=('Microsoft YaHei UI', 10, 'bold'))
        style.map('Primary.TButton', background=[('active', '#0b5da5')])
        style.configure('Danger.TButton', background='#fff1f2', foreground='#be123c', padding=(12, 7), borderwidth=0, font=self.font)
        style.map('Danger.TButton', background=[('active', '#ffe4e6')])

        root_frame = ttk.Frame(self.root, style='App.TFrame', padding=(24, 20, 24, 18))
        root_frame.pack(fill=tk.BOTH, expand=True)
        root_frame.columnconfigure(0, weight=1)

        ttk.Label(root_frame, text='模拟输入工具', style='Title.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(root_frame, text='复制文本后，用快捷键逐字符输入到当前光标位置', style='Muted.TLabel').grid(row=1, column=0, sticky='w', pady=(3, 16))

        guide = tk.Frame(root_frame, bg='#eaf3ff', highlightbackground='#cfe3fb', highlightthickness=1)
        guide.grid(row=2, column=0, sticky='ew', pady=(0, 12))
        guide.columnconfigure(1, weight=1)
        tk.Label(guide, text='快捷操作', bg='#eaf3ff', fg='#0f6cbd', font=('Microsoft YaHei UI', 9, 'bold')).grid(row=0, column=0, padx=(12, 8), pady=10, sticky='w')
        tk.Label(guide, text='复制文本后，将光标放到目标输入框', bg='#eaf3ff', fg='#1e3a5f', font=self.font_small).grid(row=0, column=1, padx=(0, 12), pady=10, sticky='w')

        self.create_speed_section(root_frame, 3)
        self.create_hotkey_section(root_frame, 4)
        self.create_tray_section(root_frame, 5)
        self.create_status_section(root_frame, 6)
        self.create_button_section(root_frame, 7)
    
    def create_speed_section(self, parent, row):
        frame = tk.Frame(parent, bg='#ffffff', highlightbackground='#e5e7eb', highlightthickness=1, padx=14, pady=12)
        frame.grid(row=row, column=0, sticky='ew', pady=(0, 10))
        tk.Label(frame, text='输入速度', bg='#ffffff', fg='#17202a', font=('Microsoft YaHei UI', 11, 'bold')).grid(row=0, column=0, columnspan=4, sticky='w')
        tk.Label(frame, text='延迟自动保存，切换窗口时停止输入。', bg='#ffffff', fg='#64748b', font=self.font_small).grid(row=1, column=0, columnspan=4, sticky='w', pady=(3, 9))
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(3, weight=1)

        self.use_random_var = tk.BooleanVar(value=self.config.get("use_random_speed", True))
        ttk.Checkbutton(frame, text='随机速度', variable=self.use_random_var, command=self.on_random_toggle, style='App.TCheckbutton').grid(row=2, column=0, columnspan=4, sticky='w', pady=(0, 6))

        tk.Label(frame, text='最小延迟', font=self.font_small, bg='#ffffff', fg='#475569').grid(row=3, column=0, sticky='w', pady=3)
        self.min_speed_var = tk.StringVar(value=str(self.config["min_speed"]))
        self.min_speed_entry = ttk.Entry(frame, textvariable=self.min_speed_var, style='App.TEntry', width=8)
        self.min_speed_entry.grid(row=3, column=1, sticky='ew', padx=(8, 18), pady=3)
        tk.Label(frame, text='最大延迟', font=self.font_small, bg='#ffffff', fg='#475569').grid(row=3, column=2, sticky='w', pady=3)
        self.max_speed_var = tk.StringVar(value=str(self.config["max_speed"]))
        self.max_speed_entry = ttk.Entry(frame, textvariable=self.max_speed_var, style='App.TEntry', width=8)
        self.max_speed_entry.grid(row=3, column=3, sticky='ew', padx=(8, 0), pady=3)
        tk.Label(frame, text='固定延迟', font=self.font_small, bg='#ffffff', fg='#475569').grid(row=4, column=0, sticky='w', pady=3)
        self.fixed_speed_var = tk.StringVar(value=str(self.config.get("fixed_speed", 100)))
        self.fixed_speed_entry = ttk.Entry(frame, textvariable=self.fixed_speed_var, style='App.TEntry', width=8)
        self.fixed_speed_entry.grid(row=4, column=1, sticky='ew', padx=(8, 18), pady=3)
        tk.Label(frame, text='单位：毫秒', font=self.font_small, bg='#ffffff', fg='#94a3b8').grid(row=4, column=2, columnspan=2, sticky='w', pady=3)
        
        self.on_random_toggle()
        self.speed_vars = (self.min_speed_var, self.max_speed_var, self.fixed_speed_var)
        for var in (*self.speed_vars, self.use_random_var):
            var.trace_add('write', self.schedule_save)
    
    def create_hotkey_section(self, parent, row):
        frame = tk.Frame(parent, bg='#ffffff', highlightbackground='#e5e7eb', highlightthickness=1, padx=14, pady=12)
        frame.grid(row=row, column=0, sticky='ew', pady=(0, 10))
        tk.Label(frame, text='快捷键', bg='#ffffff', fg='#17202a', font=('Microsoft YaHei UI', 11, 'bold')).pack(anchor='w')
        tk.Label(frame, text='按 Esc 取消录制。', bg='#ffffff', fg='#64748b', font=self.font_small).pack(anchor='w', pady=(3, 7))
        
        self.create_hotkey_row(frame, "开始输入", lambda: self.config["hotkey"], lambda: self.record_hotkey("hotkey"))
        self.create_hotkey_row(frame, "停止输入", lambda: self.config["stop_hotkey"], lambda: self.record_hotkey("stop_hotkey"))
    
    def create_hotkey_row(self, parent, label, get_config, set_cmd):
        row_frame = tk.Frame(parent, bg='#ffffff')
        row_frame.pack(fill=tk.X, pady=4)
        
        tk.Label(row_frame, text=label, font=self.font_small, width=9, anchor=tk.W,
                bg='#ffffff', fg='#475569').pack(side=tk.LEFT)
        
        var = tk.StringVar(value=get_config())
        if label == "开始输入":
            self.hotkey_var = var
        else:
            self.stop_hotkey_var = var
        
        entry_frame = tk.Frame(row_frame, bg='#f8fafc', highlightbackground='#dbe3ec', highlightthickness=1, padx=10, pady=5)
        entry_frame.pack(side=tk.LEFT, padx=10, fill=tk.X, expand=True)
        
        tk.Label(entry_frame, textvariable=var, font=self.mono_font,
                bg='#f8fafc', fg='#111827').pack(anchor=tk.W)
        ttk.Button(row_frame, text='修改', command=set_cmd, style='Secondary.TButton').pack(side=tk.LEFT)
    
    def create_tray_section(self, parent, row):
        frame = tk.Frame(parent, bg='#ffffff', highlightbackground='#e5e7eb', highlightthickness=1, padx=14, pady=10)
        frame.grid(row=row, column=0, sticky='ew', pady=(0, 10))
        frame.columnconfigure(0, weight=1)
        tk.Label(frame, text='托盘', bg='#ffffff', fg='#17202a', font=('Microsoft YaHei UI', 11, 'bold')).grid(row=0, column=0, sticky='w')
        
        if HAS_PYSTRAY:
            self.hide_to_tray_var = tk.BooleanVar(value=self.config.get("hide_to_tray", True))
            ttk.Checkbutton(frame, text='关闭窗口时隐藏到系统托盘', variable=self.hide_to_tray_var, command=self.on_tray_setting_change, style='App.TCheckbutton').grid(row=1, column=0, sticky='w', pady=(6, 0))
            tk.Label(frame, text='隐藏后可通过托盘图标恢复窗口或退出程序', font=self.font_small, bg='#ffffff', fg='#94a3b8').grid(row=2, column=0, sticky='w', pady=(3, 0))
        else:
            tk.Label(frame, text="⚠ 未安装 pystray 库，托盘功能不可用\n请运行: pip install pystray", 
                    font=self.font_small, bg='#ffffff', fg='#dc2626').grid(row=1, column=0, sticky='w', pady=(6, 0))
    
    def create_status_section(self, parent, row):
        frame = tk.Frame(parent, bg='#17202a', highlightbackground='#17202a', highlightthickness=1, padx=14, pady=11)
        frame.grid(row=row, column=0, sticky='ew', pady=(0, 10))
        tk.Label(frame, text='运行状态', font=('Microsoft YaHei UI', 10, 'bold'), bg='#17202a', fg='#ffffff').pack(anchor='w', pady=(0, 6))
        self.status_var = tk.StringVar(value="✓ 就绪 - 复制文本后按快捷键开始输入")
        self.status_label = tk.Label(frame, textvariable=self.status_var, 
                                     font=self.font_small, bg='#17202a', fg='#d7e2ef',
                                     wraplength=460, justify=tk.LEFT)
        self.status_label.pack(anchor=tk.W)
    
    def create_button_section(self, parent, row):
        frame = tk.Frame(parent, bg='#f7f8fa')
        frame.grid(row=row, column=0, sticky='ew')
        frame.columnconfigure((0, 1), weight=1, uniform='actions')
        self.reset_stop_btn = ttk.Button(frame, text='停止键改为 Esc', command=lambda: self.set_hotkey('stop_hotkey', 'esc'), style='Secondary.TButton')
        self.reset_stop_btn.grid(row=0, column=0, sticky='ew', padx=(0, 4))
        self.test_btn = ttk.Button(frame, text='测试输入', command=self.test_input, style='Primary.TButton')
        self.test_btn.grid(row=0, column=1, sticky='ew', padx=(4, 0))
        self.stop_btn = ttk.Button(frame, text='停止输入', command=self.stop_typing, state=tk.DISABLED, style='Danger.TButton')
        self.stop_btn.grid(row=1, column=0, sticky='ew', padx=(0, 4), pady=(8, 0))
        if HAS_PYSTRAY:
            ttk.Button(frame, text='隐藏到托盘', command=self.hide_to_tray, style='Secondary.TButton').grid(row=1, column=1, sticky='ew', padx=(4, 0), pady=(8, 0))
    
    def on_random_toggle(self):
        use_random = self.use_random_var.get()
        if use_random:
            self.min_speed_entry.configure(state='normal')
            self.max_speed_entry.configure(state='normal')
            self.fixed_speed_entry.configure(state='disabled')
        else:
            self.min_speed_entry.configure(state='disabled')
            self.max_speed_entry.configure(state='disabled')
            self.fixed_speed_entry.configure(state='normal')
    
    def on_tray_setting_change(self):
        if not self.save_config(dict(self.config, hide_to_tray=self.hide_to_tray_var.get())):
            self.hide_to_tray_var.set(self.config['hide_to_tray'])

    def bind_start(self, name):
        def start():
            if not self.recording and (not self.stop_hotkey_hook or self.stop_requested.is_set()):
                self.root.after(0, self.start_typing, foreground_window())
        return load_keyboard().add_hotkey(name, start)

    def record_hotkey(self, key):
        if self.stop_hotkey_hook:
            self.status_var.set("请先停止输入")
            return
        self.cancel_recording()
        try:
            self.remove_hook = load_keyboard().hook(lambda event: self.root.after(0, self.on_key_event, event))
        except Exception as exc:
            self.status_var.set(f'录制失败：{exc}')
            return
        self.recording = key
        self.keys = []
        self.status_var.set('按组合键，Esc 取消')

    def cancel_recording(self):
        if self.recording:
            self.recording = None
            self.remove_hook()
            self.status_var.set('已取消录制')

    def on_key_event(self, event):
        if not self.recording or not event.name:
            return
        name = event.name.removeprefix('left ').removeprefix('right ')
        if name == 'esc':
            return self.cancel_recording()
        if event.event_type == keyboard.KEY_DOWN:
            if name not in self.keys:
                self.keys.append(name)
            return
        if name not in self.keys:
            return
        mods = [k for k in ('ctrl', 'alt', 'shift', 'windows') if k in self.keys]
        regular = [k for k in self.keys if k not in mods]
        self.keys.clear()
        if not mods or len(regular) != 1:
            self.status_var.set('请按修饰键和一个普通键，Esc 取消')
            return
        self.set_hotkey(self.recording, '+'.join(mods + regular))

    def set_hotkey(self, key, name):
        if self.stop_hotkey_hook:
            self.status_var.set("请先停止输入")
            return
        self.cancel_recording()
        if name == self.config[key]:
            self.status_var.set('快捷键未更改')
            return
        other = 'hotkey' if key == 'stop_hotkey' else 'stop_hotkey'
        if set(name.split('+')) == set(self.config[other].lower().split('+')):
            self.status_var.set('开始和停止快捷键不能相同')
            return
        try:
            keyboard.parse_hotkey_combinations(name)
            hook = self.bind_start(name) if key == 'hotkey' else None
        except Exception as exc:
            self.status_var.set(f'快捷键注册失败：{exc}')
            return
        if not self.save_config(dict(self.config, **{key: name})):
            if hook:
                hook()
            return
        if hook:
            if self.start_hotkey_hook:
                self.start_hotkey_hook()
            self.start_hotkey_hook = hook
        (self.hotkey_var if hook else self.stop_hotkey_var).set(name)

    def start_typing(self, target):
        if self.stop_hotkey_hook and self.stop_requested.is_set():
            self.stop_typing()
        if self.stop_hotkey_hook or self.recording:
            return
        if not target or target != foreground_window():
            self.status_var.set('窗口已切换，已取消输入')
            return
        if self.dirty and not self.save_settings():
            return
        try:
            text = load_pyperclip().paste()
        except Exception as exc:
            self.status_var.set(f'读取剪贴板失败：{exc}')
            return
        if not text:
            self.status_var.set('剪贴板为空，请先复制文本')
            return
        self.stop_requested.clear()
        try:
            # 键盘钩子只设标记，不阻塞系统键盘事件。
            self.stop_hotkey_hook = keyboard.add_hotkey(self.config['stop_hotkey'], self.stop_requested.set, suppress=True)
        except Exception as exc:
            self.status_var.set(f'停止键注册失败：{exc}')
            return
        self.stop_btn.config(state=tk.NORMAL)
        self.status_var.set(f'等待输入 0/{len(text)}')
        self.type_next(target, text, 0, time.monotonic(), self.config)

    def type_next(self, target, text, index, due, config):
        self.typing_timer = None
        try:
            if self.stop_requested.is_set():
                return self.stop_typing()
            if foreground_window() != target:
                return self.stop_typing('窗口已切换，输入已停止')
            remaining = due - time.monotonic()
            if index == 0 and any(keyboard.is_pressed(k) for k in config['hotkey'].split('+')):
                if remaining < -3:
                    return self.stop_typing('快捷键未松开，已取消输入')
                wait = 20
            elif remaining > 0:
                wait = max(1, round(remaining * 1000))
            else:
                keyboard.write(text[index], delay=0, exact=True)
                index += 1
                if index == len(text):
                    return self.stop_typing(f'输入完成 {index}/{index}')
                self.status_var.set(f'已输入 {index}/{len(text)}')
                wait = (random.randint(config['min_speed'], config['max_speed'])
                        if config['use_random_speed'] else config['fixed_speed'])
                due = time.monotonic() + wait / 1000
            self.typing_timer = self.root.after(min(wait, 25), self.type_next, target, text, index, due, config)
        except Exception as exc:
            self.stop_typing(f'输入错误：{exc}')

    def stop_typing(self, message='输入已停止'):
        if self.typing_timer is not None:
            self.root.after_cancel(self.typing_timer)
            self.typing_timer = None
        if self.stop_hotkey_hook:
            self.stop_hotkey_hook()
            self.stop_hotkey_hook = None
            self.stop_btn.config(state=tk.DISABLED)
            self.status_var.set(message)

    def test_input(self):
        test_text = "这是一段测试文本，用于测试模拟输入功能。"
        try:
            load_pyperclip().copy(test_text)
        except Exception as exc:
            self.status_var.set(f'复制失败：{exc}')
            return
        self.status_var.set("✓ 已复制测试文本，请将光标放在输入框中，然后按快捷键")

    def schedule_save(self, *_):
        self.dirty = True
        if self.save_timer:
            self.root.after_cancel(self.save_timer)
        self.save_timer = self.root.after(600, self.save_settings)

    def save_settings(self):
        if self.save_timer:
            self.root.after_cancel(self.save_timer)
            self.save_timer = None
        try:
            low, high, fixed = (int(var.get()) for var in self.speed_vars)
            if min(low, high, fixed) < 0:
                raise ValueError
        except ValueError:
            self.status_var.set('延迟必须是非负整数，设置未保存')
            return False
        if low > high:
            self.status_var.set('最小延迟不能超过最大延迟，设置未保存')
            return False
        config = dict(self.config, min_speed=low, max_speed=high, fixed_speed=fixed,
                      use_random_speed=self.use_random_var.get())
        self.dirty = not self.save_config(config)
        return not self.dirty

    def create_tray_icon(self):
        pystray_module, Image, ImageDraw = load_tray()

        def create_image():
            width = 64
            height = 64
            color1 = (15, 118, 110)
            color2 = (255, 255, 255)
            image = Image.new('RGB', (width, height), color2)
            dc = ImageDraw.Draw(image)
            dc.rectangle([8, 8, 56, 56], fill=color1)
            dc.rectangle([16, 20, 48, 28], fill=color2)
            dc.rectangle([16, 32, 48, 40], fill=color2)
            dc.rectangle([16, 44, 36, 52], fill=color2)
            return image
        
        return pystray_module.Icon(
            "simulated_input",
            create_image(),
            "模拟输入工具",
            menu=pystray_module.Menu(
                pystray_module.MenuItem("显示窗口", self.show_window, default=True),
                pystray_module.MenuItem("开始输入", lambda: self.root.after(0, self.start_typing, foreground_window())),
                pystray_module.MenuItem("停止输入", lambda: self.root.after(0, self.stop_typing)),
                pystray_module.Menu.SEPARATOR,
                pystray_module.MenuItem("退出", lambda: self.root.after(0, self.quit_app))
            )
        )
    
    def setup_tray(self):
        self.tray_icon = self.create_tray_icon()
        tray_thread = threading.Thread(target=self.run_tray, daemon=True)
        tray_thread.start()
    
    def run_tray(self):
        if self.tray_icon:
            self.tray_icon.run()
    
    def hide_to_tray(self):
        if HAS_PYSTRAY:
            self.cancel_recording()
            if self.dirty and not self.save_settings():
                return
            self.root.withdraw()
    
    def show_window(self, icon=None, item=None):
        self.root.after(0, self.root.deiconify)
    
    def quit_app(self):
        self.stop_typing()
        self.cancel_recording()
        if self.dirty and not self.save_settings():
            self.root.deiconify()
            if not messagebox.askyesno('未保存', self.status_var.get() + '。放弃修改并退出？'):
                return
        if self.start_hotkey_hook:
            self.start_hotkey_hook()
        if self.tray_icon:
            self.tray_icon.stop()
        self.root.destroy()
    
    def on_closing(self):
        if HAS_PYSTRAY and self.tray_icon:
            if self.config.get("hide_to_tray", True):
                self.hide_to_tray()
            else:
                self.quit_app()
        else:
            self.quit_app()

def main():
    handle = acquire_instance()
    if sys.platform == 'win32' and handle is None:
        return
    try:
        run_app()
    finally:
        if handle is not None:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))

def run_app():
    enable_dpi_awareness()
    root = tk.Tk()
    app = SimulatedInputApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
