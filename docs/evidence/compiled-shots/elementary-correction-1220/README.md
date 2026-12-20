# Elementary app-icon correction — compiled Classic UI evidence

Head: `abf2c2d32185e63bcc790699523d6e973e82088e`. Source: `https://github.com/elementary/icons` pinned at `809bc78199dfc7a7d73c1d6611d2294276592bf7`, GPL-3.0-or-later.

Compiled Classic spike SHA-256 `4114aeb39ecf8e847c452ced361139bdbe236a2d61fb0bead089209044bca90d`. Each resolution printed 27 `SELF_TEST_PASS` and 0 `SELF_TEST_FAIL`; every PNG passed `tools/check_screenshot.py`.

| PNG | Resolution | SHA-256 |
|---|---|---|
| `desktop-1280x800.png` | 1280×800 | `868067650c4cb5c7d969876a365b5fd27850b187a90c3f7f531042b3080b8da2` |
| `launcher-1280x800.png` | 1280×800 | `1e4f00c11468505daa36eb4efe13da4749e981190d9687c0ef108d26cc1304f9` |
| `desktop-1366x768.png` | 1366×768 | `248b8f8643df81dabc1170bcb6e884d8cba2ed29f17593ca6af94d24fbaedf5d` |
| `launcher-1366x768.png` | 1366×768 | `d03d75362729a58bc7f8636ffbc88544bc75429f8a802f5bbc921abd1f3b0898` |
| `desktop-1920x1080.png` | 1920×1080 | `ae1c82fb6cff55ea24873897d05fa5b8414a3df6f5503e28f3b1fcf9613de050` |
| `launcher-1920x1080.png` | 1920×1080 | `a5741a96ddac7a2ed9c918853d0c7791ae91d62e86cbed3907cf7e0928a1a555` |

Functional inspection: dock and launcher show all six app tiles — Files, Browser, Settings, Photos, Terminal, Trash — with no blank or broken slots. Browser and Settings are visible on the white launcher panel after a documented Elementary-derived contrast outline. This is a functional glyph-rendering check, not owner visual acceptance.
