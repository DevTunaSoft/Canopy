    // CANOPY_PANEL_PROBE_BEGIN -- measurement only, never in a normal launch.
    // With CANOPY_STARTUP_TIMING and CANOPY_STARTUP_OPEN_PANEL both set, one
    // host panel is opened once through its real keyboard entry point after the
    // first frame, and the same StageClock dates the dispatch. A startup run
    // cannot see what a first open costs; this can. The process exits by itself
    // afterwards so the stage lines are flushed.
    if (startupStage.enabled()
        && qEnvironmentVariableIsSet("CANOPY_STARTUP_OPEN_PANEL")) {
        const QString panelToOpen =
            qEnvironmentVariable("CANOPY_STARTUP_OPEN_PANEL");
        QObject::connect(
            window, &QQuickWindow::frameSwapped, window,
            [&startupStage, window, panelToOpen, quickControlsShortcut,
             settingsShortcut]() {
                QTimer::singleShot(0, window,
                    [&startupStage, panelToOpen, quickControlsShortcut,
                     settingsShortcut]() {
                        QShortcut *entry = panelToOpen == QLatin1String("settings")
                            ? settingsShortcut : quickControlsShortcut;
                        startupStage.mark("panel_open_begin");
                        QMetaObject::invokeMethod(entry, "activated",
                                                  Qt::DirectConnection);
                        startupStage.mark("panel_open_end");
                        QMetaObject::invokeMethod(entry, "activated",
                                                  Qt::DirectConnection);
                        startupStage.mark("panel_open_close_end");
                        startupStage.mark("panel_reopen_begin");
                        QMetaObject::invokeMethod(entry, "activated",
                                                  Qt::DirectConnection);
                        startupStage.mark("panel_reopen_end");
                        QTimer::singleShot(1500, qApp,
                                           []() { QCoreApplication::quit(); });
                    });
            },
            Qt::SingleShotConnection);
    }
    // CANOPY_PANEL_PROBE_END
