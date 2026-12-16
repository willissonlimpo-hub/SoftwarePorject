"""GUI entry point — launchable via `videocaptioner` (no args) or `python -m videocaptioner.ui.main`."""

import os
import platform
import sys


def main():
    import traceback

    # Windows GUI executables have no console streams; dependency initializers
    # still expect writable stdout/stderr (for example progress/log handlers).
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))

    from PyQt5.QtCore import Qt, QTranslator
    from PyQt5.QtWidgets import QApplication

    from videocaptioner.config import APP_DISPLAY_NAME, TRANSLATIONS_PATH

    # Suppress qfluentwidgets ad
    with open(os.devnull, "w") as _devnull:
        sys.stdout, _stdout = _devnull, sys.stdout
        from qfluentwidgets import FluentTranslator

        sys.stdout = _stdout

    from videocaptioner.ui.common.studio_theme import initialize_fonts

    # Qt platform plugin path
    lib_folder = "Lib" if platform.system() == "Windows" else "lib"
    plugin_path = os.path.join(sys.prefix, lib_folder, "site-packages", "PyQt5", "Qt5", "plugins")
    # Frozen applications use the plugin directory configured by PyInstaller.
    if not getattr(sys, "frozen", False) and os.path.isdir(plugin_path):
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugin_path

    # Account selection must precede imports that capture settings/cache paths.
    import json

    from videocaptioner.config import GLOBAL_APPDATA_PATH

    try:
        display_scale = json.loads(
            (GLOBAL_APPDATA_PATH / "display.json").read_text(encoding="utf-8")
        ).get("scale", "Auto")
    except (OSError, ValueError, AttributeError):
        display_scale = "Auto"
    if display_scale in (1, 1.25, 1.5, 1.75, 2):
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
        os.environ["QT_SCALE_FACTOR"] = str(display_scale)
    else:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setAttribute(Qt.AA_DontCreateNativeWidgetSiblings, True)  # type: ignore
    initialize_fonts()

    app.setQuitOnLastWindowClosed(False)
    from contextlib import suppress

    from PyQt5.QtWidgets import QMessageBox

    from videocaptioner.core.data.client import AccountAPI
    from videocaptioner.core.data.common import DataError
    from videocaptioner.core.data.local_service import start_local_account_service
    from videocaptioner.core.data.session import activate, deactivate
    from videocaptioner.ui.view.account_interface import LoginDialog

    try:
        account_service = start_local_account_service()
    except Exception as error:
        QMessageBox.critical(
            None,
            "无法启动账户服务",
            f"本地账户服务启动失败，请检查数据目录权限后重试。\n{error}",
        )
        return

    login = None
    relaunch_command = None
    try:
        try:
            login = LoginDialog(AccountAPI(account_service.url if account_service else None))
            if not login.exec_():
                if login.user:
                    login.user.logout()
                return
            from PyQt5.QtCore import QLockFile

            from videocaptioner.config import GLOBAL_APPDATA_PATH

            lock_path = GLOBAL_APPDATA_PATH / "users" / login.user.user_id
            lock_path.mkdir(parents=True, exist_ok=True)
            account_lock = QLockFile(str(lock_path / "session.lock"))
            if not account_lock.tryLock(0):
                login.user.logout()
                QMessageBox.information(
                    None, "账户正在使用", "此账户已在另一个窗口登录，请先关闭原窗口。"
                )
                return
            activate(login.user)
            login.deleteLater()
        except Exception as error:
            if login and login.user:
                with suppress(DataError):
                    login.user.logout()
            QMessageBox.critical(None, "无法打开用户数据", str(error))
            return

        from videocaptioner.core.utils.cache import disable_cache, enable_cache
        from videocaptioner.core.utils.logger import setup_logger
        from videocaptioner.ui.common.config import cfg
        from videocaptioner.ui.view.main_window import MainWindow

        logger = setup_logger("VideoCaptioner")

        def exception_hook(exctype, value, tb):
            if isinstance(value, DataError):
                QMessageBox.warning(None, "账户服务", str(value))
                return
            logger.error("".join(traceback.format_exception(exctype, value, tb)))
            sys.__excepthook__(exctype, value, tb)

        sys.excepthook = exception_hook
        if cfg.get(cfg.cache_enabled):
            enable_cache()
        else:
            disable_cache()

        # i18n
        locale = cfg.get(cfg.language).value
        app.installTranslator(FluentTranslator(locale))
        my_translator = QTranslator()
        my_translator.load(str(TRANSLATIONS_PATH / f"VideoCaptioner_{locale.name()}.qm"))
        app.installTranslator(my_translator)

        try:
            w = MainWindow()
        except DataError as error:
            with suppress(DataError):
                deactivate()
            QMessageBox.critical(None, "无法读取账户数据", str(error))
            return
        w.show()
        app.setQuitOnLastWindowClosed(True)
        code = app.exec_()
        try:
            deactivate()
        except DataError:
            QMessageBox.warning(
                None, "未能连接服务端", "本机凭证已清除，服务端会话将在到期后失效。"
            )
        if getattr(w, "logout_requested", False):
            import atexit

            atexit.unregister(w.stop)
            w.stop()
            account_lock.unlock()
            relaunch_command = (
                [sys.executable]
                if getattr(sys, "frozen", False)
                else [sys.executable, "-m", "videocaptioner.ui.main"]
            )
    finally:
        if account_service is not None:
            with suppress(Exception):
                account_service.stop()
    if relaunch_command:
        import subprocess

        subprocess.Popen(relaunch_command, cwd=os.getcwd(), close_fds=True)
    sys.exit(code)


if __name__ == "__main__":
    main()
