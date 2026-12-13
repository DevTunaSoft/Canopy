// Offline truth-table test for every user-visible dock refusal sentence.
//
// These are the acceptance tests for honesty: for each sentence the shell can
// show, construct the condition that would make its stated cause FALSE and
// assert the sentence is not produced. No display, GIO, desktop database,
// window manager or session is touched: the composer is a pure function of
// facts the caller holds, and this test supplies them directly.
//
// Run with QT_QPA_PLATFORM=offscreen.

#include <QtTest>

#include "DockRefusalText.h"

namespace {

using Refusal = SystemAppLauncher::Refusal;

const QString kNotInstalled = QStringLiteral("is not installed");
const QString kHidden = QStringLiteral("hidden from this session");
const QString kCouldNotLaunch = QStringLiteral("could not be launched");
const QString kLaunchingOff = QStringLiteral("system app launching is off");
const QString kNoEntrySupport = QStringLiteral("no desktop entry support");
const QString kFocusUnavailable = QStringLiteral("focus is unavailable");
const QString kStateUnavailable = QStringLiteral("activation state unavailable");

bool contains(const QString &text, const QString &fragment)
{
    return text.contains(fragment);
}

}  // namespace

class DockRefusalTextTest final : public QObject {
    Q_OBJECT

private slots:
    // ---- the four launch causes each say only what the launcher checked ----

    void absenceIsSaidOnlyWhenNoEntryExists()
    {
        const QString sentence = DockRefusalText::launchRefusal(
            QStringLiteral("Photos"), Refusal::NotInstalled);
        QVERIFY(contains(sentence, kNotInstalled));
        // Negative control: absence may not borrow either other cause.
        QVERIFY(!contains(sentence, kLaunchingOff));
        QVERIFY(!contains(sentence, kCouldNotLaunch));
    }

    void theEndorsedCalendarSentenceIsUnchanged()
    {
        // The guest measured this sentence and the owner endorsed it. Calendar
        // has no allowlisted entry on that guest, so its answer is NotInstalled
        // and this change may not alter one byte of what the person reads.
        const QString sentence = DockRefusalText::launchRefusal(
            QStringLiteral("Calendar"), Refusal::NotInstalled);
        QCOMPARE(sentence,
                 QStringLiteral("Calendar is not installed on this system"));
    }

    void aHiddenEntryIsPresentAndIsNeverCalledAbsent()
    {
        // The conflation this arm exists for: an allowlisted entry that GIO
        // says this session should not show is presence, not absence. The
        // sentence must name the exclusion and must not deny the program.
        const QString sentence = DockRefusalText::launchRefusal(
            QStringLiteral("Photos"), Refusal::HiddenEntry);
        QVERIFY2(contains(sentence, kHidden), qPrintable(sentence));
        // Negative control: the "not installed" sentence is the one thing a
        // hidden-but-present program may never produce, and it is also the
        // only sentence that may contain the word at all.
        QVERIFY2(!contains(sentence, kNotInstalled), qPrintable(sentence));
        QVERIFY2(!contains(sentence, QStringLiteral("install")),
                 qPrintable(sentence));
        QVERIFY(!contains(sentence, kCouldNotLaunch));
        QVERIFY(!contains(sentence, kLaunchingOff));
    }

    void disabledNeverClaimsAbsenceOrAFailedLaunch()
    {
        const QString sentence = DockRefusalText::launchRefusal(
            QStringLiteral("Mail"), Refusal::Disabled);
        QVERIFY(contains(sentence, kLaunchingOff));
        // The constructed false-cause condition: the program may be installed
        // and launch fine from a shell; the launcher was merely not opted in.
        QVERIFY(!contains(sentence, kNotInstalled));
        QVERIFY(!contains(sentence, kCouldNotLaunch));
    }

    void unsupportedNeverClaimsAbsence()
    {
        const QString sentence = DockRefusalText::launchRefusal(
            QStringLiteral("Photos"), Refusal::Unsupported);
        QVERIFY(contains(sentence, kNoEntrySupport));
        // A build that cannot see the database knows nothing about what is
        // installed, so it may not say the program is missing.
        QVERIFY(!contains(sentence, kNotInstalled));
        QVERIFY(!contains(sentence, kCouldNotLaunch));
    }

    void aFailedStartIsTheOnlyCouldNotBeLaunched()
    {
        const QString sentence = DockRefusalText::launchRefusal(
            QStringLiteral("Mail"), Refusal::None);
        QVERIFY(contains(sentence, kCouldNotLaunch));
        QVERIFY(!contains(sentence, kNotInstalled));
        QVERIFY(!contains(sentence, kLaunchingOff));
    }

