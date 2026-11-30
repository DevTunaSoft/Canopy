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
    void hostileInputsNeverWrite();
    void invalidUserAndRootAreRefused_data();
    void invalidUserAndRootAreRefused();
    void boundedEntryCountRefusesOverCapPins();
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
