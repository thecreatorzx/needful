import json
from pathlib import Path

import pytest

from needful.sync import crypto as C

F = json.loads((Path(__file__).parent / "fixtures" / "sync" / "interop.json").read_text(encoding="utf-8"))
KEY = C.derive_key(F["passphrase"], F["salt"], F["iterations"])


def test_python_reads_a_record_the_browser_crypto_wrote():
    assert C.decrypt_record(KEY, F["js_record"]) == F["payload"]  # accents, CJK and symbols survive both ways


def test_the_python_record_in_the_fixture_is_the_one_the_js_test_decrypts():
    assert C.decrypt_record(KEY, F["py_record"])["type"] == "journal.save"


def test_round_trip_wrong_key_tamper_and_moved_record_fail():
    meta = {"id": "j-1", "kind": "journal", "v": 1, "updated_at": 5}
    rec = C.encrypt_record(KEY, meta, {"t": "SECRET words"})
    assert "SECRET" not in json.dumps(rec) and C.decrypt_record(KEY, rec) == {"t": "SECRET words"}
    with pytest.raises(Exception):
        C.decrypt_record(C.derive_key("other pass", F["salt"], F["iterations"]), rec)
    with pytest.raises(Exception):
        C.decrypt_record(KEY, {**rec, "ct": rec["ct"][:-4] + "AAAA"})
    for moved in ({**rec, "id": "j-2"}, {**rec, "kind": "day"}, {**rec, "v": 2}):
        with pytest.raises(Exception):
            C.decrypt_record(KEY, moved)  # the ciphertext is bound to its own id, kind and version
    assert (
        C.encrypt_record(KEY, meta, {"t": 1})["iv"] != C.encrypt_record(KEY, meta, {"t": 1})["iv"]
    )  # fresh iv each time


def test_salt_is_16_random_bytes_in_base64():
    s = C.new_salt()
    assert len(s) == 24 and s != C.new_salt()


def test_the_passphrase_check_value_crosses_languages_and_a_wrong_passphrase_fails():
    assert (
        C.decrypt_text(KEY, F["js_check"]) == "needful-check" and C.decrypt_text(KEY, F["py_check"]) == "needful-check"
    )
    with pytest.raises(Exception):
        C.decrypt_text(C.derive_key("wrong", F["salt"], F["iterations"]), F["js_check"])
