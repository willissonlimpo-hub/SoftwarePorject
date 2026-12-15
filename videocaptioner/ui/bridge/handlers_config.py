from pathlib import Path

from PyQt5.QtWidgets import QFileDialog
from qfluentwidgets import (
    BoolValidator,
    FolderValidator,
    OptionsValidator,
    RangeValidator,
)

from videocaptioner.ui.common.config import cfg

from .handlers_common import (
    config_items,
    is_secret_key,
    json_value,
    optional_str,
    require_list,
    require_str,
    serialize_item,
)
from .protocol import BridgeError


def _serialized(item, value):
    try:
        return json_value(item.serializer.serialize(value))
    except Exception:
        return json_value(value)


def _field_type_and_extras(key, item, default):
    validator = item.validator
    field = {}

    if is_secret_key(key):
        return "secret", field
    if isinstance(validator, BoolValidator):
        return "bool", field
    if isinstance(validator, RangeValidator):
        field["min"] = json_value(validator.min)
        field["max"] = json_value(validator.max)
        return ("int" if type(item.value) is int else "float"), field
    if isinstance(validator, FolderValidator) or key.endswith("_dir"):
        return "folder", field
    if isinstance(validator, OptionsValidator):
        options = []
        for option in getattr(validator, "options", []) or []:
            value = _serialized(item, option)
            options.append({"value": value, "label": str(value)})
        if options:
            field["options"] = options
            return "enum", field
        return "string", field
    if key == "workflow_mode":
        field["options"] = [
            {"value": "review", "label": "人工确认"},
            {"value": "auto", "label": "自动处理"},
        ]
        return "enum", field

    lowered = key.lower()
    if lowered.endswith("color") or (
        isinstance(default, str)
        and default.startswith("#")
        and len(default) in (7, 9)
    ):
        return "color", field
    current = item.value
    if isinstance(current, bool):
        return "bool", field
    if isinstance(current, int):
        return "int", field
    if isinstance(current, float):
        return "float", field
    return "string", field


def handle_config_describe(service, params):
    fields = []
    for key, item in config_items().items():
        default = _serialized(item, item.defaultValue)
        field_type, extras = _field_type_and_extras(key, item, default)
        field = {
            "key": key,
            "title": key,
            "group": item.group,
            "type": field_type,
            "default": default,
            "value": serialize_item(item),
            "restart": bool(getattr(item, "restart", False)),
        }
        field.update(extras)
        fields.append(field)
    return {"fields": fields}


def _cfg_text(key):
    value = cfg.get(config_items()[key])
    return "" if value is None else str(value)


def handle_config_test_connection(service, params):
    target = require_str(params, "target")
    if target == "llm":
        from videocaptioner.core.llm.check_llm import (
            check_llm_connection,
            get_available_models,
        )

        service_value = cfg.llm_service.value
        prefix = getattr(service_value, "name", str(service_value)).lower()
        base = _cfg_text(f"{prefix}_api_base")
        api_key = _cfg_text(f"{prefix}_api_key")
        model = _cfg_text(f"{prefix}_model")
        ok, message = check_llm_connection(base, api_key, model)
        result = {"ok": bool(ok), "message": str(message or "")}
        if ok:
            result["models"] = list(get_available_models(base, api_key) or [])
        return result
    if target == "whisper":
        from videocaptioner.core.llm.check_whisper import check_whisper_connection

        ok, message = check_whisper_connection(
            _cfg_text("whisper_api_base"),
            _cfg_text("whisper_api_key"),
            _cfg_text("whisper_api_model"),
        )
        return {"ok": bool(ok), "message": str(message or "")}
    raise BridgeError("INVALID_PARAMS", 'target 必须是 "llm" 或 "whisper"')


def _run_modal(dialog):
    from videocaptioner.ui.common.studio_theme import polish_dialog

    polish_dialog(dialog)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return bool(dialog.exec_())


def handle_dialog_pick_folder(service, params):
    title = optional_str(params, "title") or "选择文件夹"
    initial_dir = optional_str(params, "initial_dir") or ""
    path = QFileDialog.getExistingDirectory(None, title, initial_dir)
    if path:
        return {"path": path, "cancelled": False}
    return {"path": None, "cancelled": True}


