"""Model manager rules: what fits, what is found, what activation persists."""

import os

import pytest

from clipper import hardware, models


@pytest.fixture
def low_memory(monkeypatch):
    monkeypatch.setattr(hardware, "memory_gb", lambda: (16.0, 1.0))
    monkeypatch.setattr(hardware, "probe", lambda: {"memory": {"total_gb": 16.0, "available_gb": 1.0}})


def test_small_models_fit_when_the_machine_is_busy(low_memory):
    # 0.15 GB into 1 GB free is fine; a fixed reserve would wrongly reject it.
    assert models._fits(0.15) is True
    assert models._fits(0.49) is True
    assert models._fits(4.7) is False


def test_fits_uses_at_most_three_quarters_of_free_memory(low_memory):
    assert models._fits(0.74) is True
    assert models._fits(0.76) is False


def test_failed_memory_probe_falls_back_to_half_of_total(monkeypatch):
    monkeypatch.setattr(hardware, "memory_gb", lambda: (16.0, 0.0))
    assert models._available_gb() == pytest.approx(8.0)


def test_the_manifest_offers_multilingual_speech_models():
    by_id = {model["id"]: model for model in hardware.MODELS}
    assert by_id["whisper-small"]["filename"] == "ggml-small.bin"
    assert not by_id["whisper-small"]["filename"].endswith(".en.bin")
    assert by_id["whisper-large-v3-turbo"]["filename"] == "ggml-large-v3-turbo-q5_0.bin"


def test_advice_prefers_a_multilingual_speech_model():
    advice = hardware.advise(
        {
            "os": "Windows",
            "memory": {"total_gb": 16.0},
            "primary_gpu": {"vendor": "intel", "vram_gb": 0.0},
            "ffmpeg": True,
        }
    )
    assert advice["asr"] is not None
    assert not advice["asr"]["filename"].endswith(".en.bin")


