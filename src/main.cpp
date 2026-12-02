#include <QApplication>
#include <QDateTime>
#include <QDesktopServices>
#include <QKeyEvent>
#include <QLinearGradient>
#include <QPainter>
#include <QTimer>
#include <QUrl>
#include <QWidget>

class ZeroTV final : public QWidget {
    int section_ = 0;
    int focus_ = 0;
    const QStringList nav_{"Home", "Discover", "Apps", "Library", "Settings"};
    struct Card { QString title, subtitle, tag; QColor color; };
    const QList<Card> cards_{
        {"Continue watching", "Pick up where you left off", "RESUME", QColor("#244d68")},
        {"YouTube", "Videos, music and creators", "APP", QColor("#71302c")},
        {"Your media", "Play files from this device", "LOCAL", QColor("#2c5548")},
        {"Discover", "Find something worth watching", "EXPLORE", QColor("#4b3b69")}
    };

    static void label(QPainter& p, int x, int y, const QString& value, int size,
                      const QColor& color, QFont::Weight weight = QFont::Normal) {
        QFont f("DejaVu Sans");
        f.setPixelSize(size);
        f.setWeight(weight);
        p.setFont(f);
        p.setPen(color);
        p.drawText(x, y, value);
    }

protected:
    void paintEvent(QPaintEvent*) override {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing, true);
        p.scale(width() / 1920.0, height() / 1080.0);

        QLinearGradient bg(0, 0, 0, 1080);
        bg.setColorAt(0, QColor("#111a29"));
        bg.setColorAt(0.58, QColor("#090d15"));
        bg.setColorAt(1, QColor("#07090e"));
        p.fillRect(0, 0, 1920, 1080, bg);

        QLinearGradient glow(320, 250, 1500, 750);
        glow.setColorAt(0, QColor(35, 63, 101, 105));
        glow.setColorAt(1, QColor(9, 13, 21, 0));
        p.setPen(Qt::NoPen);
        p.setBrush(glow);
        p.drawRoundedRect(320, 220, 1500, 560, 42, 42);

        p.fillRect(0, 0, 300, 1080, QColor(8, 11, 17, 246));
        label(p, 54, 91, "ZERO", 52, QColor("#f4f6fa"), QFont::Bold);
        label(p, 178, 91, "TV", 52, QColor("#83aaff"), QFont::Bold);
        label(p, 56, 125, "SMART ENTERTAINMENT", 15, QColor("#718096"), QFont::DemiBold);

        for (int i = 0; i < nav_.size(); ++i) {
            const int y = 220 + i * 78;
            if (i == section_) {
                p.setBrush(QColor("#1d2b40"));
                p.drawRoundedRect(28, y - 42, 244, 58, 12, 12);
                p.fillRect(28, y - 42, 4, 58, QColor("#7da5ff"));
            }
            label(p, 62, y, nav_[i], 25,
                  i == section_ ? QColor("#f6f8ff") : QColor("#929daf"),
                  i == section_ ? QFont::DemiBold : QFont::Normal);
        }
        label(p, 58, 968, "CONNECTED DISPLAY", 14, QColor("#65748a"), QFont::DemiBold);
        label(p, 58, 1000, "PHILIPS  •  1080p / 60", 16, QColor("#a8b5c9"));

        label(p, 360, 82, "YOUR SPACE  /  ZERO TV", 15, QColor("#91a3bd"), QFont::DemiBold);
        label(p, 360, 174, section_ == 0 ? "Good evening." : nav_[section_] + ".", 54,
              QColor("#f8f9fc"), QFont::Bold);
        label(p, 360, 222, "Everything you love, in one place.", 23, QColor("#9caabd"));
        label(p, 1665, 86, QDateTime::currentDateTime().toString("HH:mm"), 42,
              QColor("#f5f7fc"), QFont::DemiBold);

        p.setBrush(QColor("#172337"));
        p.setPen(QPen(QColor("#293b56"), 1));
        p.drawRoundedRect(360, 270, 1460, 300, 24, 24);
        p.fillRect(402, 312, 6, 214, QColor("#789fff"));
        label(p, 438, 350, "ZERO TV  /  THE BIG SCREEN", 16, QColor("#91afe8"), QFont::DemiBold);
        label(p, 438, 420, "Entertainment,", 54, QColor("#f9fafc"), QFont::Bold);
        label(p, 438, 482, "without the noise.", 54, QColor("#f9fafc"), QFont::Bold);
        label(p, 442, 530, "Your screen. Your rules.", 22, QColor("#a5b4ca"));

        label(p, 360, 630, "PICK UP WHERE YOU LEFT OFF", 15, QColor("#91a3bd"), QFont::DemiBold);
        const int cardW = 340, cardY = 674, gap = 25;
        for (int i = 0; i < cards_.size(); ++i) {
            const int x = 360 + i * (cardW + gap);
            const bool selected = i == focus_;
            p.setBrush(selected ? QColor("#263650") : QColor("#171f2d"));
            p.setPen(QPen(selected ? QColor("#7da5ff") : QColor("#273246"), selected ? 3 : 1));
            p.drawRoundedRect(x, cardY, cardW, 230, 18, 18);
            p.setPen(Qt::NoPen);
            p.setBrush(cards_[i].color);
            p.drawRoundedRect(x + 13, cardY + 13, cardW - 26, 124, 13, 13);
            p.fillRect(x + 36, cardY + 37, 4, 76, QColor(235, 240, 255, 190));
            label(p, x + 58, cardY + 83, cards_[i].tag, 15, QColor("#f0f3fa"), QFont::DemiBold);
            label(p, x + 22, cardY + 177, cards_[i].title, 19, QColor("#f5f7fb"), QFont::DemiBold);
            label(p, x + 22, cardY + 207, cards_[i].subtitle, 14, QColor("#9baabd"));
        }
        label(p, 360, 1030, "←  →  Sections     ↑  ↓  Select     ENTER  Open     ESC  Exit",
              15, QColor("#77869d"));
        p.end();
    }

    void keyPressEvent(QKeyEvent* e) override {
        switch (e->key()) {
        case Qt::Key_Escape: close(); return;
        case Qt::Key_Left: section_ = (section_ + nav_.size() - 1) % nav_.size(); break;
        case Qt::Key_Right: section_ = (section_ + 1) % nav_.size(); break;
        case Qt::Key_Up: focus_ = (focus_ + cards_.size() - 1) % cards_.size(); break;
        case Qt::Key_Down: focus_ = (focus_ + 1) % cards_.size(); break;
        case Qt::Key_Return:
        case Qt::Key_Enter:
            if (focus_ == 1) QDesktopServices::openUrl(QUrl("https://www.youtube.com/tv"));
            else if (focus_ == 2) QDesktopServices::openUrl(QUrl::fromLocalFile("/home"));
            break;
        default: QWidget::keyPressEvent(e); return;
        }
        update();
    }

public:
    ZeroTV() {
        setWindowTitle("ZERO TV");
        setWindowFlags(Qt::Window | Qt::FramelessWindowHint);
        setFocusPolicy(Qt::StrongFocus);
        setAttribute(Qt::WA_OpaquePaintEvent);
        resize(1920, 1080);
        QTimer* clock = new QTimer(this);
        connect(clock, &QTimer::timeout, this, QOverload<>::of(&ZeroTV::update));
        clock->start(30000);
    }
};

int main(int argc, char** argv) {
    QApplication app(argc, argv);
    ZeroTV window;
    window.showFullScreen();
    window.setFocus();
    return app.exec();
}