def handle_shell_reveal_path(service, params):
    path = require_str(params, "path")
    target = Path(path)
    if not target.exists():
        raise BridgeError(
            "FILE_NOT_FOUND", f"路径不存在: {path}", {"path": path}
        )
    from videocaptioner.core.utils.platform_utils import (
        open_folder,
        reveal_in_explorer,
    )

    if target.is_dir():
        open_folder(str(target))
    else:
        reveal_in_explorer(str(target))
    return {"ok": True}


def handle_dialog_confirm_overwrite(service, params):
    paths = require_list(
        params,
        "paths",
        lambda item: isinstance(item, str) and bool(item.strip()),
    )
    from videocaptioner.ui.components.OverwriteConfirmDialog import (
        confirm_overwrite,
    )

    return {"confirmed": bool(confirm_overwrite(None, paths))}


def handle_dialog_open_language(service, params):
    model_text = optional_str(params, "model")
    if not model_text:
        model = cfg.transcribe_model.value
    else:
        from videocaptioner.core.entities import (
            TranscribeModelEnum,
            resolve_transcribe_model,
        )

        model = resolve_transcribe_model(model_text)
        if model is None:
            try:
                model = TranscribeModelEnum[model_text.upper()]
            except KeyError as exc:
                raise BridgeError(
                    "INVALID_PARAMS",
                    f"不支持的转录模型: {model_text}",
                    {"model": model_text},
                ) from exc

    from videocaptioner.ui.components.LanguageSettingDialog import (
        LanguageSettingDialog,
    )

    dialog = LanguageSettingDialog(model, None)
    with service.config_source("dialog"):
        confirmed = _run_modal(dialog)
    result = {"confirmed": confirmed}
    if confirmed:
        result["language"] = serialize_item(config_items()["transcribe_language"])
    return result


def handle_dialog_open_prompt(service, params):
    from videocaptioner.ui.view.subtitle_interface import PromptDialog

    dialog = PromptDialog(None)
    with service.config_source("dialog"):
        confirmed = _run_modal(dialog)
    if confirmed:
        return {
            "confirmed": True,
            "prompt": serialize_item(config_items()["custom_prompt_text"]),
        }
    return {"confirmed": False}


def handle_dialog_open_subtitle_settings(service, params):
    from videocaptioner.ui.components.SubtitleSettingDialog import (
        SubtitleSettingDialog,
    )

    dialog = SubtitleSettingDialog(None)
    with service.config_source("dialog"):
        _run_modal(dialog)
    return {"closed": True}


def handle_dialog_open_transcription_settings(service, params):
    from videocaptioner.ui.components.TranscriptionSettingDialog import (
        TranscriptionSettingDialog,
    )

    dialog = TranscriptionSettingDialog(None)
    with service.config_source("dialog"):
        _run_modal(dialog)
    return {"closed": True}


def handle_dialog_open_model_manager(service, params):
    model = require_str(params, "model")
    if model == "whisper_cpp":
        from videocaptioner.ui.components.WhisperCppSettingWidget import (
            WhisperCppDownloadDialog,
        )

        dialog_cls = WhisperCppDownloadDialog
    elif model == "faster_whisper":
        from videocaptioner.ui.components.FasterWhisperSettingWidget import (
            FasterWhisperDownloadDialog,
        )

        dialog_cls = FasterWhisperDownloadDialog
    else:
        raise BridgeError(
            "INVALID_PARAMS",
            'model 必须是 "whisper_cpp" 或 "faster_whisper"',
            {"model": model},
        )
    dialog = dialog_cls(None)
    _run_modal(dialog)
    return {"closed": True}


def install_config_hooks(service):
    if getattr(service, "_config_hooks_installed", False):
        return
    for key, item in config_items().items():
        item.valueChanged.connect(
            lambda *_args, key=key: service._on_config_item_changed(key)
        )
    service._config_hooks_installed = True
    service.refresh_config_cache()


HANDLERS = {
    "config.describe": handle_config_describe,
    "config.test_connection": handle_config_test_connection,
    "dialog.pick_folder": handle_dialog_pick_folder,
    "shell.reveal_path": handle_shell_reveal_path,
    "dialog.confirm_overwrite": handle_dialog_confirm_overwrite,
    "dialog.open_language": handle_dialog_open_language,
    "dialog.open_prompt": handle_dialog_open_prompt,
    "dialog.open_subtitle_settings": handle_dialog_open_subtitle_settings,
    "dialog.open_transcription_settings": handle_dialog_open_transcription_settings,
    "dialog.open_model_manager": handle_dialog_open_model_manager,
}