def test_the_face_model_is_listed_but_cannot_be_activated(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    items = {item.id: item for item in models.statuses("A")}
    assert items["face-yunet"].kind == "face"
    assert items["face-yunet"].installed is False
    path = models.face_model_path()
    assert path.parent == tmp_path
    assert path.name == "face_detection_yunet_2023mar.onnx"
    path.write_bytes(b"x" * 2048)
    with pytest.raises(ValueError, match="cannot be activated"):
        models.activate("face-yunet")


def test_unknown_model_raises():
    with pytest.raises(KeyError):
        models.download("no-such-model")


def test_activating_a_model_that_was_never_downloaded_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    with pytest.raises(FileNotFoundError):
        models.activate("whisper-base-en")


def test_activating_an_unactivatable_kind_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    model = models.find("silero-vad")
    (tmp_path / model["filename"]).write_bytes(b"\0" * 2048)
    # vad is activatable; a made-up kind must not crash the route either.
    assert models.ACTIVE_KEYS.get("vad")
    with pytest.raises(KeyError):
        models.activate("not-a-model")


def test_find_whisper_cli_prefers_an_explicit_env_path(tmp_path, monkeypatch):
    binary = tmp_path / "whisper-cli.exe"
    binary.write_bytes(b"x")
    monkeypatch.setenv("CLIPPER_WHISPER_CLI", str(binary))
    assert hardware.find_whisper_cli() == str(binary)


def test_find_whisper_cli_searches_a_bin_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("CLIPPER_WHISPER_CLI", raising=False)
    binary = tmp_path / "whisper-cli.exe"
    binary.write_bytes(b"x")
    assert hardware.find_whisper_cli([tmp_path]) == str(binary)


def test_find_whisper_cli_ignores_a_control_panel_applet_on_path(tmp_path, monkeypatch):
    """which("main") answers main.CPL on Windows; that is not a whisper binary."""
    if os.name != "nt":
        pytest.skip("PATHEXT substitution is a Windows behaviour")
    monkeypatch.delenv("CLIPPER_WHISPER_CLI", raising=False)
    (tmp_path / "main.CPL").write_bytes(b"x")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD;.CPL")
    assert hardware.find_whisper_cli([tmp_path]) == ""


def test_find_whisper_cli_reports_nothing_when_absent(tmp_path, monkeypatch):
    monkeypatch.delenv("CLIPPER_WHISPER_CLI", raising=False)
    monkeypatch.setattr(hardware, "WHISPER_BINARIES", ("definitely-not-installed-xyz",))
    assert hardware.find_whisper_cli([tmp_path]) == ""

def _custom_payload(**overrides):
    payload = {
        "label": "My speech model",
        "kind": "asr",
        "url": "https://example.com/ggml-custom.bin",
        "filename": "ggml-custom.bin",
        "size_gb": 0.2,
        "sha256": "",
    }
    payload.update(overrides)
    return payload


def test_custom_models_are_registered_listed_and_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    entry = models.add_custom(_custom_payload())
    assert entry["custom"] is True
    assert any(item.id == entry["id"] for item in models.statuses("A"))
    (tmp_path / entry["filename"]).write_bytes(b"lmgg" + b"x" * 2048)
    item = next(item for item in models.statuses("A") if item.id == entry["id"])
    assert item.installed is True
    assert models.summary()["custom_count"] == 1

    removed = models.remove_custom(entry["id"])
    assert removed["ok"] is True
    assert not (tmp_path / entry["filename"]).exists()
    assert not any(item.id == entry["id"] for item in models.statuses("A"))


def test_custom_model_validation_rejects_paths_and_bad_kinds(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    with pytest.raises(ValueError, match="kind"):
        models.add_custom(_custom_payload(kind="video"))
    with pytest.raises(ValueError, match="plain file name"):
        models.add_custom(_custom_payload(filename="../escape.bin"))
    with pytest.raises(ValueError, match="http"):
        models.add_custom(_custom_payload(url="file:///etc/passwd"))
    with pytest.raises(ValueError, match="already used"):
        models.add_custom(_custom_payload(filename="ggml-small.bin"))


def test_custom_model_name_collisions_get_a_stable_suffix(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    one = models.add_custom(_custom_payload())
    two = models.add_custom(_custom_payload(filename="ggml-other.bin", url="https://example.com/other.bin"))
    assert one["id"] != two["id"]
    assert two["id"].startswith(one["id"])


def test_verify_reports_each_check_for_a_healthy_model(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    monkeypatch.setattr(models, "_whisper_load_test", lambda path: (True, "loaded", False))
    entry = models.add_custom(_custom_payload())
    path = tmp_path / entry["filename"]
    path.write_bytes(b"lmgg" + b"x" * 2048)
    models._record_hash(path)

    report = models.verify_model(entry["id"])
    assert report["ok"] is True
    by_name = {check["name"]: check for check in report["checks"]}
    assert by_name["file"]["ok"] is True
    assert by_name["header"]["ok"] is True
    assert by_name["checksum"]["ok"] is True
    assert by_name["load"]["ok"] is True


def test_verify_catches_a_changed_file(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    entry = models.add_custom(_custom_payload())
    path = tmp_path / entry["filename"]
    path.write_bytes(b"lmgg" + b"x" * 2048)
    models._record_hash(path)
    path.write_bytes(b"lmgg" + b"y" * 2048)

    report = models.verify_model(entry["id"])
    assert report["ok"] is False
    checksum = next(check for check in report["checks"] if check["name"] == "checksum")
    assert checksum["ok"] is False


def test_verify_missing_file_does_not_pretend(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    report = models.verify_model("whisper-base-en")
    assert report["ok"] is False
    assert report["checks"][0]["name"] == "file"


def test_verify_pinned_hash_wins_over_a_recorded_one(tmp_path, monkeypatch):
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    monkeypatch.setattr(models, "_whisper_load_test", lambda path: (True, "loaded", False))
    entry = models.add_custom(_custom_payload(sha256="0" * 64, kind="llm", filename="x.gguf",
                                              url="https://example.com/x.gguf"))
    path = tmp_path / "x.gguf"
    path.write_bytes(b"GGUF" + b"x" * 2048)
    models._record_hash(path)  # a local baseline that matches the bytes
    report = models.verify_model(entry["id"])
    checksum = next(check for check in report["checks"] if check["name"] == "checksum")
    assert checksum["ok"] is False
    assert "pinned" in checksum["detail"]
