#ifndef CANOPY_ENTER_ACTIVATION_H
#define CANOPY_ENTER_ACTIVATION_H

// Enter activates a focused Classic control exactly as Space already does.
//
// Why this exists: every `Button` in Classic is a Qt Quick Control, and
// QQuickAbstractButton::keyPressEvent handles Space and nothing else. A person
// on a desktop shell presses Enter/Return to activate the focused control, so
// Tab-then-Enter did nothing on a dock tile, either dock capsule, the top-bar
// menu buttons and every panel button - while Tab-then-Space worked. This is
// Qt Quick Controls behaviour, not a defect in any one component, so the rule
// is applied once, here, rather than in twenty `Keys.onReturnPressed` copies.
//
// It is a lossless substitution, not a second activation path:
//
//   * only an enabled, visible QQuickAbstractButton with focus is translated,
//     so a control that handles Return itself is untouched - a text field
//     keeps Return (submit/search), the launcher's grid Item keeps its own
//     Keys.onReturnPressed, and a disabled button still lets Return propagate
//     to its parent exactly as before;
//   * the delivered event *is* a Space press/release, so a button takes the
//     same press/release path (pressed state, release-inside test, one
//     clicked() emission) that the keyboard already proved works. There is no
//     second click and no synthesised "activate" that could fire twice.
//
// Header-only and pure: no file, clock, environment variable, socket or
// service. The compiled shell installs one instance on the application (so
// popups, which are their own windows, are covered too), and the offline
// interaction test installs the same class over a real ApplicationWindow, so
// the rule the test proves is the rule the product runs.
#include <QCoreApplication>
#include <QEvent>
#include <QKeyEvent>
#include <QObject>
#include <QQuickItem>
#include <QQuickWindow>
#include <QString>

namespace canopy::classic {

class EnterActivation final : public QObject
{
public:
    explicit EnterActivation(QObject *parent = nullptr) : QObject(parent) {}

    // Watch every window this process presents. One filter, one instance.
    void install()
    {
        if (QCoreApplication *application = QCoreApplication::instance())
            application->installEventFilter(this);
    }

protected:
    bool eventFilter(QObject *watched, QEvent *event) override
    {
        // The translated Space event arrives here too; let it through
        // untouched instead of translating it again.
        if (m_translating)
            return QObject::eventFilter(watched, event);

        const QEvent::Type type = event->type();
        if (type != QEvent::KeyPress && type != QEvent::KeyRelease)
            return QObject::eventFilter(watched, event);

        auto *key = static_cast<QKeyEvent *>(event);
        if (key->key() != Qt::Key_Return && key->key() != Qt::Key_Enter)
            return QObject::eventFilter(watched, event);

        auto *window = qobject_cast<QQuickWindow *>(watched);
        if (window == nullptr)
            return QObject::eventFilter(watched, event);

        // The focused control decides. Anything that is not a button - a text
        // field, a list, the launcher's grid, a menu - keeps its own Return.
        //
        // The class is named rather than cast because Qt Quick Controls ships
        // no public C++ header for AbstractButton (QtQuickTemplates2 installs
        // only private headers, and nothing in Classic includes Qt private
        // API). QObject::inherits() walks the meta-object chain, so every
        // button subclass - Button, ToolButton, MenuItem, CheckBox, the dock
        // tile itself - answers true.
        QQuickItem *focus = window->activeFocusItem();
        if (focus == nullptr || !focus->inherits("QQuickAbstractButton"))
            return QObject::eventFilter(watched, event);
        if (!focus->isEnabled() || !focus->isVisible())
            return QObject::eventFilter(watched, event);

        QKeyEvent space(type, Qt::Key_Space, key->modifiers(),
                        QStringLiteral(" "), key->isAutoRepeat(),
                        key->count());
        m_translating = true;
        QCoreApplication::sendEvent(window, &space);
        m_translating = false;
        return true;
    }

private:
    bool m_translating = false;
};

}  // namespace canopy::classic

#endif  // CANOPY_ENTER_ACTIVATION_H
