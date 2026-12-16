"""Контрактные проверки надёжности интерфейса (JS без сборки и без Node-зависимостей в CI)."""
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "app" / "static" / "js"


def test_doctor_fields_have_no_prefilled_personal_data():
    src = (JS / "assistant.js").read_text(encoding="utf-8")
    assert "Богдан Елена Евгеньевна" not in src
    assert "Врач-терапевт, майер-терапевт" not in src
    assert 'const DOC_KEY = "verba.doc.v2"' in src
    assert 'localStorage.removeItem("verba.doc")' in src
    # при пустом хранилище поля должны оставаться пустыми, а не получать значение по умолчанию
    assert "const d = raw ? JSON.parse(raw) : {};" in src


def test_chat_has_abort_and_retry_hooks():
    src = (JS / "assistant.js").read_text(encoding="utf-8")
    assert "new AbortController()" in src
    assert "signal: ctrl.signal" in src
    assert 'send.textContent = "Остановить"' in src
    assert "activeAbort.abort()" in src
    assert 'again.textContent = "Повторить запрос"' in src
    assert "if (busy)" in src  # защита от параллельной отправки


def test_network_errors_are_translated_and_both_retries_exist():
    common = (JS / "common.js").read_text(encoding="utf-8")
    assert "window.verbaErrorText" in common
    assert "Не удалось связаться с сервером" in common
    assert "verbaErrorText" in (JS / "assistant.js").read_text(encoding="utf-8")
    assert "verbaErrorText" in (JS / "formulary.js").read_text(encoding="utf-8")
    assert "verbaErrorText" in (JS / "admin.js").read_text(encoding="utf-8")
    assert "Повторить" in (JS / "formulary.js").read_text(encoding="utf-8")
    assert "retry-save" in (JS / "admin.js").read_text(encoding="utf-8")
