//! External parity driver for the panel render join.
//!
//! Reads generated worlds on stdin (protocol below), renders each through
//! [`canopy_contracts::panel_model::render_panel`], and writes the resulting
//! views on stdout. A Python harness generates worlds from the reference
//! implementation (`canopy_features/notifications/panel_model.py`), renders
//! them with `NotificationPanelModel.render` (panel_model.py:468), feeds the
//! identical sheet facts to this driver, and compares membership, order and
//! every rendered value. Reference semantics this driver serves:
//! identity (panel_model.py:304-336), structured-row shape (:353-364),
//! field reads (:343-350), display cleaning (:367-377), arrival validity
//! (:380-384), store probe (:439-465), render join (:468-547).
//!
//! Protocol (one block per world; text tokens are percent-encoded UTF-8, so
//! no token contains a space; `S:` prefixes a text token, `N` means absent
//! or non-text, `A:` prefixes an integer arrival, `T`/`F` are booleans):
//!
//! ```text
//! W <index>
//! STORE <present 0/1> <prune_failed 0/1> <raw_status> <writable T|F|N> <has_is_dismissed 0/1>
//! CTX <query_failed 0/1> <dismissed-count> [<dismissed-token> ...]
//! ROW <S|M> <id> <app> <source> <title> <body> <topic> <arrival>
//! END
//! ```
//!
//! Every row carries all seven fields; `M` only states the shape verdict.
//! The reference reads fields for every row (panel_model.py:343-350,
//! 496-504) and uses ``structured`` solely for the reason token
//! (panel_model.py:487-488), so even a malformed row's stated field values
//! render. S:|N: means absent or non-text.
//!
//! Output per world:
//!
//! ```text
//! VIEW <index> <status-token> <degraded 0/1> <truncated 0/1> <status_line>
//! OROW <identity> <app> <summary> <body> <topic> <arrival> <dismiss 0/1> <reason>
//! END
//! ```
//!
//! Sheet mapping decisions (the Python values that have no typed home):
//! non-text fields, boolean/float/text arrivals and raised queries arrive
//! as stated absences/facts; a store whose construction prune raised or was
//! missing arrives as `prune_failed`. Lone-surrogate text and arrivals
//! outside the `i64` range are not generated: unrepresentable on the sheet.
//! Snapshot container shapes stay host-side (panel_model.py:387-406), so
//! worlds are plain row lists, exactly as a caller would extract them.

use canopy_contracts::panel_model::{
    render_panel, RenderContext, RowKind, SnapshotRow, StoreFacts,
};
use std::io::Read;

const DIGITS: &[u8; 16] = b"0123456789ABCDEF";

fn pct_decode(token: &str) -> String {
    let bytes = token.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' {
            let hex = std::str::from_utf8(&bytes[index + 1..index + 3]).expect("percent escape");
            out.push(u8::from_str_radix(hex, 16).expect("percent escape hex"));
            index += 3;
        } else {
            out.push(bytes[index]);
            index += 1;
        }
    }
    String::from_utf8(out).expect("percent-decoded UTF-8")
}

fn pct_encode(value: &str) -> String {
    let mut out = String::new();
    for byte in value.bytes() {
        match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'.' | b'_' | b'~' => {
                out.push(char::from(byte));
            }
            _ => {
                out.push('%');
                out.push(char::from(DIGITS[usize::from(byte >> 4)]));
                out.push(char::from(DIGITS[usize::from(byte & 0x0f)]));
            }
        }
    }
    out
}

fn enc_text(value: &str) -> String {
    format!("S:{}", pct_encode(value))
}

fn enc_opt(value: &Option<String>) -> String {
    match value {
        None => "N".to_owned(),
        Some(text) => enc_text(text),
    }
}

fn enc_arrival(value: Option<i64>) -> String {
    match value {
        None => "N".to_owned(),
        Some(arrival) => format!("A:{arrival}"),
    }
}

fn dec_text(token: &str) -> Option<String> {
    if token == "N" {
        None
    } else {
        Some(pct_decode(token.strip_prefix("S:").expect("text token")))
    }
}

