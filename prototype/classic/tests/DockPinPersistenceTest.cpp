// Offline QTest for DockPinPersistence (port of tests/test_c100_dock_pin_persistence.py).
// No display, no QML. Run with QT_QPA_PLATFORM=offscreen.

#include "DockPinPersistence.h"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QTemporaryDir>
#include <QTest>

using namespace canopy_dock_pins;

namespace {

QByteArray readAll(const QString &path)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return {};
    return file.readAll();
}

QString outcomeName(Outcome outcome)
{
    switch (outcome) {
    case Outcome::Changed: return QStringLiteral("Changed");
    case Outcome::Unchanged: return QStringLiteral("Unchanged");
    case Outcome::InvalidInput: return QStringLiteral("InvalidInput");
    case Outcome::WriteFailed: return QStringLiteral("WriteFailed");
    }
    return QStringLiteral("unknown");
}

} // namespace

class DockPinPersistenceTest : public QObject
{
    Q_OBJECT

private slots:
    void init();
    void cleanup();

    void absentStateIsEmptyAndLoadingWritesNothing();
    void pinOrderSurvivesRestart();
    void unpinAndRepinPersistWithoutDuplicates();
    void profilesKeepTheirOwnOrder();
    void corruptStateIsDiscardedWithoutMutatingTheFile_data();
    void corruptStateIsDiscardedWithoutMutatingTheFile();
    void failedWriteRollsBackMemoryAndKeepsFileAbsent();
    void failedWriteWhenTargetIsLockedRollsBack();
    void hostileInputsNeverWrite();
    void invalidUserAndRootAreRefused_data();
    void invalidUserAndRootAreRefused();
    void boundedEntryCountRefusesOverCapPins();
    void maxLengthIdsFillToCapAndSurviveRestart();
    void idOneOverLengthBoundIsRejected();
    void escapedIdsHitByteCapWithoutWriteFailure();
    void moveClampsAndPersists();
    void canonicalBytesAreDeterministic();
    void noTemporaryFilesRemain();

private:
    QString userDir() const { return m_root.path() + "/users/alice"; }
    QString statePath() const { return userDir() + "/dock_pins.json"; }

    QTemporaryDir m_root;
};

void DockPinPersistenceTest::init()
{
    QVERIFY(m_root.isValid());
}

void DockPinPersistenceTest::cleanup()
{
    // Each test uses a fresh directory under the same QTemporaryDir root.
    QDir(m_root.path()).removeRecursively();
    QVERIFY(QDir().mkpath(m_root.path()));
}

void DockPinPersistenceTest::absentStateIsEmptyAndLoadingWritesNothing()
{
    DockPinStore store(m_root.path(), "alice");
    QVERIFY(store.isValid());
    QCOMPARE(store.snapshot(), QStringList());
    QCOMPARE(store.status(), LoadStatus::Absent);
    QVERIFY(!QFileInfo::exists(statePath()));
    QVERIFY(!QFileInfo::exists(userDir()));
}

void DockPinPersistenceTest::pinOrderSurvivesRestart()
{
    DockPinStore store(m_root.path(), "alice");
    QCOMPARE(store.pin("nemo"), Outcome::Changed);
    QCOMPARE(store.pin("terminal"), Outcome::Changed);
    QCOMPARE(store.pin("files"), Outcome::Changed);
    QCOMPARE(store.snapshot(), (QStringList{"nemo", "terminal", "files"}));
    QCOMPARE(store.move("terminal", 0), Outcome::Changed);
    const QStringList expected{"terminal", "nemo", "files"};
    QCOMPARE(store.snapshot(), expected);

    DockPinStore restarted(m_root.path(), "alice");
    QCOMPARE(restarted.snapshot(), expected);
    QCOMPARE(restarted.status(), LoadStatus::Ok);
    QCOMPARE(restarted.pin("browser"), Outcome::Changed);
    DockPinStore again(m_root.path(), "alice");
    QCOMPARE(again.snapshot(), expected + QStringList{"browser"});
}

void DockPinPersistenceTest::unpinAndRepinPersistWithoutDuplicates()
{
    DockPinStore store(m_root.path(), "alice");
    store.pin("nemo");
    store.pin("terminal");
    QCOMPARE(store.unpin("nemo"), Outcome::Changed);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(), QStringList{"terminal"});
    QCOMPARE(store.unpin("missing"), Outcome::Unchanged);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(), QStringList{"terminal"});
    QCOMPARE(store.pin("terminal"), Outcome::Unchanged);
    store.pin("nemo");
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(),
             (QStringList{"terminal", "nemo"}));
}

