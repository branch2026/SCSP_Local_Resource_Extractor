"""Non-destructive release smoke test: uses a fresh temporary user profile and synthetic index fixture."""
import importlib.util
import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "source"))


def main():
    with tempfile.TemporaryDirectory(prefix="scsp-lre-clean-") as tmp:
        profile = Path(tmp) / "Fresh User"
        profile.mkdir()
        # Must run before importing the application. Do not touch the operator's settings/cache.
        for key, path in {"HOME": profile, "USERPROFILE": profile,
                          "LOCALAPPDATA": profile / "AppData" / "Local",
                          "APPDATA": profile / "AppData" / "Roaming",
                          "TEMP": Path(tmp), "TMP": Path(tmp)}.items():
            os.environ[key] = str(path)
        os.environ.pop("HOMEDRIVE", None)
        os.environ.pop("HOMEPATH", None)
        tempfile.tempdir = str(Path(tmp))
        import tkinter
        from scsp_lre import ui
        from scsp_lre import __version__
        failures = []
        # Fail instead of blocking on any unexpected dialog in noninteractive tests.
        def error(*args, **kwargs):
            failures.append(str(args))
        ui.messagebox.showerror = error
        ui.messagebox.showwarning = error
        ui.messagebox.showinfo = error
        app = ui.App()
        app.report_callback_exception = lambda a, b, c: failures.append("".join(traceback.format_exception(a, b, c)))
        try:
            app.update()
            assert app.index_path is None and app.master_dir is None and app.db is None
            assert ui.release_settings().is_relative_to(profile)
            assert app.config_path.is_relative_to(profile)
            title = app.title()
            assert __version__ in title, title
            empty = dict(version=__version__, window_title=title, manual_import_required=True,
                         config_initially_absent=not app.config_path.exists())
            print("EMPTY_STARTUP", json.dumps(empty, ensure_ascii=False), flush=True)
            # Build a valid synthetic index in scratch, not a real game index.
            from scsp_lre.catalog_db import file_key
            entries = []
            for i, name in enumerate(("probe_icon.png", "probe_model.prefab", "probe_material.mat"), 1):
                entry = dict(id="probe/" + name, catalog="probe", name=name,
                             type=name.rsplit(".", 1)[1], size=100+i,
                             checksum=i, label_crc=i+100, seed=0, resource_type=64,
                             dependencies=[], content_addresses=[])
                entry["file"] = file_key(entry)
                entries.append(entry)
            fixture = Path(tmp) / "synthetic-index.json"
            fixture.write_text(json.dumps(dict(schema=1, game_version="0.0.0",
                                              resource_version="123456@synthetic=", entries=entries)),
                               encoding="utf-8")
            expected = len(entries)
            app._load_index_async(fixture)
            deadline = time.monotonic() + 45
            while app._loading or app.filter_busy or app.page_busy or app.preview_pending:
                app.update()
                if failures:
                    raise RuntimeError(failures)
                if time.monotonic() > deadline:
                    raise TimeoutError("fixture import or asynchronous UI did not settle")
                time.sleep(.02)
            app.update()
            assert not failures, failures
            assert app.index is not None and app.index["resources"] == expected
            assert app.db_path.is_relative_to(profile)
            print("SYNTHETIC_INDEX_IMPORT", json.dumps({"resources": expected, "sqlite_created": True}), flush=True)
            app._on_close()
            assert app.closing and app.config_path.is_file(), failures
            deps = {name: bool(importlib.util.find_spec(name)) for name in ("tkinter", "PIL", "lz4", "cryptography", "UnityPy")}
            print("CLEAN_STARTUP_PASS", json.dumps({"python": sys.version.split()[0], "platform": sys.platform,
                  "isolated_venv": sys.prefix != sys.base_prefix, "dependencies": deps, "close": True}), flush=True)
        finally:
            if not app.closing:
                try:
                    app.destroy()
                except tkinter.TclError:
                    pass


if __name__ == "__main__":
    main()
