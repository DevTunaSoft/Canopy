from pathlib import Path

P = Path("C:/tmp/pr1044-interp-support-20261209/prototype/classic/SettingsPanel.qml")
text = P.read_text(encoding="utf-8")


def cut(old, new=""):
    global text
    count = text.count(old)
    assert count == 1, (count, old[:100])
    text = text.replace(old, new)


# 1. No per-panel status property: the probe is already on the engine root
#    context (main.cpp), and a declared property the host never injects is the
#    dead-row defect test_c100_state_reachability_wiring pins.
cut("    property var hostStatus: null\n")

# 2. Adapter reads the root-context probe only; node-safe and context-safe.
cut(
    """    function trustedHostStatus(candidate) {
        return candidate !== null
                && typeof candidate === "object"
                && typeof candidate.view === "function"
                ? candidate : null
    }

    function hostStatusAdapter() {
        var injected = trustedHostStatus(hostStatus)
        if (injected)
            return injected
        if (typeof canopyHostStatus !== "undefined")
            return trustedHostStatus(canopyHostStatus)
        return null
    }""",
    """    function hostStatusAdapter() {
        if (typeof canopyHostStatus === "undefined" || canopyHostStatus === null)
            return null
        return typeof canopyHostStatus.view === "function"
                ? canopyHostStatus : null
    }""",
)

# 3. Power sentence: the closed vocabulary is enforced whenever the compiled
#    probe is present; the row-reading path stays for a harness that supplies a
#    read-only view instead of an adapter.
cut(
    """            var adapter = hostStatusAdapter()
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
        }""",
    """            var adapter = hostStatusAdapter()
            if (adapter !== null) {
                var powerView = null
                try {
                    powerView = adapter.view("power")
                } catch (error) {
                    return ""
                }
                if (powerView && typeof powerView === "object"
                        && powerView.domain === "power") {
                    var state = powerStatusLabel(powerView.status)
                    if (state === "" || powerView.status_label !== state)
                        return ""
                    if (boundedPercent(powerView.detail_value))
                        state += " · " + powerView.detail_value + "%"
                    return state
                }
            }
        }""",
)

# 4. the row-reading fall-through still names the power state.
cut(
    """        } else if (key === "session") {""",
    """        } else if (key === "power") {
            state = hostStatusLabel(view.status)
            if (boundedPercent(view.detail_value))
                state += " · " + view.detail_value + "%"
        } else if (key === "session") {""",
)

P.write_text(text, encoding="utf-8")
print("ok", len(text.splitlines()))