    // ---- a running tile was never launched ----

    void runningTileNeverSaysItCouldNotBeLaunched_data()
    {
        QTest::addColumn<int>("refusal");
        QTest::addColumn<QString>("intent");
        QTest::newRow("reject/no-grant") << int(Refusal::None) << "REJECT";
        QTest::newRow("focus/no-window") << int(Refusal::None) << "FOCUS";
        QTest::newRow("reject/installed") << int(Refusal::NotInstalled) << "REJECT";
        QTest::newRow("reject/hidden") << int(Refusal::HiddenEntry) << "REJECT";
        QTest::newRow("ignore/disabled") << int(Refusal::Disabled) << "IGNORE";
        QTest::newRow("focus/unsupported") << int(Refusal::Unsupported) << "FOCUS";
    }

    void runningTileNeverSaysItCouldNotBeLaunched()
    {
        QFETCH(int, refusal);
        QFETCH(QString, intent);
        const QString sentence = DockRefusalText::activationRefusal(
            QStringLiteral("Terminal"), Refusal(refusal),
            /*running=*/true, /*stateReady=*/true, intent);
        // It is on screen: nothing was launched, so nothing may say so.
        QVERIFY(!contains(sentence, kCouldNotLaunch));
        // And a running program is not absent, whatever the launcher says
        // about its launchability in this session.
        QVERIFY(!contains(sentence, kNotInstalled));
        QVERIFY(!contains(sentence, kLaunchingOff));
        if (intent == QStringLiteral("IGNORE"))
            QVERIFY(contains(sentence, QStringLiteral("activation ignored")));
        else
            QVERIFY(contains(sentence, kFocusUnavailable));
    }

    void ignoredLaunchNamesDisabledOnlyWhenTheLauncherSaidSo()
    {
        // IGNORE is produced by the intent gate when the launcher is off, and
        // the launcher's own answer then says Disabled. If an IGNORE ever
        // arrives with any other answer, the sentence may not claim the
        // launcher was disabled: it falls back to the fact that is always true
        // for a live tile.
        const QString confirmed = DockRefusalText::activationRefusal(
            QStringLiteral("Browser"), Refusal::Disabled,
            /*running=*/true, /*stateReady=*/true, QStringLiteral("IGNORE"));
        QVERIFY(contains(confirmed, QStringLiteral("launcher disabled")));
        const QString unconfirmed = DockRefusalText::activationRefusal(
            QStringLiteral("Browser"), Refusal::None,
            /*running=*/true, /*stateReady=*/true, QStringLiteral("IGNORE"));
        QVERIFY(!contains(unconfirmed, QStringLiteral("launcher disabled")));
        QVERIFY(contains(unconfirmed, kFocusUnavailable));
    }

    // ---- a stopped tile says what the launcher answered ----

    void stoppedTileUsesTheLauncherAnswer_data()
    {
        QTest::addColumn<int>("refusal");
        QTest::addColumn<QString>("expected");
        QTest::addColumn<QString>("forbidden");
        QTest::newRow("not installed")
            << int(Refusal::NotInstalled) << kNotInstalled << kLaunchingOff;
        QTest::newRow("present but hidden")
            << int(Refusal::HiddenEntry) << kHidden << kNotInstalled;
        QTest::newRow("disabled")
            << int(Refusal::Disabled) << kLaunchingOff << kNotInstalled;
        QTest::newRow("unsupported")
            << int(Refusal::Unsupported) << kNoEntrySupport << kNotInstalled;
        QTest::newRow("candidate failed")
            << int(Refusal::None) << kCouldNotLaunch << kNotInstalled;
    }

    void stoppedTileUsesTheLauncherAnswer()
    {
        QFETCH(int, refusal);
        QFETCH(QString, expected);
        QFETCH(QString, forbidden);
        const QString sentence = DockRefusalText::activationRefusal(
            QStringLiteral("Music"), Refusal(refusal),
            /*running=*/false, /*stateReady=*/true,
            QStringLiteral("REJECT"));
        QVERIFY2(contains(sentence, expected), qPrintable(sentence));
        QVERIFY2(!contains(sentence, forbidden), qPrintable(sentence));
    }

    // ---- no trusted snapshot: name that, claim nothing else ----

