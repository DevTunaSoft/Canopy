from pathlib import Path

ROOT = Path("C:/tmp/pr1044-interp-support-20261209")


def edit(rel, pairs):
    p = ROOT / rel
    text = p.read_text(encoding="utf-8")
    for old, new in pairs:
        assert text.count(old) == 1, (rel, text.count(old), old[:70])
        text = text.replace(old, new)
    p.write_text(text, encoding="utf-8")
    print("edited", rel)


edit("tests/test_classic_status_a11y.py", [(
    """        "baeaabdc28f6bab6d8391d1079becce42d6e164479aa5581cdd909403ca0e9af",""",
    """        # Pin refreshed by tools/qa/pin_refresh.py for the cross-panel
        # sentence reconciliation: the row keeps one composed name and the
        # status line drops the repeated badge prefix. Rendered text only;
        # geometry, colours, fonts and component order are unchanged.
        "7b54387165e53e21cef0061add7032d106ede101267c71278918e79280899b88",""",
), (
    """        "f90478125276b8341057d4f4851f933773d6e8b1c6a51a5eda10e0b640dc712e",""",
    """        # Same reconciliation on the settings half: the status line drops the
        # repeated "Read-only — " prefix and the sound row appends its bounded
        # volume detail. Rendered text only; geometry, colours, fonts and the
        # row delegate are unchanged.
        "1b99162922504e366a8ba6ce8c6bf54c0870a767bbaf751aeb0e5a97825cad03",""",
)])

edit("tests/test_nd041_native_settings_controls_wiring.py", [(
    """        "4ca07a759f29a151ef4ad7061d240832ef6936fa00f8b49005f1fd5df9624010",""",
    """        # Pin refreshed by tools/qa/pin_refresh.py for the cross-panel
        # sentence reconciliation: the settings row's status line no longer
        # repeats the badge word and the sound row carries its bounded volume
        # detail. No colour, geometry, font, object name or component order
        # changed.
        "d64a3f89a32fe448787d2e048d9f017f973ff3a06864275b2fdaa9d2b4e7c47b",""",
), (
    """        "19a48af870650d946f77ec4c557202019258d1500a7fe1535f8d6ec993f50993",""",
    """        # Same reconciliation, quick-controls half: the row's status line
        # names the missing observation and the composed accessible name is
        # joined with the em dash. Rendered text only.
        "df461b312fc04a5929636d3a9af40ea643937e80da0379e3bbc2e1357cdc69de",""",
)])
