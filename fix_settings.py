from pathlib import Path

P = Path("C:/tmp/pr1044-interp-support-20261209/prototype/classic/SettingsPanel.qml")
text = P.read_text(encoding="utf-8")


def cut(old, new=""):
    global text
    count = text.count(old)
    assert count == 1, (count, old[:80])
    text = text.replace(old, new)


# 1. trunk's duplicate power-only adapter + hostStateSentence block.
cut(
    """    // The same read-only host-status probe Quick Controls reads. It is the
    // compiled mirror of canopy_features/quick_controls/host_status_provider.py,
    // registered on the engine root context before this panel is created (see
    // main.cpp), so no second probe, timer or injected property is needed.
    // Absent is absent: the row keeps its honest "no information" line.
    function hostStatusAdapter() {
        if (typeof canopyHostStatus === "undefined" || canopyHostStatus === null)
            return null
        return typeof canopyHostStatus.view === "function"
                ? canopyHostStatus : null
    }

    // One bounded power sentence, or "" when the host reported nothing (or
    // when the key is not the Power row). The token and the label it published
    // must agree with the shared vocabulary, so a hostile probe cannot rename
    // a state. The percentage is quoted only when it is an exact integer in
    // 0..100; no zero is ever synthesised.
    function hostStateSentence(key) {
        if (key !== "power")
            return ""
        var adapter = hostStatusAdapter()
        if (adapter === null)
            return ""
        var view = null
        try {
            view = adapter.view("power")
        } catch (error) {
            return ""
        }
        if (!view || typeof view !== "object" || view.domain !== "power")
            return ""
        var label = powerStatusLabel(view.status)
        if (label === "" || view.status_label !== label)
            return ""
        var value = view.detail_value
        if (view.detail_kind === "battery" && typeof value === "number"
                && value >= 0 && value <= 100 && Math.floor(value) === value)
            return label + " · " + value + "%"
        return label
    }

    // The badge names what the row is, not what the panel failed to do. A row
    // carrying a real host observation is read-only; every other word comes
    // from rowBadgeText(), the one vocabulary the row's announcement also
    // quotes, so the badge beside the row and the word a screen reader hears
    // can never disagree. readonlyMarker is that vocabulary's spelling of the
    // read-only word.
    readonly property string readonlyMarker: "Read-only"
    function rowBadgeFor(key) {
        if (viewFor(key).readOnly === true)
            return readonlyMarker
        return rowBadgeText(key)
    }

""",
    "",
)

# 2. branch's view-shaped powerStatusLabel: trunk's token vocabulary wins and
#    hostStateSentence below calls powerStatusLabel(status).
cut(
    """    // The five kernel battery states get five distinct sentences. Charging
    // and discharging arrive as tokens; "Full" and "Not charging" arrive as
    // the bounded raw kernel detail, because neither is charging and neither
    // is on battery. Anything else keeps the honest "Battery present" plus the
    // percentage the probe actually read.
    function powerStatusLabel(view) {
        var detail = typeof view.detail === "string"
                ? view.detail.trim().toLowerCase() : ""
        if (detail === "full")
            return "Full"
        if (detail === "not charging")
            return "Not charging"
        if (view.status === "charging")
            return "Charging"
        if (view.status === "discharging")
            return "On battery"
        return "Battery present"
    }

""",
    "",
)

# 3. hostStateSentence: keep the five-token validation on the power row and
#    the four-domain reading for the rest.
old_sentence = """    function hostStateSentence(key) {
        var reading = hostReading(key)
        if (reading.state === hostStateAbsent)
            return hostStatusAbsent
        if (reading.state === hostStateUnreadable)
            return hostStatusUnreadable
        if (reading.state !== hostStateObserved)
            return hostUnreportedSentence(key)
        var view = reading.view
        var state = ""
        if (key === "network") {"""
new_sentence = """    function hostStateSentence(key) {
        if (key === "power") {
            // The Power row is the one row whose words are a closed vocabulary:
            // the token and the label the probe published must agree, so a
            // hostile or stale probe cannot rename a state. An observed row
            // never borrows another word, and an unknown battery stays unknown.
            var adapter = hostStatusAdapter()
            if (adapter === null)
                return ""
            var powerView = null
            try {
                powerView = adapter.view("power")
            } catch (error) {
                return ""
            }
            if (!powerView || typeof powerView !== "object"
                    || powerView.domain !== "power")
                return ""
            var state = powerStatusLabel(powerView.status)
            if (state === "" || powerView.status_label !== state)
                return ""
            if (boundedPercent(powerView.detail_value))
                state += " · " + powerView.detail_value + "%"
            return state
        }
        var reading = hostReading(key)
        if (reading.state === hostStateAbsent)
            return hostStatusAbsent
        if (reading.state === hostStateUnreadable)
            return hostStatusUnreadable
        if (reading.state !== hostStateObserved)
            return hostUnreportedSentence(key)
        var view = reading.view
        var state = ""
        if (key === "network") {"""
cut(old_sentence, new_sentence)

# 3b. the per-domain power branch is unreachable now (power returns above).
cut(
    """        } else if (key === "power") {
            state = powerStatusLabel(view)
            if (boundedPercent(view.detail_value))
                state += " · " + view.detail_value + "%"
        } else if (key === "session") {""",
    """        } else if (key === "session") {""",
)

# 4. rowBadgeFor: trunk's delegation to rowBadgeText() so the visible word is
#    the announced one; the read-only ternary shape stays.
cut(
    """    function rowBadgeFor(key) {
        return viewFor(key).readOnly === true ? readonlyMarker : "Unavailable"
    }""",
    """    function rowBadgeFor(key) {
        var badge = viewFor(key).readOnly === true ? readonlyMarker
                : rowBadgeText(key)
        return badge
    }""",
)

# 5. viewFor: the Power row keeps its own early branch (it is the row whose
#    state is an observation rather than a preference) before the four-domain
#    read-only row.
cut(
    """        if (isStatusDomain(key))
            return hostStatusRow(key)
        return preferenceViewFor(key)""",
    """        if (key === "power") {
            var power = hostStateSentence("power")
            if (power !== "")
                return {
                    key: "power",
                    title: titleFor("power"),
                    value: "",
                    available: false,
                    readOnly: true,
                    disclosure: power,
                    source: "host-status"
                }
        }
        if (isStatusDomain(key))
            return hostStatusRow(key)
        return preferenceViewFor(key)""",
)

P.write_text(text, encoding="utf-8")
print("ok", len(text.splitlines()))