fn dec_arrival(token: &str) -> Option<i64> {
    if token == "N" {
        None
    } else {
        Some(
            token
                .strip_prefix("A:")
                .expect("arrival token")
                .parse()
                .expect("arrival integer"),
        )
    }
}

fn flag(token: &str) -> bool {
    token == "1"
}

struct OwnedRow {
    malformed: bool,
    id: Option<String>,
    app: Option<String>,
    source: Option<String>,
    title: Option<String>,
    body: Option<String>,
    topic: Option<String>,
    arrival: Option<i64>,
}

fn tokens<'a>(lines: &[&'a str], pos: &mut usize) -> Vec<&'a str> {
    let collected: Vec<&str> = lines[*pos].split_whitespace().collect();
    *pos += 1;
    collected
}

fn main() {
    let mut input = String::new();
    std::io::stdin()
        .read_to_string(&mut input)
        .expect("read stdin");
    let lines: Vec<&str> = input.lines().collect();
    let mut pos = 0;
    while pos < lines.len() {
        let head = tokens(&lines, &mut pos);
        if head.is_empty() {
            continue;
        }
        assert_eq!(head[0], "W");
        let index = head[1];

        let store_tokens = tokens(&lines, &mut pos);
        assert_eq!(store_tokens[0], "STORE");
        let store = StoreFacts {
            present: flag(store_tokens[1]),
            prune_failed: flag(store_tokens[2]),
            raw_status: dec_text(store_tokens[3]),
            writable: match store_tokens[4] {
                "T" => Some(true),
                "F" => Some(false),
                _ => None,
            },
            has_is_dismissed: flag(store_tokens[5]),
        };

        let ctx_tokens = tokens(&lines, &mut pos);
        assert_eq!(ctx_tokens[0], "CTX");
        let dismissed: Vec<String> = ctx_tokens[3..]
            .iter()
            .map(|token| dec_text(token).expect("dismissed token"))
            .collect();
        let ctx = if flag(ctx_tokens[1]) {
            RenderContext::query_failed(dismissed)
        } else {
            RenderContext::new(dismissed)
        };

        let mut owned: Vec<OwnedRow> = Vec::new();
        loop {
            let row_tokens = tokens(&lines, &mut pos);
            if row_tokens[0] == "END" {
                break;
            }
            assert_eq!(row_tokens[0], "ROW");
            owned.push(OwnedRow {
                malformed: row_tokens[1] == "M",
                id: dec_text(row_tokens[2]),
                app: dec_text(row_tokens[3]),
                source: dec_text(row_tokens[4]),
                title: dec_text(row_tokens[5]),
                body: dec_text(row_tokens[6]),
                topic: dec_text(row_tokens[7]),
                arrival: dec_arrival(row_tokens[8]),
            });
        }

        let sheet: Vec<SnapshotRow<'_>> = owned
            .iter()
            .map(|row| SnapshotRow {
                kind: if row.malformed {
                    RowKind::Malformed
                } else {
                    RowKind::Structured
                },
                id: row.id.as_deref(),
                app: row.app.as_deref(),
                source: row.source.as_deref(),
                title: row.title.as_deref(),
                body: row.body.as_deref(),
                topic: row.topic.as_deref(),
                arrival: row.arrival,
            })
            .collect();
        let view = render_panel(&sheet, &store, &ctx);

        println!(
            "VIEW {} {} {} {} {}",
            index,
            view.status.as_str(),
            u8::from(view.degraded),
            u8::from(view.truncated),
            enc_text(view.status_line)
        );
        for row in &view.rows {
            println!(
                "OROW {} {} {} {} {} {} {} {}",
                enc_opt(&row.identity),
                enc_text(&row.app),
                enc_text(&row.summary),
                enc_text(&row.body),
                enc_text(&row.topic),
                enc_arrival(row.arrival),
                u8::from(row.dismiss_available),
                enc_text(row.reason.as_str())
            );
        }
        println!("END");
    }
}
