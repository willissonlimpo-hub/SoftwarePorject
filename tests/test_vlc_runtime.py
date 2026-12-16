from videocaptioner.core.utils.vlc_runtime import (
    configure_vlc_environment,
    find_vlc_directory,
    vlc_library_names,
)


def fake_vlc(tmp_path):
    runtime = tmp_path / "portable-vlc"
    runtime.mkdir()
    (runtime / vlc_library_names()[0]).write_bytes(b"fake")
    (runtime / "plugins").mkdir()
    return runtime.resolve()


def test_vlc_home_override_configures_python_vlc(tmp_path):
    runtime = fake_vlc(tmp_path)
    environment = {"VLC_HOME": str(runtime), "PATH": ""}

    assert configure_vlc_environment(environ=environment, include_system=False) == runtime
    assert environment["PYTHON_VLC_MODULE_PATH"] == str(runtime)
    assert environment["VLC_PLUGIN_PATH"] == str(runtime / "plugins")


def test_bundled_runtime_is_used_when_override_is_invalid(tmp_path):
    runtime = fake_vlc(tmp_path)
    environment = {"VLC_HOME": str(tmp_path / "missing"), "PATH": ""}

    found = find_vlc_directory(
        extra_candidates=(tmp_path / "missing", runtime),
        environ=environment,
        include_system=False,
    )

    assert found == runtime


def test_missing_runtime_is_reported_as_none(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert (
        find_vlc_directory(
            extra_candidates=(empty,),
            environ={"PATH": ""},
            include_system=False,
        )
        is None
    )