void DockPinPersistenceTest::profilesKeepTheirOwnOrder()
{
    DockPinStore alice(m_root.path(), "alice");
    DockPinStore bob(m_root.path(), "bob");
    alice.pin("nemo");
    bob.pin("browser");
    bob.pin("files");
    QCOMPARE(alice.snapshot(), QStringList{"nemo"});
    QCOMPARE(bob.snapshot(), (QStringList{"browser", "files"}));
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(), QStringList{"nemo"});
    QVERIFY(alice.statePath() != bob.statePath());
}

void DockPinPersistenceTest::corruptStateIsDiscardedWithoutMutatingTheFile_data()
{
    QTest::addColumn<QByteArray>("raw");
    QTest::newRow("not json") << QByteArray("{not json");
    QTest::newRow("array root") << QByteArray("[]");
    QTest::newRow("duplicate item") << QByteArray(R"({"version":1,"items":["nemo","nemo"]})");
    QTest::newRow("unknown version") << QByteArray(R"({"version":2,"items":["nemo"]})");
    QTest::newRow("bool version") << QByteArray(R"({"version":true,"items":["nemo"]})");
    QTest::newRow("NaN constant") << QByteArray(R"({"version":NaN,"items":[]})");
    QTest::newRow("items not array") << QByteArray(R"({"version":1,"items":"nemo"})");
    QTest::newRow("non-string item") << QByteArray(R"({"version":1,"items":[7]})");
    QTest::newRow("padded id") << QByteArray(R"({"version":1,"items":[" nemo "]})");
    QTest::newRow("extra key") << QByteArray(R"({"version":1,"items":["nemo"],"extra":1})");
    QTest::newRow("duplicate key") << QByteArray(R"({"version":1,"items":["nemo"],"items":["browser"]})");
    QTest::newRow("lone surrogate") << QByteArray(R"({"version":1,"items":["\ud800"]})");
    QTest::newRow("trailing byte") << QByteArray(R"({"version":1,"items":["nemo"]})") + QByteArray("\xff", 1);
    QTest::newRow("oversized") << (QByteArray(R"({"version":1,"items":[")")
                                   + QByteArray(5000, 'x') + QByteArray(R"("]})"));
    QTest::newRow("invalid utf8 id") << QByteArray("{\"version\":1,\"items\":[\"\xc3\x28\"]}");
    QTest::newRow("too many ids") << [] {
        QByteArray items;
        for (int i = 0; i <= kMaxPins; ++i) {
            if (i)
                items += ',';
            items += "\"app" + QByteArray::number(i) + "\"";
        }
        return QByteArray(R"({"version":1,"items":[)") + items + QByteArray("]}");
    }();
}

void DockPinPersistenceTest::corruptStateIsDiscardedWithoutMutatingTheFile()
{
    QFETCH(QByteArray, raw);
    QDir().mkpath(userDir());
    QFile file(statePath());
    QVERIFY(file.open(QIODevice::WriteOnly));
    file.write(raw);
    file.close();

    DockPinStore store(m_root.path(), "alice");
    QVERIFY(store.isValid());
    QCOMPARE(store.snapshot(), QStringList());
    QCOMPARE(store.status(), LoadStatus::Corrupt);
    QVERIFY(!store.corruptReason().isEmpty());
    QCOMPARE(readAll(statePath()), raw);  // untouched until a user action

    // Recovery: the next user action writes a clean, ordered state.
    QCOMPARE(store.pin("nemo"), Outcome::Changed);
    QCOMPARE(store.snapshot(), QStringList{"nemo"});
    QCOMPARE(store.status(), LoadStatus::Ok);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(), QStringList{"nemo"});
}

void DockPinPersistenceTest::failedWriteRollsBackMemoryAndKeepsFileAbsent()
{
    // A directory at the state path makes the rename-over fail on every host.
    QDir().mkpath(statePath());
    DockPinStore store(m_root.path(), "alice");
    QCOMPARE(store.status(), LoadStatus::Corrupt);
    QCOMPARE(store.pin("nemo"), Outcome::WriteFailed);
    QCOMPARE(store.snapshot(), QStringList());
    QVERIFY(!store.lastError().isEmpty());
    QVERIFY(QFileInfo(statePath()).isDir());
    QCOMPARE(QDir(userDir()).entryList(QDir::Files | QDir::Hidden).size(), 0);
}

