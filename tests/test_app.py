import ctypes
import json
import subprocess
import tempfile
import sys
import tkinter as tk
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import main


class AppTests(unittest.TestCase):
    def test_normal_startup(self):
        with patch.object(main, 'acquire_instance', return_value=123), patch.object(
            main.ctypes.windll.kernel32, 'CloseHandle'
        ), patch.object(main, 'run_app') as run:
            main.main()
            run.assert_called_once()

    def test_layout_at_common_scales(self):
        main.enable_dpi_awareness()
        for scale in (1, 1.25, 1.5, 2):
            with self.subTest(scale=scale):
                root = tk.Tk()
                root.withdraw()
                self.addCleanup(root.destroy)
                root.tk.call('tk', 'scaling', 96 * scale / 72)
                with patch.object(main.SimulatedInputApp, 'initialize_background_features'), patch.object(
                    main.SimulatedInputApp, 'load_config', return_value=main.DEFAULT_CONFIG.copy()
                ):
                    app = main.SimulatedInputApp(root)
                    root.deiconify()
                    root.update()
                    pending = [root]
                    while pending:
                        parent = pending.pop()
                        for child in parent.winfo_children():
                            pending.append(child)
                            if child.winfo_ismapped():
                                self.assertLessEqual(child.winfo_x() + child.winfo_width(), parent.winfo_width() + 2)
                                self.assertLessEqual(child.winfo_y() + child.winfo_height(), parent.winfo_height() + 2)
                                if child.winfo_class() in ('Label', 'TLabel', 'TButton'):
                                    self.assertGreaterEqual(child.winfo_width(), child.winfo_reqwidth() - 2)
                    app.use_random_var.set(False)
                    app.on_random_toggle()
                    root.after_cancel(app.save_timer)
                    self.assertTrue(app.min_speed_entry.instate(['disabled']))
                    self.assertTrue(app.fixed_speed_entry.instate(['!disabled']))
                root.withdraw()

    @unittest.skipUnless(sys.platform == 'win32', 'Windows mutex')
    def test_single_instance_across_processes(self):
        name = 'Local\\SimulatedInputTool.Test.' + uuid.uuid4().hex
        with patch.object(main, 'INSTANCE_MUTEX_NAME', name):
            handle = main.acquire_instance()
            self.assertIsNotNone(handle)
            try:
                code = (
                    'import main; '
                    f'main.INSTANCE_MUTEX_NAME = {name!r}; '
                    'assert main.acquire_instance() is None'
                )
                subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).resolve().parents[1], check=True, timeout=10)
            finally:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
            handle = main.acquire_instance()
            self.assertIsNotNone(handle)
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))


class InputTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        folder = tempfile.TemporaryDirectory(dir='tmp' if Path('tmp').is_dir() else None)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'config.json'
        self.keyboard = Mock(KEY_DOWN='down')
        self.keyboard.is_pressed.return_value = False
        self.clipboard = Mock()
        patches = patch.multiple(main, CONFIG_FILE=str(self.path), keyboard=self.keyboard,
                                 pyperclip=self.clipboard, foreground_window=Mock(return_value=42),
                                 HAS_PYSTRAY=False)
        patches.start()
        self.addCleanup(patches.stop)
        self.app = main.SimulatedInputApp(self.root)
        self.root.update()
        self.app.config.update(use_random_speed=False, fixed_speed=0)

    def test_stop_and_restart(self):
        self.clipboard.paste.side_effect = ['AB', 'XYZ']
        self.app.start_typing(42)
        self.assertIn('1/2', self.app.status_var.get())
        self.keyboard.add_hotkey.call_args.args[1]()
        self.app.start_typing(42)
        self.root.update()
        self.assertEqual(''.join(c.args[0] for c in self.keyboard.write.call_args_list), 'AXYZ')
        self.assertIn('3/3', self.app.status_var.get())
        self.assertIsNone(self.app.stop_hotkey_hook)

    def test_wait_for_start_key_release(self):
        self.clipboard.paste.return_value = 'A'
        self.keyboard.is_pressed.return_value = True
        self.keyboard.add_hotkey.call_args.args[1]()
        self.root.update()
        self.keyboard.write.assert_not_called()
        self.keyboard.is_pressed.return_value = False
        self.root.after(100, self.root.quit)
        self.root.mainloop()
        self.keyboard.write.assert_called_once_with('A', delay=0, exact=True)

    def test_switch_window(self):
        self.clipboard.paste.return_value = 'AB'
        self.app.start_typing(42)
        main.foreground_window.return_value = 77
        self.root.update()
        self.keyboard.write.assert_called_once_with('A', delay=0, exact=True)
        self.assertIn('窗口已切换', self.app.status_var.get())

    def test_stop_during_long_delay(self):
        self.app.config['fixed_speed'] = 60000
        self.clipboard.paste.return_value = 'AB'
        self.app.start_typing(42)
        self.keyboard.add_hotkey.call_args.args[1]()
        self.root.after(120, self.root.quit)
        self.root.mainloop()
        self.assertIsNone(self.app.typing_timer)
        self.keyboard.write.assert_called_once()
        self.keyboard.add_hotkey.return_value.assert_called_once()

    def test_invalid_settings_do_not_change_config(self):
        before = self.app.config.copy()
        original = self.path.read_bytes()
        self.app.min_speed_var.set('80')
        for value in ('', '-1', 'abc', '40'):
            self.app.max_speed_var.set(value)
            self.assertFalse(self.app.save_settings())
            self.assertEqual(self.app.config, before)
            self.assertEqual(self.path.read_bytes(), original)

    def test_auto_save(self):
        self.app.fixed_speed_var.set('123')
        self.app.use_random_var.set(False)
        self.root.after(750, self.root.quit)
        self.root.mainloop()
        config = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(config['fixed_speed'], 123)
        self.assertFalse(config['use_random_speed'])

    def test_failed_replace_keeps_settings_and_hook(self):
        original = self.path.read_bytes()
        old_hook = self.app.start_hotkey_hook
        new_hook = Mock()
        self.keyboard.add_hotkey.return_value = new_hook
        with patch.object(main.os, 'replace', side_effect=PermissionError('denied')):
            self.app.set_hotkey('hotkey', 'alt+x')
        self.assertIn('保存失败', self.app.status_var.get())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.app.config['hotkey'], 'ctrl+alt+v')
        old_hook.assert_not_called()
        new_hook.assert_called_once()

    def test_record_cancel_and_restore_esc(self):
        self.app.record_hotkey('stop_hotkey')
        event = Mock()
        event.name = 'esc'
        self.app.on_key_event(event)
        self.assertIsNone(self.app.recording)
        self.app.set_hotkey('stop_hotkey', 'alt+x')
        self.app.reset_stop_btn.invoke()
        self.assertEqual(self.app.load_config()['stop_hotkey'], 'esc')

    def test_clipboard_failure(self):
        self.clipboard.paste.side_effect = OSError('busy')
        self.app.start_typing(42)
        self.assertIn('读取剪贴板失败', self.app.status_var.get())
        self.keyboard.write.assert_not_called()


if __name__ == '__main__':
    unittest.main()
