import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EnvironmentScriptTests(unittest.TestCase):
    def read_bat(self, name):
        raw = (ROOT / name).read_bytes()
        self.assertIn(b"\r\n", raw, f"{name} must use CRLF")
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{name} contains LF-only line endings")
        return raw.decode("ascii")

    def test_setup_creates_project_local_venv(self):
        text = self.read_bat("Setup_Optional_Dependencies.bat")
        self.assertIn('set "VENV_DIR=%~dp0.venv"', text)
        self.assertIn('set "VENV_PY=%VENV_DIR%\\Scripts\\python.exe"', text)
        self.assertIn('-m venv "%VENV_DIR%"', text)

    def test_setup_installs_with_venv_python(self):
        text = self.read_bat("Setup_Optional_Dependencies.bat")
        self.assertIn('"%VENV_PY%" -m pip install -r "%~dp0requirements-optional.txt"', text)
        self.assertNotIn('pip install --user', text)
        self.assertIn('set "PIP_USER="', text)

    def test_run_prefers_project_venv(self):
        text = self.read_bat("Run.bat")
        self.assertIn('if exist "%VENV_PY%"', text)
        self.assertIn('set "PY_EXE=%VENV_PY%"', text)
        self.assertIn('source\\main.py', text)

    def test_tests_prefers_project_venv(self):
        text = self.read_bat("Run_Tests.bat")
        self.assertIn('if exist "%VENV_PY%"', text)
        self.assertIn('unittest discover -s tests -v', text)

    def test_release_no_system_python_fallback(self):
        for name in ('Run.bat','Run_Tests.bat'):
            text=self.read_bat(name)
            self.assertNotIn('where py',text)
            self.assertNotIn('where python',text)
            self.assertIn('sys.prefix != sys.base_prefix',text)
            self.assertIn('V0.7.5-dev_GUI_Preview',text)

    def test_test_script_returns_exit_status(self):
        text=self.read_bat('Run_Tests.bat')
        self.assertIn('set "TEST_EXIT=1"',text)
        self.assertIn('endlocal & exit /b %TEST_EXIT%',text)

    def test_diagnostics_reports_venv_and_packages(self):
        text = self.read_bat("Diagnose.bat")
        self.assertIn('sys.executable', text)
        self.assertIn('sys.prefix', text)
        self.assertIn('site.ENABLE_USER_SITE', text)
        self.assertIn("find_spec('PIL')", text)
        self.assertIn("find_spec('UnityPy')", text)

    def test_requirements_keep_optional_dependencies(self):
        text = (ROOT / 'requirements-optional.txt').read_text(encoding='utf-8')
        self.assertIn('Pillow', text)
        self.assertIn('UnityPy', text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