    void untrustedStateClaimsNoCause_data()
    {
        QTest::addColumn<bool>("running");
        QTest::addColumn<int>("refusal");
        QTest::newRow("running/disabled") << true << int(Refusal::Disabled);
        QTest::newRow("stopped/not installed") << false << int(Refusal::NotInstalled);
        QTest::newRow("stopped/hidden") << false << int(Refusal::HiddenEntry);
        QTest::newRow("stopped/candidate") << false << int(Refusal::None);
    }

    void untrustedStateClaimsNoCause()
    {
        QFETCH(bool, running);
        QFETCH(int, refusal);
        const QString sentence = DockRefusalText::activationRefusal(
            QStringLiteral("Browser"), Refusal(refusal), running,
            /*stateReady=*/false, QStringLiteral("REJECT"));
        QVERIFY2(contains(sentence, kStateUnavailable), qPrintable(sentence));
        QVERIFY(!contains(sentence, kCouldNotLaunch));
        QVERIFY(!contains(sentence, kNotInstalled));
        QVERIFY(!contains(sentence, kFocusUnavailable));
    }

    // ---- exhaustive negative control over the whole table ----

    void noSentenceClaimsACauseItsFactsDoNotSupport()
    {
        const QVector<Refusal> refusals = {
            Refusal::None, Refusal::NotInstalled, Refusal::HiddenEntry,
            Refusal::Disabled, Refusal::Unsupported};
        const QStringList intents = {QStringLiteral("LAUNCH"),
                                     QStringLiteral("FOCUS"),
                                     QStringLiteral("REJECT"),
                                     QStringLiteral("IGNORE")};
        for (const Refusal refusal : refusals) {
            for (const bool running : {false, true}) {
                for (const bool ready : {false, true}) {
                    for (const QString &intent : intents) {
                        const QString sentence =
                            DockRefusalText::activationRefusal(
                                QStringLiteral("Mail"), refusal, running,
                                ready, intent);
                        const QByteArray where = QStringLiteral(
                            "refusal=%1 running=%2 ready=%3 intent=%4 -> %5")
                            .arg(int(refusal)).arg(running).arg(ready)
                            .arg(intent, sentence).toUtf8();
                        // Absence is said only for NotInstalled, on a trusted
                        // snapshot, and only when the tile is not running.
                        const bool maySayAbsent = ready && !running
                            && refusal == Refusal::NotInstalled;
                        QVERIFY2(contains(sentence, kNotInstalled)
                                     == maySayAbsent, where.constData());
                        // A running tile was never launched.
                        if (ready && running)
                            QVERIFY2(!contains(sentence, kCouldNotLaunch),
                                     where.constData());
                        // "hidden from this session" is a fact about the
                        // session's app list, so it may only appear when the
                        // launcher said HiddenEntry on a stopped, trusted tile.
                        QVERIFY2(contains(sentence, kHidden)
                                     == (ready && !running
                                         && refusal == Refusal::HiddenEntry),
                                 where.constData());
                        // "launching is off" is a fact about the launcher, so
                        // it may only appear when the launcher said Disabled.
                        QVERIFY2(contains(sentence, kLaunchingOff)
                                     == (ready && !running
                                         && refusal == Refusal::Disabled),
                                 where.constData());
                        // "launcher disabled" is a fact the launcher reports, so
                        // it may only appear on a live tile whose intent was
                        // IGNORE and whose answer was Disabled.
                        QVERIFY2(contains(sentence, QStringLiteral("launcher disabled"))
                                     == (ready && running && refusal == Refusal::Disabled
                                         && intent == QStringLiteral("IGNORE")),
                                 where.constData());
                    }
                }
            }
        }
    }

    // ---- every sentence names the tile the person clicked ----

    void everySentenceNamesTheTile()
    {
        const QVector<Refusal> refusals = {
            Refusal::None, Refusal::NotInstalled, Refusal::HiddenEntry,
            Refusal::Disabled, Refusal::Unsupported};
        for (const Refusal refusal : refusals) {
            for (const bool running : {false, true}) {
                for (const bool ready : {false, true}) {
                    const QString sentence =
                        DockRefusalText::activationRefusal(
                            QStringLiteral("Photos"), refusal, running, ready,
                            QStringLiteral("REJECT"));
                    QVERIFY2(sentence.startsWith(QStringLiteral("Photos ")),
                             qPrintable(sentence));
                }
            }
        }
    }
};

QTEST_MAIN(DockRefusalTextTest)
#include "DockRefusalTextTest.moc"