void DockPinPersistenceTest::failedWriteWhenTargetIsLockedRollsBack()
{
#ifdef Q_OS_WIN
    DockPinStore store(m_root.path(), "alice");
    QCOMPARE(store.pin("nemo"), Outcome::Changed);
    const QByteArray before = readAll(statePath());
    QVERIFY(!before.isEmpty());

    // Qt opens the target without FILE_SHARE_DELETE, so the replace-by-rename
    // in QSaveFile::commit() must fail while this handle stays open.
    QFile lock(statePath());
    QVERIFY(lock.open(QIODevice::ReadOnly));

    QCOMPARE(store.pin("browser"), Outcome::WriteFailed);
    QVERIFY(!store.lastError().isEmpty());
    QCOMPARE(store.snapshot(), QStringList{"nemo"});
    QCOMPARE(readAll(statePath()), before);
    QCOMPARE(QDir(userDir()).entryList(QDir::Files | QDir::Hidden),
             QStringList{"dock_pins.json"});

    // The same mutation succeeds once the lock is released: the lock was the cause.
    lock.close();
    QCOMPARE(store.pin("browser"), Outcome::Changed);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(),
             (QStringList{"nemo", "browser"}));
#else
    QSKIP("Windows share-mode semantics: rename-over of an open target");
#endif
}

void DockPinPersistenceTest::hostileInputsNeverWrite()
{
    DockPinStore store(m_root.path(), "alice");
    const QStringList hostile{
        QString(), " nemo ", QString(kMaxIdLength + 1, 'x'), QStringLiteral("nemo\n"),
    };
    for (const QString &appId : hostile) {
        QCOMPARE(store.pin(appId), Outcome::InvalidInput);
        QCOMPARE(store.unpin(appId), Outcome::InvalidInput);
        QCOMPARE(store.move(appId, 0), Outcome::InvalidInput);
    }
    QCOMPARE(store.snapshot(), QStringList());
    QVERIFY(!QFileInfo::exists(statePath()));
}

void DockPinPersistenceTest::invalidUserAndRootAreRefused_data()
{
    QTest::addColumn<QString>("user");
    QTest::addColumn<bool>("rootExists");
    QTest::newRow("empty user") << QString() << true;
    QTest::newRow("upper case alias") << QString("ALICE") << true;
    QTest::newRow("traversal") << QString("../bob") << true;
    QTest::newRow("separator") << QString("a/b") << true;
    QTest::newRow("leading dot") << QString(".hidden") << true;
    QTest::newRow("missing root") << QString("alice") << false;
}

void DockPinPersistenceTest::invalidUserAndRootAreRefused()
{
    QFETCH(QString, user);
    QFETCH(bool, rootExists);
    const QString root = rootExists ? m_root.path() : m_root.path() + "/absent";
    DockPinStore store(root, user);
    QVERIFY(!store.isValid());
    QCOMPARE(store.status(), LoadStatus::Invalid);
    QVERIFY(!store.configError().isEmpty());
    QCOMPARE(store.pin("nemo"), Outcome::InvalidInput);
    QVERIFY(!QFileInfo::exists(m_root.path() + "/users"));
}

void DockPinPersistenceTest::boundedEntryCountRefusesOverCapPins()
{
    DockPinStore store(m_root.path(), "alice");
    for (int i = 0; i < kMaxPins; ++i)
        QCOMPARE(store.pin("app" + QString::number(i)), Outcome::Changed);
    QCOMPARE(store.size(), kMaxPins);
    QCOMPARE(store.pin("overflow"), Outcome::Unchanged);
    QCOMPARE(store.size(), kMaxPins);
    QVERIFY(!store.contains("overflow"));
    QCOMPARE(DockPinStore(m_root.path(), "alice").size(), kMaxPins);
}

namespace {

// Distinct id of exactly `length` characters: "pNN" + 'x' filler.
QString paddedId(int index, int length)
{
    return QStringLiteral("p%1").arg(index, 2, 10, QLatin1Char('0'))
        + QString(length - 3, QLatin1Char('x'));
}

} // namespace

void DockPinPersistenceTest::maxLengthIdsFillToCapAndSurviveRestart()
{
    DockPinStore store(m_root.path(), "alice");
    QStringList expected;
    for (int i = 0; i < kMaxPins; ++i) {
        const QString appId = paddedId(i, kMaxIdLength);
        QCOMPARE(appId.length(), kMaxIdLength);
        const Outcome outcome = store.pin(appId);
        QVERIFY2(outcome == Outcome::Changed,
                 qPrintable(QStringLiteral("pin %1 returned %2 (lastError: %3)")
                                .arg(i + 1).arg(outcomeName(outcome))
                                .arg(store.lastError())));
        expected.append(appId);
    }
    QCOMPARE(store.size(), kMaxPins);
    QCOMPARE(store.snapshot(), expected);
    // Measured from the real serializer: 64 ids of kMaxIdLength (60) ASCII chars.
    QCOMPARE(QFileInfo(statePath()).size(), qint64{4055});
    QVERIFY(QFileInfo(statePath()).size() <= kMaxStateBytes);

    DockPinStore restarted(m_root.path(), "alice");
    QCOMPARE(restarted.status(), LoadStatus::Ok);
    QCOMPARE(restarted.snapshot(), expected);

    const QByteArray before = readAll(statePath());
    const Outcome overflow = restarted.pin(paddedId(kMaxPins, kMaxIdLength));
    QVERIFY2(overflow == Outcome::Unchanged,
             qPrintable(QStringLiteral("65th pin returned %1").arg(outcomeName(overflow))));
    QCOMPARE(restarted.size(), kMaxPins);
    QCOMPARE(readAll(statePath()), before);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(), expected);
}

