# Real interactive Modern capture — BLOCKED / NOT_RUN

Exact head `984e8be69fbd55a714054f2c2605ccc0c7cf0413`; live base `641c8f2ffc5abcffe88aab6cd3392803daee4c2e`. Existing VM permissions only: SSH key auth to `canopy@127.0.0.1:2223` succeeded; real X11 session `:0` found with kwin/plasmashell at 1024×768.

Blocker evidence:
- `modern_interactive_real_1024x768.png` SHA-256 `21020b8af218c3c3372188d732b0e81f0e7fe66400fa671443f71bc3721baa63` — real root grab shows the SDDM lock screen. No credentials were guessed or entered.
- `modern_window_blocked_evidence_1024x686.png` SHA-256 `d2a4139c7b94e1a2de6f3ead37a69dddd010a0726515c46fe7ce6a0a8ba7aa5a` — exact-head Modern window was genuinely mapped at `1024x686+0+0`, but the window-id grab is 100% background; its self-test logs `SYNTHETIC` and `native_session=NOT_RUN`.

1920×1080 is unattainable without changing VM settings, which is prohibited. No synthetic/offscreen image is presented as acceptable. Final visual acceptance remains NOT_RUN / AWAITING_OWNER. PR #1450 remains OPEN and unmerged.
