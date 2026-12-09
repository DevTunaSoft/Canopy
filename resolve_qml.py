import re
import sys
from pathlib import Path

ROOT = Path("C:/tmp/pr1044-interp-support-20261209")

CONFLICT = re.compile(
    r"<<<<<<< HEAD\n(?P<ours>.*?)=======\n(?P<theirs>.*?)>>>>>>> [0-9a-f]+\n",
    re.S,
)

# QuickControls: 1 ours, 2 union, 3 ours, 4 ours+theirs
QC_BLOCK2 = """    // The status half of the row: why there is no status to show. Same words
    // and same order as SettingsPanel.qml's hostStateSentence(), because both
    // panels are describing the same probe. A registered probe that ran and
    // found nothing is not a read failure — it is the absence of a
    // network/sound/battery/session observation, and the row says exactly
    // which one. Only a domain with no trusted adapter at all gets the
    // "no source is connected" sentence.
    function statusSourceSentence(domain) {
        if (!adapterPresentFor(domain))
            return statusSourceAbsent
        // Defensive: a caller that hands UNAVAILABLE a live observation still
        // gets the observation, never "nothing was observed".
        if (viewFor(domain).observed === true)
            return observedSentence(domain, viewFor(domain))
        // A registered probe that refuses a bounded view did not report
        // "nothing"; it could not be read.
        if (viewFor(domain).source === "none")
            return statusSourceUnreadable
"""


def resolve_quick(text):
    blocks = list(CONFLICT.finditer(text))
    assert len(blocks) == 4, len(blocks)

    def pick(i, block):
        ours, theirs = block.group("ours"), block.group("theirs")
        if i == 1:
            return ours
        if i == 2:
            return QC_BLOCK2
        if i == 3:
            return ours
        return ours + "\n" + theirs

    out, last = [], 0
    for i, block in enumerate(blocks, 1):
        out.append(text[last:block.start()])
        out.append(pick(i, block))
        last = block.end()
    out.append(text[last:])
    return "".join(out)


def resolve_settings(text):
    blocks = list(CONFLICT.finditer(text))
    assert len(blocks) == 5, len(blocks)

    def pick(i, block):
        ours, theirs = block.group("ours"), block.group("theirs")
        if i == 5:
            return theirs
        return ours

    out, last = [], 0
    for i, block in enumerate(blocks, 1):
        out.append(text[last:block.start()])
        out.append(pick(i, block))
        last = block.end()
    out.append(text[last:])
    return "".join(out)


for name, fn in (("prototype/classic/QuickControlsOverlay.qml", resolve_quick),
                 ("prototype/classic/SettingsPanel.qml", resolve_settings)):
    path = ROOT / name
    text = path.read_text(encoding="utf-8")
    path.write_text(fn(text), encoding="utf-8")
    print("resolved", name)
