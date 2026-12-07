//! Deterministic JSON and human serialization. Hand-rolled so the wire shape is
//! visible and the crate stays dependency-free.

use crate::model::{HostStatus, Reason, State};

/// Escape one string as JSON with `ensure_ascii` semantics.
///
/// Every byte above `0x7e` becomes a `\uXXXX` escape (surrogate pairs above
/// the BMP), so the document is ASCII-only and byte-identical to Python's
/// `json.dumps(..., ensure_ascii=True)`.
pub(crate) fn escape(text: &str) -> String {
    let mut out = String::with_capacity(text.len() + 2);
    for ch in text.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c if (c as u32) > 0x7e => {
                let mut units = [0u16; 2];
                for unit in c.encode_utf16(&mut units) {
                    out.push_str(&format!("\\u{unit:04x}"));
                }
            }
            c => out.push(c),
        }
    }
    out
}

fn string(value: Option<&str>) -> String {
    match value {
        Some(text) => format!("\"{}\"", escape(text)),
        None => "null".to_string(),
    }
}

fn boolean(value: Option<bool>) -> String {
    match value {
        Some(true) => "true".to_string(),
        Some(false) => "false".to_string(),
        None => "null".to_string(),
    }
}

fn number(value: Option<u8>) -> String {
    match value {
        Some(number) => number.to_string(),
        None => "null".to_string(),
    }
}

fn notes(notes: &[Reason]) -> String {
    let rendered: Vec<String> = notes
        .iter()
        .map(|reason| format!("\"{}\"", reason.as_str()))
        .collect();
    format!("[{}]", rendered.join(","))
}

fn state_reason(state: State, reason: Reason) -> String {
    format!(
        "\"state\":\"{}\",\"reason\":\"{}\"",
        state.as_str(),
        reason.as_str()
    )
}

/// Serialize one document. Key order is fixed and every key is always present.
pub(crate) fn to_json(status: &HostStatus) -> String {
    let network = format!(
        "{{\"domain\":\"network\",{},\"connected\":{},\"interface\":{},\"signal\":{},\"notes\":{}}}",
        state_reason(status.network.state, status.network.reason),
        boolean(status.network.connected),
        string(status.network.interface.as_deref()),
        string(status.network.signal.map(|signal| signal.as_str())),
        notes(&status.network.notes),
    );
    let audio = format!(
        "{{\"domain\":\"audio\",{},\"card_index\":{},\"card_name\":{},\"default_sink\":{},\"notes\":{}}}",
        state_reason(status.audio.state, status.audio.reason),
        number(status.audio.card_index),
        string(status.audio.card_name.as_deref()),
        string(status.audio.default_sink.as_deref()),
        notes(&status.audio.notes),
    );
    let power = format!(
        "{{\"domain\":\"power\",{},\"status\":{},\"detail\":{},\"percent\":{},\"device\":{},\"notes\":{}}}",
        state_reason(status.power.state, status.power.reason),
        string(status.power.status.map(|state| state.as_str())),
        string(status.power.detail.as_deref()),
        number(status.power.percent),
        string(status.power.device.as_deref()),
        notes(&status.power.notes),
    );
    let session = format!(
        "{{\"domain\":\"session\",{},\"session_type\":{},\"seat\":{},\"desktop\":{},\"locked\":{},\"notes\":{}}}",
        state_reason(status.session.state, status.session.reason),
        string(status.session.session_type.map(|kind| kind.as_str())),
        string(status.session.seat.as_deref()),
        string(status.session.desktop.as_deref()),
        boolean(status.session.locked),
        notes(&status.session.notes),
    );
    format!(
        "{{\"schema\":\"{}\",\"domains\":{{\"network\":{},\"audio\":{},\"power\":{},\"session\":{}}}}}",
        crate::model::SCHEMA,
        network,
        audio,
        power,
        session,
    )
}

fn field(name: &str, value: Option<&str>) -> String {
    match value {
        Some(text) => format!(" {name}={text}"),
        None => format!(" {name}=-"),
    }
}

fn human_line(domain: &str, state: State, reason: Reason) -> String {
    format!("{domain:<8} {:<12} {}", state.as_str(), reason.as_str())
}

/// Render one line per domain. Meant for a terminal glance, not for parsing.
pub(crate) fn to_human(status: &HostStatus) -> String {
    let mut lines = Vec::new();
    let mut line = human_line("network", status.network.state, status.network.reason);
    line.push_str(&format!(" connected={}", boolean(status.network.connected)));
    line.push_str(&field("interface", status.network.interface.as_deref()));
    line.push_str(&field(
        "signal",
        status.network.signal.map(|signal| signal.as_str()),
    ));
    lines.push(line);

    let mut line = human_line("audio", status.audio.state, status.audio.reason);
    line.push_str(&field("card", status.audio.card_name.as_deref()));
    line.push_str(&field("sink", status.audio.default_sink.as_deref()));
    lines.push(line);

    let mut line = human_line("power", status.power.state, status.power.reason);
    line.push_str(&field(
        "status",
        status.power.status.map(|state| state.as_str()),
    ));
    line.push_str(&format!(" percent={}", number(status.power.percent)));
    line.push_str(&field("device", status.power.device.as_deref()));
    lines.push(line);

    let mut line = human_line("session", status.session.state, status.session.reason);
    line.push_str(&field(
        "type",
        status.session.session_type.map(|kind| kind.as_str()),
    ));
    line.push_str(&field("seat", status.session.seat.as_deref()));
    line.push_str(&format!(" locked={}", boolean(status.session.locked)));
    lines.push(line);
    lines.join("\n")
}