void DockPinPersistenceTest::idOneOverLengthBoundIsRejected()
{
    QCOMPARE(kMaxIdLength, 60);
    DockPinStore store(m_root.path(), "alice");
    const QString atBound = QString(kMaxIdLength, QLatin1Char('a'));
    const QString overBound = QString(kMaxIdLength + 1, QLatin1Char('a'));
    QVERIFY(DockPinStore::isValidId(atBound));
    QVERIFY(!DockPinStore::isValidId(overBound));
    QCOMPARE(store.pin(overBound), Outcome::InvalidInput);
    QCOMPARE(store.unpin(overBound), Outcome::InvalidInput);
    QCOMPARE(store.move(overBound, 0), Outcome::InvalidInput);
    QCOMPARE(store.pin(atBound), Outcome::Changed);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(), QStringList{atBound});
}

void DockPinPersistenceTest::escapedIdsHitByteCapWithoutWriteFailure()
{
    // Each quote costs two bytes in JSON, so these ids reach kMaxStateBytes
    // before kMaxPins. The store must refuse with Unchanged, never WriteFailed.
    QCOMPARE(kMaxIdLength, 60);
    DockPinStore store(m_root.path(), "alice");
    // Per pin: 2 quotes + 3 plain + 57 escaped quotes (2 bytes each) + comma = 120.
    // 24 + 33 * 119 + 32 = 3983 <= 4096; a 34th pin would be 4103 > 4096.
    const int pinsBeforeCap = 33;
    for (int i = 0; i < pinsBeforeCap; ++i) {
        const QString appId = QStringLiteral("q%1").arg(i, 2, 10, QLatin1Char('0'))
            + QString(kMaxIdLength - 3, QLatin1Char('"'));
        const Outcome outcome = store.pin(appId);
        QVERIFY2(outcome == Outcome::Changed,
                 qPrintable(QStringLiteral("escaped pin %1 returned %2")
                                .arg(i + 1).arg(outcomeName(outcome))));
    }
    QCOMPARE(QFileInfo(statePath()).size(), qint64{3983});
    const QByteArray before = readAll(statePath());
    const QString next = QStringLiteral("q99") + QString(kMaxIdLength - 3, QLatin1Char('"'));
    const Outcome outcome = store.pin(next);
    QVERIFY2(outcome == Outcome::Unchanged,
             qPrintable(QStringLiteral("34th escaped pin returned %1 (lastError: %2)")
                            .arg(outcomeName(outcome), store.lastError())));
    QVERIFY(store.lastError().isEmpty());
    QCOMPARE(readAll(statePath()), before);
    QVERIFY(QFileInfo(statePath()).size() <= kMaxStateBytes);
    QCOMPARE(DockPinStore(m_root.path(), "alice").size(), pinsBeforeCap);
}

void DockPinPersistenceTest::moveClampsAndPersists()
{
    DockPinStore store(m_root.path(), "alice");
    store.pin("a");
    store.pin("b");
    store.pin("c");
    QCOMPARE(store.move("a", 99), Outcome::Changed);
    QCOMPARE(store.snapshot(), (QStringList{"b", "c", "a"}));
    QCOMPARE(store.move("a", -5), Outcome::Changed);
    QCOMPARE(store.snapshot(), (QStringList{"a", "b", "c"}));
    QCOMPARE(store.move("missing", 0), Outcome::Unchanged);
    QCOMPARE(DockPinStore(m_root.path(), "alice").snapshot(),
             (QStringList{"a", "b", "c"}));
    QCOMPARE(store.indexOf("c"), 2);
    QCOMPARE(store.indexOf("missing"), -1);
}

void DockPinPersistenceTest::canonicalBytesAreDeterministic()
{
    DockPinStore store(m_root.path(), "alice");
    QCOMPARE(store.pin("nemo"), Outcome::Changed);
    QCOMPARE(readAll(statePath()), QByteArray(R"({"items":["nemo"],"version":1})"));
}

void DockPinPersistenceTest::noTemporaryFilesRemain()
{
    DockPinStore store(m_root.path(), "alice");
    store.pin("nemo");
    store.pin("terminal");
    const QStringList entries = QDir(userDir()).entryList(QDir::Files | QDir::Hidden);
    QCOMPARE(entries, QStringList{"dock_pins.json"});
}

QTEST_APPLESS_MAIN(DockPinPersistenceTest)
#include "DockPinPersistenceTest.moc"
